# Where Tripwire's numbers come from

All market data is real, from Delta Exchange India's public **production** feeds (no API key). Positions, balance
and orders use the testnet key against `https://cdn-ind.testnet.deltaex.org` (see `app/delta.py`). Code:
`app/market.py`. Verified against docs.delta.exchange and live responses on **2026-12-17**.

## Endpoints and channels used

| What | Source | Doc section |
|---|---|---|
| Product catalog | `GET https://api.india.delta.exchange/v2/products?states=live&page_size=1000` (cursor `meta.after`; 1452 products = 2 pages) | Products → Get list of products |
| Ticker (fallback) | `GET /v2/tickers/{symbol}` (unknown symbol returns `success:true, result:null`) | Tickers → Get ticker for a product by symbol |
| Option chain | `GET /v2/tickers?contract_types=call_options,put_options&underlying_asset_symbols=BTC&expiry_date=DD-MM-YYYY` | Tickers → Get tickers for products |
| Order book | `GET /v2/l2orderbook/{symbol}?depth=N` (`buy`/`sell` lists of `{price,size,depth}`) | Orderbook → Get L2 orderbook |
| Candles | `GET /v2/history/candles?resolution&symbol&start&end` (≤2000/call, newest first; `MARK:SYM` = mark-price candles). Resolutions 1m 3m 5m 15m 30m 1h 2h 4h 6h 1d 1w | Historical OHLC Candles |
| Live feed | `wss://public-socket.india.delta.exchange` channels `ticker` (every 5 s: mark, quotes, 24h OHLC, greeks, IV), `mark_price` (`MARK:SYM`, every 2 s), `ob_l1` (best bid/ask, 100 ms), `funding_rate` (perps). `enable_heartbeat` on connect | Websocket Feed → Public Channels |

The old `v2/ticker` channel on `wss://socket.india.delta.exchange` was marked for removal on 31 Jul 2026 (docs
changelog 17.04.26), so we use the new public socket. Delta accepts a subscription for an unknown symbol silently, so
a missing ticker is detected by our freshness rule, not by the subscribe reply.

Units: `funding_rate` is Delta's number as given, a **percent per funding interval** (`fi` = 28800 s = 8 h; BTCUSD
`annualized_funding` 10.95 = 0.01 % × 3 × 365). `initial_margin_pct`/`maintenance_margin_pct` are percent of
notional (BTCUSD 0.5 % / 0.25 % = 200x). `taker_fee`/`maker_fee` are fractions (0.0005 = 0.05 %). `volume_24h` is
24 h turnover in USD. Greek order on the WS `g` array is delta, gamma, rho, theta, vega.

## Products found today (production, all `state=live`, `trading_status=operational`)

How `kind` is derived: `contract_type` first; perpetuals tagged `metal` in `product_specs.tags` are commodities;
perpetuals tagged `xStock` are stocks, or ETFs when the underlying name/description says ETF, Fund, Nasdaq or S&P 500.

| kind | count | examples |
|---|---|---|
| crypto_perp | 198 | BTCUSD, ETHUSD, SOLUSD, DOGEUSD, XRPUSD |
| stock_perp | 37 | AAPLBUSD, NVDABUSD, TSLABUSD, MSFTBUSD, AMZNBUSD, GOOGLBUSD, METABUSD, ANTBUSD (Anthropic), SPCXBUSD (SpaceX), MSTRBUSD, PLTRBUSD, TSMBUSD |
| etf_perp | 10 | SPYBUSD, QQQBUSD, TQQQBUSD, SOXLBUSD, EWYBUSD, KORUBUSD, MVLLBUSD, SNXXBUSD, MUUBUSD, DRAMBUSD |
| commodity_perp | 5 | XAUTUSD (Tether Gold), PAXGUSD (PAX Gold), SILVERUSD, SLVONUSD, OILUSD |
| option | 1185 | BTC 760, ETH 330, XAUT (gold) 95; e.g. C-BTC-47200-191226, P-ETH-1500-191226, C-XAUT-3570-181226; expiries 17/18/19/25 Dec 2026, 1 Jan, 29 Jan, 26 Feb 2027 |
| crypto_future | 0 | no dated futures listed |
| other | 17 | 13 MOVE options (MV-BTC-45000-171226), 4 spot (BTC_INR, ETH_INR, SOL_INR, XRP_INR) |

Stocks/ETFs are **tokenized** ("bStocks Token" perpetuals quoted in USD), not ordinary shares. Delta India lists no
ordinary shares and Tripwire shows none.

## Testnet vs production

Testnet lists 697 products: crypto_perp 8 (BTCUSD, ETHUSD, SOLUSD, XRPUSD, DOGEUSD, ADAUSD, 1000SHIBUSD, DOGSUSD),
commodity_perp 4 (XAUTUSD, PAXGUSD, SILVERUSD, SLVONUSD), stock_perp 2 (NVDAXUSD, SNDKBUSD), etf_perp 3 (SPYXUSD,
QQQXUSD, USOONUSD), options 664 (BTC 332, ETH 248, XAUT 84), MOVE 13, spot 3. So a testnet order is possible for
crypto, gold/silver, a few stock/ETF tokens and options, but most production stock symbols (e.g. NVDABUSD, AAPLBUSD)
do not exist on testnet, and testnet stock tokens use different symbols (NVDAXUSD vs NVDABUSD).

**Product IDs differ** between the two (BTCUSD is 27 on production, 84 on testnet; ETHUSD 3136 vs 1699). Orders
must use the testnet product id looked up on testnet by symbol.

Mark price gap at 2026-12-17 ~07:18 UTC (testnet minus production):

| symbol | production | testnet | gap |
|---|---|---|---|
| BTCUSD | 45136.55 | 45137.80 | +0.003 % |
| ETHUSD | 1406.96 | 1406.93 | −0.003 % |
| XAUTUSD | 3671.65 | 3667.44 | −0.115 % |
| PAXGUSD | 3665.25 | 3666.57 | +0.036 % |
| SNDKBUSD | 94.46 | 88.97 | **−5.81 %** (testnet spot index reads 11.79: broken) |

Crypto and gold track closely; testnet stock tokens can be far off. The UI should show both and label the
source of each number.

## Freshness rules

* A ticker snapshot's `received_at` is our clock when its **mark price** last arrived (WS `ticker` or `mark_price`,
  or REST). Quotes (`ob_l1`) and funding alone never make it fresh.
* `ticker_fresh(sym, max_age_s=5)`: use the WS copy if younger than `max_age_s`, else call REST (at most once a
  second per symbol); if that fails or returns nothing, raise `NoLiveData`.
* Catalog is cached 10 minutes. Order book and option chain are fetched fresh on each call.

## When a feed fails

* WebSocket down: reconnect with backoff 1→2→…→60 s (300 s after an HTTP 429, per the docs' 150 connections /
  5 min / IP limit); a missing heartbeat for 35 s forces a reconnect. Meanwhile `status()["fallback"] == "rest"` and
  `ticker_fresh` serves REST data marked `source: "rest"`.
* REST also down, or unknown symbol: `NoLiveData` is raised; `stream()` yields `None` for that symbol. The UI must
  show "no live data" and disable ordering. There is no cached or simulated substitute.
* `status()` lists the last 20 errors with times.
