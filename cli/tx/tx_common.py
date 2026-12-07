"""Shared Esplora access, key loading, and sizing helpers for the tx tools.

The transaction tools (estimate-fee, fetch-utxos, create-tx, sign-tx,
broadcast-tx) import from this module. Sizing constants mirror
sweep/sweep_key.py so every tool estimates fees the same way.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from bip_utils import Bip39MnemonicValidator, Bip39SeedGenerator
from embit import ec, script
from embit.bip32 import HDKey
from embit.networks import NETWORKS
from embit.transaction import Transaction, TransactionOutput

ESPLORA_BASES = (
    "https://blockstream.info/api",
    "https://mempool.space/api",
)
FEE_FALLBACK_API_URL = "https://mempool.space/api/v1/fees/recommended"
REQUEST_TIMEOUT_SECONDS = 20
DEFAULT_FEE_RATE = 10  # sat/vB, used when every fee endpoint is unavailable
FEE_TARGET = 3  # Esplora fee target in blocks, roughly a half hour
DUST_LIMIT = 546  # conservative dust limit for change and sweep outputs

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
    request = urllib.request.Request(url, headers={"User-Agent": "btc-py-tx/1.0"})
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
            "User-Agent": "btc-py-tx/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return response.read().decode("utf-8", errors="replace").strip()


def recommended_fee_rate(target: int = FEE_TARGET) -> int:
    """Return the fee estimate for a block target, in sat/vB.

    Tries the Esplora fees-estimated endpoint of every known base, then the
    mempool.space recommended-fees endpoint, then a static fallback.

    Args:
        target: Desired confirmation target in blocks (default: ~half hour).

    Returns:
        The fee rate as a positive integer in sat/vB.
    """
    for base in ESPLORA_BASES:
        try:
            fees = http_get_json(f"{base}/fees-estimated")
            rate = fees[str(target)]
            if int(rate) >= 1:
                return int(rate)
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
            continue
    try:
        fees = http_get_json(FEE_FALLBACK_API_URL)
        return max(1, math.ceil(float(fees["halfHourFee"])))
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
        return DEFAULT_FEE_RATE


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


def address_type(address: str) -> str:
    """Classify an address as p2pkh, p2sh-p2wpkh, p2wpkh, or p2tr.

    A generic p2sh address is assumed to be a nested segwit output because
    every tool in this directory spends single-key wallets only.
    """
    script_pubkey = script.address_to_scriptpubkey(address)
    script_type = script_pubkey.script_type()
    if script_type == "p2sh":
        return "p2sh-p2wpkh"
    if script_type in INPUT_VSIZE:
        return script_type
    raise ValueError(f"unsupported address type: {address}")


def source_script(address: str) -> script.Script:
    """Return the scriptPubKey that holds the funds of one address."""
    return script.address_to_scriptpubkey(address)


def holding_script(private_key: ec.PrivateKey, address_type: str) -> script.Script:
    """Build the scriptPubKey a key controls for the given address type."""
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


def redeem_script(private_key: ec.PrivateKey, address_type: str) -> script.Script | None:
    """Return the redeem script for p2sh-p2wpkh inputs, otherwise None."""
    if address_type == "p2sh-p2wpkh":
        return script.p2wpkh(private_key.to_public())
    return None


def address_of(private_key: ec.PrivateKey, address_type: str) -> str:
    """Derive the address a private key controls for the given type."""
    return holding_script(private_key, address_type).address(NETWORKS["main"])


def fetch_prev_tx(txid: str) -> Transaction:
    """Fetch and parse the full previous transaction of a legacy input.

    Esplora can answer /tx/{txid}/hex for both confirmed and mempool
    transactions, which gives an exact non_witness_utxo for signing.

    Raises:
        RuntimeError: If no endpoint returns the transaction.
    """
    errors = []
    for base in ESPLORA_BASES:
        try:
            request = urllib.request.Request(
                f"{base}/tx/{urllib.parse.quote(txid, safe='')}/hex",
                headers={"User-Agent": "btc-py-tx/1.0"},
            )
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                raw_hex = response.read().decode("utf-8").strip()
            return Transaction.parse(bytes.fromhex(raw_hex))
        except (OSError, ValueError, urllib.error.URLError) as error:
            errors.append(f"{base}: {error}")
    raise RuntimeError(f"could not fetch previous transaction {txid}; " + "; ".join(errors))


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
    input_count: int,
    input_type: str,
    outputs: list[script.Script | TransactionOutput],
) -> int:
    """Estimate the virtual size before the transaction is signed.

    Args:
        input_count: Number of inputs.
        input_type: Script type of the inputs (key of INPUT_VSIZE).
        outputs: Destinations the transaction pays to, as scriptPubKeys or
            transaction outputs.
    """
    output_scripts = [
        out.script_pubkey if isinstance(out, TransactionOutput) else out for out in outputs
    ]
    output_vsize = sum(
        OUTPUT_VSIZE.get(out.script_type() or "p2tr", 43) for out in output_scripts
    )
    return 11 + input_count * INPUT_VSIZE[input_type] + output_vsize


def parse_derivation_path(path: str) -> list[tuple[int, bool]]:
    """Parse a BIP32 path string such as m/84'/0'/0'/0/0.

    Returns:
        A list of (index, hardened) tuples, excluding the master level.
    """
    path = path.strip()
    if not path.startswith("m"):
        raise ValueError("derivation path must start with 'm'")
    elements = []
    for token in path.lstrip("m/").split("/"):
        if not token:
            continue
        hardened = token in ("h", "H") or token.endswith("'")
        if hardened and token not in ("h", "H"):
            token = token[:-1]
        try:
            index = int(token)
        except ValueError as error:
            raise ValueError(f"invalid derivation path component: {token}") from error
        if hardened:
            index += 0x80000000
        if not 0 <= index < 0x100000000:
            raise ValueError(f"derivation index out of range: {token}")
        elements.append((index, hardened))
    return elements


def add_key_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the mutually exclusive key-material arguments."""
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--private-key",
        default=None,
        metavar="HEX",
        help="32-byte private key in hex, or - to read one line from stdin.",
    )
    group.add_argument(
        "--wif",
        default=None,
        metavar="WIF",
        help="Private key in Wallet Import Format.",
    )
    group.add_argument(
        "--mnemonic",
        default=None,
        metavar="WORDS",
        help="Quoted BIP39 mnemonic; requires --path.",
    )
    parser.add_argument(
        "--path",
        default=None,
        metavar="PATH",
        help="BIP32 path for --mnemonic, for example m/84'/0'/0'/0/0.",
    )
    parser.add_argument(
        "--passphrase",
        default="",
        help="Optional BIP39 passphrase (default: empty).",
    )


def load_private_key(args: argparse.Namespace) -> ec.PrivateKey:
    """Build the private key named by the parsed key-material arguments."""
    if args.private_key is not None:
        secret = (
            sys.stdin.readline().strip() if args.private_key == "-" else args.private_key.strip()
        )
        try:
            key_bytes = bytes.fromhex(secret)
        except ValueError as error:
            raise ValueError("private key must be 64 hex characters") from error
        if len(key_bytes) != 32:
            raise ValueError("private key must be 32 bytes of hex")
        return ec.PrivateKey(key_bytes)
    if args.wif is not None:
        try:
            return ec.PrivateKey.from_wif(args.wif.strip())
        except Exception as error:
            raise ValueError(f"invalid WIF: {error}") from error
    # --mnemonic branch (the group is required, so one source always applies)
    if not args.path:
        raise ValueError("--path is required when signing from a mnemonic")
    mnemonic = args.mnemonic.strip()
    if not Bip39MnemonicValidator().IsValid(mnemonic):
        raise ValueError("invalid mnemonic phrase")
    seed = Bip39SeedGenerator(mnemonic).Generate(passphrase=args.passphrase)
    try:
        return HDKey.from_seed(seed).derive(args.path.strip()).key
    except Exception as error:
        raise ValueError(f"cannot derive {args.path}: {error}") from error
