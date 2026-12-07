#!/usr/bin/env python3
"""Sweep the full balance of one derived address to a destination address.

The private key is read from stdin so it never appears in the process list.
UTXOs are fetched from a public Esplora API (mempool.space, with blockstream.info
as a fallback), the transaction is signed locally with embit, and the raw
transaction is broadcast through the same API.

Supported source address types: p2pkh, p2sh-p2wpkh, p2wpkh, p2tr.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.error
import urllib.request
from typing import Any

from embit import ec, script
from embit.finalizer import finalize_psbt
from embit.networks import NETWORKS
from embit.psbt import PSBT
from embit.transaction import Transaction, TransactionInput, TransactionOutput

ESPLORA_BASES = (
    "https://mempool.space/api",
    "https://blockstream.info/api",
)
REQUEST_TIMEOUT_SECONDS = 20
FEE_API_URL = "https://mempool.space/api/v1/fees/recommended"
DEFAULT_FEE_RATE = 10  # sat/vB, used when the fee endpoint is unavailable
DUST_LIMIT = 546  # conservative dust limit for the sweep output

# Conservative per-input virtual sizes, in vbytes, including signature variance.
INPUT_VSIZE = {
    "p2pkh": 149,
    "p2sh-p2wpkh": 92,
    "p2wpkh": 69,
    "p2tr": 58,
}
# Per-output virtual sizes by the destination script type.
OUTPUT_VSIZE = {
    "p2pkh": 34,
    "p2sh": 32,
    "p2wpkh": 31,
    "p2tr": 43,
}


def http_get_json(url: str) -> Any:
    """Fetch and decode a JSON document."""
    request = urllib.request.Request(url, headers={"User-Agent": "btc-py-sweep/1.0"})
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def http_post_text(url: str, body: str) -> str:
    """POST a plain-text body and return the response body."""
    request = urllib.request.Request(
        url,
        data=body.encode("ascii"),
        method="POST",
        headers={
            "Content-Type": "text/plain",
            "User-Agent": "btc-py-sweep/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return response.read().decode("utf-8", errors="replace").strip()


def source_script(private_key: ec.PrivateKey, address_type: str) -> script.Script:
    """Build the scriptPubKey that holds the funds for this key and type."""
    public_key = private_key.to_public()
    if address_type == "p2pkh":
        return script.p2pkh(public_key)
    if address_type == "p2sh-p2wpkh":
        return script.p2sh(script.p2wpkh(public_key))
    if address_type == "p2wpkh":
        return script.p2wpkh(public_key)
    if address_type == "p2tr":
        return script.p2tr(public_key)
    raise ValueError(f"unsupported address type: {address_type}")


def redeem_script(
    private_key: ec.PrivateKey, address_type: str
) -> script.Script | None:
    """Return the redeem script for p2sh-p2wpkh inputs, otherwise None."""
    if address_type == "p2sh-p2wpkh":
        return script.p2wpkh(private_key.to_public())
    return None


def fetch_utxos(address: str) -> tuple[str, list[dict]]:
    """Return the Esplora base URL that answered and the address UTXOs."""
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
        return base, utxos
    raise RuntimeError("could not fetch UTXOs; " + "; ".join(errors))


def default_fee_rate() -> int:
    """Return the current half-hour fee estimate in sat/vB."""
    try:
        fees = http_get_json(FEE_API_URL)
        return max(1, math.ceil(float(fees["halfHourFee"])))
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
        return DEFAULT_FEE_RATE


def tx_vsize(transaction: Transaction) -> int:
    """Return the virtual size of a fully signed transaction."""
    raw = transaction.serialize()
    if transaction.is_segwit:
        witness_bytes = 2 + sum(
            len(txin.witness.serialize()) for txin in transaction.vin
        )
        base_bytes = len(raw) - witness_bytes
        weight = base_bytes * 3 + len(raw)
    else:
        weight = len(raw) * 4
    return (weight + 3) // 4


def estimate_vsize(
    input_count: int, address_type: str, dest_script: script.Script
) -> int:
    """Estimate the virtual size before the transaction is signed."""
    dest_vsize = OUTPUT_VSIZE.get(dest_script.script_type(), 43)
    return 11 + input_count * INPUT_VSIZE[address_type] + dest_vsize


def create_psbt(
    private_key: ec.PrivateKey,
    address_type: str,
    dest_script: script.Script,
    utxos: list[dict],
    fee: int,
) -> PSBT:
    """Build an unsigned PSBT spending every UTXO of one address."""
    total = sum(int(utxo["value"]) for utxo in utxos)
    amount = total - fee
    if amount <= 0:
        raise RuntimeError(f"balance {total} sats is not enough to pay a {fee} sat fee")
    if amount < DUST_LIMIT:
        raise RuntimeError(
            f"output of {amount} sats is below the dust limit; nothing to sweep"
        )

    inputs = [
        TransactionInput(bytes.fromhex(utxo["txid"])[::-1], int(utxo["vout"]))
        for utxo in utxos
    ]
    transaction = Transaction(
        version=2,
        vin=inputs,
        vout=[TransactionOutput(amount, dest_script)],
    )
    psbt = PSBT(transaction)
    holding_script = source_script(private_key, address_type)
    redeem = redeem_script(private_key, address_type)

    for index, utxo in enumerate(utxos):
        value = int(utxo["value"])
        if address_type == "p2pkh":
            # A legacy input must not carry a witness_utxo: embit treats any
            # witness_utxo as a segwit input and would sign the wrong sighash.
            # Supply the previous output through a synthetic non-witness UTXO
            # instead. Only its script and value are used for signing.
            previous_outputs = [
                TransactionOutput(0, script.Script(b""))
                for _ in range(int(utxo["vout"]))
            ]
            previous_outputs.append(TransactionOutput(value, holding_script))
            psbt.inputs[index].non_witness_utxo = Transaction(
                version=2, vin=[], vout=previous_outputs
            )
        else:
            psbt.inputs[index].witness_utxo = TransactionOutput(value, holding_script)
        if redeem is not None:
            psbt.inputs[index].redeem_script = redeem
    return psbt


def build_sweep(
    private_key: ec.PrivateKey,
    address_type: str,
    dest_script: script.Script,
    utxos: list[dict],
    fee: int,
) -> Transaction:
    """Create, sign, and finalize a transaction spending every UTXO."""
    psbt = create_psbt(private_key, address_type, dest_script, utxos, fee)
    signed = psbt.sign_with(private_key)
    if signed != len(utxos):
        raise RuntimeError(
            f"only {signed} of {len(utxos)} inputs were signed; "
            "the private key does not match one of the UTXOs"
        )
    finalized = finalize_psbt(psbt)
    if finalized is None:
        raise RuntimeError("could not finalize the signed transaction")
    return finalized


def sweep(
    private_key_hex: str,
    address_type: str,
    destination: str,
    expected_address: str | None,
    fee_rate: int | None,
    dry_run: bool,
) -> int:
    """Sweep one address and return a process exit code."""
    private_key = ec.PrivateKey(bytes.fromhex(private_key_hex))
    dest_script = script.address_to_scriptpubkey(destination)
    holding_script = source_script(private_key, address_type)
    source_address = holding_script.address(NETWORKS["main"])

    if expected_address and source_address != expected_address:
        raise RuntimeError(
            f"derived address {source_address} does not match the funded "
            f"address {expected_address}; refusing to sign"
        )
    if source_address == destination:
        raise RuntimeError("source and destination addresses are identical")

    base, utxos = fetch_utxos(source_address)
    if not utxos:
        raise RuntimeError(f"{source_address} has no unspent outputs")

    total = sum(int(utxo["value"]) for utxo in utxos)
    rate = fee_rate or default_fee_rate()
    fee = max(
        1, math.ceil(estimate_vsize(len(utxos), address_type, dest_script) * rate)
    )

    transaction = build_sweep(private_key, address_type, dest_script, utxos, fee)
    for _ in range(4):
        required_fee = math.ceil(tx_vsize(transaction) * rate)
        if fee >= required_fee:
            break
        fee = required_fee
        transaction = build_sweep(private_key, address_type, dest_script, utxos, fee)

    vsize = tx_vsize(transaction)
    if fee < math.ceil(vsize * rate):
        raise RuntimeError("could not settle on a fee that covers the signed size")
    amount = total - fee
    txid = transaction.txid().hex()
    raw_transaction = transaction.serialize().hex()

    print(f"source:      {source_address} ({address_type})")
    print(f"destination: {destination}")
    print(f"utxos:       {len(utxos)} ({total} sats)")
    print(f"vsize:       {vsize} vB")
    print(f"fee:         {fee} sats ({fee / vsize:.2f} sat/vB)")
    print(f"send:        {amount} sats")
    print(f"txid:        {txid}")

    if dry_run:
        print("broadcast:   no (dry run)")
        print(f"raw_tx:      {raw_transaction}")
        return 0

    response = None
    errors = []
    for candidate in dict.fromkeys((base, *ESPLORA_BASES)):
        try:
            response = http_post_text(f"{candidate}/tx", raw_transaction)
            break
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace").strip()
            errors.append(f"{candidate}: HTTP {error.code} {body}")
        except (OSError, urllib.error.URLError) as error:
            errors.append(f"{candidate}: {error}")
    if response is None:
        raise RuntimeError("broadcast failed; " + "; ".join(errors))

    print(f"broadcast:   yes ({response})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Sweep the full balance of a single-key address to a destination."
    )
    parser.add_argument(
        "--private-key",
        required=True,
        metavar="HEX",
        help="32-byte private key in hex, or - to read one line from stdin.",
    )
    parser.add_argument(
        "--address-type",
        required=True,
        choices=sorted(INPUT_VSIZE),
        help="Script type of the address holding the funds.",
    )
    parser.add_argument(
        "--to",
        required=True,
        dest="destination",
        help="Destination Bitcoin address.",
    )
    parser.add_argument(
        "--expect-address",
        default=None,
        help="Abort unless the key derives exactly this address.",
    )
    parser.add_argument(
        "--fee-rate",
        type=int,
        default=None,
        metavar="SAT_VB",
        help="Fee rate in sat/vB (default: mempool.space half-hour estimate).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build and sign the transaction without broadcasting it.",
    )
    return parser


def main() -> int:
    """Parse arguments, sign the sweep, and optionally broadcast it."""
    args = build_parser().parse_args()
    private_key_hex = (
        sys.stdin.readline().strip()
        if args.private_key == "-"
        else args.private_key.strip()
    )
    if len(private_key_hex) != 64:
        print("Error: private key must be 32 bytes of hex.", file=sys.stderr)
        return 2
    if args.fee_rate is not None and args.fee_rate < 1:
        print("Error: fee rate must be at least 1 sat/vB.", file=sys.stderr)
        return 2

    try:
        return sweep(
            private_key_hex=private_key_hex,
            address_type=args.address_type,
            destination=args.destination,
            expected_address=args.expect_address,
            fee_rate=args.fee_rate,
            dry_run=args.dry_run,
        )
    except Exception as error:  # noqa: BLE001 - CLI boundary
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
