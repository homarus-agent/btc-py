# cli

Educational Python command-line tools for Bitcoin address derivation, mnemonic generation, and blockchain queries.

## Account 1, Bitcoin donation addresses:

```
"address": "bc1qmr2sm7fmejfaqcd0l067m75c8c8h46kq5uw70g"
"address": "bc1qa3tjj9fc7n0j3lnfuc56tqdhlqrt0uw0czrkm6"
"address": "bc1qyu3zy7nasur5ju8hghs3kc3480h5rccs3fthfh"
"address": "bc1q6jskxdgjevhs407gw0th2k3tkzg092hsymu72d"
```

Project donation QR code (root `assets/donation-qr.png`, verified to encode
`bc1q6jskxdgjevhs407gw0th2k3tkzg092hsymu72d`):

![Bitcoin donation QR code](../assets/donation-qr.png)

---

## Setup

- Python 3.10+
- `uv` or `pip`

```bash
uv self update
uv venv && source .venv/bin/activate
uv sync
uv pip install -e ".[dev]"
```

---

## Derivation Scripts (named after the BIP32 path)

| Filename | Path | Address Type | Era / Notes |
|---|---|---|---|
| `derive/pre-hd-keygen.py` | (no path) | Legacy P2PKH | Pre-HD (2009–2011), random non-deterministic keys |
| `derive/m-0-i.py` | `m/0/{i}` | Legacy P2PKH | Early Electrum receive (~2011) |
| `derive/multibit-classic.py` | (no path) | Legacy P2PKH | MultiBit Classic (2011–2015), non-HD random keys |
| `derive/m-0h-0h-0h.py` | `m/0'/0'/0'` | Legacy P2PKH | Bitcoin Core old HD first address (2012) |
| `derive/m-0h-0h-ih.py` | `m/0'/0'/{i}'` | Legacy P2PKH | Bitcoin Core old HD receive (workspace only) |
| `derive/m-0h-1h-ih.py` | `m/0'/1'/{i}'` | Legacy P2PKH | Bitcoin Core old HD change (workspace only) |
| `derive/m-0h-0-i.py` | `m/0'/0/{i}` | Legacy P2PKH | MultiBit HD (2014); Bread / Electrum 2.x (2015) |
| `derive/m-44h-0h-0h-0.py` | `m/44'/0'/0'/0` | Legacy P2PKH | BIP44 external-chain xpub boundary (2014) |
| `derive/m-44h-0h-0h-0-i.py` | `m/44'/0'/0'/0/{i}` | Legacy P2PKH | BIP44 receive (2014) |
| `derive/m-44h-0h-0h-1-i.py` | `m/44'/0'/0'/1/{i}` | Legacy P2PKH | BIP44 change (2014) |
| `derive/m-49h-0h-0h-0-i.py` | `m/49'/0'/0'/0/{i}` | Wrapped SegWit (P2SH-P2WPKH) | BIP49 receive (2016) |
| `derive/m-49h-0h-0h-1-i.py` | `m/49'/0'/0'/1/{i}` | Wrapped SegWit (P2SH-P2WPKH) | BIP49 change (2016) |
| `derive/m-84h-0h-0h-0-i.py` | `m/84'/0'/0'/0/{i}` | Native SegWit (P2WPKH) | BIP84 receive (2017) — most common today |
| `derive/m-84h-0h-0h-1-i.py` | `m/84'/0'/0'/1/{i}` | Native SegWit (P2WPKH) | BIP84 change (2017) |
| `derive/m-86h-0h-0h-i.py` | walks `m/86'/0'/0'/0/{i}`, reports `m/86'/0'/0'/{i}` | Taproot (P2TR) | BIP86 kept as the reporting-bug reference |
| `derive/m-86h-0h-0h-0-i.py` | `m/86'/0'/0'/0/{i}` | Taproot (P2TR) | BIP86 receive (2021) |
| `derive/m-86h-0h-0h-1-i.py` | `m/86'/0'/0'/1/{i}` | Taproot (P2TR) | BIP86 change (2021) |

Usage:

```bash
python derive/m-84h-0h-0h-0-i.py -n 3 "word1 word2 ... word12"
python derive/m-0-i.py -n 2 "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about"
python derive/m-0h-0h-0h.py -n 1 "mnemonic phrase"
```

Utility scripts:

- `derive/all-address-types.py` — sweeps every derivation template in one run
- `derive/brain-wallet.py` — passphrase-hash brain wallets (insecure by design)
- `derive/generate-mnemonic.py` — BIP39 mnemonic, seed, and BIP32 root key
- `derive/gen-wallets.py` — batch BIP44/49/84/86 accounts into Electrum/BTCPay-style wallet files
- `derive/derivation_cli.py` — shared argument parsing (imported, not run)

```bash
python derive/gen-wallets.py --purposes 44,49,84,86 --accounts 2 --count 5 --output-dir wallets/ "mnemonic words"
```

---

## Transaction Tools

Each step prints JSON for the next; signing is local, only broadcast-tx
touches the network with a fully signed transaction.

| Tool | Purpose |
|---|---|
| `tx/estimate-fee.py` | Fee estimates in sat/vB (`-t BLOCKS` for one target) |
| `tx/fetch-utxos.py` | UTXOs of one or more addresses as a JSON array |
| `tx/create-tx.py` | Build an unsigned PSBT (`--from-address`/`--from-file`, `--to`/`--sweep`) |
| `tx/sign-tx.py` | Sign a PSBT locally (`--wif`, `--private-key`, or `--mnemonic --path`) |
| `tx/broadcast-tx.py` | Broadcast signed raw-hex via Esplora and print the txid |

```bash
python tx/fetch-utxos.py bc1qfundedaddress > utxos.json
python tx/create-tx.py --from-file utxos.json --sweep bc1qdestination... --wif <wif> --fee-rate 10
python tx/sign-tx.py <psbt> --wif <wif>        # prints txid + raw_tx
python tx/broadcast-tx.py <raw_tx_hex>
```

---

## Explorers

Balance lookups print one address's confirmed balance in satoshis:

```bash
python explorers/mempool.space.py bc1qexampleaddress
```

Blockstream/Esplora tools cover the same API family:

| Tool | Purpose |
|---|---|
| `explorers/blockstream.info.py` | One address's balance from Esplora |
| `explorers/blockstream-balance-loop.py` | Loop over many addresses and report balances (`--file`, `--watch`, `--json`) |
| `explorers/blockstream-tx.py` | Transaction lookup and summary (`--json`, `--raw`, `--watch`) |

```bash
python explorers/blockstream-balance-loop.py --file addresses.txt
python explorers/blockstream-tx.py 66bb4e5ff100d4aea34d95df75b5ea85978aedc07a83489ddb70b23099e458db
```

Some services are unavailable by design; the script says so and exits 1 rather
than returning a wrong number.

| Explorer | Status | Notes |
|---|---|---|
| `bitcore.io` | works | no key |
| `blockchain.info` | works | no key |
| `blockcypher.com` | works | no key |
| `blockstream.info` | works | no key |
| `mempool.space` | works | no key |
| `blockchair.com` | rate limited | free tier blacklists IPs with HTTP 430; pass `--api-key` or set `BLOCKCHAIR_API_KEY` |
| `cryptoapis.io` | needs key | pass `--api-key` or set `CRYPTO_APIS_KEY` |
| `alchemy.com` | unsupported | Alchemy's Bitcoin API is a JSON-RPC relay with no address-balance endpoint |

`alchemy.com.py` is kept for reference only.

Note: the explorers disagree on the genesis address
`1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa`. `blockchain.info`, `bitcore.io` and
`blockcypher.com` report ~107.70 BTC, while `blockstream.info` and
`mempool.space` report ~57.69 BTC. UTXO-summing APIs exclude the unspendable
50 BTC genesis coinbase, which accounts for most of the gap. They agree on
every normal address.

---

## Tests

- `tests/test_*.py` — 20 test files: golden-fixture comparisons, the offline
  create-tx → sign-tx pipeline, and argument checks for the network tools
- `tests/fixtures/*.json` — golden reference outputs plus the UTXO document
  used by the pipeline test (generate-mnemonic excluded — random output)

```bash
pytest tests/
```

---

## Security Best Practices

1. **Never use the bundled test mnemonic** for real funds
2. **Never share or commit** real mnemonics, seeds, private keys, WIFs
3. **Verify derivation paths, address types, and network** match your wallet
4. **Prefer established wallets** with hardware signer support
5. **Test first** — use testnet or small amounts
6. **Keep backups secure** — offline, encrypted
