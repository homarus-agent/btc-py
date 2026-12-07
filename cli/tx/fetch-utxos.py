#!/usr/bin/env python3
"""Fetch the unspent outputs (UTXOs) of Bitcoin addresses via Esplora APIs.

The JSON array printed by this tool is what create-tx.py consumes through its
--from-file option.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error

from tx_common import ESPLORA_BASES, http_get_json


def fetch_utxos(address: str) -> list[dict]:
    """Return the UTXO documents of one address, tagged with the address."""
    errors = []
    for base in ESPLORA_BASES:
        try:
            utxos = http_get_json(f"{base}/address/{address}/utxo")
        except (OSError, ValueError, urllib.error.URLError) as error:
            errors.append(f"{base}: {error}")
            continue
        if not isinstance(utxos, list):
            errors.append(f"{base}: unexpected response")
            continue
        return [
            {
                "address": address,
                "txid": utxo.get("txid"),
                "vout": utxo.get("vout"),
                "value": utxo.get("value"),
                "status": utxo.get("status", {}),
            }
            for utxo in utxos
        ]
    raise RuntimeError(f"could not fetch UTXOs for {address}; " + "; ".join(errors))


def collect_addresses(args: argparse.Namespace) -> list[str]:
    """Gather addresses from the command line, a file, or stdin."""
    addresses = [address.strip() for address in args.addresses]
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


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Fetch UTXOs for one or more addresses. Addresses come from the "
            "command line, a file, or stdin (one per line); output is a JSON "
            "array compatible with create-tx.py --from-file."
        )
    )
    parser.add_argument("addresses", nargs="*", help="Bitcoin addresses to query.")
    parser.add_argument(
        "-f",
        "--file",
        dest="file",
        default=None,
        metavar="FILE",
        help="Read addresses from FILE, one per line ('-' reads stdin).",
    )
    parser.add_argument(
        "--confirmed",
        action="store_true",
        help="Only include UTXOs with at least one confirmation.",
    )
    return parser


def main() -> int:
    """Fetch the UTXOs of every address and print one JSON array."""
    args = build_parser().parse_args()
    addresses = collect_addresses(args)

    if not addresses:
        print("Error: no addresses given (use arguments, --file, or stdin).", file=sys.stderr)
        return 2

    all_utxos: list[dict] = []
    try:
        for address in addresses:
            for utxo in fetch_utxos(address):
                if args.confirmed and not utxo["status"].get("confirmed"):
                    continue
                all_utxos.append(utxo)
    except (OSError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(json.dumps(all_utxos, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
