#!/usr/bin/env python3
"""Offline checks for the network tools: argument handling only, no requests."""
import subprocess, sys
from pathlib import Path

TOOLS = [
    "tx/estimate-fee.py",
    "tx/fetch-utxos.py",
    "tx/broadcast-tx.py",
    "tx/sign-tx.py",
    "explorers/blockstream-balance-loop.py",
    "explorers/blockstream-tx.py",
]

def test():
    for tool in TOOLS:
        result = subprocess.run(
            [sys.executable, str(Path(tool)), "--help"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0, f"{tool} --help exited {result.returncode}"

    # Tools that require arguments must fail fast without touching the network.
    for tool, argv in [
        ("tx/fetch-utxos.py", []),
        ("tx/broadcast-tx.py", []),
        ("explorers/blockstream-balance-loop.py", []),
        ("explorers/blockstream-tx.py", []),
        ("tx/sign-tx.py", []),
    ]:
        result = subprocess.run(
            [sys.executable, str(Path(tool))] + argv,
            capture_output=True, text=True,
        )
        assert result.returncode != 0, f"{tool} without arguments must fail"
        assert result.stderr.strip(), f"{tool} must explain the failure on stderr"

    print("PASS: network tools (argument handling)")

if __name__ == "__main__":
    test()
