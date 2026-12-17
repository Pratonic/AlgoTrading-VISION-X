# Tripwire v5 contract (Master, binding) — simpler, maths-first, real order types

Sources: 7 perspective reviews (Delta, experienced trader, new trader, ML, quant, finance, tech), 17 Dec 2026.

## Principles
1. **Hard STOP only when the order is certainly wrong** (list below). Everything else is a one-tap warning with numbers.
2. **Every number is a formula on live inputs; every threshold is the trader's own editable setting**, shown next to the number.
3. **Every card says why and why not**: what was compared, and the smallest change that would flip the result.
4. Main screen: verdict + one sentence + worst case ₹ + liquidation ₹ + the button. Everything else under "Details".

## Order (POST /api/check body; stored with the check; re-checked before sending)
```
symbol, side: buy|sell, size: int contracts (>0), leverage: float (default 1),
order_type: market|limit|stop_market|stop_limit   (default market)
limit_price: float|None      required for limit, stop_limit
trigger_price: float|None    required for stop_market, stop_limit
stop_loss: float|None        optional bracket stop-loss (sent as bracket_stop_loss_price, trigger mark_price)
take_profit: float|None      optional bracket target (bracket_take_profit_price)
time_in_force: gtc|ioc       (default gtc; FOK does not exist on Delta)
post_only: bool=False        only with limit + gtc; maker fee
reduce_only: bool=False
what_if_drop_pct: float=0    simulation only, never sent
```
Delta mapping (verified in docs.delta.exchange): market→`market_order`; limit→`limit_order`+`limit_price`;
stop_market→`market_order`+`stop_order_type:"stop_loss_order"`+`stop_price`+`stop_trigger_method:"mark_price"`;
stop_limit→same with `limit_order`+`limit_price`; stop_loss/take_profit→`bracket_stop_loss_price` /
`bracket_take_profit_price` + `bracket_stop_trigger_method:"mark_price"`; always `time_in_force`, `post_only`,
`reduce_only`. All prices strings snapped to `tick_size`. Existing position SL/TP: `POST /v2/orders/bracket`.

## Limits (trader-editable, bounded; each shown with a one-line meaning)
| key | default | bounds | meaning |
|---|---|---|---|
| risk_pct | 2.0 | 0.25–10 | most I'll lose on one order, % of balance |
| liq_prob_max_pct | 2 | 0.1–20 | highest chance I accept of touching liquidation within a day (no stop) |
| max_total_leverage | 5 | 1–50 | all open positions together ÷ balance |
| max_age_s | 5 | 1–60 | oldest price I'll trade on |
| testnet_gap_pct | 1 | 0.1–10 | testnet price vs real market |
| price_far_pct | 3 | 0.5–20 | limit/trigger price this far from market = probably a typo |
| stop_slip_pct | 0.02 | 0–1 | expected slippage when a stop fires |
| liq_buffer_pct | 0.1 | 0–2 | stop must fire at least this far before liquidation |
| option_expiry_ask_h | 24 | 1–168 | ask before opening an option this close to expiry |
| spread_max_pct | 10 | 1–50 | widest option bid/ask gap |

## Maths (app/risk.py, pure, closed form)
- σ_h = EWMA(λ=0.99, half-life ≈ 69 h) of hourly log returns over ≤30 days of production candles; σ_T = σ_h·√T,
  T = 24 h. ML review: calibrated on ~400 days of Delta BTC/ETH (barrier hits at 2–3% within 0.01).
- Fat-tail factor: a "bad day" is 3·σ_T (measured on Delta data: exceeded on ~2.3% of days; 2.576σ was exceeded 3.4%).
- Entry E: limit price (limit / stop_limit), trigger price (stop_market, + slippage), else book-walk fill (market).
- Fees: entry maker if post_only (or a resting limit), else taker; exit always taker.
- Risk per contract, with stop S: r = |E−S|·cv + f_in·E·cv + f_out·S·cv + slip·S·cv.
- Risk per contract, no stop: r = min(E·cv/Lev, 3·σ_T·E·cv) + f_in·E·cv + f_out·E·cv (isolated); cross: not capped by margin.
- Budget R = risk_pct% × balance. Size that fits = floor(R / r).
- Liquidation (isolated, estimate): long E·(1−1/Lev+MM), short E·(1+1/Lev−MM). Cross: account-level
  E ∓ (balance − Σ maintenance)/(qty·cv). Prefer Delta's liquidation_price for existing positions.
- R1 stop before liquidation: long S > L·(1+b), short S < L·(1−b). Max safe leverage = floor(1/(|E−S|/E + MM + b)).
- R2 no stop: P(touch liquidation within T) = 2·(1 − Φ(ln(E/L) / (k_ft·σ_T))) ≤ liq_prob_max_pct, with
  k_ft = 1 + 0.25·min(1, d/(3σ_T)) (fat tails, ML review). Max safe leverage: largest L meeting it (bisection on L).
- P(limit fills within T) = 2·(1 − Φ(|ln(mark/limit)| / σ_T)) for a resting limit (info).
- Bracket, no edge: P(target first) = d_SL/(d_SL+d_TP) (log distances); EV = P·gain − (1−P)·loss − fees (info).
- Delta max leverage = min(100/IM%, from max_leverage_notional when given).
- Reward: RR = (|T−E|·cv − fees)/r; break-even win rate = 1/(1+RR). Info only.
- Suggested stop (when none): E ∓ 1·σ_T·E (one typical day), snapped to tick.

## Verdict rules (worst wins)
| rule | verdict | why-not text pattern |
|---|---|---|
| no live price / older than max_age_s | STOP | "Wait for a live price." |
| account unreadable (order adds risk) | STOP | "Fix the account connection." |
| leverage > Delta max | STOP | "Use ≤ {max}×." |
| stop on wrong side of entry | STOP | "Put the stop below your entry for a buy." |
| R1 fails | STOP | "Use ≤ {lev}× or move the stop past {liq}." |
| post_only limit would cross the book | STOP | "Lower your buy price below {ask} or turn off post-only." |
| qty·r > R and floor(R/r) ≥ 1 | REDUCE | "GO at ≤ {n} contracts, or with a stop at {S'}." |
| floor(R/r) = 0 | ASK YOU | "Even 1 contract risks {x}% > your {y}%." |
| no stop and R2 fails | ASK YOU | "GO at ≤ {lev}× (chance {p}% ≤ your {q}%) or with a stop at {S}." |
| no stop (R2 passes) | ASK YOU only if margin > R, else GO with a note | "Add a stop to cap the loss at {₹}." |
| total leverage after > max_total_leverage | ASK YOU | "GO at ≤ {n} contracts." |
| limit/trigger price > price_far_pct from market | ASK YOU | "Did you mean {mark}?" |
| option: expiry < ask_h, spread > max, naked short | ASK YOU | per check |
| option buy premium > R | REDUCE | "GO at ≤ {n} contracts." |
| closing / reducing orders (live price) | GO | "It lowers your risk." |
| market today unusual, US market closed, RR < 1 | info only | — |
Removed (ML + finance + trader reviews): the market-today card and its z/KS, the regime model that halved limits, the fixed 5% liquidation minimum, the 99th-percentile "bad day",
the 3× exposure rule, STOP on option expiry < 2 h, the 2-minute stale-check rule (re-check before send stays).

## Output (unchanged keys, plus)
Each card adds `why_not` (str) and `formula` (str, plain). Verdict adds `order` (the normalized spec),
`reward: {rr, breakeven_win_pct}|None`, `suggested_stop`, `sigma_daily_pct`.
