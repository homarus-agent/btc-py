#!/usr/bin/env python3
"""
Educational brute-force demo: randomly generates Bitcoin private keys,
derives their legacy (P2PKH) addresses, and checks them against a target
list (e.g. early_unspent_50btc.csv). Prints throughput and a realistic
estimate of time-to-exhaustion, so you can see just how astronomically
large the keyspace is.

This will not meaningfully increase your odds of finding a match. The
private key space is 2^256; even at billions of guesses per second, the
expected time to find one specific key exceeds the age of the universe by
many, many orders of magnitude. This script is for learning, not for
"wallet recovery."

Usage (with uv):
    uv run brute_force_search.py --targets early_unspent_50btc.csv
    uv run brute_force_search.py --targets early_unspent_50btc.csv --seconds 30
    uv run brute_force_search.py --targets early_unspent_50btc.csv --workers 8
"""

import argparse
import csv
import hashlib
import multiprocessing as mp
import os
import secrets
import sys
import time

B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SECP256K1_ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


# ---------------------------------------------------------------------------
# Key / address derivation
# ---------------------------------------------------------------------------

try:
    from coincurve import PrivateKey as _CoincurvePrivateKey
    HAVE_COINCURVE = True
except ImportError:
    HAVE_COINCURVE = False
    from ecdsa import SigningKey, SECP256k1


def ripemd160(data):
    try:
        h = hashlib.new("ripemd160")
        h.update(data)
        return h.digest()
    except ValueError:
        from Crypto.Hash import RIPEMD160
        return RIPEMD160.new(data).digest()


def base58check(payload):
    checksum = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    data = payload + checksum
    num = int.from_bytes(data, "big")
    encoded = ""
    while num > 0:
        num, rem = divmod(num, 58)
        encoded = B58_ALPHABET[rem] + encoded
    leading_zeros = len(data) - len(data.lstrip(b"\x00"))
    return "1" * leading_zeros + encoded


def privkey_to_pubkey_bytes(priv_int, compressed):
    if HAVE_COINCURVE:
        priv_bytes = priv_int.to_bytes(32, "big")
        pk = _CoincurvePrivateKey(priv_bytes)
        return pk.public_key.format(compressed=compressed)
    else:
        sk = SigningKey.from_secret_exponent(priv_int, curve=SECP256k1)
        vk = sk.get_verifying_key()
        x = vk.pubkey.point.x()
        y = vk.pubkey.point.y()
        if compressed:
            prefix = b"\x02" if y % 2 == 0 else b"\x03"
            return prefix + x.to_bytes(32, "big")
        else:
            return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def pubkey_to_address(pubkey_bytes):
    hash160 = ripemd160(hashlib.sha256(pubkey_bytes).digest())
    return base58check(b"\x00" + hash160)


def random_private_key():
    while True:
        candidate = secrets.randbelow(SECP256K1_ORDER - 1) + 1
        if 0 < candidate < SECP256K1_ORDER:
            return candidate


def int_to_wif(priv_int, compressed=True):
    priv_bytes = priv_int.to_bytes(32, "big")
    payload = b"\x80" + priv_bytes + (b"\x01" if compressed else b"")
    return base58check(payload)


# ---------------------------------------------------------------------------
# Target loading
# ---------------------------------------------------------------------------

def load_targets(csv_path):
    targets = set()
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if "address" not in (reader.fieldnames or []):
            raise ValueError("CSV must have an 'address' column. Found: " + str(reader.fieldnames))
        for row in reader:
            addr = row.get("address", "").strip()
            if addr and addr != "UNKNOWN":
                targets.add(addr)
    return targets


# ---------------------------------------------------------------------------
# Worker process
# ---------------------------------------------------------------------------

def worker(worker_id, targets, stop_event, counter, found_queue, check_both_formats):
    local_count = 0
    report_every = 2000
    while not stop_event.is_set():
        priv_int = random_private_key()

        pub_uncompressed = privkey_to_pubkey_bytes(priv_int, False)
        addr_uncompressed = pubkey_to_address(pub_uncompressed)

        hit_address = None
        if addr_uncompressed in targets:
            hit_address = addr_uncompressed

        if hit_address is None and check_both_formats:
            pub_compressed = privkey_to_pubkey_bytes(priv_int, True)
            addr_compressed = pubkey_to_address(pub_compressed)
            if addr_compressed in targets:
                hit_address = addr_compressed

        if hit_address:
            found_queue.put({
                "worker": worker_id,
                "private_key_hex": "%064x" % priv_int,
                "wif": int_to_wif(priv_int),
                "address": hit_address,
            })
            stop_event.set()
            break

        local_count += 1
        if local_count % report_every == 0:
            with counter.get_lock():
                counter.value += report_every
            local_count = 0

    with counter.get_lock():
        counter.value += local_count


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def format_duration(seconds):
    units = [
        ("years", 365.25 * 24 * 3600),
        ("days", 24 * 3600),
        ("hours", 3600),
        ("minutes", 60),
    ]
    for name, size in units:
        if seconds >= size:
            return "%.3g %s" % (seconds / size, name)
    return "%.2f seconds" % seconds


def main():
    parser = argparse.ArgumentParser(description="Brute-force BTC private key search (educational).")
    parser.add_argument("--targets", required=True, help="CSV file with an 'address' column.")
    parser.add_argument("--seconds", type=float, default=0, help="Stop after this many seconds (0 = run until Ctrl+C or a match).")
    parser.add_argument("--workers", type=int, default=max(1, os.cpu_count() - 1), help="Number of parallel processes (default: CPU count - 1).")
    parser.add_argument("--both-formats", action="store_true", help="Also check the compressed-pubkey address for each key (slower, more thorough).")
    args = parser.parse_args()

    if not HAVE_COINCURVE:
        print("Note: 'coincurve' not installed, falling back to pure-Python ECDSA (much slower).")
        print("      It should have installed automatically via pyproject.toml.\n")

    print("Loading targets from " + args.targets + " ...")
    targets = load_targets(args.targets)
    if not targets:
        print("No usable addresses found in that CSV (need an 'address' column).")
        sys.exit(1)
    print("Loaded " + str(len(targets)) + " target addresses.\n")

    keyspace = SECP256K1_ORDER
    print("Private key space size: ~%.3e" % keyspace)
    print("Target addresses:       " + str(len(targets)))
    print("Effective odds per guess: ~%.3e\n" % (len(targets) / keyspace))

    manager = mp.Manager()
    stop_event = manager.Event()
    found_queue = manager.Queue()
    counter = mp.Value("l", 0)

    procs = []
    for i in range(args.workers):
        p = mp.Process(target=worker, args=(i, targets, stop_event, counter, found_queue, args.both_formats))
        p.start()
        procs.append(p)

    print("Running with " + str(args.workers) + " worker process(es). Press Ctrl+C to stop.\n")
    start_time = time.time()
    last_report = start_time
    last_count = 0

    try:
        while True:
            time.sleep(1)
            elapsed = time.time() - start_time

            if not found_queue.empty():
                result = found_queue.get()
                print("\n*** MATCH FOUND ***")
                print(result)
                print("\n(Yes, really -- if this ever happens for real, stop and verify "
                      "independently before trusting it; it's astronomically more likely "
                      "to be a bug than a genuine collision.)")
                break

            if time.time() - last_report >= 5:
                with counter.get_lock():
                    current = counter.value
                rate = (current - last_count) / (time.time() - last_report)
                last_count = current
                last_report = time.time()

                if rate > 0:
                    remaining_keys = keyspace / max(len(targets), 1)
                    eta_seconds = remaining_keys / rate
                    eta_str = format_duration(eta_seconds)
                else:
                    eta_str = "n/a"

                print("[%.0fs] checked ~%s keys | %s keys/sec | expected time to a match: %s" % (
                    elapsed, "{:,}".format(current), "{:,.0f}".format(rate), eta_str))

            if args.seconds and elapsed >= args.seconds:
                print("\nTime limit reached, stopping.")
                break
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        stop_event.set()
        for p in procs:
            p.join(timeout=2)
        for p in procs:
            if p.is_alive():
                p.terminate()


if __name__ == "__main__":
    main()