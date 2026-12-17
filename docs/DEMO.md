# 7-minute demo script

Before: server running, testnet key in `.env`, `python scripts/prove_testnet.py` prints SIGNED CALL OK, browser at
1366×768 on http://127.0.0.1:8790, Chrome with the extension loaded and a Delta demo tab open.

**0:00 – 0:40 The problem.** "Most retail derivatives traders lose money, and the fastest way is one order that is
too big or too leveraged. Tripwire checks every order before you place it and tells you why in one sentence."

**0:40 – 1:30 It is live.** Point at the header: LIVE, Delta India production. Ticker strip moving every second.
Market list: crypto, options, tokenized stocks and ETFs, gold — counts come from Delta's product list (no ordinary
shares, Delta doesn't list them). Under the price: "Testnet price … differs from production by 0.00%".

**1:30 – 2:45 A risky order → REDUCE.** Tether Gold (XAUTUSD), Buy, 40 contracts, 5× (the testnet balance is $100,
so BTC contracts are too big for a 2% limit — say so if a judge tries BTC: that STOP is the product working). Check my order. Read the sentence aloud:
"This order risks ₹…, which is …% of your money; your limit is 2%." Cards appear one by one; the size shrinks to the
safer size; before/after table. Click the safer-order button (e.g. **Use 12 contracts**) → testnet order ID appears. "That ID is on Delta
testnet right now."

**2:45 – 3:30 Too much leverage → STOP.** BTCUSD 5 contracts at 100×: "would be wiped out if the price moves 0.8%
against you; use 19× or less". No "place mine" button.

**3:30 – 4:30 Different markets, different checks.** A tokenized stock (NVDA) at night: "US stock market closed —
price may jump when it opens" → ASK YOU. A BTC option expiring today: expiry and bid/ask gap cards.

**4:30 – 5:15 Show the maths and the simulation.** Show the maths: every number with its formula and source.
Drag "what if the price drops 10%": stamped SIMULATION, never sent.

**5:15 – 6:00 History and value.** Click a past STOP in History: replayed exactly as it was. "What Tripwire saved or
cost you": losses avoided and gains missed, measured on live prices.

**6:00 – 6:40 Chrome side panel.** Delta demo page → Tripwire panel detects the market from the page, same verdict.
Say the limit: it doesn't click or block Delta's own buttons.

**6:40 – 7:00 Value for Delta.** Traders who don't blow up keep trading; no new infrastructure, only Delta's APIs;
pilot in monitor mode and measure saved vs cost.

Hand the keyboard to the judge: any market, any size; the answer changes with the input.
