# lab



Worth repeating given what this experiment is really showing: the printed ETA from the throughput logging will be a number with dozens of zeros in it (years), and that number won’t meaningfully shrink no matter how long you run this or how many cores you throw at it. If you ever do see a real `MATCH FOUND` block before the heat death of the universe, the far more likely explanation is a bug in the script, not a genuine key collision — worth independently re-deriving the address from that private key with a separate tool before believing it.

So a match would print something like:

```
*** MATCH FOUND ***
{'worker': 3, 'private_key_hex': '1e99423a4ed27608a15a2616a2b0e9e52ced330ac530edcc32c8ffc6a526aed', 'wif': 'KxFC1jmwwCoACiCAWZ3eXa96mBM6tb3TYzGmf6YwgdGWZgawvrtJ', 'address': '1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa'}
```





```
pip install ecdsa
pip install coincurve   # strongly recommended, much faster C implementation
```

```
python brute_force_search.py --targets early_bitcoin_unspent_50btc_rewards.csv
```








```
uv init --no-workspace .        # only if this folder isn't already a uv project

# place pyproject.toml, brute_force_search.py, and scan_blocks.py in the folder

uv sync                         # installs ecdsa + coincurve into .venv

uv run scan_blocks.py 100       # build the CSV of unspent early rewards
uv run brute_force_search.py --targets early_bitcoin_unspent_50btc_rewards.csv
```

