#!/usr/bin/env python3
"""Broadcast a signed raw transaction through public Esplora APIs."""

from __future__ import annotations

import argparse
import sys
import urllib.error

from tx_common import ESPLORA_BASES, http_post_text


def broadcast(raw_transaction: str) -> str:
    """POST the raw hex to every Esplora base until one accepts it.

    Args:
        raw_transaction: Fully signed transaction in hex.

    Returns:
        The txid reported by the API that accepted the transaction.

    Raises:
        RuntimeError: If every endpoint rejects the transaction.
    """
    errors = []
    for base in ESPLORA_BASES:
        try:
            return http_post_text(f"{base}/tx", raw_transaction)
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace").strip()
            errors.append(f"{base}: HTTP {error.code} {body}")
        except (OSError, urllib.error.URLError) as error:
            errors.append(f"{base}: {error}")
    raise RuntimeError("broadcast failed; " + "; ".join(errors))


def read_raw_transaction(args: argparse.Namespace) -> str:
    """Return the raw hex from the argument, a file, or stdin."""
    if args.file is not None:
        if args.file == "-":
            return sys.stdin.read().strip()
        with open(args.file, encoding="utf-8") as handle:
            return handle.read().strip()
    return args.raw_tx.strip()


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Broadcast a signed raw transaction (hex) and print its txid. "
            "Take the hex from the argument, a file, or stdin."
        )
    )
    parser.add_argument(
        "raw_tx",
        nargs="?",
        default=None,
        metavar="RAW_TX_HEX",
        help="Signed transaction in hex, or - to read it from stdin.",
    )
    parser.add_argument(
        "--file",
        default=None,
        metavar="FILE",
        help="Read the raw transaction hex from FILE ('-' reads stdin).",
    )
    return parser


def main() -> int:
    """Broadcast the transaction and print the resulting txid."""
    args = build_parser().parse_args()

    if args.raw_tx is None and args.file is None:
        print(
            "Error: pass the raw transaction hex as an argument, via --file, or on stdin.",
            file=sys.stderr,
        )
        return 2

    raw_transaction = read_raw_transaction(args).strip()
    if not raw_transaction:
        print("Error: empty transaction.", file=sys.stderr)
        return 2

    try:
        txid = broadcast(raw_transaction)
    except RuntimeError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(txid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
