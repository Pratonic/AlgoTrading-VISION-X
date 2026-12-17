"""The trader's testnet account, read with the signed key. Source label: "Delta testnet account".

Production market data never comes from here and testnet orders never go anywhere else (config.py guards the
base URL). If the account cannot be read, callers get {ok: False, error} and must not invent a balance.
"""
from __future__ import annotations

import asyncio
import time

from .delta import DeltaClient, DeltaError

SOURCE = "Delta testnet account"


def _f(x, default=None):
    try:
        v = float(x)
        return v if v == v else default
    except (TypeError, ValueError):
        return default


class Account:
    def __init__(self, client: DeltaClient, has_keys: bool):
        self.c = client
        self.has_keys = has_keys
        self._cache: tuple[float, dict] | None = None
        self._tn_products: dict[str, dict] = {}
        self._tn_at = 0.0
        self._lock = asyncio.Lock()

    async def testnet_products(self) -> dict[str, dict]:
        """symbol -> raw testnet product (ids differ from production). Cached 10 min. Public call."""
        if self._tn_products and time.time() - self._tn_at < 600:
            return self._tn_products
        out, after = {}, None
        for _ in range(20):
            params = {"page_size": 1000, "states": "live"}
            if after:
                params["after"] = after
            data = await self.c._request("GET", "/v2/products", params)
            for p in data.get("result") or []:
                out[p["symbol"]] = p
            after = (data.get("meta") or {}).get("after")
            if not after:
                break
        self._tn_products, self._tn_at = out, time.time()
        return out

    async def testnet_mark(self, symbol: str) -> float | None:
        try:
            t = await self.c.ticker(symbol)
        except DeltaError:
            return None
        return _f((t or {}).get("mark_price"))

    async def read(self, max_age_s: float = 2.0) -> dict:
        """{ok, error, source, equity_usd, available_usd, positions[...]}. Cached briefly (rate limits)."""
        if not self.has_keys:
            return {"ok": False, "error": "The server has no testnet key yet, so Tripwire cannot see your testnet balance or place test orders.",
                    "source": SOURCE, "equity_usd": None, "available_usd": None, "positions": []}
        async with self._lock:
            if self._cache and time.time() - self._cache[0] < max_age_s:
                return self._cache[1]
            try:
                wallet, positions = await asyncio.gather(self.c.wallet(), self.c.positions_margined())
            except DeltaError as e:
                out = {"ok": False, "error": f"Delta testnet said: {e.code} {e.message}".strip(),
                       "source": SOURCE, "equity_usd": None, "available_usd": None, "positions": []}
                self._cache = (time.time(), out)
                return out
            meta = wallet.get("meta") or {}
            rows = wallet.get("result") or []
            usd = [w for w in rows if w.get("asset_symbol") in ("USD", "USDT")]
            equity = _f(meta.get("net_equity"))
            if equity is None:
                equity = sum(_f(w.get("balance"), 0.0) for w in usd)
            available = sum(_f(w.get("available_balance"), 0.0) for w in usd) if usd else None
            tn = {}
            try:
                tn = await self.testnet_products()
            except DeltaError:
                pass
            pos = []
            for p in positions or []:
                size = int(_f(p.get("size"), 0) or 0)
                if size == 0:
                    continue
                sym = p.get("product_symbol") or (p.get("product") or {}).get("symbol")
                prod = p.get("product") or tn.get(sym) or {}
                cv = _f(prod.get("contract_value"), 0.0)
                mark = _f(p.get("mark_price")) or await self.testnet_mark(sym) or _f(p.get("entry_price"))
                ct = prod.get("contract_type", "")
                pos.append({
                    "symbol": sym, "kind": "option" if ct in ("call_options", "put_options") else "perp",
                    "size": size, "entry_price": _f(p.get("entry_price")), "mark_price": mark,
                    "liquidation_price": _f(p.get("liquidation_price")), "margin_usd": _f(p.get("margin")),
                    "contract_value": cv, "notional_usd": abs(size) * cv * (mark or 0),
                    "upnl_usd": ((mark - _f(p.get("entry_price"), mark)) * size * cv) if mark else None,
                    "margin_mode": p.get("margin_mode"), "product_id": p.get("product_id") or prod.get("id"),
                    "underlying": (prod.get("underlying_asset") or {}).get("symbol"),
                })
            modes = {p.get("margin_mode") for p in pos if p.get("margin_mode")}
            if modes == {"isolated"}:
                mode, mode_src = "isolated", "read from your Delta positions"
            elif "cross" in modes:
                mode, mode_src = "cross", "read from your Delta positions"
            else:   # no open position to read it from: assume cross, the case where a loss can reach the whole balance
                mode, mode_src = "cross", "assumed (no open position to read it from); cross is the cautious case"
            out = {"ok": True, "error": None, "source": SOURCE, "equity_usd": equity, "available_usd": available,
                   "positions": pos, "margin_mode": mode, "margin_mode_source": mode_src, "read_at": time.time()}
            self._cache = (time.time(), out)
            return out

    def invalidate(self) -> None:
        self._cache = None


def health(pos: dict, equity: float | None = None, total_notional: float | None = None) -> dict:
    """Position health from the distance between mark and Delta's own liquidation price.
    Cross margin (Delta gives no per-position liquidation price): the price move, against all open positions at
    once, that would use up the whole balance = equity / total value of open positions.
    100% = 20%+ away, 0% = at liquidation. Words always accompany the colour."""
    mark, liq = pos.get("mark_price"), pos.get("liquidation_price")
    basis = "Delta's liquidation price"
    if mark and liq:
        dist = abs(mark - liq) / mark * 100
    elif equity and total_notional:
        dist = equity / total_notional * 100
        basis = "cross margin: move that would use up your whole balance"
    else:
        return {"health_pct": None, "health_label": "No liquidation price from Delta", "liq_distance_pct": None,
                "health_basis": None}
    pct = max(0.0, min(100.0, dist / 20 * 100))
    label = "Safe" if dist >= 10 else ("Watch" if dist >= 5 else "At risk")
    return {"health_pct": round(pct, 1), "health_label": label, "liq_distance_pct": round(dist, 2),
            "health_basis": basis}
