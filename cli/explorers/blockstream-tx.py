"""Look up a Bitcoin transaction through Blockstream's Esplora API."""

from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
from urllib.parse import quote

API_HOST = "blockstream.info"
REQUEST_TIMEOUT_SECONDS = 15
TXID_LENGTH = 64


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Fetch and summarize a Bitcoin transaction from Blockstream Esplora."
    )
    parser.add_argument("txid", help="Transaction id (64 hex characters).")
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the full Esplora transaction document as JSON.",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Print the raw transaction hex instead of a summary.",
    )
    parser.add_argument(
        "--watch",
        type=float,
        default=0,
        metavar="SECONDS",
        help="Re-poll the transaction forever with this pause between rounds.",
    )
    return parser


def fetch_tx(txid: str) -> dict:
    """Request and decode the Esplora transaction document.

    Args:
        txid: Transaction id to look up.

    Returns:
        The decoded transaction document as a dictionary.

    Raises:
        RuntimeError: If the API returns a non-success or unexpected response.
        OSError: If the network request cannot be completed.
    """
    encoded_txid = quote(txid, safe="")
    connection = http.client.HTTPSConnection(API_HOST, timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        connection.request("GET", f"/api/tx/{encoded_txid}")
        response = connection.getresponse()
        response_body = response.read().decode("utf-8", errors="replace")
    finally:
        connection.close()

    if response.status == http.HTTPStatus.BAD_REQUEST:
        raise RuntimeError(f"{txid} is not a valid transaction id for Esplora.")
    if response.status == http.HTTPStatus.NOT_FOUND:
        raise RuntimeError(f"transaction {txid} not found.")
    if response.status != http.HTTPStatus.OK:
        raise RuntimeError(
            f"Blockstream returned HTTP {response.status} {response.reason}: {response_body}"
        )

    try:
        return json.loads(response_body)
    except json.JSONDecodeError as error:
        raise RuntimeError("Blockstream returned an unexpected transaction response.") from error


def fetch_raw_tx(txid: str) -> str:
    """Request and return the raw transaction hex.

    Raises:
        RuntimeError: If the API returns a non-success response.
        OSError: If the network request cannot be completed.
    """
    encoded_txid = quote(txid, safe="")
    connection = http.client.HTTPSConnection(API_HOST, timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        connection.request("GET", f"/api/tx/{encoded_txid}/hex")
        response = connection.getresponse()
        response_body = response.read().decode("utf-8", errors="replace").strip()
    finally:
        connection.close()

    if response.status != http.HTTPStatus.OK:
        raise RuntimeError(
            f"Blockstream returned HTTP {response.status} {response.reason}: {response_body}"
        )
    return response_body


def fetch_tip_height() -> int | None:
    """Return the current chain tip height, or None when unavailable."""
    connection = http.client.HTTPSConnection(API_HOST, timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        connection.request("GET", "/api/blocks/tip/height")
        response = connection.getresponse()
        response_body = response.read().decode("utf-8", errors="replace").strip()
    finally:
        connection.close()
    if response.status != http.HTTPStatus.OK:
        return None
    try:
        return int(response_body)
    except ValueError:
        return None


def summarize(tx: dict, tip_height: int | None) -> str:
    """Render a compact human-readable summary of one transaction."""
    status = tx.get("status", {})
    lines = [f"txid:        {tx.get('txid')}"]
    if status.get("confirmed"):
        confirmed_at = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.gmtime(status.get("block_time", 0))
        )
        lines.append(f"status:      confirmed in block {status.get('block_height')} ({confirmed_at})")
        if tip_height is not None:
            confirmations = tip_height - status.get("block_height", tip_height) + 1
            lines.append(f"confirmations: {confirmations}")
    else:
        lines.append("status:      unconfirmed (in mempool)")

    size = tx.get("size")
    fee = tx.get("fee")
    lines.append(f"size:        {size} bytes (weight {tx.get('weight')})")
    if fee is not None and size:
        lines.append(f"fee:         {fee} sat ({fee / size:.2f} sat/B)")
    lines.append(f"inputs:      {len(tx.get('vin', []))}")
    lines.append(f"outputs:     {len(tx.get('vout', []))}")
    for output in tx.get("vout", []):
        address = output.get("scriptpubkey_address", "(no address)")
        lines.append(f"  -> {address}  {output.get('value')} sat")
    return "\n".join(lines)


def validate_txid(txid: str) -> str | None:
    """Return an error message when the txid is malformed, else None."""
    txid = txid.strip()
    if len(txid) != TXID_LENGTH:
        return f"txid must be {TXID_LENGTH} hex characters."
    try:
        bytes.fromhex(txid)
    except ValueError:
        return "txid must be 64 hex characters."
    return None


def main() -> int:
    """Parse arguments, fetch the transaction, and print it."""
    args = build_parser().parse_args()
    txid = args.txid.strip()

    error = validate_txid(txid)
    if error:
        print(f"Error: {error}", file=sys.stderr)
        return 2

    try:
        while True:
            if args.raw:
                print(fetch_raw_tx(txid))
            elif args.json:
                print(json.dumps(fetch_tx(txid), indent=2))
            else:
                tx = fetch_tx(txid)
                tip_height = None if tx.get("status", {}).get("confirmed") is False else fetch_tip_height()
                print(summarize(tx, tip_height))
            if args.watch <= 0:
                break
            print("---")
            time.sleep(args.watch)
    except (OSError, http.client.HTTPException, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
