#!/usr/bin/env python3
"""Sign a PSBT created by create-tx.py and produce the raw transaction.

The tool signs locally with the supplied key material and never broadcasts.
Take the base64 PSBT from create-tx.py as an argument, from a file, or on
stdin, then hand the printed raw transaction to broadcast-tx.py.
"""

from __future__ import annotations

import argparse
import json
import sys

from embit.finalizer import finalize_psbt
from embit.psbt import PSBT
from tx_common import add_key_arguments, load_private_key


def read_psbt(args: argparse.Namespace) -> str:
    """Return the base64 PSBT from the argument, a file, or stdin."""
    if args.file is not None:
        if args.file == "-":
            return sys.stdin.read().strip()
        with open(args.file, encoding="utf-8") as handle:
            return handle.read().strip()
    return args.psbt.strip()


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Sign an unsigned PSBT locally and print the signed raw transaction. "
            "This tool never broadcasts."
        )
    )
    parser.add_argument(
        "psbt",
        nargs="?",
        default=None,
        metavar="PSBT",
        help="Base64 PSBT, or - to read it from stdin.",
    )
    parser.add_argument(
        "--file",
        default=None,
        metavar="FILE",
        help="Read the base64 PSBT from FILE ('-' reads stdin).",
    )
    parser.add_argument(
        "--out",
        default=None,
        metavar="FILE",
        help="Also write the signed raw transaction hex to FILE.",
    )
    add_key_arguments(parser)
    return parser


def main() -> int:
    """Sign the PSBT and print the finalized transaction."""
    args = build_parser().parse_args()

    if args.psbt is None and args.file is None:
        print("Error: pass the PSBT as an argument, via --file, or on stdin.", file=sys.stderr)
        return 2

    try:
        private_key = load_private_key(args)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2

    try:
        psbt = PSBT.from_base64(read_psbt(args))
    except Exception as error:  # noqa: BLE001 - CLI boundary
        print(f"Error: cannot parse the PSBT: {error}", file=sys.stderr)
        return 1

    total_inputs = len(psbt.inputs)
    signed_inputs = psbt.sign_with(private_key)
    if signed_inputs == 0:
        print("Error: the key does not match any input of this PSBT.", file=sys.stderr)
        return 1

    finalized = finalize_psbt(psbt)
    if finalized is None:
        print(
            f"Error: signed {signed_inputs} of {total_inputs} inputs, "
            "but the transaction could not be finalized (missing signatures "
            "or UTXO information).",
            file=sys.stderr,
        )
        return 1

    raw_transaction = finalized.serialize().hex()
    result = {
        "txid": finalized.txid().hex(),
        "raw_tx": raw_transaction,
        "inputs_signed": signed_inputs,
        "inputs_total": total_inputs,
    }

    if args.out is not None:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(raw_transaction + "\n")
        print(f"raw transaction written to {args.out}", file=sys.stderr)

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
