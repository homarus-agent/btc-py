'''
Generates BIP84 (Native SegWit P2WPKH) change addresses.
BIP84 (Native SegWit, P2WPKH) uses 84'; the change chain is m/84'/0'/0'/1/{i}.
'''
import json

from bip_utils import (
    Bip39MnemonicValidator,
    Bip39SeedGenerator,
    Bip44Changes,
    Bip84,
    Bip84Coins,
)
from bip_utils.utils.mnemonic import MnemonicChecksumError
from derivation_cli import parse_derivation_arguments

# Example BIP39 mnemonic seed phrase
mnemonic, num_addresses = parse_derivation_arguments("Generate BIP84 native SegWit P2WPKH change addresses from a BIP39 mnemonic.")
passphrase = ""  # Optional passphrase (default is empty string; can be changed by user)

try:
    # Validate the mnemonic phrase
    if not Bip39MnemonicValidator().IsValid(mnemonic):
        raise ValueError("Invalid mnemonic phrase provided. Please check the words and try again.")

    # Generate seed from mnemonic with passphrase
    seed_bytes = Bip39SeedGenerator(mnemonic).Generate(passphrase=passphrase)

    # Initialize BIP84 for Bitcoin mainnet and derive the default account (m/84'/0'/0')
    bip84_mst_ctx = Bip84.FromSeed(seed_bytes, Bip84Coins.BITCOIN)
    bip84_acc_ctx = bip84_mst_ctx.Purpose().Coin().Account(0)

    # Print the Account Extended Public Key
    account_xpub = bip84_acc_ctx.PublicKey().ToExtended()
    account_xpriv = bip84_acc_ctx.PrivateKey().ToExtended()
    addresses = []

    # Generate a set number of BIP84 change addresses
    for i in range(num_addresses):
        # Derive the internal (change) chain and address at index i
        bip84_chg_ctx = bip84_acc_ctx.Change(Bip44Changes.CHAIN_INT)
        bip84_addr_ctx = bip84_chg_ctx.AddressIndex(i)

        # Construct derivation path manually (BIP84 change: m/84'/0'/0'/1/i)
        derivation_path = f"m/84'/0'/0'/1/{i}"

        address = bip84_addr_ctx.PublicKey().ToAddress()  # Native SegWit address (P2WPKH)
        public_key = bip84_addr_ctx.PublicKey().RawCompressed().ToHex()
        private_key = bip84_addr_ctx.PrivateKey().Raw().ToHex()  # Private key in hex
        wif = bip84_addr_ctx.PrivateKey().ToWif()  # Private key in WIF format

        addresses.append({"index": i, "derivation_path": derivation_path, "address": address, "public_key": public_key, "private_key": private_key, "wif": wif})

    print(json.dumps({"mnemonic_phrase": mnemonic, "passphrase": passphrase, "seed_hex": seed_bytes.hex(), "address_type": "BIP84 P2WPKH change", "account_extended_public_key": account_xpub, "account_extended_private_key": account_xpriv, "addresses": addresses}, indent=2))

except MnemonicChecksumError as e:
    print(f"Error: Invalid mnemonic checksum. Details: {e}")
except ValueError as e:
    print(f"Error: {e}")
except Exception as e:
    print(f"An unexpected error occurred: {e}")
