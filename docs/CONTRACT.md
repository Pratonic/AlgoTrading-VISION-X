# Tripwire v4 contract (Master, binding for all builders)

## File ownership (do not edit files you do not own)
| Owner | Files |
|---|---|
| Master (integration) | `app/main.py`, `app/account.py`, `app/history.py`, `app/config.py`, `app/delta.py`, `README.md`, `docs/*` except below |
| Quant + options + ML (verdict engine) | `app/verdict.py`, `app/options.py`, `app/cards.py`, `tests/test_verdict.py`, `tests/test_options.py` |
| Frontend + UI/UX | `app/static/**` |
| Extension | `extension/**` |
| Data engineer (done, Master maintains) | `app/market.py`, `tests/test_market.py` |

Old v1–v3 modules (`engine.py`, `policy.py`, `explain.py`, `book.py`, `rules.py`, `impact.py`, `ledger.py`,
`drift.py`) are being retired by Master. Builders may read them for ideas; nothing new may import them except
`drift.py` (statistics) which the verdict engine may import.

## Data sources (every number carries one)
- `"Delta India production"`: `https://api.india.delta.exchange` + `wss://public-socket.india.delta.exchange`
  (public, no key). Prices, candles, mark, order book, funding, option chain, product catalogue.
- `"Delta testnet account"`: `https://cdn-ind.testnet.deltaex.org`, signed with `DELTA_TESTNET_KEY/SECRET`.
  Balance, positions, orders. Never production orders.
- `"Tripwire calculation"`: computed by our code from the above; card `maths` shows inputs and formula.

## Verdict engine interface (`app/verdict.py`, pure, no I/O)
```python
def decide(order: dict, market: dict, account: dict, limits: dict, now: float) -> dict
```
`order`: the full v5 spec (docs/CONTRACT_V5.md "Order") plus `what_if_drop_pct: float (0 = live)`

`market`:
```
{ product:  normalized product from market.normalize_product (symbol, id, kind, contract_value, contract_unit,
            initial_margin_pct, maintenance_margin_pct, taker_fee, expiry, strike, option_type, tags, underlying, ...),
  ticker:   market snapshot (mark_price, best_bid, best_ask, spot_price, funding_rate, change_24h_pct,
            greeks{delta,gamma,theta,vega,rho} | None, mark_iv, received_at, source), or None if no live data,
  ticker_age_s: float | None,
  orderbook: {buy:[{price,size}], sell:[{price,size}]} | None,
  candles_1h: [{time,open,high,low,close,volume}] ascending, ~31 days, production (no longer candles_long),
  testnet_mark: float | None,   # same symbol on testnet, for the gap check
  usd_inr: float }
```
`account`:
```
{ ok: bool, error: str|None, equity_usd: float|None, available_usd: float|None,
  positions: [{symbol, kind, size (signed contracts, + long), entry_price, mark_price, liquidation_price,
               margin_usd, contract_value, notional_usd, upnl_usd}] }
```
If `account.ok` is false: no money-based numbers can be computed → verdict STOP, sentence says the testnet
account could not be read, `can_place=false`. Never assume a balance.

`limits` (defaults, user-editable, bounded): `{risk_pct: 2.0, liq_min_pct: 5.0, exposure_pct: 300,
max_age_s: 5, today_z_ask: 2.5, option_expiry_ask_h: 24, option_expiry_stop_h: 2, spread_max_pct: 10}`

Return (also the JSON the UI renders):
```
{ verdict: "GO"|"REDUCE"|"ASK YOU"|"STOP",
  sentence: str,                       # one plain sentence, e.g. "This order risks ₹X, which is Y% of your money; your limit is Z%."
  risk: {money_at_risk_usd, money_at_risk_inr, share_pct, limit_pct, how: str},
  liquidation: {price, distance_pct, limit_pct} | None,
  cards: [Card.to_dict()],             # order: price, size, portfolio, liquidation, market_today, option (when relevant), tokenized (when relevant)
  safer: {size, leverage, sentence} | None,
  before_after: [{label, before, after}],   # plain labels, formatted strings
  what_if: {drop_pct, label: "Simulation: price X% lower"} | None,
  can_place: bool, blocked_reason: str|None }
```
Card = `app/cards.py` Card: `key, title, status(pass|warn|fail|info), value, limit, why (<15 words), effect, source,
maths (dict of name -> value/formula, shown only behind "show the maths")`. Main-screen text has no jargon
(no z-score, KS, Greeks, IV, notional, isolated). Those live in `maths`.

## HTTP API (`app/main.py`, served on one port, e.g. http://127.0.0.1:8790)
- `GET /api/status` → `{market:{live, ws_connected, age_s, source}, account:{ok, error, source, base}, keys, usd_inr, server_time}`
- `GET /api/markets?kind=&q=` → `{groups:[{kind, label, count}], markets:[{symbol, kind, label, underlying, mark_price, change_24h_pct, on_testnet, expiry, strike, option_type}]}`.
  `kind` ∈ crypto_perp, stock_perp, etf_perp, commodity_perp, option. Ordinary shares never appear.
- `GET /api/ticker/{symbol}` → `{symbol, production:{mark_price, best_bid, best_ask, funding_rate, change_24h_pct, age_s, source}, testnet:{mark_price, source}|null, gap_pct|null, live: bool}`
- `GET /api/stream?symbols=A,B` → Server-Sent Events, one `data:` JSON per second: `{symbol: ticker-or-null, ...}`; null = no live data.
- `GET /api/candles/{symbol}?resolution=5m&hours=24` → `{candles:[{time,open,high,low,close}], source}`
- `GET /api/account` → `{ok, error, source, equity_usd, equity_inr, available_usd, positions:[... + health_pct, health_label, liq_distance_pct]}`
- `GET /api/limits` → `{limits, defaults, bounds:{key:[lo,hi]}|null, help:{key: one-line meaning}}` (from
  `verdict.DEFAULT_LIMITS / LIMIT_BOUNDS / LIMIT_HELP`; `{}` while absent). `POST /api/limits` (admin, bounded).
- `POST /api/check` body (v5 order spec, see CONTRACT_V5.md):
  `{symbol, side: buy|sell, size: int>0, leverage=1, order_type: market|limit|stop_market|stop_limit = market,
  limit_price?, trigger_price?, stop_loss?, take_profit? (floats > 0), time_in_force: gtc|ioc = gtc,
  post_only=false, reduce_only=false, what_if_drop_pct=0}`. 422 (plain sentence in `detail`) when: limit/stop_limit
  without `limit_price`; stop_* without `trigger_price`; `post_only` not on a GTC limit. Fields that do not apply
  to the type are dropped (market ignores limit/trigger). SL/TP on the wrong side are the engine's STOP, not 422.
  → verdict + `{id, at, symbol, side, size, leverage, order_type, order (normalized spec), order_spec, spec_hash,
  kind, label, market_snapshot:{mark, age_s, source, testnet_mark}, timings_ms}`.
- `POST /api/place` (admin) body `{check_id, choice: "mine"|"safer"}`. Re-checks the FULL stored spec ("safer" =
  stored spec with the engine's `safer` keys applied: size, leverage, stop_loss, …) live, refuses if the spec
  re-checked hashes differently from the one approved. Never sends a simulation, a re-check record, or a STOP
  "mine"; checks older than 1 h → 409. Response always has `status`:
  `sent` → `{ok:true, order_id, client_order_id, testnet_product_id, size, side, leverage, order, body (exact Delta
  JSON), state, average_fill_price, recheck_verdict, recheck_id}`;
  `not_sent` → `{ok:false, error, recheck}` (live re-check got worse / STOP / not on testnet);
  `refused` → `{ok:false, error (plain sentence), code (Delta code), delta_message}` — the check can be tried again;
  `unknown` → `{ok:false, error, client_order_id}` — Delta timed out and the order is not visible: check Delta;
  the check stays claimed (never resent).
- `POST /api/protect` (admin) body `{symbol, stop_loss?, take_profit?}` (at least one): attaches a stop-loss/target
  to the OPEN testnet position via `POST /v2/orders/bracket` (both legs market exits, mark-price trigger, whole
  position). 400 with a plain sentence when there is no position, a stop is on the wrong side of the current mark
  (long: SL below, TP above), or the stop is past the liquidation price. → `{ok, status:"sent", symbol,
  product_id, position_size, mark_price, liquidation_price, stop_loss, take_profit, body}` or `status:"refused"`
  as for /api/place (e.g. `position_bracket_exist_or_invalid_data` when one already exists).
- `GET /api/history` → `{items:[{id, at, symbol, side, size, leverage, order_type, verdict, why, order_id,
  order_status: sent|refused|unknown|sending|recheck|null, ...}]}` (simulations hidden); `GET /api/history/{id}` →
  the stored verdict as it was (replay), `order` = the checked spec, `placement` = `{order_id, choice, size, at,
  error, status}|null` (was `order` before v5).
- `GET /api/impact` → `{saved_inr, cost_inr, net_inr, items:[...], method}` measured from later real prices.
- Web page `/` (full app) and `/?embed=1&symbol=BTCUSD` (compact 380 px side-panel layout, used by the Chrome extension iframe).
