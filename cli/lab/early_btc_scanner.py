#!/usr/bin/env python3
"""
Builds a CSV of early Bitcoin coinbase outputs (50 BTC rewards) that are
still unspent, using the public Blockstream Esplora API.

Usage (with uv):
    uv run scan_blocks.py                # finds 100 unspent early rewards
    uv run scan_blocks.py 250            # finds 250 instead

Output:
    early_bitcoin_unspent_50btc_rewards.csv

Notes:
- Early coinbase outputs used pay-to-public-key (P2PK) scripts, so the
  address is derived from the public key (hash160 + Base58Check).
- "Unspent" is checked per coinbase output (txid:0), which is the accurate
  test for "this specific 50 BTC reward has never moved".
- Requires only the Python standard library plus the fallback extra if your
  OpenSSL build lacks RIPEMD-160 (uv run --extra fallback scan_blocks.py).
"""

import csv
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = "https://blockstream.info/api"
OUTPUT_FILE = "early_bitcoin_unspent_50btc_rewards.csv"
REWARD_SATS = 50 * 100_000_000
START_HEIGHT = 1          # block 0 (genesis) is unspendable, so skip it
MAX_HEIGHT = 60_000       # safety limit on how far to scan
DELAY_SECONDS = 0.25      # be polite to the API
B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def http_get(path, as_json=True, retries=5):
    """GET a path from the API with simple retry/backoff."""
    url = f"{API}{path}"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "early-btc-scan/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body) if as_json else body.strip()
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
            wait = 2 ** attempt
            print(f"  request failed ({exc}); retrying in {wait}s...", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError(f"Giving up on {url}")


def ripemd160(data: bytes) -> bytes:
    """RIPEMD-160 with a fallback for OpenSSL builds that dropped it."""
    try:
        h = hashlib.new("ripemd160")
        h.update(data)
        return h.digest()
    except ValueError:
        from Crypto.Hash import RIPEMD160  # from pycryptodome fallback extra
        return RIPEMD160.new(data).digest()


def base58check(payload: bytes) -> str:
    checksum = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    data = payload + checksum
    num = int.from_bytes(data, "big")
    encoded = ""
    while num > 0:
        num, rem = divmod(num, 58)
        encoded = B58_ALPHABET[rem] + encoded
    leading_zeros = len(data) - len(data.lstrip(b"\x00"))
    return "1" * leading_zeros + encoded


def p2pk_to_address(pubkey_hex: str) -> str:
    """Convert a raw public key into its legacy P2PKH address."""
    pubkey = bytes.fromhex(pubkey_hex)
    hash160 = ripemd160(hashlib.sha256(pubkey).digest())
    return base58check(b"\x00" + hash160)


def extract_address(vout: dict) -> str:
    """Get an address from a coinbase output, deriving it for P2PK scripts."""
    if vout.get("scriptpubkey_address"):
        return vout["scriptpubkey_address"]
    script_hex = vout.get("scriptpubkey", "")
    # P2PK: <push 65 bytes> <pubkey> OP_CHECKSIG   (uncompressed key)
    if vout.get("scriptpubkey_type") == "p2pk" or script_hex.endswith("ac"):
        pubkey_hex = script_hex[2:-2]
        if len(pubkey_hex) in (66, 130):
            return p2pk_to_address(pubkey_hex)
    return "UNKNOWN"


def main():
    target = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    rows = []
    height = START_HEIGHT

    print(f"Scanning from block {START_HEIGHT} for {target} unspent 50 BTC rewards...")

    while len(rows) < target and height <= MAX_HEIGHT:
        block_hash = http_get(f"/block-height/{height}", as_json=False)
        time.sleep(DELAY_SECONDS)

        coinbase_txid = http_get(f"/block/{block_hash}/txid/0", as_json=False)
        time.sleep(DELAY_SECONDS)

        tx = http_get(f"/tx/{coinbase_txid}")
        time.sleep(DELAY_SECONDS)

        vout = tx["vout"][0]
        if vout["value"] == REWARD_SATS:
            outspend = http_get(f"/tx/{coinbase_txid}/outspend/0")
            time.sleep(DELAY_SECONDS)

            if not outspend.get("spent", True):
                block_time = tx["status"].get("block_time")
                date = (
                    datetime.fromtimestamp(block_time, tz=timezone.utc).strftime("%Y-%m-%d")
                    if block_time else ""
                )
                address = extract_address(vout)
                rows.append({
                    "block_height": height,
                    "date_utc": date,
                    "address": address,
                    "coinbase_txid": coinbase_txid,
                    "value_btc": 50,
                    "script_type": vout.get("scriptpubkey_type", ""),
                })
                print(f"  [{len(rows)}/{target}] block {height}: {address}")

        height += 1

    with open(OUTPUT_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["block_height", "date_utc", "address", "coinbase_txid",
                        "value_btc", "script_type"],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nWrote {len(rows)} rows to {OUTPUT_FILE} (scanned up to block {height - 1}).")
    if len(rows) < target:
        print("Target not reached; raise MAX_HEIGHT to scan further.")


if __name__ == "__main__":
    main()