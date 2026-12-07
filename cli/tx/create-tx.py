#!/usr/bin/env python3
"""Create an unsigned PSBT spending the UTXOs of one address.

UTXOs come from the Esplora API (--from-address) or from a fetch-utxos.py
document (--from-file). The transaction is built locally and never broadcast;
sign the printed PSBT with sign-tx.py and broadcast it with broadcast-tx.py.

Key material is required so the tool can verify that the address is yours and
so the PSBT carries complete signing data (witness/redeem scripts).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.error

from embit.psbt import PSBT
from embit.transaction import Transaction, TransactionInput, TransactionOutput
from tx_common import (
    DUST_LIMIT,
    add_key_arguments,
    address_of,
    address_type,
    estimate_vsize,
    fetch_prev_tx,
    fetch_utxos,
    holding_script,
    load_private_key,
    recommended_fee_rate,
    redeem_script,
    source_script,
)


def read_utxo_file(path: str, from_address: str | None) -> tuple[str, list[dict]]:
    """Load UTXOs written by fetch-utxos.py and their single source address."""
    if path == "-":
        utxos = json.loads(sys.stdin.read())
    else:
        with open(path, encoding="utf-8") as handle:
            utxos = json.load(handle)
    if not isinstance(utxos, list) or not utxos:
        raise ValueError("the UTXO file must be a non-empty JSON array")
    addresses = {utxo.get("address") for utxo in utxos}
    if None in addresses:
        raise ValueError("UTXO records must include an address; use fetch-utxos.py output")
    if len(addresses) > 1:
        raise ValueError(f"UTXO file mixes several addresses: {sorted(addresses)}")
    source_address = next(iter(addresses))
    if from_address is not None and source_address != from_address:
        raise ValueError(
            f"UTXO file holds {source_address} but --from-address says {from_address}"
        )
    for utxo in utxos:
        if not utxo.get("txid") or utxo.get("vout") is None or utxo.get("value") is None:
            raise ValueError("UTXO records need txid, vout, and value fields")
    return source_address, utxos


def parse_outputs(pairs: list[list[str]]) -> list[tuple[str, int]]:
    """Validate the repeated --to ADDRESS AMOUNT options."""
    outputs = []
    for address, amount_text in pairs:
        try:
            amount = int(amount_text)
        except ValueError as error:
            raise ValueError(f"amount for {address} must be an integer satoshi count") from error
        if amount < DUST_LIMIT:
            raise ValueError(f"amount for {address} is below the dust limit ({DUST_LIMIT} sat)")
        try:
            source_script(address)
        except Exception as error:
            raise ValueError(f"invalid destination address {address}: {error}") from error
        outputs.append((address, amount))
    return outputs


def build_psbt(
    private_key,
    input_type: str,
    utxos: list[dict],
    outputs: list[TransactionOutput],
    locktime: int,
) -> PSBT:
    """Assemble the unsigned PSBT with complete per-input signing data."""
    transaction = Transaction(
        version=2,
        locktime=locktime,
        vin=[
            TransactionInput(bytes.fromhex(utxo["txid"])[::-1], int(utxo["vout"]))
            for utxo in utxos
        ],
        vout=outputs,
    )
    psbt = PSBT(transaction)
    psbt_script = holding_script(private_key, input_type)
    redeem = redeem_script(private_key, input_type)
    for index, utxo in enumerate(utxos):
        value = int(utxo["value"])
        if input_type == "p2pkh":
            # A legacy input must not carry a witness_utxo: embit treats any
            # witness_utxo as a segwit input and would sign the wrong sighash.
            # Signers need the full previous transaction instead, so fetch it.
            psbt.inputs[index].non_witness_utxo = fetch_prev_tx(utxo["txid"])
        else:
            psbt.inputs[index].witness_utxo = TransactionOutput(value, psbt_script)
        if redeem is not None:
            psbt.inputs[index].redeem_script = redeem
    return psbt


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Create an unsigned PSBT from the UTXOs of one address. "
            "Prints a summary including the base64 PSBT; never broadcasts."
        )
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--from-address",
        default=None,
        metavar="ADDR",
        help="Fetch the UTXOs of this address from the Esplora API.",
    )
    source.add_argument(
        "--from-file",
        default=None,
        metavar="FILE",
        help="Read UTXOs from a fetch-utxos.py document ('-' reads stdin).",
    )
    spend = parser.add_mutually_exclusive_group(required=True)
    spend.add_argument(
        "--to",
        nargs=2,
        action="append",
        default=None,
        metavar=("ADDR", "SATS"),
        help="Destination as ADDRESS SATS; repeatable.",
    )
    spend.add_argument(
        "--sweep",
        default=None,
        metavar="ADDR",
        help="Send everything minus the fee to this single address.",
    )
    parser.add_argument(
        "--change-address",
        default=None,
        metavar="ADDR",
        help="Where the remaining funds go (required unless --sweep).",
    )
    parser.add_argument(
        "--fee-rate",
        type=int,
        default=None,
        metavar="SAT_VB",
        help="Fee rate in sat/vB (default: live Esplora estimate).",
    )
    parser.add_argument(
        "--locktime",
        type=int,
        default=0,
        metavar="HEIGHT",
        help="Transaction locktime (default: 0).",
    )
    parser.add_argument(
        "--out",
        default=None,
        metavar="FILE",
        help="Also write the base64 PSBT to FILE.",
    )
    add_key_arguments(parser)
    return parser


def main() -> int:
    """Build the unsigned PSBT and print or store it."""
    args = build_parser().parse_args()

    try:
        private_key = load_private_key(args)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2

    try:
        if args.sweep is not None and args.change_address is not None:
            print(
                "Error: --change-address makes no sense together with --sweep.",
                file=sys.stderr,
            )
            return 2

        # Resolve the source address and its UTXOs.
        if args.from_file is not None:
            input_address, utxos = read_utxo_file(args.from_file, args.from_address)
        else:
            input_address = args.from_address
            _, utxos = fetch_utxos(input_address)
        if not utxos:
            raise RuntimeError(f"{input_address} has no unspent outputs")

        # The key must control the source address.
        input_type = address_type(input_address)
        derived = address_of(private_key, input_type)
        if derived != input_address:
            raise RuntimeError(
                f"the key derives {derived} ({input_type}) and does not control {input_address}"
            )

        total = sum(int(utxo["value"]) for utxo in utxos)
        rate = args.fee_rate if args.fee_rate is not None else recommended_fee_rate()
        if rate < 1:
            raise ValueError("fee rate must be at least 1 sat/vB")

        # Resolve the outputs and the fee.
        if args.sweep is not None:
            try:
                source_script(args.sweep)
            except Exception as error:
                raise ValueError(f"invalid sweep address {args.sweep}: {error}") from error
            fee = math.ceil(
                estimate_vsize(len(utxos), input_type, [source_script(args.sweep)]) * rate
            )
            sweep_amount = total - fee
            if sweep_amount < DUST_LIMIT:
                raise RuntimeError(
                    f"balance {total} sat leaves only {sweep_amount} sat for the sweep "
                    f"output (dust limit {DUST_LIMIT}); the fee of {fee} sat is too high"
                )
            outputs_spec = [(args.sweep, sweep_amount)]
            change = None
        else:
            destinations = parse_outputs(args.to or [])
            if not args.change_address:
                print(
                    "Error: --change-address is required unless you use --sweep.",
                    file=sys.stderr,
                )
                return 2
            try:
                source_script(args.change_address)
            except Exception as error:
                raise ValueError(
                    f"invalid change address {args.change_address}: {error}"
                ) from error
            explicit_outputs = [
                TransactionOutput(amount, source_script(address))
                for address, amount in destinations
            ]
            fee = math.ceil(
                estimate_vsize(
                    len(utxos), input_type, explicit_outputs + [source_script(args.change_address)]
                )
                * rate
            )
            change = total - sum(amount for _, amount in destinations) - fee
            if change <= 0:
                raise RuntimeError(
                    f"outputs of {sum(a for _, a in destinations)} sat plus a {fee} sat fee "
                    f"exceed the {total} sat balance"
                )
            if change < DUST_LIMIT:
                raise RuntimeError(
                    f"change of {change} sat is below the dust limit; "
                    "raise the amounts or use --sweep"
                )
            outputs_spec = destinations + [(args.change_address, change)]

        tx_outputs = [
            TransactionOutput(amount, source_script(address))
            for address, amount in outputs_spec
        ]
        psbt = build_psbt(private_key, input_type, utxos, tx_outputs, args.locktime)
    except (OSError, RuntimeError, ValueError, urllib.error.URLError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    summary = {
        "psbt": psbt.to_base64(),
        "signed": False,
        "input_address": input_address,
        "input_type": input_type,
        "inputs": [
            {"txid": utxo["txid"], "vout": int(utxo["vout"]), "value": int(utxo["value"])}
            for utxo in utxos
        ],
        "total_input": total,
        "fee": fee,
        "fee_rate_sat_vb": rate,
        "vsize_estimate": estimate_vsize(
            len(utxos), input_type, [out.script_pubkey for out in tx_outputs]
        ),
        "outputs": [
            {"address": address, "value": amount} for address, amount in outputs_spec
        ],
        "change": {"address": args.change_address, "value": change} if change is not None else None,
    }

    if args.out is not None:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(psbt.to_base64() + "\n")
        print(f"PSBT written to {args.out}", file=sys.stderr)

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
