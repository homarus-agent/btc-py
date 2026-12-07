"""Loop over Bitcoin addresses and report their balances via Blockstream Esplora."""

from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
from urllib.parse import quote

API_HOST = "blockstream.info"
REQUEST_TIMEOUT_SECONDS = 15


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Loop over Bitcoin addresses and report confirmed/pending balances "
            "from Blockstream Esplora. Addresses come from the command line, "
            "a file, or stdin (one per line)."
        )
    )
    parser.add_argument(
        "addresses",
        nargs="*",
        help="Bitcoin addresses to check (for example, bc1..., 1..., or 3...).",
    )
    parser.add_argument(
        "-f",
        "--file",
        dest="file",
        default=None,
        metavar="FILE",
        help="Read addresses from FILE, one per line ('-' reads stdin).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        metavar="SECONDS",
        help="Pause between API requests (default: 1.0).",
    )
    parser.add_argument(
        "--watch",
        type=float,
        default=0,
        metavar="SECONDS",
        help="Re-poll every address forever with this pause between rounds.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print one aggregated JSON document instead of per-address lines.",
    )
    return parser


def collect_addresses(args: argparse.Namespace) -> list[str]:
    """Gather addresses from the command line, a file, or stdin."""
    addresses: list[str] = [address.strip() for address in args.addresses]
    if args.file is not None:
        if args.file == "-":
            lines = sys.stdin.read().splitlines()
        else:
            with open(args.file, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        addresses.extend(line.strip() for line in lines)
    seen: set[str] = set()
    unique = []
    for address in addresses:
        if address and address not in seen:
            seen.add(address)
            unique.append(address)
    return unique


def get_address_summary(address: str) -> dict:
    """Request and summarize one address's stats from Blockstream Esplora.

    Args:
        address: Bitcoin address to look up.

    Returns:
        A dictionary with confirmed and pending balances in satoshis and the
        transaction counts.

    Raises:
        RuntimeError: If the API returns a non-success or unexpected response.
        OSError: If the network request cannot be completed.
    """
    encoded_address = quote(address, safe="")
    connection = http.client.HTTPSConnection(API_HOST, timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        connection.request("GET", f"/api/address/{encoded_address}")
        response = connection.getresponse()
        response_body = response.read().decode("utf-8", errors="replace")
    finally:
        connection.close()

    if response.status != http.HTTPStatus.OK:
        raise RuntimeError(
            f"Blockstream returned HTTP {response.status} {response.reason}: {response_body}"
        )

    try:
        details = json.loads(response_body)
        chain_stats = details["chain_stats"]
        mempool_stats = details["mempool_stats"]
        summary = {
            "address": address,
            "tx_count": chain_stats["tx_count"] + mempool_stats["tx_count"],
            "confirmed_balance": chain_stats["funded_txo_sum"] - chain_stats["spent_txo_sum"],
            "pending_balance": (
                mempool_stats["funded_txo_sum"] - mempool_stats["spent_txo_sum"]
            ),
        }
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise RuntimeError("Blockstream returned an unexpected address response.") from error

    summary["balance"] = summary["confirmed_balance"] + summary["pending_balance"]
    return summary


def run_round(addresses: list[str], interval: float) -> list[dict]:
    """Poll every address once and return the per-address summaries."""
    summaries = []
    for index, address in enumerate(addresses):
        if index > 0 and interval > 0:
            time.sleep(interval)
        try:
            summaries.append(get_address_summary(address))
        except (OSError, http.client.HTTPException, RuntimeError) as error:
            summaries.append({"address": address, "error": str(error)})
    return summaries


def print_lines(summaries: list[dict]) -> int:
    """Print one line per address plus a total; return the grand balance."""
    total = 0
    for entry in summaries:
        if "error" in entry:
            print(f"{entry['address']}  ERROR: {entry['error']}")
            continue
        total += entry["balance"]
        print(
            f"{entry['address']}  balance: {entry['balance']} sat "
            f"(confirmed: {entry['confirmed_balance']}, pending: {entry['pending_balance']}, "
            f"txs: {entry['tx_count']})"
        )
    print(f"TOTAL: {total} sat")
    return total


def main() -> int:
    """Parse arguments, poll the addresses, and report the balances."""
    args = build_parser().parse_args()
    addresses = collect_addresses(args)

    if not addresses:
        print("Error: no addresses given (use arguments, --file, or stdin).", file=sys.stderr)
        return 2

    try:
        while True:
            summaries = run_round(addresses, args.interval)
            if args.json:
                total = sum(entry.get("balance", 0) for entry in summaries)
                print(json.dumps({"addresses": summaries, "total_balance": total}, indent=2))
            else:
                print_lines(summaries)
            if args.watch <= 0:
                break
            print("---")
            time.sleep(args.watch)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except OSError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
