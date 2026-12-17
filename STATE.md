# STATE.md

Last update: 17 Dec 2026, afternoon IST. Owner: Master (Claude) unless marked TEAM.

## Runs (with evidence)
- `pytest`: 65 passed (policy hand-computed cases incl. isolated margin, stop risk, night rule, runaway bot; engine flow incl. preview-bound consent, Fix size/stop, modes, duplicates, demo cap; API input handling; impact counterfactual; drift rates incl. a Delta BTC fixture).
- Public Delta calls from this laptop (Mumbai IP, IIT Bombay network) work; live drift computed on Delta candles.
- Full UI journey walked in the browser against the dev fake: 5,000 BLOCK → Fix 332 + stop → SENT with order id → Recent orders + What it saved.
- No key: orders that add risk BLOCK with "could not read your account" (fail closed).

## Blocked on TEAM
1. **Testnet API key** (demo.delta.exchange, trading permission, this laptop's IP whitelisted) in `.env`. Until then no signed call, bracket stop, or `close_all` is verified.
2. **Judging deadline** (IST) and team members/roles.
3. **ANTHROPIC_API_KEY** on the server for plain-English rules (or `ant auth login`).
4. OK to download a tunnel (cloudflared/ngrok) for the public link.
5. Round 1 backtest code, if the original 35 → 0 is to be audited (the Delta rerun did not reproduce it).

## Reviews done (verdict → resolution)
Senior Financial, Senior Tech, ML (v1); Research ×3, Quant backtest, Trader, Finance, Tech (v2). All blocking findings fixed and tested; see DECISIONS.md and git log.

## Known risks
- IIT Bombay NAT IP may change: re-check before judging.
- Delta rate limit: previews cached (account 1.5 s, candles 60 s, tickers 2 s), capped 90/min per visitor and 150/min overall.
- Value case is thin with honest defaults; the pitch says so and leads with bot blow-up prevention and monitor-mode pilot.
