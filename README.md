# btc-py

Bitcoin tooling: a FastAPI service and a CLI for mnemonic generation, address
derivation, and address balance lookups.

## Layout

```
api/       FastAPI service (v2.0.0)
cli/       command-line tools
  derive/     key and address derivation, wallet file generation
  explorers/  address balance lookups via public APIs
  sweep/      scan a seed and sweep a full balance to an address
  tx/         build, sign, and broadcast transactions
  tests/
```

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)

## Install

Each directory is an independent environment.

```bash
# API
cd api
uv venv && source .venv/bin/activate
uv pip install -r requirements.in

# CLI
cd cli
uv venv && source .venv/bin/activate
uv sync
uv pip install -r requirements.txt
```

`uv sync` alone is not enough for `cli`: `pyproject.toml` lists only `bit`
and `bip-utils`, while the CLI also needs `mnemonic`, `base58`, `bip32utils`
and `bitcoinlib` from `requirements.in`.

## Run

### API

```bash
cd api && source .venv/bin/activate
python main.py                      # or: uvicorn main:app --port 8000
```

- <http://127.0.0.1:8000/docs> — Swagger UI
- <http://127.0.0.1:8000/redoc> — ReDoc

| Endpoint | Method |
| --- | --- |
| `/generate-mnemonic` | GET |
| `/generate-brain-wallet` | POST |
| `/generate-bip32-addresses` | POST |
| `/generate-bip44-addresses` | POST |
| `/generate-bip49-addresses` | POST |
| `/generate-bip84-addresses` | POST |
| `/generate-bip86-addresses` | POST |

```bash
curl -X POST http://127.0.0.1:8000/generate-bip84-addresses \
  -H "Content-Type: application/json" \
  -d '{"mnemonic": "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about", "num_addresses": 1}'
```

### CLI

```bash
cd cli && source .venv/bin/activate

python derive/generate-mnemonic.py -s 128
python derive/m-84h-0h-0h-0-i.py -n 1 "word1 word2 ... word12"
python explorers/mempool.space.py bc1qexampleaddress

# Build, sign, and broadcast a sweep (each step prints JSON for the next one).
python tx/fetch-utxos.py bc1qfundedaddress > utxos.json
python tx/create-tx.py --from-file utxos.json --sweep bc1qdestination... \
    --wif <wif> --fee-rate 10 | jq -r .psbt > unsigned.psbt
python tx/sign-tx.py "$(cat unsigned.psbt)" --wif <wif> | jq -r .raw_tx > signed.hex
python tx/broadcast-tx.py "$(cat signed.hex)"

# Scan 10 addresses per BIP44/49/84/86 type and sweep the first funded one.
# Read the mnemonic from stdin so it stays out of shell history.
./sweep/scan_and_sweep.sh - bc1qdestination... <<< "word1 word2 ... word12"
```

Derivation commands are named after their BIP32 path, where `/` becomes `-` and
`'` becomes `h` — so `m-84h-0h-0h-0-i.py` is `m/84'/0'/0'/0/{i}`.

## Tests

```bash
cd cli && .venv/bin/python -m pytest tests/
```

Tests invoke each command as a subprocess and compare the output against the
golden fixtures in `tests/fixtures/`, so they must be run from `cli/`.

## Security

Never use the bundled test mnemonic for real funds, and never commit real
mnemonics, seeds or private keys. See [SECURITY.md](SECURITY.md).

## Donations

If you find this project useful, you can support its development with Bitcoin (native SegWit):

```
bc1q6jskxdgjevhs407gw0th2k3tkzg092hsymu72d
```

Scan or tap:

![Bitcoin donation QR code](.github/qrcode.png)

## Disclaimer

Educational software, provided as-is with no warranties. Use at your own risk.