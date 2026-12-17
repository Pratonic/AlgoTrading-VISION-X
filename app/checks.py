"""Helpers for the verdict engine: order normalization, fills, market hours, the what-if price shift and
plain formatting. Pure functions, no I/O. The risk maths itself lives in app/risk.py."""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta, timezone

from .cards import Card, INFO, WARN

ORDER_TYPES = ("market", "limit", "stop_market", "stop_limit")


def f_(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def pos_(x) -> float | None:
    v = f_(x)
    return v if v is not None and v > 0 else None


# ------------------------------------------------------------------------------------------- the order
def normalize_order(order: dict) -> dict:
    """The v5 order spec with defaults filled (docs/CONTRACT_V5.md). Raises ValueError only for side/size;
    other mistakes (a missing limit price, post-only on a market order) become STOP cards."""
    side = order.get("side")
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    try:
        size = int(order.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:
        raise ValueError("size must be a whole number of contracts above 0")
    ot = order.get("order_type") or "market"
    if ot not in ORDER_TYPES:
        raise ValueError(f"order_type must be one of {', '.join(ORDER_TYPES)}")
    tif = (order.get("time_in_force") or "gtc").lower()
    return {"symbol": order.get("symbol"), "side": side, "size": size,
            "leverage": max(f_(order.get("leverage")) or 1.0, 1.0), "order_type": ot,
            "limit_price": pos_(order.get("limit_price")), "trigger_price": pos_(order.get("trigger_price")),
            "stop_loss": pos_(order.get("stop_loss")), "take_profit": pos_(order.get("take_profit")),
            "time_in_force": tif if tif in ("gtc", "ioc") else "gtc",
            "post_only": bool(order.get("post_only")), "reduce_only": bool(order.get("reduce_only")),
            "what_if_drop_pct": min(max(f_(order.get("what_if_drop_pct")) or 0.0, 0.0), 99.0)}


def scale_order(o: dict, k: float) -> dict:
    """The what-if: every price the trader typed moves with the market."""
    return {**o, **{p: o[p] * k for p in ("limit_price", "trigger_price", "stop_loss", "take_profit") if o[p]}}


def levels(ob: dict | None, side: str) -> list[tuple[float, float]]:
    """Levels a buy takes (asks) or a sell takes (bids). Accepts {buy,sell:[{price,size}]} or {bids,asks:[[p,s]]}."""
    if not ob:
        return []
    raw = ob.get("sell") if side == "buy" else ob.get("buy")
    if raw is None:
        raw = ob.get("asks") if side == "buy" else ob.get("bids")
    out = []
    for lv in raw or []:
        p, s = (f_(lv.get("price")), f_(lv.get("size"))) if isinstance(lv, dict) else (f_(lv[0]), f_(lv[1]))
        if p and s and p > 0 and s > 0:
            out.append((p, s))
    return out


def fill_price(lv: list[tuple[float, float]], size: int, quote: float | None, mark: float) -> tuple[float, str]:
    """Average price to fill `size` contracts by walking the live book; beyond its depth the last level is
    assumed. Falls back to the best quote, then the mark."""
    if lv and size > 0:
        left, cost = float(size), 0.0
        for p, s in lv:
            take = min(left, s)
            cost += take * p
            left -= take
            if left <= 0:
                return cost / size, "order book"
        return (cost + left * lv[-1][0]) / size, "order book (deeper than shown: last level assumed)"
    if quote:
        return quote, "best quote"
    return mark, "mark price"


# ------------------------------------------------------------------------------------------ formatting
def _indian(n: int) -> str:
    s = str(abs(n))
    if len(s) > 3:
        head, tail, groups = s[:-3], s[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return ("-" if n < 0 else "") + s


def inr(usd: float | None, usd_inr: float | None) -> str:
    if usd is None or not usd_inr:
        return "unknown"
    r = usd * usd_inr
    if r == 0:
        return "₹0"
    if abs(r) < 0.01:
        return "under ₹0.01"
    return f"₹{r:,.2f}" if abs(r) < 100 else "₹" + _indian(int(round(r)))


def usd_txt(usd: float) -> str:
    if usd == 0:
        return "$0"
    return "under $0.001" if abs(usd) < 0.001 else f"${usd:.2g}" if abs(usd) < 0.01 else f"${usd:,.2f}"


def money(usd: float | None, usd_inr: float | None) -> str:
    """'₹3,812 ($45.10)', or '$45.10' when no rupee rate is known."""
    if usd is None:
        return "unknown"
    if usd == 0:
        return "₹0" if usd_inr else "$0"
    return f"{inr(usd, usd_inr)} ({usd_txt(usd)})" if usd_inr else usd_txt(usd)


def amount(usd: float | None, usd_inr: float | None) -> str:
    """Rupees when known, else dollars: for sentences."""
    return inr(usd, usd_inr) if usd_inr and usd is not None else money(usd, None)


def pct(x: float | None) -> str:
    if x is None:
        return "unknown"
    if x == 0:
        return "0%"
    if abs(x) < 0.01:
        return "under 0.01%"
    if abs(x) < 1:
        return f"{x:.2f}%"
    one = f"{x:.1f}"
    if float(one) == round(x) and abs(x - round(x)) >= 0.005:
        return f"{x:.2f}%"      # 2.01% must not read as "2.0%" next to a 2% limit
    return f"{one}%"


def price_txt(x: float | None) -> str:
    if x is None:
        return "unknown"
    return f"${x:,.2f}" if x >= 1 else f"${x:.6g}"


def lev_txt(x: float) -> str:
    return f"{x:g}×"


def hours_txt(h: float) -> str:
    if h < 1:
        return f"{max(h, 0) * 60:.0f} minutes"
    return f"{h:.1f} hours" if h < 48 else f"{h / 24:.1f} days"


# -------------------------------------------------------------------------------------- market hours
def _ny(now: float) -> datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(now, ZoneInfo("America/New_York"))
    except Exception:  # no tz database: US rule, DST 2nd Sunday of March to 1st Sunday of November
        utc = datetime.fromtimestamp(now, timezone.utc)

        def sunday(month: int, nth: int) -> datetime:
            d = datetime(utc.year, month, 1, tzinfo=timezone.utc)
            return d + timedelta(days=(6 - d.weekday()) % 7, weeks=nth - 1)
        dst = sunday(3, 2) + timedelta(hours=7) <= utc < sunday(11, 1) + timedelta(hours=6)
        return utc.astimezone(timezone(timedelta(hours=-4 if dst else -5)))


def us_stock_market(now: float) -> dict:
    """NYSE/Nasdaq regular session 9:30-16:00 New York time, Monday-Friday. Holidays are not modelled."""
    t = _ny(now)
    mins = t.hour * 60 + t.minute
    is_open = t.weekday() < 5 and 570 <= mins < 960
    nxt = None
    if not is_open:
        nxt = t.replace(hour=9, minute=30, second=0, microsecond=0)
        if not (t.weekday() < 5 and mins < 570):
            nxt += timedelta(days=1)
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
    return {"open": is_open, "new_york_time": t.strftime("%a %Y-%m-%d %H:%M %Z"),
            "next_open": nxt.strftime("%a %Y-%m-%d %H:%M %Z") if nxt else None,
            "hours_to_open": (nxt.timestamp() - now) / 3600 if nxt else 0.0,
            "rule": "open Mon-Fri 09:30-16:00 America/New_York; exchange holidays not included"}


def cme_metals(now: float) -> dict:
    """CME Globex metals/energy: Sunday 18:00 to Friday 17:00 New York time, daily break 17:00-18:00."""
    t = _ny(now)
    wd, h = t.weekday(), t.hour
    is_open = not (wd == 5 or (wd == 4 and h >= 17) or (wd == 6 and h < 18)) and h != 17
    return {"open": is_open, "new_york_time": t.strftime("%a %Y-%m-%d %H:%M %Z"),
            "rule": "CME Globex: Sun 18:00 - Fri 17:00 New York time, daily break 17:00-18:00; holidays not included"}


def unusual(value_usd: float | None, past_usd: list, min_history: int = 5) -> dict | None:
    """This order's value against the median of the trader's own past orders (information only)."""
    vals = [v for v in (f_(x) for x in past_usd or []) if v and v > 0]
    if not value_usd or len(vals) < min_history:
        return None
    med = statistics.median(vals)
    return {"ratio": value_usd / med, "median_usd": med, "orders": len(vals)}


# ------------------------------------------------------------------------------------------- what if
def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(spot: float, strike: float, years: float, vol: float, is_put: bool) -> float:
    """Black-Scholes value per unit of underlying, interest rate 0 (Delta quotes options per 1 unit)."""
    intrinsic = max(strike - spot, 0.0) if is_put else max(spot - strike, 0.0)
    if years <= 0 or vol <= 0 or spot <= 0 or strike <= 0:
        return intrinsic
    sd = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + 0.5 * sd * sd) / sd
    call = spot * _ncdf(d1) - strike * _ncdf(d1 - sd)
    return max(call - spot + strike if is_put else call, intrinsic)


def option_reprice(product: dict, ticker: dict, f: float, now: float | None) -> tuple[float | None, dict]:
    """Ratio new/old of an option's price when the underlying moves by factor f: Black-Scholes with Delta's
    implied volatility (same vol and time left, r = 0); without it, delta-gamma clamped to a sane range."""
    mark, spot, strike = f_(ticker.get("mark_price")), f_(ticker.get("spot_price")), f_(product.get("strike"))
    is_put = product.get("option_type") == "put"
    notes: dict = {"old_option_mark": mark, "old_spot": spot, "new_spot": spot * f if spot else None}
    if not mark or mark <= 0 or not spot or not strike:
        notes["option_method"] = "not repriced: missing mark, spot or strike"
        return None, notes
    s1 = spot * f
    try:
        exp = datetime.fromisoformat(str(product.get("expiry")).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        exp = None
    years = max((exp - now) / (365.0 * 86400), 0.0) if (exp is not None and now is not None) else None
    iv = f_(ticker.get("mark_iv"))
    ratio = None
    if iv and iv > 0 and years is not None:
        v0, v1 = bs_price(spot, strike, years, iv, is_put), bs_price(s1, strike, years, iv, is_put)
        if v0 > 0:
            ratio = v1 / v0
            notes.update({"option_method": "Black-Scholes with Delta's implied volatility, r = 0 "
                                           "[new mark = mark × BS(new spot) / BS(spot)]",
                          "implied_volatility": iv, "years_left": years})
    if ratio is None:
        g = ticker.get("greeks") or {}
        d, gm = f_(g.get("delta")), f_(g.get("gamma"))
        if d is None:
            notes["option_method"] = "not repriced: no implied volatility and no delta"
            return None, notes
        ds = s1 - spot
        new = mark + d * ds + (0.5 * (gm or 0.0) * ds * ds if abs(ds) <= 0.10 * spot else 0.0)
        intrinsic = max(strike - s1, 0.0) if is_put else max(s1 - strike, 0.0)
        lo, hi = (mark, strike) if is_put else (min(intrinsic, mark), mark)
        new = min(max(new, lo), hi)
        ratio = (new if new > 0 else mark * 0.01) / mark
        notes.update({"option_method": "no implied volatility: delta and gamma (delta only beyond a 10% move), "
                                       "clamped to [intrinsic, old price] for a call, [old price, strike] for a put",
                      "delta": d, "gamma": gm})
    notes.update({"option_value_ratio": ratio, "new_option_mark": mark * ratio})
    return ratio, notes


def _scale_level(lv, k):
    return {**lv, "price": float(lv["price"]) * k} if isinstance(lv, dict) else [float(lv[0]) * k, lv[1]]


def shift_prices(market: dict, account: dict, drop_pct: float, now: float | None = None) -> tuple[dict, dict, dict]:
    """The underlying lowered by drop_pct %. Perpetuals move one for one; an option is repriced (option_reprice)
    and its quotes, testnet mark and book move by the same ratio. Equity changes by the open perpetuals' P&L.
    Past candles are history and stay as they are."""
    f = 1 - drop_pct / 100.0
    m, notes = dict(market), {"factor": f, "candles": "unchanged (history)"}
    t = dict(market.get("ticker") or {}) if market.get("ticker") else None
    prod = market.get("product") or {}
    px = f
    if t:
        if prod.get("kind") == "option":
            ratio, onotes = option_reprice(prod, t, f, now)
            notes.update(onotes)
            px = ratio if ratio is not None else 1.0
            if f_(t.get("spot_price")) is not None:
                t["spot_price"] = f_(t["spot_price"]) * f
            keys = ("mark_price", "best_bid", "best_ask", "last_price")
        else:
            keys = ("mark_price", "best_bid", "best_ask", "spot_price", "last_price")
        for k in keys:
            if f_(t.get(k)) is not None:
                t[k] = f_(t[k]) * px
    m["ticker"] = t
    notes["price_factor_this_market"] = px
    if f_(market.get("testnet_mark")) is not None:
        m["testnet_mark"] = f_(market["testnet_mark"]) * px
    ob = market.get("orderbook")
    if ob:
        m["orderbook"] = {k: [_scale_level(lv, px) for lv in (ob.get(k) or [])] for k in ("buy", "sell", "bids", "asks")
                          if k in ob}
    a, pnl, pos = dict(account or {}), 0.0, []
    for p in (account or {}).get("positions") or []:
        q = dict(p)
        mk, cv, sz = f_(p.get("mark_price")), f_(p.get("contract_value")), f_(p.get("size"))
        if mk is not None and cv and sz and "option" not in (p.get("kind") or ""):
            q["mark_price"] = mk * f
            pnl += sz * cv * (q["mark_price"] - mk)
            q["notional_usd"] = abs(sz) * cv * q["mark_price"]
        pos.append(q)
    a["positions"] = pos
    if f_(a.get("equity_usd")) is not None:
        a["equity_usd"] = f_(a["equity_usd"]) + pnl
    notes["equity_change_usd"] = pnl
    return m, a, notes


# ---------------------------------------------------------------------------------- readable maths
IST = timezone(timedelta(hours=5, minutes=30))
_TIME_KEYS = {"now", "settlement_epoch_s"}
_LABELS = {"ticker_source": "price came from", "ticker_received_at": "price received at (unix seconds)",
           "now": "checked at", "implied_volatility": "expected yearly swing priced in (implied volatility)",
           "order_delta_per_unit": "how much this option moves with the coin, per unit (delta)",
           "theta_usd_per_unit_per_day": "value lost per day per unit, $ (theta)",
           "sigma_daily_pct": "typical daily move (%)", "mm": "maintenance margin"}
_FEED = {"ws": "live feed (WebSocket)", "rest": "REST fallback (live feed was late)"}


def ist(ts: float | None, ref: float | None = None) -> str | None:
    t = f_(ts)
    if t is None:
        return None
    d = datetime.fromtimestamp(t, IST)
    if ref is not None and datetime.fromtimestamp(ref, IST).date() != d.date():
        return d.strftime("%d %b %Y %H:%M IST")
    return d.strftime("%H:%M:%S IST")


def maths_label(key: str) -> str:
    """Plain label for a raw maths key (used by "show the maths" and by tests)."""
    if key in _LABELS:
        return _LABELS[key]
    for suf, word in (("_usd", " ($)"), ("_inr", " (₹)"), ("_pct", " (%)"), ("_s", " (seconds)"), ("_h", " (hours)")):
        if key.endswith(suf):
            return (key[: -len(suf)] + word).replace("_", " ")
    return key.replace("_", " ")


def _num(key: str, v):
    if isinstance(v, bool) or not isinstance(v, float):
        return v
    if not math.isfinite(v):
        return "unlimited" if v > 0 else v
    money_like = key.endswith(("_usd", "_inr")) or (
        not any(w in key for w in ("pct", "distance", "size", "prob")) and
        any(w in key for w in ("price", "mark", "entry", "strike", "spot", "bid", "ask", "liq", "fill", "equity", "stop")))
    return round(v, 2) if money_like and abs(v) >= 0.01 else float(f"{v:.4g}")


def tidy(maths, now: float | None = None):
    """Readable maths: plain labels, <= 4 significant figures (money 2 dp), times in IST."""
    if isinstance(maths, list):
        return [tidy(x, now) for x in maths]
    if not isinstance(maths, dict):
        return maths
    out = {}
    for k, v in maths.items():
        if k in _TIME_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool):
            out[maths_label(k)] = ist(v, now)
        elif k == "ticker_source":
            out[maths_label(k)] = _FEED.get(v, v)
        elif k == "ticker_received_at":
            out[maths_label(k)] = v
        else:
            out[maths_label(k)] = tidy(v, now) if isinstance(v, (dict, list)) else _num(k, v)
    return out


# ------------------------------------------------------------------------------------ small shared pieces
_INFO_ONLY = "Information only: this never changes the verdict."
SRC_CALC = "Tripwire calculation"


def largest(ok, hi: int) -> int:
    """Largest n in [0, hi] with ok(n), for ok true at 0 and monotone."""
    lo = 0
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid - 1)
    return lo


def pos_txt(signed: int, cv: float, product: dict) -> str:
    if signed == 0:
        return "no position"
    unit = product.get("contract_unit") or product.get("underlying") or ""
    return f"{'long' if signed > 0 else 'short'} {n_txt(abs(signed))} ({abs(signed) * cv:g} {unit})".strip()


def n_txt(k: int) -> str:
    return f"{k} contract" + ("" if k == 1 else "s")


def liq_txt(liq: float | None, mark: float, long: bool) -> str:
    if not liq:
        return "none within reach"
    d = (mark - liq) / mark * 100 if long else (liq - mark) / mark * 100
    return f"{price_txt(liq)} ({d:.1f}% away)" if d > 0 else f"wiped out at once ({price_txt(liq)})"


def tokenized_card(x) -> None:
    if x.kind in ("stock_perp", "etf_perp"):
        h = us_stock_market(x.now)
        val = ("US stock market open" if h["open"] else
               f"US stock market closed: price may jump when it opens in {hours_txt(h['hours_to_open'])}")
        why = "When the real share isn't trading, news can gap this price at the open."
    else:
        h = cme_metals(x.now)
        val = "Main futures market open" if h["open"] else "Main futures market closed; price may jump when it reopens"
        why = "Metals trade almost all week; weekends can gap."
    x.ck.add(Card("tokenized", "Underlying market hours", INFO if h["open"] else WARN, val, "for information", why, "",
                  SRC_CALC, {**h, "underlying": x.product.get("underlying")}, _INFO_ONLY, h["rule"]))


def unusual_card(x) -> None:
    cv, mark = f_(x.product.get("contract_value")), getattr(x, "mark", None)
    value = mark * cv * x.o["size"] if (mark and cv) else None
    un = unusual(value, x.market.get("past_order_values_usd") or [])
    if un and un["ratio"] >= 5 and not x.closing:
        x.ck.add(Card("unusual", "Unusual size for you", WARN, f"{un['ratio']:.0f}× your usual order",
                      "for information", "Big jumps in size are often typing mistakes.", "", "your Tripwire history",
                      {**un, "order_value_usd": value}, _INFO_ONLY,
                      f"{money(value, None)} ÷ median of your last {un['orders']} orders {money(un['median_usd'], None)}"
                      f" = {un['ratio']:.1f}×"))
