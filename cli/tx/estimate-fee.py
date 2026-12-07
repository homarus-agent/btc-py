#!/usr/bin/env python3
"""Estimate current transaction fee rates in sat/vB via Esplora APIs."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error

from tx_common import ESPLORA_BASES, FEE_FALLBACK_API_URL, http_get_json


def fetch_estimates() -> dict[str, int]:
    """Return block-target -> sat/vB estimates from the first API that answers.

    Tries the Esplora fees-estimated endpoint of every known base, then falls
    back to the mempool.space recommended fees mapped onto block targets.

    Raises:
        RuntimeError: If no fee endpoint answers.
    """
    errors = []
    for base in ESPLORA_BASES:
        try:
            fees = http_get_json(f"{base}/fees-estimated")
            estimates = {str(target): int(rate) for target, rate in fees.items()}
            if estimates:
                return estimates
            errors.append(f"{base}: empty response")
        except (OSError, ValueError, TypeError, urllib.error.URLError) as error:
            errors.append(f"{base}: {error}")
    try:
        fees = http_get_json(FEE_FALLBACK_API_URL)
        return {
            "1": int(fees["fastestFee"]),
            "3": int(fees["halfHourFee"]),
            "6": int(fees["hourFee"]),
            "144": int(fees["economyFee"]),
        }
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError) as error:
        errors.append(f"FEE_FALLBACK_API_URL: {error}")
    raise RuntimeError("no fee endpoint answered; " + "; ".join(errors))


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Estimate transaction fee rates (sat/vB) from public Esplora APIs."
    )
    parser.add_argument(
        "-t",
        "--target",
        type=int,
        default=None,
        metavar="BLOCKS",
        help=(
            "Print only the sat/vB estimate for this confirmation target in "
            "blocks (default: print the whole table)."
        ),
    )
    return parser


def main() -> int:
    """Fetch fee estimates and print them."""
    args = build_parser().parse_args()

    try:
        estimates = fetch_estimates()
    except RuntimeError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    if args.target is not None:
        key = str(args.target)
        if key not in estimates:
            available = ", ".join(sorted(estimates, key=int))
            print(
                f"Error: no estimate for target {args.target} blocks "
                f"(available targets: {available}).",
                file=sys.stderr,
            )
            return 1
        print(estimates[key])
        return 0

    print(json.dumps(estimates, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
