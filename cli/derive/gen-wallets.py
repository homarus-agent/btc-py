'''
Batch-generate Electrum / BTCPay-style wallet files for BIP44/49/84/86 accounts.

Accepts a seed file (one BIP39 mnemonic per line), a single mnemonic, a master
xprv, or a bare WIF, then derives the requested purposes and accounts and emits
import-ready wallet files:

  * Electrum-style wallet JSON (bip32 keystore with xpub/xprv, derivation and
    root fingerprint, plus the first addresses), or an imported-key keystore
    for WIF input.
  * BTCPay-style account key JSON (derivation path, account xpub/xprv and the
    first addresses) for watch-only or re-scan imports.

Seed words are never written to the output. Use --no-private-keys to omit all
extended private keys. Educational tool: verify any file in the target wallet
before relying on it.
'''
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bip_utils import (
    Bip32Secp256k1,
    Bip39MnemonicValidator,
    Bip39SeedGenerator,
    Hash160,
    P2PKHAddrEncoder,
    P2SHAddrEncoder,
    P2TRAddrEncoder,
    P2WPKHAddrEncoder,
)
from embit import ec as embit_ec

HARDENED = 0x80000000
COIN = 0  # Bitcoin mainnet coin type
ELECTRUM_SEED_VERSION = 18

# purpose -> (address type, Electrum seed_type label)
PURPOSES: dict[int, tuple[str, str]] = {
    44: ("P2PKH", "standard"),
    49: ("P2SH-P2WPKH", "standard"),
    84: ("P2WPKH", "segwit"),
    86: ("P2TR", "segwit"),
}


def encode_address(pub_key_bytes: bytes, address_type: str) -> str:
    """Encode a compressed public key as a mainnet Bitcoin address."""
    if address_type == "P2SH-P2WPKH":
        return P2SHAddrEncoder.EncodeKey(pub_key_bytes, net_ver=b"\x05")
    if address_type == "P2WPKH":
        return P2WPKHAddrEncoder.EncodeKey(pub_key_bytes, hrp="bc")
    if address_type == "P2TR":
        return P2TRAddrEncoder.EncodeKey(pub_key_bytes, hrp="bc")
    return P2PKHAddrEncoder.EncodeKey(pub_key_bytes, net_ver=b"\x00")


def parse_purposes(value: str) -> list[int]:
    """Parse the comma-separated purpose list (44, 49, 84, 86)."""
    purposes = []
    for token in value.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            purpose = int(token)
        except ValueError as error:
            raise ValueError(f"invalid purpose '{token}'; use 44, 49, 84, 86") from error
        if purpose not in PURPOSES:
            raise ValueError(f"unsupported purpose {purpose}; use 44, 49, 84, 86")
        if purpose not in purposes:
            purposes.append(purpose)
    if not purposes:
        raise ValueError("at least one purpose is required")
    return purposes


def derivation_string(purpose: int, account: int) -> str:
    """Return the account-level derivation path, e.g. m/44'/0'/0'."""
    return f"m/{purpose}'/{COIN}'/{account}'"


def derive_account_node(root: Bip32Secp256k1, purpose: int, account: int) -> Bip32Secp256k1:
    """Derive m/purpose'/coin'/account' from a root (master) key."""
    return (
        root.ChildKey(HARDENED + purpose)
        .ChildKey(HARDENED + COIN)
        .ChildKey(HARDENED + account)
    )


def chain_addresses(
    account_node: Bip32Secp256k1,
    purpose: int,
    account: int,
    address_type: str,
    chain: int,
    count: int,
) -> list[dict]:
    """Derive the first `count` addresses of one chain (0 receiving, 1 change)."""
    chain_node = account_node.ChildKey(chain)
    addresses = []
    for index in range(count):
        node = chain_node.ChildKey(index)
        addresses.append(
            {
                "index": index,
                "chain": "receiving" if chain == 0 else "change",
                "derivation_path": (
                    f"m/{purpose}'/{COIN}'/{account}'/"
                    f"{'0' if chain == 0 else '1'}/{index}"
                ),
                "address": encode_address(
                    node.PublicKey().RawCompressed().ToBytes(), address_type
                ),
            }
        )
    return addresses


def electrum_wallet_file(wallet: dict, include_private_keys: bool) -> dict:
    """Model an Electrum wallet file around the bip32 keystore."""
    keystore = {
        "type": "bip32",
        "derivation": wallet["derivation"],
        "root_fingerprint": wallet["root_fingerprint"],
        "xpub": wallet["account_xpub"],
    }
    if include_private_keys:
        keystore["xprv"] = wallet["account_xprv"]
    return {
        "wallet_type": "standard",
        "seed_version": ELECTRUM_SEED_VERSION,
        "use_encryption": False,
        "seed_type": wallet["seed_type"],
        "keystore": keystore,
        "addresses": {
            "receiving": [
                entry["address"] for entry in wallet["addresses"] if entry["chain"] == "receiving"
            ],
            "change": [
                entry["address"] for entry in wallet["addresses"] if entry["chain"] == "change"
            ],
        },
    }


def btcpay_account_key(wallet: dict, include_private_keys: bool) -> dict:
    """Model a BTCPay account key document for one account."""
    document = {
        "derivation": wallet["derivation"],
        "address_type": wallet["address_type"],
        "root_fingerprint": wallet["root_fingerprint"],
        "account_xpub": wallet["account_xpub"],
        "addresses": wallet["addresses"],
    }
    if include_private_keys:
        document["account_xprv"] = wallet["account_xprv"]
    return document


def imported_key_wallet(wif: str) -> dict:
    """Build an Electrum-style imported-key keystore for a bare WIF."""
    try:
        private_key = embit_ec.PrivateKey.from_wif(wif)
    except Exception as error:
        raise ValueError(f"invalid WIF: {error}") from error
    public_key = private_key.to_public().sec()
    address = encode_address(public_key, "P2PKH")
    return {
        "wallet_type": "standard",
        "seed_version": ELECTRUM_SEED_VERSION,
        "use_encryption": False,
        "keystore": {
            "type": "imported",
            "keypairs": {public_key.hex(): wif},
        },
        "addresses": {"receiving": [address], "change": []},
    }


def wallets_from_root(
    root: Bip32Secp256k1,
    purposes: list[int],
    accounts: int,
    count: int,
    include_private_keys: bool,
) -> list[dict]:
    """Build the wallet records for every purpose/account combination."""
    fingerprint = Hash160.QuickDigest(
        root.PublicKey().RawCompressed().ToBytes()
    ).hex()
    wallets = []
    for purpose in purposes:
        address_type, seed_type = PURPOSES[purpose]
        for account in range(accounts):
            node = derive_account_node(root, purpose, account)
            addresses = (
                chain_addresses(node, purpose, account, address_type, 0, count)
                + chain_addresses(node, purpose, account, address_type, 1, count)
            )
            wallets.append(
                {
                    "purpose": purpose,
                    "coin": COIN,
                    "account": account,
                    "derivation": derivation_string(purpose, account),
                    "address_type": address_type,
                    "seed_type": seed_type,
                    "root_fingerprint": fingerprint,
                    "account_xpub": node.PublicKey().ToExtended(),
                    "account_xprv": node.PrivateKey().ToExtended(),
                    "addresses": addresses,
                }
            )
    return wallets


def build_output(wallets: list[dict], source: str, passphrase: str, include_private_keys: bool) -> dict:
    """Assemble the final JSON document with both file flavors per wallet."""
    entries = []
    for wallet in wallets:
        entries.append(
            {
                "derivation": wallet["derivation"],
                "address_type": wallet["address_type"],
                "electrum_wallet_file": electrum_wallet_file(wallet, include_private_keys),
                "btcpay_account_key": btcpay_account_key(wallet, include_private_keys),
            }
        )
    if wallets:
        first = wallets[0]
        entries.append(
            {
                "derivation": first["derivation"],
                "address_type": first["address_type"],
                "root_fingerprint": first["root_fingerprint"],
                "account_xpub": first["account_xpub"],
            }
        )
    return {
        "source": source,
        "passphrase": passphrase,
        "include_private_keys": include_private_keys,
        "wallets": entries,
    }


def write_wallet_files(output: dict, output_dir: Path) -> None:
    """Write one file per wallet flavor, named after the derivation path."""
    output_dir.mkdir(parents=True, exist_ok=True)
    for entry in output["wallets"]:
        base = entry["derivation"].replace("/", "-").replace("'", "h")
        electrum_path = output_dir / f"{base}-electrum-wallet.json"
        btcpay_path = output_dir / f"{base}-btcpay-account-key.json"
        electrum_path.write_text(json.dumps(entry["electrum_wallet_file"], indent=2) + "\n")
        btcpay_path.write_text(json.dumps(entry["btcpay_account_key"], indent=2) + "\n")
        print(f"wrote {electrum_path}", file=sys.stderr)
        print(f"wrote {btcpay_path}", file=sys.stderr)


def read_seed_file(path: Path) -> list[str]:
    """Read one BIP39 mnemonic per line; blank lines and # comments are skipped."""
    mnemonics = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            mnemonics.append(line)
    if not mnemonics:
        raise ValueError(f"no mnemonics found in {path}")
    return mnemonics


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Batch BIP44/49/84/86 accounts into Electrum/BTCPay-style wallet files."
    )
    parser.add_argument(
        "mnemonic",
        nargs="?",
        default=None,
        help="Quoted BIP39 mnemonic (alternative to --seed-file/--xprv/--wif).",
    )
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument(
        "--seed-file",
        type=Path,
        default=None,
        metavar="FILE",
        help="Text file with one BIP39 mnemonic per line.",
    )
    source_group.add_argument(
        "--xprv",
        default=None,
        metavar="XPRV",
        help="Master extended private key (m) to derive accounts from.",
    )
    source_group.add_argument(
        "--wif",
        default=None,
        metavar="WIF",
        help="Single private key in WIF form; emits an imported-key keystore.",
    )
    parser.add_argument(
        "--passphrase",
        default="",
        help="Optional BIP39 passphrase (default: empty).",
    )
    parser.add_argument(
        "--purposes",
        default="44,49,84,86",
        help="Comma-separated BIP purposes to derive (default: 44,49,84,86).",
    )
    parser.add_argument(
        "--accounts",
        type=int,
        default=1,
        metavar="N",
        help="Number of accounts per purpose (default: 1).",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=5,
        metavar="N",
        help="Addresses per receiving/change chain (default: 5).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Write each wallet file into DIR instead of printing JSON.",
    )
    parser.add_argument(
        "--no-private-keys",
        action="store_true",
        help="Omit xprv/WIF material (watch-only output).",
    )
    return parser


def main() -> int:
    """Parse arguments, derive the accounts, and emit the wallet files."""
    parser = build_parser()
    args = parser.parse_args()

    if sum(bool(source) for source in (args.mnemonic, args.seed_file, args.xprv, args.wif)) != 1:
        parser.error("provide exactly one of: MNEMONIC, --seed-file, --xprv, --wif")

    try:
        if args.wif is not None:
            output = {
                "source": "wif",
                "passphrase": "",
                "include_private_keys": not args.no_private_keys,
                "wallets": [
                    {
                        "derivation": "imported",
                        "address_type": "P2PKH",
                        "electrum_wallet_file": imported_key_wallet(args.wif),
                        "btcpay_account_key": {
                            "derivation": "imported",
                            "address_type": "P2PKH",
                            "wif": args.wif,
                        },
                    }
                ],
            }
        else:
            purposes = parse_purposes(args.purposes)
            if args.accounts < 1:
                raise ValueError("accounts must be at least 1")
            if args.count < 0:
                raise ValueError("count must not be negative")
            wallets = []
            if args.seed_file is not None:
                source = "seed-file"
                mnemonics = read_seed_file(args.seed_file)
                roots = []
                for mnemonic in mnemonics:
                    if not Bip39MnemonicValidator().IsValid(mnemonic):
                        raise ValueError(f"invalid mnemonic in {args.seed_file}: {mnemonic}")
                    seed = Bip39SeedGenerator(mnemonic).Generate(passphrase=args.passphrase)
                    roots.append(Bip32Secp256k1.FromSeed(seed))
            else:
                source = "mnemonic" if args.mnemonic is not None else "xprv"
                mnemonic_or_xprv = args.mnemonic if args.mnemonic is not None else args.xprv
                if args.xprv is not None:
                    root = Bip32Secp256k1.FromExtendedKey(args.xprv)
                else:
                    if not Bip39MnemonicValidator().IsValid(mnemonic_or_xprv):
                        raise ValueError("invalid mnemonic phrase")
                    seed = Bip39SeedGenerator(mnemonic_or_xprv).Generate(
                        passphrase=args.passphrase
                    )
                    root = Bip32Secp256k1.FromSeed(seed)
                roots = [root]
            for root in roots:
                wallets.extend(
                    wallets_from_root(
                        root, purposes, args.accounts, args.count, not args.no_private_keys
                    )
                )
            output = build_output(wallets, source, args.passphrase, not args.no_private_keys)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2

    if args.output_dir is not None:
        write_wallet_files(output, args.output_dir)
    else:
        print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
