"""Offline tests for sweep/sweep_key.py (no network access)."""

import sys
from pathlib import Path

from bip_utils import (
    Bip39SeedGenerator,
    Bip44,
    Bip44Changes,
    Bip44Coins,
    Bip49,
    Bip49Coins,
    Bip84,
    Bip84Coins,
    Bip86,
    Bip86Coins,
)
from embit import ec, script
from embit.networks import NETWORKS
from embit.psbt import SIGHASH

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sweep"))

import sweep_key

MNEMONIC = (
    "abandon abandon abandon abandon abandon abandon "
    "abandon abandon abandon abandon abandon about"
)
DESTINATION = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"
UTXOS = [
    {"txid": "aa" * 32, "vout": 0, "value": 70_000},
    {"txid": "bb" * 32, "vout": 3, "value": 50_000},
]
CASES = [
    ("p2pkh", Bip44, Bip44Coins.BITCOIN, "1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabA"),
    ("p2sh-p2wpkh", Bip49, Bip49Coins.BITCOIN, "37VucYSaXLCAsxYyAPfbSi9eh4iEcbShgf"),
    ("p2wpkh", Bip84, Bip84Coins.BITCOIN, "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"),
    (
        "p2tr",
        Bip86,
        Bip86Coins.BITCOIN,
        "bc1p5cyxnuxmeuwuvkwfem96lqzszd02n6xdcjrs20cac6yqjjwudpxqkedrcr",
    ),
]


def derive(cls, coin):
    """Return the first external key of the account as an embit key and address."""
    node = (
        cls.FromSeed(Bip39SeedGenerator(MNEMONIC).Generate(), coin)
        .Purpose()
        .Coin()
        .Account(0)
        .Change(Bip44Changes.CHAIN_EXT)
        .AddressIndex(0)
    )
    private_key = ec.PrivateKey(node.PrivateKey().Raw().ToBytes())
    return private_key, node.PublicKey().ToAddress()


def test_source_scripts_match_known_addresses():
    for address_type, cls, coin, expected in CASES:
        private_key, address = derive(cls, coin)
        assert address == expected
        holding_script = sweep_key.source_script(private_key, address_type)
        assert holding_script.address(NETWORKS["main"]) == expected


def test_signed_transaction_is_complete_and_correctly_sized():
    dest_script = script.address_to_scriptpubkey(DESTINATION)
    total = sum(utxo["value"] for utxo in UTXOS)
    fee = 2_000

    for address_type, cls, coin, _ in CASES:
        private_key, _ = derive(cls, coin)
        estimate = sweep_key.estimate_vsize(len(UTXOS), address_type, dest_script)
        transaction = sweep_key.build_sweep(
            private_key, address_type, dest_script, UTXOS, fee
        )
        assert transaction.vout[0].value == total - fee
        assert sweep_key.tx_vsize(transaction) <= estimate
        assert len(transaction.vin) == len(UTXOS)


def test_every_signature_verifies_with_the_right_sighash():
    dest_script = script.address_to_scriptpubkey(DESTINATION)
    fee = 2_000

    for address_type, cls, coin, _ in CASES:
        private_key, _ = derive(cls, coin)
        public_key = private_key.to_public()
        psbt = sweep_key.create_psbt(private_key, address_type, dest_script, UTXOS, fee)
        assert psbt.sign_with(private_key) == len(UTXOS)

        for index, utxo in enumerate(UTXOS):
            if address_type == "p2tr":
                sighash = psbt.sighash(index, sighash=SIGHASH.DEFAULT)
                witness = psbt.inputs[index].final_scriptwitness
                signature = ec.SchnorrSig.parse(witness.items[0])
                output_key = private_key.taproot_tweak(b"").to_public()
                assert output_key.schnorr_verify(signature, sighash)
                continue

            if address_type == "p2pkh":
                sighash = psbt.sighash_legacy(index, script.p2pkh(public_key))
                assert psbt.sighash(index) == sighash
            else:
                bip143_script = script.p2pkh_from_p2wpkh(script.p2wpkh(public_key))
                sighash = psbt.sighash_segwit(index, bip143_script, utxo["value"])
                assert psbt.sighash(index) == sighash

            pubkey, signature = next(iter(psbt.inputs[index].partial_sigs.items()))
            assert signature[-1] == SIGHASH.ALL
            assert pubkey.verify(ec.Signature.parse(signature[:-1]), sighash)

        assert sweep_key.finalize_psbt(psbt) is not None
