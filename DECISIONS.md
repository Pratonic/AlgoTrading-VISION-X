# DECISIONS.md

Each dispute, the evidence, and the resolution. The guidelines beat the Round 1 deck wherever they conflict.

## D1. Where Tripwire sits (known problem 1)
- Deck slide 5 puts Tripwire inside Delta's order gateway. We cannot do that.
- **Resolution:** the prototype receives the order intent itself (web form, `POST /webhook/tradingview`, `POST /api/pretrade/check`), decides, then places the order through Delta's public REST API (`POST /v2/orders`) on the **testnet**. Native integration in Delta's gateway is a Delta-side roadmap item, said out loud in the pitch.

## D2. One policy table (known problem 2)
Slide 5 said "gap > 1% → BLOCK"; slide 4 showed a 1.6% gap → RESIZE 50% + CONFIRM. Both are superseded by the table below. Code: `app/policy.py`. Screen: every check row shows value, threshold and outcome. Pitch: use this table only.

Every rule is evaluated; the most severe outcome across all rules wins (BLOCK > CONFIRM > RESIZE > PASS). Resize factors combine as their minimum:

| # | Check | Input | Threshold (trader can tighten in UI) | Outcome |
|---|-------|-------|--------------------------------------|---------|
| 0 | Rule 0: reducing part | live position from Delta `GET /v2/positions` | opposite side to the live position | reducing quantity is sent at once with `reduce_only=true`; never held, resized or delayed |
| 1 | Account state | Delta wallet + positions | any fetch fails | opening part: BLOCK (fail closed). Reducing part still sent only if caller flagged reduce-only (Delta enforces `reduce_only`) |
| 2 | Duplicate alert id | alert id vs ledger | already seen | BLOCK |
| 3 | Alert age | now − alert time | > hard (300 s) | BLOCK |
| 4 | Price gap | \|alert − mark\| / mark | > hard (2.0%) | BLOCK |
| 5 | Fat finger | this order's notional / equity | > 5 × bot size cap | BLOCK |
| 6 | Liquidation distance | d after order (see D4; isolated also per position) | can only keep d ≥ buffer (8%) at < 25% of requested open size | BLOCK |
| 7 | Size cap | **position after the order** notional / equity | > bot size cap (1.5×) | RESIZE to what still fits |
| 8 | Liquidation distance | d after order | d < buffer | RESIZE to largest size with d ≥ buffer |
| 9 | Drift flag | vol z or KS D above train 97.5th pct | either flag on | RESIZE × 0.5 (never below 1 contract) **and** CONFIRM |
| 10 | Price gap soft | gap | > soft (0.5%) | CONFIRM |
| 11 | Alert age soft | age | > soft (60 s) | CONFIRM |
| 12 | Unmodelled risk | options position in book, or drift data unavailable | present | CONFIRM |
| — | none of the above | | | PASS |

Resize factors multiply only as a minimum: final = floor(requested × min(factors)), at least 1 contract, otherwise BLOCK. CONFIRM waits for the trader; on timeout the trader's chosen default applies (`cancel` by default, or `place proposed`). The trader's hard limits always win; the drift statistic can only tighten.

Slide 4's example (1.6% gap + drift flag) gives: gap soft → CONFIRM, drift → RESIZE 50% + CONFIRM ⇒ **CONFIRM, proposed size 50%**. Consistent with the deck's card.

## D3. "Hedges are never held" (known problem 3)
- A reduce-only close can be verified against the live position. A "hedge" that opens a new position (e.g. short ETH against long BTC) cannot be identified from a flag.
- **Resolution:** the word "hedge" is removed from Rule 0. Rule 0 covers only the part of an order that reduces the live position on the same product, determined from Delta's live position, not the caller's flag. A flip (order bigger than the position) is split: the reducing part passes under Rule 0, the remainder is a new opening order and goes through every check. Cross-product hedges are treated as new risk (they add gross notional). Hedge detection is not built.

## D4. Liquidation distance (known problem 4)
- Deck formula d = (E − m·G)/G with m = 0.5% flat. Live product specs (testnet, fetched 17 Dec 2026): BTCUSD maintenance 0.25%, ETHUSD 0.5%, both with scaling factor 0 on testnet (non-zero on production, e.g. BTCUSD 0.00000125). So a flat 0.5% is wrong for BTC.
- **Resolution:** d = (E − Σ mᵢ·Nᵢ) / Σ Nᵢ, with mᵢ taken per product from `GET /v2/products/{symbol}` and Nᵢ = |size|·contract_value·mark. E = `meta.net_equity` from `GET /v2/wallet/balances`. The opening fee (taker rate from the product spec) is subtracted from E for the new order.
- What d means: the uniform adverse move, as a fraction of price, against every position at once, that would bring equity to total maintenance margin (**cross-margin stress model**).
- **Isolated margin (Senior Financial review, finding 1):** under isolated margin a position can only lose its own margin, so the cross figure is anti-conservative (10x isolated liquidates at ≈9.7%, cross d said 99.7%). Margin mode is read from each position's `margin_mode` in `/v2/positions/margined`; with no open position it is assumed isolated (Delta India default) and the screen says so. Order leverage comes from `GET /v2/products/{id}/orders/leverage`. Isolated distance of the traded position after the order: (M + q·n/lev − f·q·n − m·N)/N; the check uses min(cross, isolated). If the leverage alone makes the buffer impossible (1/lev − f − m < buffer), BLOCK with "lower order leverage to ≤ X". Delta's own `liquidation_price` for existing positions is shown and is the authority. `GET /v2/profile` is not used (docs: closed to API keys from 19 Aug 2026).
- Ignored: closing/liquidation fee, `maintenance_margin_scaling_factor` (0 on testnet, non-zero on production). The screen shows d with "≈".
- Demo restricted to **perpetual futures**. Options Greeks are not built. If an options position is present, the check says so and asks (CONFIRM).

## D5. Drift claim (known problem 5)
- Deck: hit rate under a drift flag 32% (19–47, n=38) vs 43% (36–50, n=200). The intervals overlap; this does not show that drift predicts losses.
- **Resolution:** drift is presented as a **regime-change warning**, nothing more. No p-values on screen (hourly returns are autocorrelated; KS p-values assume i.i.d.).
- **Calibration (ML review):** thresholds are the 97.5th percentile of each statistic over rolling windows inside training; each training KS window is compared with training minus that window. Measured: i.i.d. false-alarm rate 9.0% (300 trials); walk-forward over 365 days of Delta 1h candles, share of days flagged: BTC 12.1%, ETH 15.1%, SOL 14.0%, XRP 8.2% (measured 17 Dec 2026, `tests/fixtures/delta_btcusd_1h.json` for BTC). The live hour in progress is excluded.
- **Blind spots (ML review, 200 trials each, measured by the reviewer):** misses fat tails at equal variance (1%), vol ×0.7 (2%), vol ×1.5 (12%), a jump older than 72 h; catches a single 15% jump, vol ×3, strong trends. Do not claim it detects regime change in general.

## D6. Round 1 backtest numbers (known problems 6, 7)
- The Round 1 backtest code is **not in this folder**. The 35 → 0 liquidations, 93.4% caught, 72.9% drawdown and 9 µs figures cannot be reproduced here and were computed on Binance data.
- **Resolution:** none of those numbers appear in the app. The pitch may cite them only as "Round 1, Binance data, injected errors matched to the rules, not reproduced at the hackathon". Ablation and Delta-data rerun stay open until the team supplies the code.

## D7. Fingerprint source (known problem 8)
- "90 days of her fills" cannot describe the market a strategy was fitted on.
- **Resolution:** the fingerprint is the distribution of **hourly log returns of the traded symbol from Delta India's public candles** (`GET /v2/history/candles`, production market data, no key sent) over the bot's declared training window (default: 120 to 30 days before now). Fills are not used.

## D8. Where is the AI (known problem 9)
- Rules: signal checks, size cap, Rule 0, policy table. Statistics: volatility z-score, two-sample KS distance, each against an empirical 95th-percentile threshold computed on the training window only. Learned: nothing in the decision path. The explanation is generated from the rule trace (deterministic text), not by an LLM.
- Isolation forest: **cut**. There is no alert history to train on, and it could not be validated out of sample in the time available.

## D9. Quantum (Master's record, not an independent review)
Quantum computing adds nothing here: the check is a handful of positions and two one-dimensional statistics, solved in microseconds classically, while the latency budget is dominated by network calls to Delta. No quantum algorithm beats a closed-form calculation on a problem of this size, so none was considered further.

## D10. Simulated scenarios
Scenarios (vol shock, ±5% mark move) transform live inputs before the real decision logic. Screen labels them SIMULATED. Orders decided under a simulated scenario are **never sent** to Delta.

## D11. Latency (known problem 11)
The 9 µs Round 1 figure excludes the network. The app measures and shows end-to-end time per decision: Delta fetches, compute, order placement.

## D12. Public demo link (Senior Tech review)
Anyone with the link could change limits and place testnet orders. If `ADMIN_TOKEN` is set, `POST /api/order`, `/api/confirm`, `/api/limits` need it; the page reads it from the link's `#t=` fragment (never sent in URLs to servers). Limits are bounded (e.g. buffer 2–50%, hard gap ≤ 5%) so the guard cannot be switched off. Rate limit 30/min per visitor, keyed on Cloudflare's `cf-connecting-ip` only. Webhook is disabled unless `WEBHOOK_TOKEN` is 16+ characters.

## D13. v2 decisions (17 Dec, after research and the Delta backtest)
- **Positioning:** sizing beside the exchange already exists (truesized); lead with "one gate for every order, human or bot, against the whole account and your own rules, with a ledger of what it saved and cost" (RESEARCH.md).
- **Consent:** Fix and Proceed carry the preview id; the server re-decides and sends only if the verdict did not get worse; Fix sends exactly the previewed size and stop (Tech v2 blockers 1–2).
- **Bot modes:** monitor sends the bot's order as is; advise asks, timeout sends the bot's order; enforce applies the verdict. Duplicate alerts are held in every mode. "original" is accepted only in advise mode.
- **LLM role:** translation of the trader's words into a fixed, bounded schema; trader confirms; code enforces. No LLM in the decision path or in the explanations.
- **Backtest result (Quant):** negative for liquidations, positive for tail loss via the size cap, drift effect not significant. Stated in the app and pitch.
- **Value formula (Finance):** Net = N·l·q·F·M·(1−s) + N·a·F − N·s·F − N·l·Lf with break-even l·q ≥ s/M shown; honest defaults make it thin; pitch = monitor-mode pilot first.
- **Money at risk:** stop → loss at stop (min margin if liquidation comes first); isolated no stop → margin incl. existing position; cross no stop → this order's loss at the account-liquidating move; capped at equity.
- **Cut:** daily-loss cooling-off, morning summary, strategy health list (only if the five must-haves pass live with a key).
