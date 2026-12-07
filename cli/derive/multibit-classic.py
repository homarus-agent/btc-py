'''
MultiBit Classic (2011-2015): non-HD wallet software with no derivation path.
Every address comes from an independent private key drawn from the OS CSPRNG,
with the uncompressed public keys of that era. Pass a 64-hex private key to
inspect an existing key, or --count to generate fresh ones.
Educational/recovery use only: this scheme is historical.
'''
import argparse
import json
import secrets
import sys

import base58
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from embit import hashes

SECP256K1_ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


def uncompressed_pubkey(private_key_int: int) -> bytes:
    """Derive the 65-byte uncompressed public key (0x04 || X || Y)."""
    private_key = ec.derive_private_key(private_key_int, ec.SECP256K1())
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )


def build_record(private_key_bytes: bytes) -> dict:
    """Build the MultiBit Classic-era record for one private key."""
    private_key_int = int.from_bytes(private_key_bytes, "big")
    public_key = uncompressed_pubkey(private_key_int)
    return {
        "derivation_path": None,
        "address": base58.b58encode_check(b"\x00" + hashes.hash160(public_key)).decode(),
        "public_key": public_key.hex(),
        "private_key": private_key_bytes.hex(),
        "wif": base58.b58encode_check(b"\x80" + private_key_bytes).decode(),
    }


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Generate MultiBit Classic-style non-HD P2PKH keys and addresses."
    )
    parser.add_argument(
        "private_key",
        nargs="?",
        default=None,
        metavar="HEX",
        help="Optional 64-hex private key to inspect (default: generate random keys).",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=1,
        metavar="N",
        help="Number of random keys to generate (default: 1).",
    )
    return parser


def main() -> int:
    """Generate or inspect non-HD keys and print them as JSON."""
    args = build_parser().parse_args()

    if args.private_key is not None:
        try:
            private_key_bytes = bytes.fromhex(args.private_key)
        except ValueError:
            print("Error: private key must be 64 hex characters.", file=sys.stderr)
            return 2
        if len(private_key_bytes) != 32:
            print("Error: private key must be 32 bytes (64 hex characters).", file=sys.stderr)
            return 2
        if not 1 <= int.from_bytes(private_key_bytes, "big") <= SECP256K1_ORDER - 1:
            print("Error: private key out of range for secp256k1.", file=sys.stderr)
            return 2
        records = [build_record(private_key_bytes)]
    else:
        if args.count < 1:
            print("Error: count must be a positive integer.", file=sys.stderr)
            return 2
        records = [
            build_record(secrets.randbits(256).to_bytes(32, "big"))
            for _ in range(args.count)
        ]

    print(json.dumps({"address_type": "MultiBit Classic P2PKH (non-HD)", "keys": records}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
