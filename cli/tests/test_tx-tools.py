#!/usr/bin/env python3
"""Offline golden test for the create-tx -> sign-tx pipeline.

Uses the public test mnemonic, a fake funded UTXO document (fixtures/tx-utxos-test-mnemonic.json)
for the address at m/84'/0'/0'/0/0, and sweeps to the BIP173 reference address
at a fixed fee rate. Signatures are deterministic (RFC 6979), so the PSBT, the
raw transaction, and the txid are stable.
"""
import json, subprocess, sys
from pathlib import Path

MNEMONIC = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about"
DESTINATION = "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"

def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, f"Exit {result.returncode}: {result.stderr}"
    return result

def test():
    utxo_file = Path(__file__).parent / "fixtures" / "tx-utxos-test-mnemonic.json"

    created = run([
        sys.executable, str(Path("tx/create-tx.py")),
        "--from-file", str(utxo_file),
        "--sweep", DESTINATION,
        "--fee-rate", "2",
        "--mnemonic", MNEMONIC,
        "--path", "m/84'/0'/0'/0/0",
    ])
    summary = json.loads(created.stdout)
    assert summary["input_address"].startswith("bc1q"), summary
    assert summary["signed"] is False, summary

    # A key from the wrong path must be refused before anything is built.
    refused = subprocess.run(
        [sys.executable, str(Path("tx/create-tx.py")),
         "--from-file", str(utxo_file),
         "--sweep", DESTINATION,
         "--fee-rate", "2",
         "--mnemonic", MNEMONIC,
         "--path", "m/44'/0'/0'/0/0"],
        capture_output=True, text=True,
    )
    assert refused.returncode != 0, "wrong-path key must be refused"
    assert "does not control" in refused.stderr, refused.stderr

    signed = run([
        sys.executable, str(Path("tx/sign-tx.py")),
        summary["psbt"],
        "--mnemonic", MNEMONIC,
        "--path", "m/84'/0'/0'/0/0",
    ])
    result = json.loads(signed.stdout)
    assert result["inputs_signed"] == result["inputs_total"] == 1, result

    with open(Path(__file__).parent / "fixtures" / Path(__file__).with_suffix(".json").name) as f:
        golden = json.load(f)
    assert result["txid"] == golden["txid"], "txid mismatch against golden file"
    assert result["raw_tx"] == golden["raw_tx"], "raw_tx mismatch against golden file"
    assert summary["psbt"] == golden["psbt"], "psbt mismatch against golden file"
    assert summary["fee"] == golden["fee"], "fee mismatch against golden file"
    print("PASS: tx pipeline (create-tx -> sign-tx matches golden file)")

if __name__ == "__main__":
    test()
