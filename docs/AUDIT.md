# Audit of the rejected build (17 Dec 2026, before the "fix and finish" rebuild)

Ran the app (dev fake on 127.0.0.1:8770, no-key mode on 8767) and walked every screen: order ticket, verdict, Why table, Your rules, Bots, Account, What it saved, Value for Delta, Chrome side panel.

## What was fake or not real data
| Item | Where | Verdict |
|---|---|---|
| In-memory fake Delta (prices, positions, candles) | `app/devfake.py`, `TRIPWIRE_DEV_FAKE` | **Delete** |
| "Volatility shock ×3" and "mark ±5%" scenarios | `engine.SCENARIOS` | **Delete**; keep only a labelled "what if price drops X%" slider |
| Mark price for the verdict from the **testnet** demo market, not the real market | `engine._state` (`perp_tickers` on testnet) | **Replace**: market data from Delta India production; testnet mark only for testnet positions, gap shown |
| Two hard-coded markets (BTCUSD, ETHUSD via "Bot A/B") | `config.BOTS` | **Replace** with the live product catalogue (perps, options, stock/ETF/gold perps) |
| Value tab inputs | `index.html` | Kept, but every input is labelled assumed/backtested and editable (not output) |
| ₹ at fixed ₹85/$ | Delta India's published rate | Kept, labelled with source |
| Test doubles (`tests/test_engine.py` FakeDelta) | tests only | Kept: tests, never served |

## Why the UI failed
- Dark, dense three-column layout; technical words on the main screen (isolated, stress distance, drift, KS).
- Verdict words PASS/RESIZE/CONFIRM/BLOCK and a 14-row table instead of a reason a trader can repeat.
- No chart, no market list, no history replay, no first-run guidance.

## Kept (works, reviewed, tested)
Signed REST client and testnet guard; policy maths (hand-computed tests: isolated/cross liquidation distance, size cap per position, risk at stop, night rule, runaway bot); Rule 0 for closing orders; preview-bound consent for Fix/Proceed; bot modes; plain-English rules → bounded numbers; ledger and counterfactual; drift statistics calibrated on Delta data; Delta-data backtest.

# Audit before v4 (17 Dec 2026, "fix and finish")
Ran the v3 WIP: `pytest` 63 passed / 26 failed (old engine tests against a changed interface). Server started; UI
screenshot shows the dark v2 page stuck on "connecting…" with an empty market picker (it calls v2 endpoints that
no longer exist). `/api/check` crashed with `ValueError: Out of range float values are not JSON compliant: nan`.

| Item | Status found | v4 action |
|---|---|---|
| `app/devfake.py` fake Delta | already deleted in v3 | verified absent (`grep -ri fake app/`) |
| Engine scenarios (vol ×3, mark ±5%) | still in `engine.py` | engine retired; only the labelled "what if price drops X%" slider remains, never sent |
| Hard-coded bots/markets (`config.BOTS`) | still in config | retired; markets come from `/v2/products` (1452 live) |
| UI (`static/index.html`) | v2 dark page, jargon, no chart | rewritten to the wireframe |
| Testnet keys | **no `.env` file on disk** | signed call and testnet order blocked until the key is added; app fails closed |
| Production market data (`market.py`) | real, tested | kept |
| Signed client (`delta.py`) | real, unverified without key | kept; added set-leverage |
