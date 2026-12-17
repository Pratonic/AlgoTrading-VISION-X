# Research (17 Dec 2026): who does what, the gap, the pain

Three separate search passes. "Not found" means not found in our search, not "nobody does it".

## Who does what

| Who | What | Source |
|---|---|---|
| Binance | Futures cooling-off (cannot be lifted early); liquidation-price calculator; **AI Pro** turns plain language into a strategy that runs in a separate AI sub-account | [responsible trading](https://www.binance.com/en/futures/responsible-trading), [AI Pro](https://www.binance.com/learn/binance-ai-pro) |
| Bybit | Cooling-off 1/3 days; **daily loss limit triggers it and blocks the Webhook tool**, but not Trading Bot or Copy Trading; TradeGPT, AI Hub | [cooling-off](https://www.bybit.com/en/help-center/article/Introduction-to-the-Cooling-off-Period), [TradeGPT](https://www.bybit.com/en/help-center/article/Introduction-to-Bybit-TradeGPT) |
| OKX | Per-coin futures cooling-off, reportedly covering API and bots (page not fetched); Agent Trade Kit (trade by natural language) | [help](https://www.okx.com/en-ae/help/how-do-i-turn-on-the-cool-off-period), [Agent Trade Kit](https://web3.okx.com/learn/agent-trade-kit) |
| Coinbase derivatives | Liquidation buffer view, position limits | [buffer](https://help.coinbase.com/en/coinbase/trading-and-funding/derivatives/futures-liquidation-buffer) |
| **Delta India** | Bracket orders with SL/TP; TradingView Trading Bot page lists **no pre-order risk checks**; API Copilot writes code. Cooling-off / loss limit: not found | [bracket](https://deltaexchangeindia.freshdesk.com/support/solutions/articles/80001148578-what-are-bracket-orders-and-how-to-use-them), [trading bot](https://www.delta.exchange/algo/trading-bot) |
| **truesized** (Chrome, Indore, updated 7 Dec 2026, 4 users) | Stop-based sizing beside Delta/Bybit/Binance, places the order with a stop, per-trade "liquidation before stop" warning. No account-wide view, no bots | [Chrome Web Store](https://chromewebstore.google.com/detail/truesized-position-sizer/kiehkgdagmeeaeholiijnbhohcampjno) |
| TradersPost | Risk-dollar sizing; "max strategy positions" across the broker account | [docs](https://docs.traderspost.io/docs/learn/platform-concepts/position-sizing) |
| Tradetron | Portfolio-level P&L target / stop across strategies | [help](https://help.tradetron.tech/en/article/portfolio-level-target-stop-loss-tsl-one-control-to-rule-them-all-ig86wd) |
| Zerodha, Dhan | Kill switch; Dhan P&L exit, also via API | [Zerodha](https://support.zerodha.com/category/console/segments/killswitch/articles/what-is-the-kill-switch), [Dhan](https://dhanhq.co/docs/v2/traders-control/) |
| Guard AI | Strategy → rules, blocks revenge trades after daily loss limit (natural-language claim seen only in a snippet) | [Product Hunt](https://www.producthunt.com/products/guard-ai) |

## The gap, honestly
- **Taken:** sizing beside the exchange with a stop in one click (truesized, on Delta, this month); lockouts (Zerodha, Dhan, Bybit, Binance, OKX); plain-language strategies (Binance AI Pro).
- **Not found:** (a) per-order check against the **whole account's** liquidation distance; (b) one gate that **human and bot/webhook orders** both pass through, with monitor / advise / enforce per source; (c) a ledger that prices **what each block saved and what it cost** (losses avoided and gains missed). Plain-English *guardrails* (not strategies) enforced by fixed code: partly at Guard AI.
- **On Delta India specifically** the gap is clear: no cooling-off, no loss limit and no pre-order checks on webhooks found.
- **Sharper positioning:** "the risk firewall between you, your bots and Delta: every order, human or webhook, checked against your whole account and your own rules, with a ledger that shows whether it earned its keep." Sizing and plain-English rules are how it works, not the headline.

## The pain (four lines every screen serves)
1. **Who:** a young, lower-income retail trader who trades often, with leverage. *Supported:* SEBI Aug 2026: under-30s 89% lose; income < ₹5 lakh took 53% of losses; traders active > 100 days took 87% of losses ([profitability](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf), [behaviour](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233601328.pdf)). Night trading after a day job: *our hypothesis*.
2. **When they lose:** sizing up after a loss to win it back, or a leveraged position without a stop that gets liquidated. *Supported:* Coval & Shumway 2005 ([abstract](https://ideas.repec.org/a/bla/jfinan/v60y2005i1p1-34.html)); on Hyperliquid manual traders lost $226m net to forced liquidations and were 96% of liquidation volume ([Jia et al. 2026](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.AFT.2026.36)). Unattended bots adding to it: *our hypothesis*.
3. **What they do today:** keep trading; 90–92% of traders who lost two years running lose again the next year (SEBI behaviour study, sample of ~5,050, "indicative").
4. **What Tripwire does at that moment:** caps effective size and attaches a stop before the order goes in. Regulator-imposed leverage caps cut losses: ASIC 2021, net retail CFD losses −91% ([ASIC 22-082MR](https://asic.gov.au/about-asic/news-centre/find-a-media-release/2022-releases/22-082mr-asic-s-cfd-product-intervention-order-extended-for-five-years/)); US forex cap 2010, high-leverage losses −40%, volume −23% ([Heimer & Simsek](https://ideas.repec.org/a/eee/jfinec/v132y2019i3p1-21.html)); automatic stop orders reduced the disposition effect in a lab ([Fischbacher et al.](https://ideas.repec.org/a/oup/rfinst/v30y2017i6p2110-2129..html)). That a **voluntary** check works like a mandate: *our hypothesis*.

## Facts used in the build
- INR: Delta India shows margin and P/L in INR at a **fixed 1 USD = ₹85** ([guide](https://guides.delta.exchange/delta-exchange-india-user-guide/account-setup/usd-inr-rate), page ~225 days old when indexed: re-check). The app shows ₹ at this rate and labels it.
- Domains: `india.delta.exchange` 301s to `www.delta.exchange`; trading at `https://www.delta.exchange/app/...`; demo at `https://testnet.delta.exchange/app` (docs also name `demo.delta.exchange`). Per-symbol URL pattern not confirmed: the extension always allows manual selection.
