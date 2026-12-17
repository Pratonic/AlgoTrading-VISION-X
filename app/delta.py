"""Minimal async client for Delta Exchange India REST API v2 (docs.delta.exchange)."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode

import httpx

USER_AGENT = "tripwire-prototype/0.1 python-httpx"


class DeltaError(Exception):
    def __init__(self, code: str, message: str = "", status: int | None = None, payload=None):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message
        self.status = status
        self.payload = payload


def sign(secret: str, method: str, timestamp: str, path: str, query_string: str, body: str) -> str:
    msg = method + timestamp + path + query_string + body
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


class DeltaClient:
    def __init__(self, trade_base: str, market_base: str, api_key: str = "", api_secret: str = "",
                 timeout_s: float = 5.0):
        self.trade_base = trade_base
        self.market_base = market_base
        self._key = api_key
        self._secret = api_secret
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=3.0),
                                       headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._products: dict[str, dict] = {}
        self._tickers: tuple[float, dict] | None = None
        self.last_rate_limit_reset_ms: int | None = None

    async def close(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, params: dict | None = None, body: dict | None = None,
                       auth: bool = False, market: bool = False) -> dict:
        base = self.market_base if market else self.trade_base
        if auth and (market or base != "https://cdn-ind.testnet.deltaex.org"):
            raise ValueError("signed requests go to Delta testnet only")
        query_string = ("?" + urlencode(params)) if params else ""
        payload = json.dumps(body, separators=(",", ":")) if body is not None else ""
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if auth:
            if not (self._key and self._secret):
                raise DeltaError("no_api_key", "DELTA_API_KEY / DELTA_API_SECRET not set")
            ts = str(int(time.time()))
            headers.update({"api-key": self._key, "timestamp": ts,
                            "signature": sign(self._secret, method, ts, path, query_string, payload)})
        try:
            r = await self._http.request(method, base + path + query_string, content=payload or None,
                                         headers=headers)
        except httpx.TimeoutException as e:
            raise DeltaError("timeout", f"{method} {path} timed out") from e
        except httpx.HTTPError as e:
            raise DeltaError("network_error", f"{method} {path}: {type(e).__name__}") from e
        if r.status_code == 429:
            reset = r.headers.get("X-RATE-LIMIT-RESET")
            self.last_rate_limit_reset_ms = int(reset) if reset and reset.isdigit() else None
            raise DeltaError("rate_limited", f"retry after {reset} ms", 429)
        try:
            data = r.json()
        except ValueError:
            raise DeltaError("bad_response", f"HTTP {r.status_code}, not JSON", r.status_code)
        if r.status_code >= 400 or not data.get("success", False):
            err = data.get("error") or {}
            code = err.get("code", f"http_{r.status_code}") if isinstance(err, dict) else str(err)
            ctx = err.get("context") if isinstance(err, dict) else None
            raise DeltaError(code, json.dumps(ctx) if ctx else "", r.status_code, data)
        return data

    # ---- public --------------------------------------------------------------------
    async def product(self, symbol: str) -> dict:
        if symbol not in self._products:
            self._products[symbol] = (await self._request("GET", f"/v2/products/{symbol}"))["result"]
        return self._products[symbol]

    async def product_symbols(self) -> set:
        """All product symbols listed on this base URL (paged with meta.after)."""
        out, after = set(), None
        for _ in range(50):
            params = {"page_size": 500}
            if after:
                params["after"] = after
            data = await self._request("GET", "/v2/products", params)
            out.update(p["symbol"] for p in data.get("result", []))
            after = (data.get("meta") or {}).get("after")
            if not after:
                break
        return out

    async def ticker(self, symbol: str) -> dict:
        """Testnet ticker for any product (perp or option)."""
        return (await self._request("GET", f"/v2/tickers/{symbol}"))["result"]

    async def perp_tickers(self, max_age_s: float = 2.0) -> dict[str, dict]:
        """All perpetual tickers. Cached for 2 s so several open pages do not hit Delta's rate limit."""
        if self._tickers and time.monotonic() - self._tickers[0] < max_age_s:
            return self._tickers[1]
        data = await self._request("GET", "/v2/tickers", {"contract_types": "perpetual_futures"})
        out = {t["symbol"]: t for t in data["result"]}
        self._tickers = (time.monotonic(), out)
        return out

    async def candles(self, symbol: str, resolution: str, start: int, end: int, market: bool = True) -> list[dict]:
        """Ascending by time. Delta returns at most 2000 candles per call, newest first."""
        step = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}[resolution]
        out: dict[int, dict] = {}
        s = start
        while s < end:
            e = min(end, s + 2000 * step)
            data = await self._request("GET", "/v2/history/candles",
                                       {"resolution": resolution, "symbol": symbol, "start": s, "end": e},
                                       market=market)
            for c in data["result"]:
                out[int(c["time"])] = c
            s = e
        return [out[k] for k in sorted(out)]

    # ---- private (signed) ----------------------------------------------------------
    async def wallet(self) -> dict:
        return await self._request("GET", "/v2/wallet/balances", auth=True)

    async def positions_margined(self) -> list[dict]:
        return (await self._request("GET", "/v2/positions/margined", auth=True))["result"]

    async def position(self, product_id: int) -> dict:
        return (await self._request("GET", "/v2/positions", {"product_id": product_id}, auth=True))["result"]

    async def order_leverage(self, product_id: int) -> float:
        """GET /v2/products/{product_id}/orders/leverage: the leverage new orders on this product use."""
        r = (await self._request("GET", f"/v2/products/{product_id}/orders/leverage", auth=True))["result"]
        return float(r["leverage"])

    async def set_order_leverage(self, product_id: int, leverage: float) -> dict:
        """POST /v2/products/{product_id}/orders/leverage: leverage used by new orders on this product."""
        body = {"leverage": str(int(leverage)) if float(leverage).is_integer() else str(leverage)}
        return (await self._request("POST", f"/v2/products/{product_id}/orders/leverage", body=body,
                                    auth=True))["result"]

    async def place_order(self, product_id: int, side: str, size: int, client_order_id: str,
                          spec: dict | None = None, tick_size: float | None = None,
                          mark: float | None = None) -> dict:
        """POST /v2/orders with the exact body from order_body() (market, limit, stop, bracket SL/TP)."""
        body = order_body(product_id, side, size, client_order_id, spec, tick_size, mark)
        return (await self._request("POST", "/v2/orders", body=body, auth=True))["result"]

    async def create_position_bracket(self, product_id: int, stop_loss: float | None = None,
                                      take_profit: float | None = None, tick_size: float | None = None) -> dict:
        """POST /v2/orders/bracket: stop-loss / take-profit for the whole open position (one per position)."""
        body = position_bracket_body(product_id, stop_loss, take_profit, tick_size)
        data = await self._request("POST", "/v2/orders/bracket", body=body, auth=True)
        return data.get("result") or {}

    async def close_all(self, user_id: int) -> dict:
        body = {"close_all_portfolio": True, "close_all_isolated": True, "user_id": int(user_id)}
        return (await self._request("POST", "/v2/positions/close_all", body=body, auth=True))["result"]

    async def order_by_client_id(self, client_order_id: str) -> dict:
        return (await self._request("GET", f"/v2/orders/client_order_id/{client_order_id}", auth=True))["result"]


# ---- order bodies (pure; unit-tested in tests/test_orders.py) --------------------------------------
ORDER_TYPES = ("market", "limit", "stop_market", "stop_limit")
TRIGGER = "mark_price"   # stops and brackets trigger on mark price, which a single wick on the book cannot spike


def price_str(price: float, tick_size: float | None = None) -> str:
    """Delta wants prices as strings on the product's tick grid: snap to the nearest tick, no exponent."""
    d = Decimal(str(float(price)))
    if tick_size:
        t = Decimal(str(float(tick_size)))
        d = (d / t).to_integral_value(rounding=ROUND_HALF_UP) * t
        if d <= 0:
            d = t
    s = format(d.normalize(), "f")
    return s


def stop_kind(side: str, trigger: float, mark: float | None) -> str:
    """Delta stop orders: a stop_loss_order fires when price moves against the side (a buy above, a sell below);
    a trigger on the other side of the market is a take_profit_order. Without a mark: stop_loss_order."""
    if mark is None:
        return "stop_loss_order"
    if side == "buy":
        return "stop_loss_order" if trigger >= mark else "take_profit_order"
    return "stop_loss_order" if trigger <= mark else "take_profit_order"


def order_body(product_id: int, side: str, size: int, client_order_id: str, spec: dict | None = None,
               tick_size: float | None = None, mark: float | None = None) -> dict:
    """The exact JSON for POST /v2/orders (docs.delta.exchange, CreateOrderRequest)."""
    spec = spec or {}
    ot = spec.get("order_type") or "market"
    if ot not in ORDER_TYPES:
        raise ValueError(f"order_type must be one of {', '.join(ORDER_TYPES)}")
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    tif = spec.get("time_in_force") or "gtc"
    if tif not in ("gtc", "ioc"):
        raise ValueError("time_in_force must be gtc or ioc")
    body = {"product_id": int(product_id), "size": int(size), "side": side,
            "order_type": "limit_order" if ot in ("limit", "stop_limit") else "market_order",
            "client_order_id": client_order_id}
    if ot in ("limit", "stop_limit"):
        if not spec.get("limit_price"):
            raise ValueError(f"{ot} needs a limit_price")
        body["limit_price"] = price_str(spec["limit_price"], tick_size)
    if ot in ("stop_market", "stop_limit"):
        if not spec.get("trigger_price"):
            raise ValueError(f"{ot} needs a trigger_price")
        body["stop_order_type"] = stop_kind(side, float(spec["trigger_price"]), mark)
        body["stop_price"] = price_str(spec["trigger_price"], tick_size)
        body["stop_trigger_method"] = TRIGGER
    if spec.get("stop_loss"):
        body["bracket_stop_loss_price"] = price_str(spec["stop_loss"], tick_size)
    if spec.get("take_profit"):
        body["bracket_take_profit_price"] = price_str(spec["take_profit"], tick_size)
    if spec.get("stop_loss") or spec.get("take_profit"):
        body["bracket_stop_trigger_method"] = TRIGGER
    body["time_in_force"] = tif
    body["post_only"] = bool(spec.get("post_only"))
    body["reduce_only"] = bool(spec.get("reduce_only"))
    return body


def position_bracket_body(product_id: int, stop_loss: float | None, take_profit: float | None,
                          tick_size: float | None = None) -> dict:
    """The exact JSON for POST /v2/orders/bracket (CreateBracketOrderRequest). Both legs exit at market when
    the mark price reaches them; no size: a position bracket always closes the whole position."""
    if not stop_loss and not take_profit:
        raise ValueError("give a stop_loss, a take_profit, or both")
    body: dict = {"product_id": int(product_id)}
    if stop_loss:
        body["stop_loss_order"] = {"order_type": "market_order", "stop_price": price_str(stop_loss, tick_size)}
    if take_profit:
        body["take_profit_order"] = {"order_type": "market_order", "stop_price": price_str(take_profit, tick_size)}
    body["bracket_stop_trigger_method"] = TRIGGER
    return body


# ---- Delta error codes in plain words (docs.delta.exchange "Order placement errors" and "Authentication") ----
PLAIN_ERRORS = {
    "bracket_order_exists": "This position already has a stop-loss/target on Delta (one per position). "
                            "Change or cancel it on Delta first, or close the position.",
    "insufficient_margin": "Your testnet balance does not cover the margin for this size at this leverage. "
                           "Use fewer contracts.",
    "insufficient_commission": "Your testnet balance does not cover the trading fee for this order.",
    "immediate_liquidation": "Delta refused it: this order would be liquidated the moment it filled. "
                             "Use less leverage or fewer contracts.",
    "max_leverage_exceeded": "That leverage is above the maximum Delta allows for this market.",
    "min_leverage_exceeded": "That leverage is below the minimum Delta allows for this market.",
    "leverage_limit_exceeded": "At this leverage your position would be larger than Delta allows. "
                               "Lower the leverage or the size.",
    "risk_limits_breached": "Delta refused it: the order would breach Delta's risk limits for your account. "
                            "Use a smaller size.",
    "account_risk_limits_breached": "Delta refused it: the order would breach your account's risk limit.",
    "portfolio_risk_limits_breached": "Delta refused it: the order would breach your portfolio risk limit.",
    "liquidation_risk_limits_breached": "Your account is close to liquidation, so Delta only accepts orders "
                                        "that reduce a position right now.",
    "out_of_bankruptcy": "A price in this order (limit, stop or target) is beyond the price at which this "
                         "position would lose all its margin. Move it closer to the market.",
    "immediate_execution_post_only": "This post-only order would have filled immediately, so Delta cancelled it. "
                                     "Move the limit price away from the market or turn off post-only.",
    "no_position_for_reduce_only": "Reduce-only was on, but you have no open position here to reduce.",
    "no_position_left_for_reduce_only": "Reduce-only was on, but nothing is left of the position to reduce.",
    "only_reduce_only_orders_allowed": "This market only accepts orders that reduce a position right now.",
    "reduce_only_orders_allowed": "This market only accepts orders that reduce a position right now.",
    "less_than_order_min_size": "That size is below this market's minimum order size.",
    "order_max_size_exceeded": "That size is above this market's maximum order size.",
    "no_liquidity_for_market_order": "There are not enough orders in the book to fill this market order.",
    "order_size_exceed_available": "There was not enough in the book to fill this order (an IOC order is "
                                   "cancelled rather than left resting).",
    "position_under_liquidation": "This position is being liquidated, so Delta accepts no orders on it.",
    "position_bracket_exist_or_invalid_data": "This position already has a stop-loss/target, or the prices are "
                                              "not valid. Edit the existing one on Delta.",
    "no_open_position": "There is no open position to attach this to.",
    "trading_blocked": "Trading is blocked on this market or account right now.",
    "invalid_contract": "This market does not exist or has expired.",
    "ip_not_whitelisted_for_api_key": "Delta refused the key: this server's IP address is not on the API key's "
                                      "whitelist. Add it under API Management on Delta.",
    "SignatureExpired": "Delta refused the request because the server clock is off. Sync the server clock and "
                        "try again.",
    "signature_expired": "Delta refused the request because the server clock is off. Sync the server clock and "
                         "try again.",
    "Signature Mismatch": "Delta refused the request signature. Check the API secret.",
    "invalid_api_key": "Delta does not recognise the API key (testnet and production keys are different).",
    "UnauthorizedApiAccess": "The API key does not have the Trading permission on Delta.",
    "no_api_key": "The server has no testnet API key, so it cannot send orders.",
    "rate_limited": "Delta's rate limit was hit. Wait a few seconds and try again.",
    "timeout": "Delta did not answer in time.",
    "network_error": "Tripwire could not reach Delta.",
    "not_on_testnet": "This market is not listed on Delta testnet.",
    "leverage_mismatch": "Delta did not take the leverage change, so nothing was sent.",
}


def plain_error(e: "DeltaError") -> str:
    return PLAIN_ERRORS.get(e.code) or f"Delta said: {e.code} {e.message}".strip()
