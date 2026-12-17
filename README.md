# Tripwire: a check on every order before you place it on Delta Exchange India

Pick a market, type an order, press **Check my order**. In about a quarter of a second Tripwire answers
**GO**, **REDUCE**, **ASK YOU** or **STOP**, says why in one plain sentence, shows each check as a card,
offers a safer order with a before/after table, and places it on **Delta testnet** with one click, showing
the testnet order ID. Delta Exchange × Techfest IIT Bombay prototype. No real money is ever used.

## Where every number comes from (shown on screen next to the number)
| Label on screen | Source | Used for |
|---|---|---|
| Delta India production | `https://api.india.delta.exchange` REST + `wss://public-socket.india.delta.exchange` (public, no key) | prices, candles, mark price, order book, funding, option chain, product list |
| Delta testnet account | `https://cdn-ind.testnet.deltaex.org`, signed with the testnet key | balance, positions, orders |
| Tripwire calculation | `app/verdict.py`, a pure function of the two above; "Show the maths" lists inputs and formulas | the verdict and every card |

Markets come from Delta's live product list: crypto perpetuals, BTC/ETH/gold options, tokenized stock and ETF
perpetuals, gold and commodity perpetuals. Delta India lists no ordinary shares, so Tripwire shows none.
Testnet prices are compared with production prices and the gap is shown. If a feed fails, the screen says
**no live data** and ordering is disabled. The only simulation is the **"what if the price drops X%"** slider,
stamped SIMULATION and never sent.

## Run it (Windows, Python 3.12)
```
pip install -r requirements.txt
copy .env.example .env        # put DELTA_TESTNET_KEY and DELTA_TESTNET_SECRET in .env (demo.delta.exchange → API keys,
                              # trading permission, whitelist this machine's public IP; must be an Indian IP)
python scripts/prove_testnet.py --order   # one signed call + one 1-contract BTCUSD testnet order and its close
python -m uvicorn app.main:app --port 8790
python -m pytest -q
```
Open http://127.0.0.1:8790. For a public judge link, run a tunnel from the whitelisted laptop and set
`ADMIN_TOKEN` so that only you can place orders (others can still check).

## Chrome extension (optional; the web app works without it)
1. `chrome://extensions` → turn on **Developer mode** → **Load unpacked** → choose the `extension` folder.
2. Open Delta India (`www.delta.exchange/app/...`) or the demo site (`demo.delta.exchange/app/...`), click the
   Tripwire icon: the side panel opens with the same verdict screen, the market detected from the page address
   (change it with "change" in the panel header).
3. The backend must be running (default `http://127.0.0.1:8790`; set another in the extension's options).
No keys live in the extension. **Limit:** it does not intercept or click Delta's own Buy/Sell buttons; you place
the order on Delta yourself or with Tripwire's testnet button. See `extension/README.md`.

## How the verdict is made (all code, no LLM)
Checks, each a card with pass/fail, the live value, the limit and why it matters:
1. **Price freshness**: live price age vs 5 s; testnet vs production gap vs 1%.
2. **Order size**: money at risk = contracts' value × a bad day's move (99th percentile of 24-hour moves over the
   last 30 days of Delta candles), capped at the margin you put up, plus fees and the cost of filling through the
   live order book. Compared with 2% of your testnet balance → REDUCE to the largest size that fits.
3. **Effect on all your open positions**: total exposure vs 3× your balance; adding vs reducing.
4. **Distance to liquidation**: from leverage and Delta's maintenance margin vs a 5% minimum → STOP, with a safer
   leverage.
5. **How the market is behaving today**: today's 24-hour range vs earlier days → ASK YOU when unusually wild.
6. **Option risk** (options): time to expiry, bid/ask gap, premium at risk, unlimited loss on sold options.
7. **Underlying market hours** (tokenized stocks/ETFs): the US market is closed → price may jump at the open.

**Models in the decision path (Round 1, slide 5), shown under every verdict in "How Tripwire decided":**
- *Market regime model* (strategy fingerprint): fitted on 90 days of Delta hourly candles (120 to 30 days ago);
  volatility z-score of the last 72 h and KS distance of the last 168 h against 97.5th-percentile thresholds from
  rolling windows inside the fit (`app/drift.py`, `app/models.py`). A flag **halves your risk limit** for that
  order — the model can tighten your limit, never loosen it. On a year of real Delta BTC data it flags 12% of days.
- *Unusual-order check*: this order's value against the median of your own past orders; 5× or more turns a GO into
  ASK YOU (typing-mistake guard).
- *Bad-day volatility model*: 99th percentile of 24-hour moves over 30 days, used for money at risk.
- *Order-book fill model*: walks the live order book for your size. *Black-Scholes*: reprices options in what-if.

**Your limits** (risk per order, liquidation distance, total exposure) are editable in the ticket and saved; 2%
per order is only the default.

The worst card wins. Closing orders are always allowed when prices are live. Before any order is sent the server
re-checks with live data and refuses if the verdict got worse. Each check is stored; clicking any row in History
replays exactly what was shown. Limits are editable within bounds (`POST /api/limits`).

## Value for Delta
Tripwire turns "I got liquidated" into "I traded smaller and stayed". It runs on Delta's public and account APIs
with no new infrastructure, and its "What Tripwire saved or cost you" panel measures, from live Delta prices,
the losses avoided and gains missed on every order it reduced or stopped, so the claim can be tested in a
monitor-only pilot before it is switched on.

## What does not work / honest limits
- **Proven on 17 Dec 2026 (testnet key, Indian IP):** signed `GET /v2/wallet/balances` OK (401 ms); proof order
  2182440675 (buy 1 BTCUSD) and close 2182440676; through the UI, REDUCE on XAUTUSD 40 → "Use 12 contracts" placed
  testnet order 2182440836, which shows in History and in Your open positions.
- The testnet account is **cross margin**: Delta gives no per-position liquidation price, so position health uses
  the move that would use up the whole balance, and money at risk is capped at the balance, not the order's margin.
  With no open position the mode is unknown and Tripwire assumes cross (the cautious case).
- The liquidation check uses the isolated-margin formula for the new order, which is closer (more cautious) than
  a cross-margin account's real liquidation.
- The testnet balance is $100, so one BTCUSD contract (≈$45) already exceeds the 2% limit → STOP. Demo with gold,
  ETH or a smaller limit.
- Most tokenized stock symbols are not on Delta testnet (e.g. NVDABUSD); those can be checked but not placed.
- Fees exclude GST. Market hours ignore US holidays. Delta margin scaling for very large orders is not modelled.
- What-if reprices options with Black-Scholes from Delta's implied volatility (rate 0); without it, a clamped
  delta approximation. Existing option positions move in what-if only if Delta supplies their Greeks.
- Most option strikes on production have no testnet twin, so those options can be checked but not placed.
- "Money at risk" in the Before column is ₹0: it measures the risk this order adds, not the position's own risk.
- ASK YOU has been seen only in unit tests (no live market was unusually wild during testing).
- The extension has not been loaded in a real Chrome by the team yet; it cannot block Delta's own buttons.
- "Saved or cost you" needs checks at least 15 minutes old to measure.

See `docs/DEMO.md` for the 7-minute demo script, `docs/DATA.md` for endpoints and units, `docs/AUDIT.md` for the
audit of the rejected build.
