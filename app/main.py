"""Tripwire API: live Delta India market data, the verdict for an order, testnet order placement, history.

Sources are never mixed silently:
- "Delta India production": public REST + WebSocket market data (app/market.py), no key.
- "Delta testnet account": balance, positions and orders, signed with the testnet key (app/account.py).
- "Tripwire calculation": app/verdict.py, a pure function of the two above.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import json
import logging
import math
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .account import SOURCE as ACCOUNT_SOURCE
from .account import Account, health
from .config import Settings
from .delta import DeltaClient, DeltaError, order_body, plain_error, position_bracket_body
from .history import History
from .market import MarketData, NoLiveData

STATIC = Path(__file__).resolve().parent / "static"
PROD_SOURCE = "Delta India production"
CALC_SOURCE = "Tripwire calculation"
USD_INR = 85.0   # Delta India's fixed USD/INR conversion for INR display (see RESEARCH.md); label shown in UI
TRADABLE_KINDS = ("crypto_perp", "stock_perp", "etf_perp", "commodity_perp", "option")
KIND_LABEL = {"crypto_perp": "Crypto", "option": "Options", "stock_perp": "Stocks (tokenized)",
              "etf_perp": "ETFs (tokenized)", "commodity_perp": "Gold & commodities"}
MAJORS = ["BTCUSD", "ETHUSD", "SOLUSD", "XAUTUSD", "NVDABUSD", "SPYBUSD"]

log = logging.getLogger("tripwire")
settings = Settings()
client = DeltaClient(settings.trade_base, settings.market_base, settings.api_key, settings.api_secret,
                     settings.timeout_s)
market = MarketData()
account = Account(client, settings.has_keys)
history = History(settings.db_path)
try:
    from . import verdict as verdictlib
except ImportError:   # only while the verdict engine is being built; /api/check answers 503
    verdictlib = None
_limits: dict = dict(getattr(verdictlib, "DEFAULT_LIMITS", None) or {})
LIMITS_FILE = Path(settings.db_path).with_name("limits.json")
try:   # the trader's saved limits survive a restart (keys the engine no longer knows are dropped by clamp_limits)
    _limits.update(verdictlib.clamp_limits(json.loads(LIMITS_FILE.read_text(encoding="utf-8"))))
except (OSError, ValueError, AttributeError, TypeError):
    pass
_candle_cache: dict[str, tuple[float, list]] = {}
CANDLE_CACHE_MAX = 32          # symbols kept; oldest evicted first
CANDLE_TTL_S = 300
_product_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)   # leverage-set + place is one step per product


@asynccontextmanager
async def lifespan(app: FastAPI):
    await market.start()
    market.subscribe(MAJORS)
    yield
    await market.stop()
    await client.close()


app = FastAPI(title="Tripwire", lifespan=lifespan)
if STATIC.exists():
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

@app.middleware("http")
async def security_headers(request: Request, call_next):
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = "frame-ancestors 'self' chrome-extension:"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


# ---- rate limits (per visitor, plus a global cap so Delta's limits are never hit) ------------------
_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(req: Request, bucket: str, per_min: int) -> None:
    ip = (req.headers.get("cf-connecting-ip") if os.environ.get("TRUST_CF_HEADER") == "1" else None) \
        or (req.client.host if req.client else "?")
    for key, cap in ((f"{bucket}:{ip}", per_min), (f"{bucket}:*", per_min * 3)):
        q, now = _hits[key], time.time()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= cap:
            raise HTTPException(429, "Too many requests in a minute. Wait a few seconds and try again.")
        q.append(now)


def require_admin(req: Request) -> None:
    if settings.admin_token and not hmac.compare_digest(req.headers.get("x-admin-token", ""), settings.admin_token):
        raise HTTPException(403, "This demo link can check orders but not place them (no admin token).")


def _clean(x):
    """JSON-safe: NaN/inf become null (never shown as numbers)."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


# ---- pages and status ------------------------------------------------------------------------------
@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/status")
async def status():
    ms = market.status()
    age = (time.time() - ms["last_message_at"]) if ms.get("last_message_at") else None
    acc = await account.read()
    return _clean({
        "market": {"live": bool(ms["ws_connected"] and age is not None and age < 10),
                   "ws_connected": ms["ws_connected"], "age_s": age, "source": PROD_SOURCE,
                   "base": ms["rest_base"], "ws": ms["ws_url"], "catalog_size": ms["catalog_size"],
                   "errors": ms["errors"][-5:]},
        "account": {"ok": acc["ok"], "error": acc["error"], "source": ACCOUNT_SOURCE, "base": settings.trade_base},
        "keys": settings.has_keys, "usd_inr": USD_INR, "server_time": time.time(),
        "admin_token_required": bool(settings.admin_token)})


# ---- live market data (production) ----------------------------------------------------------------
def _label(p: dict) -> str:
    k = p["kind"]
    if k == "option":
        exp = (p.get("expiry") or "")[:10]
        strike = p.get("strike")
        strike_s = f"{strike:,.0f}" if strike and strike >= 100 else f"{strike:g}" if strike else "?"
        return f"{p.get('underlying')} {strike_s} {(p.get('option_type') or '').title()} · expires {exp}"
    desc = p.get("description") or ""
    for junk in (" future quoted in USD", " Perpetual", " perpetual", " bStocks Token", " Token"):
        desc = desc.replace(junk, "")
    desc = desc.strip()
    suffix = {"stock_perp": " (tokenized stock)", "etf_perp": " (tokenized ETF)"}.get(k, "")
    return (desc + suffix) if desc else p["symbol"]


_bulk: dict = {"at": 0.0, "by": {}}


async def _bulk_tickers() -> dict:
    """All perpetual and option tickers in one production call, cached 3 s, for the market list prices."""
    if time.time() - _bulk["at"] < 3:
        return _bulk["by"]
    try:
        data = await market._get("/v2/tickers", {"contract_types": "perpetual_futures,call_options,put_options"})
        _bulk["by"] = {r["symbol"]: r for r in data.get("result") or []}
        _bulk["at"] = time.time()
    except NoLiveData:
        pass
    return _bulk["by"]


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


@app.get("/api/markets")
async def markets(kind: str | None = None, q: str | None = None, limit: int = 600):
    try:
        cat = await market.catalog()
    except NoLiveData as e:
        raise HTTPException(503, f"No live data from Delta India: {e}")
    try:
        tn = set((await account.testnet_products()).keys())
    except DeltaError:
        tn = set()
    bulk = await _bulk_tickers()
    ql = (q or "").strip().lower()
    groups: dict[str, int] = defaultdict(int)
    rows = []
    for p in cat:
        if p["kind"] not in TRADABLE_KINDS or p.get("trading_status") not in (None, "operational"):
            continue
        groups[p["kind"]] += 1
        if kind and p["kind"] != kind:
            continue
        lab = _label(p)
        if ql and ql not in p["symbol"].lower() and ql not in lab.lower() and ql not in (p.get("underlying") or "").lower():
            continue
        t = market.ticker(p["symbol"]) or {}
        b = bulk.get(p["symbol"]) or {}
        rows.append({"symbol": p["symbol"], "kind": p["kind"], "label": lab, "underlying": p.get("underlying"),
                     "mark_price": t.get("mark_price") or _num(b.get("mark_price")),
                     "change_24h_pct": t.get("change_24h_pct") if t.get("change_24h_pct") is not None else _num(b.get("ltp_change_24h")),
                     "volume_24h": _num(b.get("turnover_usd")),
                     "on_testnet": (p["symbol"] in tn) if tn else None, "expiry": p.get("expiry"), "strike": p.get("strike"),
                     "option_type": p.get("option_type"), "contract_value": p.get("contract_value"),
                     "contract_unit": p.get("contract_unit")})
    # by kind; perps by 24h turnover (most traded first); options by nearest expiry then strike
    rows.sort(key=lambda r: (TRADABLE_KINDS.index(r["kind"]), r["expiry"] or "", -(r.get("volume_24h") or 0),
                             r.get("strike") or 0, r["symbol"]))
    return _clean({"groups": [{"kind": k, "label": KIND_LABEL[k], "count": groups[k]} for k in TRADABLE_KINDS],
                   "markets": rows[:max(1, min(limit, 2000))], "total": len(rows), "source": PROD_SOURCE,
                   "note": "Delta India lists tokenized stocks and ETFs as perpetuals, not ordinary shares."})


@app.get("/api/ticker/{symbol}")
async def ticker(symbol: str):
    symbol = symbol.strip().upper()
    await market.catalog()
    prod = market.product(symbol)
    if not prod:
        return {"symbol": symbol, "live": False, "production": None, "testnet": None, "gap_pct": None,
                "error": "Not a live Delta India market."}
    try:
        t = await market.ticker_fresh(symbol, max_age_s=5.0)
    except NoLiveData as e:
        return {"symbol": symbol, "live": False, "production": None, "testnet": None, "gap_pct": None,
                "error": f"No live data: {e}"}
    tn_mark = await account.testnet_mark(symbol)
    mark = t.get("mark_price")
    gap = ((tn_mark - mark) / mark * 100) if (tn_mark and mark) else None
    return _clean({
        "symbol": symbol, "live": True, "kind": (prod or {}).get("kind"), "label": _label(prod) if prod else symbol,
        "contract_value": (prod or {}).get("contract_value"), "contract_unit": (prod or {}).get("contract_unit"),
        "production": {**{k: t.get(k) for k in ("mark_price", "best_bid", "best_ask", "funding_rate",
                                                 "change_24h_pct", "spot_price", "mark_iv")},
                       "age_s": max(0.0, time.time() - (t.get("received_at") or 0)), "feed": t.get("source"),
                       "source": PROD_SOURCE},
        "testnet": {"mark_price": tn_mark, "source": "Delta testnet"} if tn_mark else None,
        "gap_pct": gap})


@app.get("/api/stream")
async def stream(symbols: str, request: Request):
    """Server-sent events, one JSON per second: {symbol: ticker | null}. null = no live data."""
    rate_limit(request, "stream", 10)
    asked = [s.strip().upper() for s in symbols.split(",") if s.strip()][:20]
    syms = [s for s in asked if market.product(s)]
    unknown = {s: None for s in asked if s not in syms}     # contract: null = no live data

    async def gen():
        async for snap in market.stream(syms, interval=1.0):
            if await request.is_disconnected():
                break
            now = time.time()
            out = {s: (None if t is None else {"mark_price": t.get("mark_price"), "change_24h_pct": t.get("change_24h_pct"),
                                                 "best_bid": t.get("best_bid"), "best_ask": t.get("best_ask"),
                                                 "age_s": now - (t.get("received_at") or now), "feed": t.get("source")})
                   for s, t in snap.items()}
            out.update(unknown)
            yield f"data: {json.dumps(_clean(out))}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/candles/{symbol}")
async def candles(symbol: str, request: Request, resolution: str = "5m", hours: int = 24):
    rate_limit(request, "candles", 30)
    step = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}.get(resolution)
    if not step:
        raise HTTPException(400, "resolution must be one of 1m, 5m, 15m, 1h, 4h, 1d")
    await market.catalog()
    if not market.product(symbol):
        raise HTTPException(404, f"{symbol} is not a live market on Delta India.")
    hours = max(1, min(hours, 24 * 90, 4000 * step // 3600))      # at most two upstream pages
    end = int(time.time())
    try:
        cs = await market.candles(symbol, resolution, end - max(1, min(hours, 24 * 90)) * 3600, end)
    except NoLiveData as e:
        raise HTTPException(503, f"No live data from Delta India: {e}")
    return {"symbol": symbol, "resolution": resolution, "candles": cs, "source": PROD_SOURCE}


@app.get("/api/orderbook/{symbol}")
async def orderbook(symbol: str, depth: int = 10):
    try:
        return await market.orderbook(symbol, depth=max(1, min(depth, 50)))
    except NoLiveData as e:
        raise HTTPException(503, f"No live data from Delta India: {e}")


@app.get("/api/option_chain/{underlying}")
async def option_chain(underlying: str, expiry: str | None = None):
    try:
        return {"underlying": underlying, "options": await market.option_chain(underlying, expiry),
                "source": PROD_SOURCE}
    except NoLiveData as e:
        raise HTTPException(503, f"No live data from Delta India: {e}")


# ---- account (testnet) ---------------------------------------------------------------------------------
@app.get("/api/account")
async def get_account():
    a = await account.read()
    out = dict(a)
    out["equity_inr"] = a["equity_usd"] * USD_INR if a.get("equity_usd") is not None else None
    tot = sum(p.get("notional_usd") or 0 for p in a["positions"])
    out["positions"] = [{**p, **health(p, a.get("equity_usd"), tot), "upnl_inr": (p["upnl_usd"] * USD_INR) if p.get("upnl_usd") is not None else None}
                        for p in a["positions"]]
    out["base"] = settings.trade_base
    return _clean(out)


@app.get("/api/limits")
async def get_limits():
    """{limits, defaults, bounds: {key: [lo, hi]}, help: {key: one-line meaning}}; missing parts are {} / null."""
    defaults = getattr(verdictlib, "DEFAULT_LIMITS", None) or {}
    return _clean({"limits": {k: v for k, v in _limits.items() if not defaults or k in defaults},
                   "defaults": defaults, "bounds": getattr(verdictlib, "LIMIT_BOUNDS", None),
                   "help": getattr(verdictlib, "LIMIT_HELP", None) or {}})


@app.post("/api/limits")
async def set_limits(payload: dict, request: Request):
    rate_limit(request, "limits", 20)
    require_admin(request)
    defaults = getattr(verdictlib, "DEFAULT_LIMITS", None)
    if not defaults or not hasattr(verdictlib, "clamp_limits"):
        raise HTTPException(503, "Verdict engine not loaded.")
    merged = {**_limits, **{k: v for k, v in payload.items() if k in defaults}}
    _limits.update(verdictlib.clamp_limits(merged))
    LIMITS_FILE.write_text(json.dumps(_limits), encoding="utf-8")
    return {"limits": _limits}


# ---- the check -------------------------------------------------------------------------------------------
def _price(desc: str):
    return Field(default=None, gt=0, allow_inf_nan=False, description=desc)


class CheckIn(BaseModel):
    """The order as the trader would type it on Delta (or Zerodha): everything but symbol/side/size is optional."""
    symbol: str = Field(min_length=2, max_length=40)

    @field_validator("symbol")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper()

    side: str = Field(pattern="^(buy|sell)$")
    size: int = Field(gt=0, le=1_000_000)
    leverage: float = Field(default=1.0, ge=1, le=200, allow_inf_nan=False)
    order_type: Literal["market", "limit", "stop_market", "stop_limit"] = "market"
    limit_price: float | None = _price("price for limit and stop_limit orders")
    trigger_price: float | None = _price("mark price that activates a stop_market / stop_limit order")
    stop_loss: float | None = _price("optional stop-loss attached to the order (bracket)")
    take_profit: float | None = _price("optional target attached to the order (bracket)")
    time_in_force: Literal["gtc", "ioc"] = "gtc"
    post_only: bool = False
    reduce_only: bool = False
    what_if_drop_pct: float = Field(default=0, ge=0, le=50, allow_inf_nan=False)
    auto: bool = False            # sent by the page while the trader types; kept out of the history list

    @model_validator(mode="after")
    def _consistent(self):
        ot = self.order_type
        if ot in ("limit", "stop_limit") and self.limit_price is None:
            raise ValueError(f"a {ot.replace('_', ' ')} order needs a limit price")
        if ot in ("stop_market", "stop_limit") and self.trigger_price is None:
            raise ValueError(f"a {ot.replace('_', ' ')} order needs a trigger price")
        if self.post_only and not (ot == "limit" and self.time_in_force == "gtc"):
            raise ValueError("post-only works only on a limit order that stays on the book (time in force GTC)")
        # Fields that do not apply to the order type are dropped, so the stored spec is exactly what is sent.
        if ot in ("market", "stop_market"):
            self.limit_price = None
        if ot in ("market", "limit"):
            self.trigger_price = None
        return self


SPEC_KEYS = ("symbol", "side", "size", "leverage", "order_type", "limit_price", "trigger_price", "stop_loss",
             "take_profit", "time_in_force", "post_only", "reduce_only")


def order_spec(o: CheckIn) -> dict:
    """The normalized order spec: what is checked, stored, re-checked and sent."""
    return {k: getattr(o, k) for k in SPEC_KEYS}


def spec_hash(spec: dict) -> str:
    def norm(k, v):
        if v is None or isinstance(v, (bool, str)):
            return v
        return int(v) if k == "size" else float(v)
    return hashlib.sha256(json.dumps({k: norm(k, spec.get(k)) for k in SPEC_KEYS}, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()[:16]


def _stored_spec(rec: dict) -> dict:
    """The spec stored with a check (checks from before v5 had only symbol/side/size/leverage: a market order)."""
    if rec.get("order_spec"):
        return dict(rec["order_spec"])
    return order_spec(CheckIn(symbol=rec["symbol"], side=rec["side"], size=rec["size"],
                              leverage=rec.get("leverage") or 1))


async def _candles_1h(symbol: str) -> list:
    now = time.time()
    hit = _candle_cache.get(symbol)
    if hit and now - hit[0] < CANDLE_TTL_S:
        return hit[1]
    end = int(now)
    # ~30 days of hourly production candles: the volatility estimate (EWMA, half-life ~69 h) needs no more.
    cs = await market.candles(symbol, "1h", end - 31 * 86400, end)
    for k in [k for k, (at, _) in _candle_cache.items() if now - at >= CANDLE_TTL_S]:
        _candle_cache.pop(k, None)
    while len(_candle_cache) >= CANDLE_CACHE_MAX:
        _candle_cache.pop(min(_candle_cache, key=lambda k: _candle_cache[k][0]))
    _candle_cache[symbol] = (time.time(), cs)
    return cs


def _past_order_values() -> list[float]:
    """USD value of the trader's recent real checks (not simulations, not automatic re-checks)."""
    out = []
    for rec in history.payloads(60):
        if (rec.get("placement") or {}).get("choice") == "recheck":
            continue
        mark = (rec.get("market_snapshot") or {}).get("mark")
        if mark and rec.get("contract_value") and rec.get("kind") != "option":
            out.append(float(mark) * float(rec["contract_value"]) * int(rec["size"]))
    return out[:50]


async def _gather_inputs(symbol: str, max_age_s: float) -> tuple[dict, dict, dict]:
    """Fetch everything the verdict needs, concurrently. Returns (market_input, account_input, timings_ms)."""
    timings: dict[str, float] = {}

    async def timed(name, coro):
        t0 = time.perf_counter()
        try:
            return await coro
        except Exception as e:      # recorded; the verdict engine turns missing data into STOP / no-data cards
            return e
        finally:
            timings[name] = round((time.perf_counter() - t0) * 1000, 1)

    await market.catalog()
    prod = market.product(symbol)
    if not prod:
        raise HTTPException(404, f"{symbol} is not a live market on Delta India.")
    if prod["kind"] not in TRADABLE_KINDS:
        raise HTTPException(404, f"Tripwire checks perpetuals and options; {symbol} is a {prod['kind'].replace('_', ' ')} market.")
    tk, ob, cs, acc, tn = await asyncio.gather(
        timed("ticker", market.ticker_fresh(symbol, max_age_s=max_age_s)),
        timed("orderbook", market.orderbook(symbol, depth=20)),
        timed("candles", _candles_1h(prod.get("underlying") + "USD" if prod["kind"] == "option" and prod.get("underlying") else symbol)),
        timed("account", account.read()),
        timed("testnet_mark", account.testnet_mark(symbol)))
    tk = None if isinstance(tk, Exception) else tk
    if tk and tk.get("received_at") and time.time() - tk["received_at"] > max_age_s:
        # A slow input (e.g. the first candle download) aged the price while we waited: fetch it once more.
        try:
            tk = await market.ticker_fresh(symbol, max_age_s=max_age_s)
        except NoLiveData:
            pass
    now = time.time()
    mkt = {"product": prod, "ticker": tk,
           "past_order_values_usd": _past_order_values(),
           "ticker_age_s": (now - tk["received_at"]) if tk and tk.get("received_at") else None,
           "orderbook": None if isinstance(ob, Exception) else ob,
           "candles_1h": [] if isinstance(cs, Exception) else cs,
           "testnet_mark": None if isinstance(tn, Exception) else tn, "usd_inr": USD_INR}
    if isinstance(acc, Exception):
        acc = {"ok": False, "error": f"{type(acc).__name__}", "equity_usd": None, "available_usd": None, "positions": []}
    return mkt, acc, timings


async def run_check(o: CheckIn) -> dict:
    t0 = time.perf_counter()
    mkt, acc, timings = await _gather_inputs(o.symbol, _limits.get("max_age_s", 5))
    t1 = time.perf_counter()
    spec = order_spec(o)
    order = {**spec, "what_if_drop_pct": o.what_if_drop_pct}
    v = verdictlib.decide(order, mkt, acc, dict(_limits), time.time())
    timings["decide"] = round((time.perf_counter() - t1) * 1000, 2)
    timings["total"] = round((time.perf_counter() - t0) * 1000, 1)
    prod, tk = mkt["product"], mkt["ticker"] or {}
    rec = {**v, "auto": bool(getattr(o, "auto", False)), "id": uuid.uuid4().hex[:12], "at": time.time(), "symbol": o.symbol, "side": o.side, "size": o.size,
           "leverage": o.leverage, "order_type": o.order_type, "order": v.get("order") or spec,
           "order_spec": spec, "spec_hash": spec_hash(spec), "kind": prod["kind"], "label": _label(prod),
           "contract_value": prod.get("contract_value"), "contract_unit": prod.get("contract_unit"),
           "market_snapshot": {"mark": tk.get("mark_price"), "age_s": mkt["ticker_age_s"], "feed": tk.get("source"),
                               "source": PROD_SOURCE, "testnet_mark": mkt["testnet_mark"]},
           "account_snapshot": {"ok": acc.get("ok"), "equity_usd": acc.get("equity_usd"),
                                "positions": len(acc.get("positions") or []), "source": ACCOUNT_SOURCE},
           "timings_ms": timings}
    tn_ok = mkt["testnet_mark"] is not None
    if not tn_ok and rec.get("can_place"):
        rec["can_place"] = False
        rec["blocked_reason"] = (f"{o.symbol} is not listed on Delta testnet, so Tripwire can check it but cannot "
                                 f"place a test order for it.")
    rec = _clean(rec)
    history.insert(rec)
    return rec


@app.post("/api/check")
async def check(o: CheckIn, request: Request):
    rate_limit(request, "check", 60)
    if verdictlib is None:
        raise HTTPException(503, "Verdict engine not loaded.")
    try:
        return await run_check(o)
    except NoLiveData as e:
        raise HTTPException(503, f"No live data from Delta India: {e}")


class PlaceIn(BaseModel):
    check_id: str = Field(min_length=6, max_length=40)
    choice: str = Field(pattern="^(mine|safer)$")


_RANK = {"GO": 0, "REDUCE": 1, "ASK YOU": 2, "STOP": 3}
CHECK_MAX_AGE_S = 3600   # the live re-check below is what protects the order; this only refuses forgotten pages


def _refused(e: DeltaError) -> dict:
    return {"ok": False, "status": "refused", "error": plain_error(e), "code": e.code,
            "delta_message": e.message or None, "sent": False}


def _wanted_spec(rec: dict, choice: str) -> dict:
    """The spec to send: the one checked ("mine") or the engine's safer version of it ("safer")."""
    spec = _stored_spec(rec)
    if rec.get("spec_hash") and spec_hash(spec) != rec["spec_hash"]:
        raise HTTPException(409, "The stored order does not match the order that was checked. Check it again.")
    if choice == "mine":
        return spec
    safer = rec.get("safer") or {}
    if not safer.get("size"):
        raise HTTPException(400, "There is no safer order for this check.")
    src = safer.get("order") if isinstance(safer.get("order"), dict) else safer
    for k in SPEC_KEYS:
        if k in ("symbol", "side"):
            continue
        if src.get(k) is not None:
            spec[k] = src[k]
    spec["size"] = int(spec["size"])
    return spec


@app.post("/api/place")
async def place(p: PlaceIn, request: Request):
    rate_limit(request, "place", 20)
    require_admin(request)
    rec = history.get(p.check_id)
    if not rec:
        raise HTTPException(404, "That check is not on record. Check the order again.")
    if rec.get("what_if"):
        raise HTTPException(400, "This was a simulation. Simulations are never sent.")
    if (rec.get("placement") or {}).get("choice") == "recheck":
        raise HTTPException(400, "This was an automatic re-check. Place the order from its original check.")
    if time.time() - rec["at"] > CHECK_MAX_AGE_S:
        raise HTTPException(409, "This check is more than an hour old. Check the order again with live prices.")
    if p.choice == "mine" and rec["verdict"] == "STOP":
        raise HTTPException(400, rec.get("sentence") or "Tripwire stopped this order. Change your order and check again.")
    spec = _wanted_spec(rec, p.choice)
    try:
        spec_in = CheckIn(**spec)
    except ValidationError as e:
        raise HTTPException(400, f"The safer order is not a valid order ({e.errors()[0].get('msg')}). Nothing was sent.")
    if verdictlib is None:
        raise HTTPException(503, "Verdict engine not loaded, so nothing can be re-checked or sent.")
    want_hash = spec_hash(order_spec(spec_in))
    if not history.claim_order(p.check_id):
        raise HTTPException(409, "An order was already sent (or is being sent) for this check.")
    settled = False           # True once Delta accepted the order, or might have (timeout): then the claim stays
    size = spec_in.size
    try:
        # Re-check the FULL spec with live data right before sending: never send on a stale verdict.
        again = await run_check(spec_in)
        history.set_order(again["id"], None, "recheck", None, f"re-check of {p.check_id}")   # not placeable itself
        if again.get("spec_hash") != want_hash:
            return _clean({"ok": False, "status": "not_sent", "sent": False, "recheck": again,
                           "error": "The order re-checked is not the order that was approved. Nothing was sent."})
        allowed = again["verdict"] != "STOP" and again.get("can_place")
        if p.choice == "mine" and _RANK[again["verdict"]] > _RANK[rec["verdict"]]:
            allowed = False
        if not allowed:
            return _clean({"ok": False, "status": "not_sent", "sent": False, "recheck": again,
                           "error": again.get("blocked_reason") or
                           f"Prices moved: the live re-check now says {again['verdict']}. Nothing was sent."})
        tn = (await account.testnet_products()).get(spec_in.symbol)
        if not tn or tn.get("id") is None:
            raise DeltaError("not_on_testnet", f"{spec_in.symbol} is not on Delta testnet")
        pid = int(tn["id"])
        tick = _num(tn.get("tick_size")) or (market.product(spec_in.symbol) or {}).get("tick_size")
        mark = (again.get("market_snapshot") or {}).get("testnet_mark") or \
            (again.get("market_snapshot") or {}).get("mark")
        lev = spec_in.leverage
        cid = f"tw-{p.check_id}"
        body = order_body(pid, spec_in.side, size, cid, order_spec(spec_in), tick, mark)  # ValueError: nothing sent
        async with _product_locks[pid]:
            if tn.get("contract_type") == "perpetual_futures":
                await client.set_order_leverage(pid, lev)        # DeltaError -> nothing sent
                if abs(await client.order_leverage(pid) - lev) > 1e-9:
                    raise DeltaError("leverage_mismatch", f"testnet leverage is not {lev:g}x; nothing sent")
            try:
                o = await client.place_order(pid, spec_in.side, size, cid, order_spec(spec_in), tick, mark)
                settled = True
            except DeltaError as e:
                if e.code not in ("timeout", "network_error"):
                    raise
                settled = True       # it may have landed: look it up, never resend
                try:
                    o = await client.order_by_client_id(cid)
                except DeltaError:
                    note = "unknown: Delta did not answer in time and the order is not visible yet. Check your " \
                           "open orders and positions on Delta testnet before trying again."
                    history.set_order(p.check_id, None, p.choice, size, note)
                    account.invalidate()
                    return {"ok": False, "status": "unknown", "sent": None, "client_order_id": cid,
                            "error": note[len("unknown: "):], "body": body}
        oid = str((o or {}).get("id"))
        history.set_order(p.check_id, oid, p.choice, size, None)
        account.invalidate()
        return _clean({"ok": True, "status": "sent", "sent": True, "order_id": oid, "client_order_id": cid,
                       "testnet_symbol": spec_in.symbol, "testnet_product_id": pid, "size": size,
                       "side": spec_in.side, "leverage": lev, "order": order_spec(spec_in), "body": body,
                       "state": (o or {}).get("state"), "average_fill_price": (o or {}).get("average_fill_price"),
                       "source": ACCOUNT_SOURCE, "recheck_verdict": again["verdict"], "recheck_id": again["id"]})
    except DeltaError as e:
        if settled:      # not reachable today (refusals raise before Delta accepts); never free the claim then
            return {"ok": False, "status": "unknown", "sent": None, "error": plain_error(e) +
                    " Check your open orders on Delta testnet before trying again."}
        history.record_refusal(p.check_id, p.choice, size, f"{e.code} {e.message}".strip())
        return _refused(e)
    except NoLiveData as e:
        raise HTTPException(503, f"No live data from Delta India, so nothing was sent: {e}")
    except ValueError as e:
        return {"ok": False, "status": "not_sent", "sent": False, "error": f"{e}. Nothing was sent."}
    finally:
        if not settled:
            history.release(p.check_id)


class ProtectIn(BaseModel):
    """Attach a stop-loss and/or target to an OPEN testnet position (POST /v2/orders/bracket)."""
    symbol: str = Field(min_length=2, max_length=40)
    stop_loss: float | None = _price("mark price at which the whole position is closed at market (loss side)")
    take_profit: float | None = _price("mark price at which the whole position is closed at market (profit side)")

    @field_validator("symbol")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper()

    @model_validator(mode="after")
    def _one(self):
        if self.stop_loss is None and self.take_profit is None:
            raise ValueError("give a stop-loss, a target, or both")
        return self


def protect_problem(long: bool, mark: float, liq: float | None, sl: float | None, tp: float | None) -> str | None:
    """Plain reason the SL/TP cannot work for this position, or None. Compared with the mark price (the trigger)."""
    side = "long (bought)" if long else "short (sold)"
    if sl is not None:
        if long and sl >= mark:
            return f"For a {side} position the stop-loss must be below the price now ({mark:g}); {sl:g} would fire at once."
        if not long and sl <= mark:
            return f"For a {side} position the stop-loss must be above the price now ({mark:g}); {sl:g} would fire at once."
        if liq and ((long and sl <= liq) or (not long and sl >= liq)):
            return f"The stop-loss {sl:g} is past your liquidation price {liq:g}, so it would never fire. " \
                   f"Put it {'above' if long else 'below'} {liq:g}."
    if tp is not None:
        if long and tp <= mark:
            return f"For a {side} position the target must be above the price now ({mark:g})."
        if not long and tp >= mark:
            return f"For a {side} position the target must be below the price now ({mark:g})."
    return None


@app.post("/api/protect")
async def protect(p: ProtectIn, request: Request):
    rate_limit(request, "place", 20)
    require_admin(request)
    account.invalidate()
    acc = await account.read()
    if not acc.get("ok"):
        raise HTTPException(503, acc.get("error") or "Tripwire cannot read your testnet account.")
    pos = next((x for x in acc.get("positions") or [] if x.get("symbol") == p.symbol and x.get("size")), None)
    if not pos:
        raise HTTPException(400, f"You have no open {p.symbol} position on Delta testnet to protect.")
    long = pos["size"] > 0
    mark = pos.get("mark_price") or pos.get("entry_price")
    if not mark:
        raise HTTPException(503, "No price for this position right now. Try again in a few seconds.")
    why = protect_problem(long, float(mark), pos.get("liquidation_price"), p.stop_loss, p.take_profit)
    if why:
        raise HTTPException(400, why)
    try:
        tn = (await account.testnet_products()).get(p.symbol) or {}
        pid = int(pos.get("product_id") or tn.get("id"))
        tick = _num(tn.get("tick_size")) or (market.product(p.symbol) or {}).get("tick_size")
        body = position_bracket_body(pid, p.stop_loss, p.take_profit, tick)
        async with _product_locks[pid]:
            await client.create_position_bracket(pid, p.stop_loss, p.take_profit, tick)
    except DeltaError as e:
        return _refused(e)
    except (TypeError, ValueError) as e:
        raise HTTPException(400, f"Could not build the order: {e}. Nothing was sent.")
    account.invalidate()
    return _clean({"ok": True, "status": "sent", "symbol": p.symbol, "product_id": pid,
                   "position_size": pos["size"], "mark_price": mark, "liquidation_price": pos.get("liquidation_price"),
                   "stop_loss": float(body["stop_loss_order"]["stop_price"]) if "stop_loss_order" in body else None,
                   "take_profit": float(body["take_profit_order"]["stop_price"]) if "take_profit_order" in body else None,
                   "trigger": "mark price", "body": body, "source": ACCOUNT_SOURCE})


# ---- history and impact --------------------------------------------------------------------------------
@app.get("/api/history")
async def get_history(limit: int = 50):
    return {"items": history.recent(limit)}


@app.get("/api/history/{cid}")
async def replay(cid: str):
    rec = history.get(cid)
    if not rec:
        raise HTTPException(404, "Not on record.")
    return {**rec, "replay": True}


@app.get("/api/impact")
async def impact():
    """For every real (non-simulated) REDUCE/STOP/ASK YOU check older than 15 minutes where the trader did not send
    their own size: what the removed contracts would have made or lost, from the check's mark to the live mark now."""
    items, saved, cost, seen = [], 0.0, 0.0, set()
    now = time.time()
    for rec in history.payloads(200):
        if rec["verdict"] == "GO" or now - rec["at"] < 900 or not (rec.get("market_snapshot") or {}).get("mark"):
            continue
        # Only Tripwire's own risk decisions count: not checks where the account, the price or the market was
        # unavailable, not automatic re-checks, and one item per repeated identical order within 5 minutes.
        if not (rec.get("account_snapshot") or {}).get("ok") or rec.get("what_if"):
            continue
        if (rec.get("placement") or {}).get("choice") == "recheck":
            continue
        key = (rec["symbol"], rec["side"], rec["size"], int(rec["at"] // 300))
        if key in seen:
            continue
        seen.add(key)
        order = rec.get("placement") or {}
        if order.get("choice") == "mine":
            continue
        sent = order.get("size") if order.get("order_id") else 0
        removed = rec["size"] - (sent or 0)
        if removed <= 0 or not rec.get("contract_value") or rec.get("kind") == "option":
            continue
        try:
            t = await market.ticker_fresh(rec["symbol"], max_age_s=30)
        except NoLiveData:
            continue
        m0, m1 = rec["market_snapshot"]["mark"], t["mark_price"]
        sign = 1 if rec["side"] == "buy" else -1
        pnl_usd = sign * (m1 - m0) * removed * rec["contract_value"]
        pnl_inr = pnl_usd * USD_INR
        if pnl_inr < 0:
            saved += -pnl_inr
        else:
            cost += pnl_inr
        items.append({"id": rec["id"], "at": rec["at"], "symbol": rec["symbol"], "side": rec["side"],
                      "verdict": rec["verdict"], "contracts_not_sent": removed, "mark_then": m0, "mark_now": m1,
                      "effect_inr": -pnl_inr})
    return _clean({"saved_inr": saved, "cost_inr": cost, "net_inr": saved - cost, "items": items[:50],
                   "method": "For each order Tripwire reduced or stopped (at least 15 minutes ago), we compare the "
                             "contracts you did not send against the live price now. A fall in price on a buy is "
                             "money saved; a rise is a gain you missed.",
                   "source": f"{PROD_SOURCE} prices; your check history"})


# ---- errors -----------------------------------------------------------------------------------------------
@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    friendly = {"side": "side must be buy or sell", "choice": "choice must be mine or safer"}
    msgs = []
    for e in exc.errors():
        field = ".".join(str(x) for x in e.get("loc", [])[1:]) or "request"
        msgs.append(friendly.get(field) if e.get("type") == "string_pattern_mismatch" and field in friendly
                    else f"{field}: {e.get('msg')}")
    prefix = "Please check the order: " if request.method == "POST" else "Please check the request: "
    return JSONResponse({"detail": prefix + "; ".join(msgs)}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled")
    return JSONResponse({"detail": f"Tripwire hit an internal error ({type(exc).__name__}). Nothing was sent."},
                        status_code=500)
