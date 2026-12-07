

| Script                | Status             | Notes for your use case                                      |
| --------------------- | ------------------ | ------------------------------------------------------------ |
| `blockstream.info.py` | ✅ Best free option | Esplora API, no key needed, indexes P2PK outputs under the derived `1...` address. Rate limits are loose but it's one public instance. |
| `mempool.space.py`    | ✅ Good free option | Also Esplora-based, no key, P2PK-aware. Slightly stricter rate limiting; throttles bursts. |
| `blockchain.info.py`  | ✅ Works            | Long-standing API, P2PK-aware. Heavily rate-limited; needs a free API key for anything sustained. |
| `blockchair.com.py`   | ✅ Works            | P2PK-aware, good data. Free tier: ~1,440 calls/day — roughly one call per minute, so exactly your 1-req/s loop *is not* sustainable; you'd need to slow to 1/60s. |
| `blockcypher.com.py`  | ⚠️ Works, degraded  | Free tier is token-based and limited; service has been less reliable in recent years. At 1 req/s you'll exhaust the free token quickly. |
| `cryptoapis.io.py`    | ⚠️ Works, paid      | Solid API but requires a paid key; free tier is tiny. Fine if you have a subscription. |
| `alchemy.com.py`      | ⚠️ Needs API key    | Alchemy has Bitcoin support, but it's an app-platform API with a key, not a free open explorer — only useful if you already have an Alchemy account. |
