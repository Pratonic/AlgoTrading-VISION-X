# Tripwire wireframe (UI/UX spec v1)

Binding for frontend + extension. One page, light theme, one main action: **Check my order**.
Card data comes from `app/cards.py` `Card` (key, title, status, value, limit, why, effect, source, maths).
UI verdict words come from `VERDICT`: PASS→GO, RESIZE→REDUCE, CONFIRM→ASK YOU, BLOCK→STOP.

## 1. Wireframes

### 1a. Desktop 1366×768, above the fold
```
+--------------------------------------------------------------------------------------------------+
| TRIPWIRE  checks every order before you place it      [● LIVE  market: Delta India production]  |
|                                                       [account: Delta testnet]  [? How it works] |
|--------------------------------------------------------------------------------------------------|
| BTCUSD 97,412.5 ▲0.8% | ETHUSD 3,610.2 ▼0.4% | XAUTUSD ... | NVDAXUSD ...   (scrolls, live, 1 s) |
|--------------------------------------------------------------------------------------------------|
| MARKETS (300 px)     | BTCUSD perpetual        mark 97,410.0  · updated 0.4 s ago  | ORDER (380px) |
| [Search: BTC, gold…] | source: production mark price                               |               |
| [Crypto][Options]    |                                                             | Buy | Sell    |
| [Stocks & ETFs][Gold]|   live candles 1m/5m/1h  (lightweight chart)               | Size [ 0.50 ] |
|----------------------|                                                             |  lots ≈ ₹41k  |
| BTCUSD   97,412 ▲0.8 |   ---- dashed line: your entry                              | Leverage [10x]|
| ETHUSD    3,610 ▼0.4 |   ---- red dashed: liquidation price (after you check)      | Price  Market |
| SOLUSD      182 ▲1.2 |                                                             |               |
| ...                  |                                                             | [ CHECK MY    |
| (group header shows  |-------------------------------------------------------------|   ORDER  ]    |
|  count, e.g. "Crypto |  WHAT IF the price drops [====o-----] 5%   SIMULATION ONLY  |  big, blue    |
|  perpetuals · 42")   |  "If BTC fell 5% now, this order would lose ₹2,050."        |               |
+--------------------------------------------------------------------------------------------------+
  ▼ Your open positions, what Tripwire saved you, history  (scroll cue)
```
Options tab rows: `BTC 100000 Call · 26 Dec · ₹ premium`. Never list ordinary shares.

### 1b. Below the fold
```
+--------------------------------------------------------------------------------------------------+
| YOUR OPEN POSITIONS  (source: Delta testnet account)                     Balance ₹2,00,000      |
|  BTCUSD  Long 0.5   P&L +₹1,240   Health [██████████░░] 72% Safe    Liquidation 88,100 (−9.6%) |
|  ETHUSD  Short 2    P&L −₹310     Health [████░░░░░░░░] 31% At risk Liquidation 3,790 (+5.0%)  |
|  (none: "No open positions on your testnet account yet.")                                        |
|--------------------------------------------------------------------------------------------------|
| WHAT TRIPWIRE SAVED OR COST YOU                                                                  |
|  Saved ₹4,800 on 3 stopped orders  |  Cost ₹600 of missed gains on 1 reduced order |  Net +₹4,200|
|  "Measured against what the market did 1 hour after each verdict."                              |
|--------------------------------------------------------------------------------------------------|
| HISTORY (click any row to replay why)                                                            |
|  14:02  BTCUSD Buy 0.5  [■ STOP]   Testnet order: none (stopped)                       [Replay] |
|  13:47  ETHUSD Sell 1   [✓ GO]     Testnet order ID 18843021                            [Replay] |
+--------------------------------------------------------------------------------------------------+
```
Replay opens the same verdict panel, stamped "Replayed from 14:02:11, prices as they were then."

### 1c. Verdict panel (overlays the 380 px ticket column, full height, white, 2 px coloured border)
```
GO                                         REDUCE
+------------------------------------+     +------------------------------------+
| (✓) GO                    [x close]|     | (▼) REDUCE                 [x]     |
| This order risks ₹2,050, which is  |     | This order risks ₹9,800, which is  |
| 1.0% of your money; your limit is  |     | 4.9% of your money; your limit is  |
| 2%.                                |     | 2%. We cut it to 0.20 BTC.         |
| Risk meter [███░░░░░░░] 1.0 / 2%   |     | Risk meter [██████████|██▌] 4.9/2% |
| [card][card][card][card][card]     |     | [cards…]                           |
| [ Place this order ]               |     | Safer order:  0.50 → 0.20 BTC      |
| Testnet order ID shown here        |     | Before | After (table, §1e)        |
+------------------------------------+     | [ Place the safer order ] (primary)|
                                           | [ Place mine anyway ]   (text link)|
ASK YOU                                    +------------------------------------+
+------------------------------------+     STOP
| (?) ASK YOU                [x]     |     +------------------------------------+
| This order is allowed, but the     |     | (■) STOP                   [x]     |
| market moved 3.4× more than usual  |     | This order would be liquidated if  |
| today. Do you still want it?       |     | the price moves 1.8%; your limit   |
| [cards…]                           |     | is 5%.                             |
| [ Yes, place it ]  [ Cancel ]      |     | [cards…]  Safer order (if any)     |
+------------------------------------+     | [ Place the safer order ] or       |
                                           | [ Change my order ]  (no "place    |
                                           |   mine" button on STOP)            |
                                           +------------------------------------+
```
Check card (one per row, full width of panel, 72 px tall):
```
| ✓ Pass  Price freshness                      0.4 s old  · limit 3 s |
|         Old prices make every other check wrong.      [source ⓘ]    |
```
"Show the maths" link at panel bottom expands every card's `maths` dict as a labelled two-column
table (name | value), never raw JSON. z-score, KS test, Greeks, formulas live only there.

### 1d. No live data state
```
| ⚠ NO LIVE DATA  Market feed silent for 12 s. Ordering is off until prices return. [Retry now] |
```
Grey banner at top (red border); ticker and chart dimmed 40% with "No live data" over the chart;
`Check my order` disabled with text "Waiting for live prices". Never show a stale price without its age.
Same if testnet account call fails: "Can't reach your testnet account. Ordering is off."

### 1e. Before / after table (REDUCE and STOP with a safer order)
```
|                    | Your order | Safer order |
| Size               | 0.50 BTC   | 0.20 BTC    |
| Money at risk      | ₹9,800     | ₹4,000      |
| Share of your money| 4.9%       | 2.0%        |
| Liquidation away   | 1.8%       | 9.6%        |
```

### 1f. Chrome side panel, 380 px (stacked, same components)
```
+----------------------------------+
| TRIPWIRE   ● LIVE  [? ]          |
| Market: BTCUSD (detected)  [edit]|
| mark 97,410 · 0.4 s · production |
|----------------------------------|
| Buy | Sell   Size [0.50] Lev[10x]|
| [      CHECK MY ORDER       ]    |
|----------------------------------|
| (▼) REDUCE                       |
| This order risks ₹9,800 … 2%.    |
| Risk [██████████|██▌]            |
| cards (stacked, 1 per row)       |
| Safer: 0.50 → 0.20  before/after |
| [ Place the safer order ]        |
|----------------------------------|
| Tripwire can't block Delta's own|
| Buy/Sell buttons. Check here     |
| first.                           |
+----------------------------------+
```
No chart, ticker or market list in the panel. "edit" opens the same market search.

## 2. Copy (exact)

Verdict sentences (numbers filled by code; the LLM may only rephrase):
- GO: "This order risks ₹{risk}, which is {pct}% of your money; your limit is {limit}%."
- REDUCE: "This order risks ₹{risk}, which is {pct}% of your money; your limit is {limit}%. We cut it to {safe_size}."
- ASK YOU: "This order is within your limits, but {reason}. Do you still want it?"
- STOP: "{failing card value in words}; your limit is {limit}. This order is blocked."
  e.g. "This order would be liquidated if the price moves 1.8%; your limit is 5%."

Card titles and why lines (each under 15 words):
| key | Title | Why |
|---|---|---|
| price | Price freshness | Old prices make every other check wrong. |
| size | Order size | One order should never risk too much of your money. |
| book | Effect on all your positions | Positions moving together can lose together. |
| liquidation | Distance to liquidation | Too close and a normal move closes your trade at a loss. |
| market | Market behaviour today | Unusual moves today make normal limits less safe. |
| option | Option risk | Options can lose value fast near expiry. |
| account | Your balance | You need enough free money to hold this trade. |

Status labels: "✓ Pass", "! Watch", "✕ Fail", "i Info". Never a bare colour.

Buttons: "Check my order" · "Place the safer order" · "Place mine anyway" · "Yes, place it" ·
"Cancel" · "Change my order" · "Show the maths" / "Hide the maths" · "Replay" · "Retry now".
After placing: "Placed on Delta testnet. Order ID {id}." (copy button). Never production.

First-run guide (3 steps, modal, "Next" / "Skip", stored in localStorage):
1. "Pick a market on the left. Prices are live from Delta Exchange India."
2. "Set your size and press Check my order."
3. "Read the verdict and the one-line reason, then place the order on testnet."

Source labels (small grey tag after a number): "production" (market data from api.india.delta.exchange),
"testnet" (balance, positions, orders), "computed" (Tripwire maths). Tooltip gives endpoint name.
If testnet and production mark differ by >0.5%, show "Testnet price differs by {x}%" under the mark.

Abbreviations: write "liquidation" not "liq", "profit and loss" on first use of P&L (tooltip), "per lot".

## 3. Tokens

Colours (contrast on #FFFFFF, measured):
| Token | Hex | Contrast | Use |
|---|---|---|---|
| go | #15803D | 5.02:1 | GO text, border, pass icon |
| reduce (amber) | #A16207 | 4.92:1 | REDUCE, "Watch" |
| ask (orange) | #C2410C | 5.18:1 | ASK YOU |
| stop (red) | #B91C1C | 6.47:1 | STOP, fail, no-live-data border |
| ink | #0F172A | 17.85:1 | body text |
| ink-2 | #475569 | 7.58:1 | secondary text |
| ink-3 | #64748B | 4.76:1 | source tags, timestamps (min) |
| action | #1D4ED8 | 6.70:1 | primary button bg (white text), links |
Tints for panel backgrounds: go #F0FDF4, reduce #FEFCE8, ask #FFF7ED, stop #FEF2F2. Page #F8FAFC, cards #FFFFFF, border #E2E8F0.
Amber vs orange are close in hue; the icon and word carry the difference, never colour alone.

Icons (inline SVG, 32 px in header, 20 px on cards): GO = check in circle; REDUCE = down arrow in
circle; ASK YOU = question mark in circle; STOP = square in octagon. Card: ✓ / ! / ✕ / i.

Type (Inter or system-ui, tabular-nums for all numbers): verdict word 40/44 bold; verdict sentence
22/30 medium; section headings 20/28 semibold; body and card titles 18/26; card values 18 tabular
semibold; labels and source tags 14/20 (minimum size anywhere). Buttons 18 semibold, min 48 px tall.

## 4. Animation

| Element | What | Duration | Easing |
|---|---|---|---|
| Verdict panel | slides in from right 24 px + fade | 220 ms | cubic-bezier(.2,.8,.2,1) |
| Verdict word/icon | scale 0.92→1 | 180 ms | same |
| Check cards | fade + 8 px rise, staggered 60 ms each (max 6 → last starts 300 ms) | 200 ms each | ease-out |
| Risk meter | width 0→value; overflow past limit pulses once | 400 ms | ease-out |
| Liquidation gauge | needle from 0 to distance | 450 ms | cubic-bezier(.3,1.3,.5,1) (slight overshoot) |
| Order shrink (REDUCE) | size number counts 0.50→0.20, bar shrinks | 400 ms | ease-in-out |
| Health meters | width tween on update | 300 ms | linear |
All done in ≤ 550 ms total. The verdict word and sentence render in the first frame of the response
(text is never waiting on an animation); animations are decoration only. Ticker price flashes
green/red background 300 ms on change.
`@media (prefers-reduced-motion: reduce)`: no movement, no stagger, no count-up, no pulse; final
state appears instantly (opacity crossfade ≤ 100 ms allowed). Ticker flash replaced by ▲/▼ only.

## 5. Five-second test (trader persona, on real screenshots)

Setup: show one screenshot per verdict (GO, REDUCE, ASK YOU, STOP) plus No live data, 5 s each,
in random order, no explanation. After each, ask:
1. "Can you place this order as it is?" 2. "Why or why not, in your words?" 3. "What would you click next?"
4. (REDUCE/STOP only) "What size does Tripwire suggest?" 5. "Is this price live, and from where?"
Pass criteria: Q1 correct on 5/5 screens; Q2 names the failing check (e.g. "too close to liquidation",
"risking too much") on ≥ 4/5; Q3 points at the primary button; Q4 states the safer size exactly;
Q5 says "live, from Delta" (or "no live data") on ≥ 4/5. Also check: no term on the main screen the
persona asks to have explained; nothing read as raw JSON or an empty box. Any fail → redesign that
screen, re-shoot, re-test (max two rounds).
