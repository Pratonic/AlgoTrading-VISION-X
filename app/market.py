"""Live market data from Delta Exchange India's public PRODUCTION feeds (no API key).

REST:  https://api.india.delta.exchange  (docs.delta.exchange, "Products", "Tickers", "Orderbook", "Historical OHLC")
WS:    wss://public-socket.india.delta.exchange  (docs "Websocket url for Delta Exchange"; channels ticker,
       mark_price, ob_l1, funding_rate. The legacy v2/ticker channel on wss://socket.india.delta.exchange was
       scheduled for removal on 31 Jul 2026, so it is not used.)

Nothing here is simulated. If neither the WebSocket nor REST can give a fresh number, NoLiveData is raised and
callers must show "no live data" and disable ordering. See docs/DATA.md.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from datetime import date, datetime

import httpx

from app.delta import USER_AGENT

log = logging.getLogger("tripwire.market")

PROD_BASE = "https://api.india.delta.exchange"
PUBLIC_WS_URL = "wss://public-socket.india.delta.exchange"
CATALOG_TTL_S = 600.0
REST_TICKER_MIN_GAP_S = 1.0       # do not hit REST for the same symbol more than once a second
HEARTBEAT_TIMEOUT_S = 35.0        # docs: server heartbeat every 30 s, client allows a 5 s buffer
RESOLUTION_S = {"1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200,
                "4h": 14400, "6h": 21600, "1d": 86400, "1w": 604800}
KINDS = ("crypto_perp", "crypto_future", "option", "stock_perp", "etf_perp", "commodity_perp", "other")
_ETF_RE = re.compile(r"\bETF\b|\bFund\b|Nasdaq|S&P ?500|SP500", re.I)  # index trackers named without "ETF"


class NoLiveData(Exception):
    """No fresh real number is available; the UI must say "no live data" and disable ordering."""


# ---------------------------------------------------------------------------------- pure parsing helpers
def _f(x) -> float | None:
    if x is None or x == "":
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _us_to_s(x) -> float | None:
    """Delta timestamps are microseconds since epoch."""
    v = _f(x)
    return v / 1e6 if v else None


def classify(raw: dict) -> str:
    """Kind from real product fields: contract_type, product_specs.tags, underlying name/description."""
    ct = raw.get("contract_type") or ""
    tags = set((raw.get("product_specs") or {}).get("tags") or [])
    if ct in ("call_options", "put_options"):
        return "option"
    if ct == "perpetual_futures":
        if "metal" in tags:
            return "commodity_perp"
        if "xStock" in tags:
            text = " ".join([(raw.get("underlying_asset") or {}).get("name") or "",
                             raw.get("short_description") or "", raw.get("description") or ""])
            return "etf_perp" if _ETF_RE.search(text) else "stock_perp"
        return "crypto_perp"
    if ct == "futures":
        return "crypto_future"
    return "other"  # spot, move_options, interest-rate swaps etc.


def normalize_product(raw: dict) -> dict:
    ct = raw.get("contract_type") or ""
    return {
        "symbol": raw["symbol"],
        "id": raw["id"],
        "kind": classify(raw),
        "contract_type": ct,
        "underlying": (raw.get("underlying_asset") or {}).get("symbol"),
        "description": raw.get("description") or raw.get("short_description") or "",
        "contract_value": _f(raw.get("contract_value")),
        "contract_unit": raw.get("contract_unit_currency"),
        "tick_size": _f(raw.get("tick_size")),
        # Delta gives margins in percent of notional (BTCUSD initial_margin "0.5" = 0.5 % = 200x).
        "maintenance_margin_pct": _f(raw.get("maintenance_margin")),
        "initial_margin_pct": _f(raw.get("initial_margin")),
        # commission rates are fractions of notional (0.0005 = 0.05 %).
        "taker_fee": _f(raw.get("taker_commission_rate")),
        "maker_fee": _f(raw.get("maker_commission_rate")),
        # largest position value (USD) allowed at the product's top leverage; above it Delta lowers max leverage.
        "max_leverage_notional": _f(raw.get("max_leverage_notional")),
        # orders priced more than this % from mark are rejected by Delta.
        "price_band": _f(raw.get("price_band")),
        "position_size_limit": _f(raw.get("position_size_limit")),
        "expiry": raw.get("settlement_time"),
        "strike": _f(raw.get("strike_price")),
        "option_type": {"call_options": "call", "put_options": "put"}.get(ct),
        "trading_status": raw.get("trading_status"),
        "state": raw.get("state"),
        "tags": list((raw.get("product_specs") or {}).get("tags") or []),
        "funding_interval_s": (raw.get("product_specs") or {}).get("rate_exchange_interval"),
    }


def _empty_ticker(symbol: str) -> dict:
    return {"symbol": symbol, "mark_price": None, "last_price": None, "best_bid": None, "best_ask": None,
            "spot_price": None, "funding_rate": None, "volume_24h": None, "change_24h_pct": None,
            "greeks": None, "mark_iv": None, "received_at": None, "exchange_ts": None, "source": None}


def parse_rest_ticker(r: dict, received_at: float) -> dict:
    """GET /v2/tickers/{symbol} result -> snapshot."""
    q = r.get("quotes") or {}
    g = r.get("greeks")
    t = _empty_ticker(r["symbol"])
    t.update({
        "mark_price": _f(r.get("mark_price")),
        "last_price": _f(r.get("close")),
        "best_bid": _f(q.get("best_bid")),
        "best_ask": _f(q.get("best_ask")),
        "spot_price": _f(r.get("spot_price")),
        "funding_rate": _f(r.get("funding_rate")),
        "volume_24h": _f(r.get("turnover_usd")),
        "change_24h_pct": _f(r.get("ltp_change_24h")),
        "greeks": ({k: _f(g.get(k)) for k in ("delta", "gamma", "theta", "vega", "rho")} if g else None),
        "mark_iv": _f(q.get("mark_iv")) if r.get("contract_type") in ("call_options", "put_options") else None,
        "received_at": received_at,
        "exchange_ts": _us_to_s(r.get("timestamp")),
        "source": "rest",
        "strike": _f(r.get("strike_price")),
        "contract_type": r.get("contract_type"),
    })
    return t


def apply_ws_message(book: dict[str, dict], msg: dict, received_at: float) -> list[str]:
    """Merge one public-socket message into `book` (symbol -> snapshot). Returns symbols touched."""
    typ = msg.get("type")
    touched: list[str] = []
    if typ == "ticker":
        sp = _f(msg.get("sp"))
        for d in msg.get("d") or []:
            sym = d.get("s")
            if not sym:
                continue
            t = book.setdefault(sym, _empty_ticker(sym))
            q = d.get("q") or [None] * 5
            ohlc = d.get("ohlc") or [None] * 4
            g = d.get("g") or []
            qiv = d.get("qiv") or [None] * 3
            to = d.get("to") or [None, None]
            o, c = _f(ohlc[0]), _f(ohlc[3])
            greeks = None
            if len(g) == 5 and any(x is not None for x in g):  # order per docs: delta, gamma, rho, theta, vega
                greeks = dict(zip(("delta", "gamma", "rho", "theta", "vega"), map(_f, g)))
            t.update({
                "mark_price": _f(d.get("m")),
                "last_price": c,
                "best_ask": _f(q[0]), "best_bid": _f(q[2]),
                "spot_price": sp,
                "volume_24h": _f(to[1]) if len(to) > 1 else None,
                "change_24h_pct": round((c - o) / o * 100, 4) if o and c is not None else None,
                "greeks": greeks,
                "mark_iv": _f(qiv[2]) if greeks else None,
                "received_at": received_at,
                "exchange_ts": _us_to_s(msg.get("ts")),
                "source": "ws",
            })
            touched.append(sym)
    elif typ == "mark_price":
        sym = (msg.get("sy") or "").removeprefix("MARK:")
        if sym:
            t = book.setdefault(sym, _empty_ticker(sym))
            t.update({"mark_price": _f(msg.get("p")), "received_at": received_at,
                      "exchange_ts": _us_to_s(msg.get("ts")), "source": "ws"})
            touched.append(sym)
    elif typ == "ob_l1":
        sym = msg.get("sy")
        if sym and sym in book:  # quotes alone do not make a snapshot fresh: mark price does
            book[sym].update({"best_ask": _f(msg.get("ap")), "best_bid": _f(msg.get("bp"))})
            touched.append(sym)
    elif typ == "funding_rate":
        sym = msg.get("sy")
        if sym and sym in book:
            book[sym]["funding_rate"] = _f(msg.get("fr"))
            touched.append(sym)
    return touched


def parse_orderbook(r: dict, depth: int, received_at: float) -> dict:
    def side(levels):
        return [[float(l["price"]), float(l["size"])] for l in (levels or [])[:depth]]
    return {"symbol": r.get("symbol"), "bids": side(r.get("buy")), "asks": side(r.get("sell")),
            "received_at": received_at, "exchange_ts": _us_to_s(r.get("last_updated_at")), "source": "rest"}


def parse_candle(c: dict) -> dict:
    return {"time": int(c["time"]), "open": _f(c.get("open")), "high": _f(c.get("high")),
            "low": _f(c.get("low")), "close": _f(c.get("close")), "volume": _f(c.get("volume"))}


def expiry_param(expiry) -> str:
    """Delta's tickers filter wants DD-MM-YYYY. Accepts that, YYYY-MM-DD, ISO datetime, or a date."""
    if isinstance(expiry, (date, datetime)):
        return expiry.strftime("%d-%m-%Y")
    s = str(expiry)
    if re.fullmatch(r"\d{2}-\d{2}-\d{4}", s):
        return s
    return datetime.fromisoformat(s.replace("Z", "+00:00")[:10]).strftime("%d-%m-%Y")


# ---------------------------------------------------------------------------------- the service
class MarketData:
    def __init__(self, prod_base: str = PROD_BASE, ws_url: str = PUBLIC_WS_URL,
                 http: httpx.AsyncClient | None = None):
        self.prod_base = prod_base.rstrip("/")
        self.ws_url = ws_url
        self._own_http = http is None
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=3.0),
                                               headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._catalog: list[dict] = []
        self._by_symbol: dict[str, dict] = {}
        self._catalog_at = 0.0
        self._catalog_lock = asyncio.Lock()
        self._book: dict[str, dict] = {}
        self._rest_at: dict[str, float] = {}
        self._subscribed: set[str] = set()
        self._ws = None
        self._ws_task: asyncio.Task | None = None
        self._ws_connected = False
        self._last_msg_at: float | None = None
        self._errors: list[str] = []
        self._stopping = False

    # ---- lifecycle
    async def start(self) -> None:
        try:
            await self.catalog()
        except NoLiveData as e:
            self._err(f"catalog: {e}")
        self._stopping = False
        if self._ws_task is None or self._ws_task.done():
            self._ws_task = asyncio.create_task(self._ws_loop(), name="delta-public-ws")

    async def stop(self) -> None:
        self._stopping = True
        if self._ws_task:
            self._ws_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._ws_task
        self._ws_task = None
        if self._own_http:
            await self._http.aclose()

    # ---- REST
    async def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            r = await self._http.get(self.prod_base + path, params=params)
        except httpx.HTTPError as e:
            raise NoLiveData(f"GET {path}: {type(e).__name__}") from e
        if r.status_code == 429:
            raise NoLiveData(f"GET {path}: rate limited, reset in {r.headers.get('X-RATE-LIMIT-RESET')} ms")
        try:
            data = r.json()
        except ValueError:
            raise NoLiveData(f"GET {path}: HTTP {r.status_code}, not JSON")
        if r.status_code >= 400 or not data.get("success"):
            raise NoLiveData(f"GET {path}: HTTP {r.status_code} {json.dumps(data.get('error'))[:200]}")
        return data

    async def catalog(self, refresh: bool = False) -> list[dict]:
        async with self._catalog_lock:
            if self._catalog and not refresh and time.time() - self._catalog_at < CATALOG_TTL_S:
                return self._catalog
            raw: list[dict] = []
            after = None
            for _ in range(20):  # 1452 live products today -> 2 pages
                params = {"page_size": 1000, "states": "live"}
                if after:
                    params["after"] = after
                data = await self._get("/v2/products", params)
                raw += data.get("result") or []
                after = (data.get("meta") or {}).get("after")
                if not after:
                    break
            prods = [normalize_product(p) for p in raw]
            self._catalog = prods
            self._by_symbol = {p["symbol"]: p for p in prods}
            self._catalog_at = time.time()
            return prods

    def product(self, symbol: str) -> dict | None:
        return self._by_symbol.get(symbol)

    def ticker(self, symbol: str) -> dict | None:
        t = self._book.get(symbol)
        return dict(t) if t and t.get("received_at") else None

    async def ticker_fresh(self, symbol: str, max_age_s: float = 5.0) -> dict:
        if symbol not in self._subscribed:
            self.subscribe([symbol])
        now = time.time()
        t = self._book.get(symbol)
        if t and t.get("received_at") and t.get("mark_price") is not None and now - t["received_at"] <= max_age_s:
            return dict(t)
        if now - self._rest_at.get(symbol, 0) < REST_TICKER_MIN_GAP_S and t and t.get("source") == "rest" \
                and now - t["received_at"] <= max_age_s + REST_TICKER_MIN_GAP_S:
            return dict(t)
        self._rest_at[symbol] = now
        data = await self._get(f"/v2/tickers/{symbol}")
        r = data.get("result")
        if not r or _f(r.get("mark_price")) is None:
            raise NoLiveData(f"{symbol}: Delta returned no ticker")
        fresh = parse_rest_ticker(r, time.time())
        cur = self._book.get(symbol)
        if cur and cur.get("received_at") and cur["received_at"] > fresh["received_at"]:
            return dict(cur)  # a WS update landed while we waited
        if cur and cur.get("funding_rate") is not None and fresh["funding_rate"] is None:
            fresh["funding_rate"] = cur["funding_rate"]
        self._book[symbol] = fresh
        return dict(fresh)

    async def orderbook(self, symbol: str, depth: int = 10) -> dict:
        data = await self._get(f"/v2/l2orderbook/{symbol}", {"depth": depth})
        if not data.get("result"):
            raise NoLiveData(f"{symbol}: empty order book response")
        return parse_orderbook(data["result"], depth, time.time())

    async def candles(self, symbol: str, resolution: str, start: int, end: int) -> list[dict]:
        """Ascending. `symbol` may be MARK:BTCUSD for mark-price candles. Delta caps 2000 per call, newest first."""
        step = RESOLUTION_S[resolution]
        out: dict[int, dict] = {}
        s = int(start)
        while s < end:
            e = min(int(end), s + 2000 * step)
            data = await self._get("/v2/history/candles",
                                   {"resolution": resolution, "symbol": symbol, "start": s, "end": e})
            for c in data.get("result") or []:
                out[int(c["time"])] = parse_candle(c)
            s = e
        return [out[k] for k in sorted(out)]

    async def option_chain(self, underlying: str, expiry_date=None) -> list[dict]:
        params = {"contract_types": "call_options,put_options", "underlying_asset_symbols": underlying}
        if expiry_date is not None:
            params["expiry_date"] = expiry_param(expiry_date)
        data = await self._get("/v2/tickers", params)
        now = time.time()
        if not self._by_symbol:
            with contextlib.suppress(NoLiveData):
                await self.catalog()
        rows = []
        for r in data.get("result") or []:
            t = parse_rest_ticker(r, now)
            p = self._by_symbol.get(t["symbol"]) or {}
            t["option_type"] = {"call_options": "call", "put_options": "put"}.get(r.get("contract_type"))
            t["expiry"] = p.get("expiry")
            t["product_id"] = r.get("product_id")
            t["underlying"] = underlying
            rows.append(t)
        rows.sort(key=lambda t: (t["expiry"] or "", t["strike"] or 0, t["option_type"] or ""))
        return rows

    # ---- WebSocket
    def subscribe(self, symbols: list[str]) -> None:
        new = [s for s in symbols if s and s not in self._subscribed]
        if not new:
            return
        self._subscribed.update(new)
        ws = self._ws
        if ws is not None and self._ws_connected:
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(self._send_subscribe(ws, new))

    def _sub_msg(self, symbols: list[str]) -> str:
        perps = [s for s in symbols if (self._by_symbol.get(s) or {}).get("contract_type") == "perpetual_futures"]
        channels = [{"name": "ticker", "symbols": symbols},
                    {"name": "mark_price", "symbols": [f"MARK:{s}" for s in symbols]},
                    {"name": "ob_l1", "symbols": symbols}]
        if perps:
            channels.append({"name": "funding_rate", "symbols": perps})
        return json.dumps({"type": "subscribe", "payload": {"channels": channels}})

    async def _send_subscribe(self, ws, symbols: list[str]) -> None:
        try:
            await ws.send(self._sub_msg(symbols))
        except Exception as e:  # the reconnect loop resubscribes everything
            self._err(f"subscribe send: {type(e).__name__}")

    async def _ws_loop(self) -> None:
        import websockets  # imported lazily so pure-parsing tests need no network stack

        backoff = 1.0
        while not self._stopping:
            try:
                async with websockets.connect(self.ws_url, user_agent_header=USER_AGENT, open_timeout=10,
                                              ping_interval=20, ping_timeout=10, max_size=2 ** 22) as ws:
                    self._ws, self._ws_connected = ws, True
                    await ws.send(json.dumps({"type": "enable_heartbeat"}))
                    if self._subscribed:
                        await ws.send(self._sub_msg(sorted(self._subscribed)))
                    connected_at = time.time()
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), HEARTBEAT_TIMEOUT_S)
                        now = time.time()
                        self._last_msg_at = now
                        if now - connected_at > 30:
                            backoff = 1.0
                        try:
                            msg = json.loads(raw)
                        except ValueError:
                            continue
                        apply_ws_message(self._book, msg, now)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                code = getattr(getattr(e, "response", None), "status_code", None)
                self._err(f"ws: {type(e).__name__}{f' HTTP {code}' if code else ''}: {str(e)[:120]}")
                if code == 429:  # docs: 150 connections / 5 min / IP; wait 5-10 minutes
                    backoff = max(backoff, 300.0)
            finally:
                self._ws, self._ws_connected = None, False
            if self._stopping:
                break
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60.0) if backoff < 300 else backoff

    def _err(self, text: str) -> None:
        log.warning(text)
        self._errors = (self._errors + [f"{time.strftime('%H:%M:%S')} {text}"])[-20:]

    def status(self) -> dict:
        return {"ws_connected": self._ws_connected, "ws_url": self.ws_url, "rest_base": self.prod_base,
                "last_message_at": self._last_msg_at, "subscribed": sorted(self._subscribed),
                "fallback": None if self._ws_connected else "rest", "errors": list(self._errors),
                "catalog_size": len(self._catalog), "catalog_at": self._catalog_at or None}

    async def stream(self, symbols: list[str], interval: float = 1.0, max_age_s: float = 10.0):
        """Yields {symbol: ticker | None} every `interval` s. None means no live data for that symbol."""
        self.subscribe(symbols)
        while True:
            out: dict[str, dict | None] = {}
            for s in symbols:
                try:
                    out[s] = await self.ticker_fresh(s, max_age_s=max_age_s)
                except NoLiveData:
                    out[s] = None
            yield out
            await asyncio.sleep(interval)

