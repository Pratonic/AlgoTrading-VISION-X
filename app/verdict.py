"""Tripwire v5 verdict engine: one order in, one verdict with its reasons out (docs/CONTRACT_V5.md).

Pure: no I/O, no clock, no randomness. The maths is app/risk.py; every threshold is the trader's own setting
(DEFAULT_LIMITS, explained in LIMIT_HELP). Every card says what was compared (`value` vs `limit`), why it
matters, the smallest change that would flip it (`why_not`) and the formula with the numbers plugged in.

Verdict, worst card wins: GO < REDUCE < ASK YOU < STOP.
  STOP     only when the order is certainly wrong: no live price, account unreadable, leverage above Delta's
           maximum, a stop on the wrong side, liquidation before the stop, a post-only order that would cross,
           a missing limit/trigger price.
  REDUCE   the money at risk is over your budget and fewer contracts fit it: floor(budget / risk per contract).
  ASK YOU  everything else that needs a look: even one contract over budget, no stop with a high chance of
           liquidation, total leverage over your limit, a typed price far from the market, option warnings.
  GO       closing or shrinking a position (with a live price), or every check within your settings.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

from . import risk as rk
from .cards import Card, PASS_, WARN, FAIL, INFO
from .checks import (f_, normalize_order, scale_order, levels, fill_price, money, amount, pct, price_txt, lev_txt,
                     us_stock_market, shift_prices, bs_price, tidy, maths_label, ist, largest, pos_txt, liq_txt,
                     n_txt, tokenized_card, unusual_card)
from .options import classify, option_checks

__all__ = ["decide", "clamp_limits", "DEFAULT_LIMITS", "LIMIT_BOUNDS", "LIMIT_HELP", "us_stock_market", "bs_price",
           "money", "maths_label", "ist"]

DEFAULT_LIMITS = {"risk_pct": 2.0, "liq_prob_max_pct": 2.0, "max_total_leverage": 5.0, "max_age_s": 5.0,
                  "testnet_gap_pct": 1.0, "price_far_pct": 3.0, "stop_slip_pct": 0.02, "liq_buffer_pct": 0.1,
                  "option_expiry_ask_h": 2.0, "spread_max_pct": 10.0}
LIMIT_BOUNDS = {"risk_pct": (0.25, 10.0), "liq_prob_max_pct": (0.1, 20.0), "max_total_leverage": (1.0, 50.0),
                "max_age_s": (1.0, 60.0), "testnet_gap_pct": (0.1, 10.0), "price_far_pct": (0.5, 20.0),
                "stop_slip_pct": (0.0, 1.0), "liq_buffer_pct": (0.0, 2.0), "option_expiry_ask_h": (1.0, 168.0),
                "spread_max_pct": (1.0, 50.0)}
LIMIT_HELP = {
    "risk_pct": "Most I'll lose on one order, as % of my balance.",
    "liq_prob_max_pct": "Highest chance I accept of touching liquidation within a day, when I have no stop.",
    "max_total_leverage": "All my open positions together, divided by my balance.",
    "max_age_s": "Oldest price (seconds) I'll trade on.",
    "testnet_gap_pct": "How far the testnet price may be from the real market.",
    "price_far_pct": "A limit or trigger price this far from the market is probably a typo.",
    "stop_slip_pct": "Expected extra loss (%) when a stop fires, from slippage.",
    "liq_buffer_pct": "My stop must fire at least this far (%) before liquidation.",
    "option_expiry_ask_h": "Ask me before opening an option this close (hours) to expiry.",
    "spread_max_pct": "Widest buy/sell gap (%) I accept on an option.",
}

GO, REDUCE, ASK, STOP = "GO", "REDUCE", "ASK YOU", "STOP"
RANK = {GO: 0, REDUCE: 1, ASK: 2, STOP: 3}
SRC_PROD, SRC_TEST, SRC_CALC = "Delta India production", "Delta testnet", "Tripwire calculation"
PERP_KINDS = ("crypto_perp", "stock_perp", "etf_perp", "commodity_perp", "crypto_future")
TOKENIZED = ("stock_perp", "etf_perp", "commodity_perp")
_ORDER = ["price", "order", "size", "liquidation", "portfolio", "option_expiry", "option_spread", "reward",
          "tokenized", "unusual"]
_ALT_ASK = "Not STOP because nothing here is certainly a mistake; it's your call."
_INFO_ONLY = "Information only: this never changes the verdict."


def clamp_limits(user: dict | None) -> dict:
    """Defaults overlaid with the trader's numbers, each forced into its range. Unknown or old keys ignored."""
    out = dict(DEFAULT_LIMITS)
    for k, v in (user or {}).items():
        x = f_(v) if k in DEFAULT_LIMITS else None
        if x is not None:
            lo, hi = LIMIT_BOUNDS[k]
            out[k] = min(max(x, lo), hi)
    return out


class _Checks(list):
    """(Card, sentence, 'Not X because' clause, short reason) for every check."""
    def add(self, card: Card, say: str | None = None, alt: str | None = None, short: str | None = None):
        self.append((card, say, alt, short))


def _eff(card: Card) -> str:
    return card.effect or GO


# ============================================================================================= decide
def decide(order: dict, market: dict, account: dict, limits: dict | None, now: float) -> dict:
    lim = clamp_limits(limits)
    o = normalize_order(order)
    account = account or {"ok": False, "error": "no account data", "positions": []}
    what_if = None
    if o["what_if_drop_pct"] > 0:
        market, account, notes = shift_prices(market, account, o["what_if_drop_pct"], now)
        o = scale_order(o, notes["price_factor_this_market"])
        what_if = {"drop_pct": o["what_if_drop_pct"], "label": f"Simulation: price {o['what_if_drop_pct']:g}% lower",
                   "maths": notes}
    product = market.get("product") or {}
    ticker = market.get("ticker") or None
    eq = f_(account.get("equity_usd"))
    acc_ok = bool(account.get("ok")) and eq is not None and eq > 0      # empty or negative balance: fail closed
    positions = list(account.get("positions") or []) if acc_ok else []
    sym = product.get("symbol") or o["symbol"]
    pos = sum(int(f_(p.get("size")) or 0) for p in positions if p.get("symbol") == sym)
    red, opn = classify(pos, o["side"], o["size"])
    if o["reduce_only"]:
        opn = 0
    closes = [f_(c.get("close")) or 0 for c in market.get("candles_1h") or []]
    sig_h = rk.ewma_sigma_hourly(closes)
    x = SimpleNamespace(o=o, lim=lim, product=product, ticker=ticker, market=market, account=account, eq=eq,
                        acc_ok=acc_ok, positions=positions, sym=sym, kind=product.get("kind"), pos=pos, red=red,
                        opn=opn, closing=opn == 0 and (acc_ok or o["reduce_only"]), long=o["side"] == "buy",
                        usd_inr=f_(market.get("usd_inr")), now=now, sig_T=rk.sigma_T(sig_h) if sig_h else None,
                        u=product.get("underlying") or sym, ck=_Checks(), unfixable=False,
                        extra={"reward": None, "p_fill": None, "p_liquidation": None, "suggested_stop": None,
                               "sigma_daily_pct": rk.sigma_T(sig_h) * 100 if sig_h else None})
    out = None
    if _price(x):
        if o["reduce_only"] and acc_ok and red == 0:
            x.ck.add(Card("order", "Your order", FAIL, "reduce-only, but there is no opposite position to shrink",
                          "reduce-only needs an open position", "Delta would reject it.", STOP, SRC_TEST, {"position": pos},
                          "Turn off reduce-only, or pick the side that shrinks your position.", ""),
                     "This reduce-only order has no position to shrink.", "Not GO because Delta would reject it.",
                     "nothing to reduce")
            x.unfixable = True
        if x.kind in PERP_KINDS:
            out = _perp(x)
        elif x.kind == "option":
            out = _option(x)
        else:
            x.ck.add(Card("size", "Order size", FAIL, "this kind of market is not checked", "perpetuals and options",
                          "Tripwire only checks perpetuals and options.", STOP, SRC_CALC, {"kind": x.kind},
                          "Pick a perpetual or an option.", ""),
                     f"Tripwire doesn't check {sym} yet, so it can't approve this order.",
                     "Not GO because nothing was checked.", "market type not checked")
        if x.kind in TOKENIZED:
            tokenized_card(x)
        unusual_card(x)
    return _finish(x, out or {}, what_if)


# ============================================================================================== price
def _price(x) -> bool:
    lim, t = x.lim, x.ticker or {}
    mark = f_(t.get("mark_price"))
    rec = f_(t.get("received_at"))
    age = f_(x.market.get("ticker_age_s"))
    if age is None and rec is not None:
        age = x.now - rec
    tn = f_(x.market.get("testnet_mark"))
    gap = (tn - mark) / mark * 100 if (tn and mark) else None
    maths = {"mark_price": mark, "ticker_source": t.get("source"), "ticker_received_at": rec, "now": x.now,
             "age_s": age, "max_age_s": lim["max_age_s"], "testnet_mark": tn, "testnet_gap_pct": gap,
             "testnet_gap_limit_pct": lim["testnet_gap_pct"]}
    lim_txt = f"under {lim['max_age_s']:g} s old; testnet within {lim['testnet_gap_pct']:g}%"
    stale_alt, wait = "Not GO because nothing can be checked without a live price.", "Wait for a live price."
    if not x.ticker or not mark or mark <= 0:
        x.ck.add(Card("price", "Price freshness", FAIL, "no live data", lim_txt,
                      "Without a live price nothing else can be checked.", STOP, SRC_PROD, maths, wait, ""),
                 f"There is no live price for {x.sym}, so Tripwire can't check this order.", stale_alt, "no live price")
        return False
    x.mark = mark
    gap_txt = (f"; testnet {abs(gap):.2f}% {'higher' if gap > 0 else 'lower'}" if gap is not None
               else "; no testnet price for this market")
    formula = f"age = now − received = {age:.1f} s (limit {lim['max_age_s']:g} s)" if age is not None else "age unknown"
    if gap is not None:
        formula += f"; testnet gap = ({tn:g} − {mark:g}) ÷ {mark:g} = {gap:+.2f}% (limit {lim['testnet_gap_pct']:g}%)"
    if age is None or age > lim["max_age_s"]:
        val = f"{age:.1f} seconds old" if age is not None else "age unknown"
        x.ck.add(Card("price", "Price freshness", FAIL, val + gap_txt, lim_txt, "An old price can hide a sudden move.",
                      STOP, SRC_PROD, maths, wait, formula),
                 (f"The last price for {x.sym} is {age:.0f} seconds old; your limit is {lim['max_age_s']:g} seconds."
                  if age is not None else f"Tripwire can't tell how old the price for {x.sym} is."),
                 stale_alt, f"price {age:.0f} s old" if age is not None else "price age unknown")
        return False
    if gap is not None and abs(gap) > lim["testnet_gap_pct"] and not x.closing:
        x.ck.add(Card("price", "Price freshness", WARN, f"Updated {age:.1f} s ago{gap_txt}", lim_txt,
                      "Your test order fills at the testnet price, which differs from the real market.", ASK,
                      SRC_PROD + " + " + SRC_TEST, maths,
                      f"GO when the testnet is within {lim['testnet_gap_pct']:g}% of the real market (now {abs(gap):.1f}%).",
                      formula),
                 f"The testnet price is {abs(gap):.1f}% away from the real market, so your test fill may differ; "
                 f"your limit is {lim['testnet_gap_pct']:g}%.", _ALT_ASK, f"testnet price {abs(gap):.1f}% off")
    else:
        x.ck.add(Card("price", "Price freshness", PASS_, f"Updated {age:.1f} s ago{gap_txt}", lim_txt,
                      "A fresh price means the checks below use the market as it is now.", "", SRC_PROD, maths,
                      f"Would STOP if the price were older than {lim['max_age_s']:g} s.", formula))
    return True


# ============================================================================================== order
def _entry(x) -> tuple[float | None, str]:
    o, t = x.o, x.ticker
    if o["order_type"] == "limit" and o["limit_price"]:
        lp = o["limit_price"]
        q = f_(t.get("best_ask")) if x.long else f_(t.get("best_bid"))
        if q and (lp >= q if x.long else lp <= q):          # marketable: fills now at the book, your limit caps it
            fill, _ = fill_price(levels(x.market.get("orderbook"), o["side"]), max(o["size"], 1), q, x.mark)
            return (min(lp, fill) if x.long else max(lp, fill)), "fills now at the book (your limit caps the price)"
        return lp, "your limit price"
    if o["order_type"] == "stop_limit":
        return o["limit_price"], "your limit price"
    if o["order_type"] == "stop_market":
        if not o["trigger_price"]:
            return None, "no trigger price"
        s = x.lim["stop_slip_pct"] / 100
        return o["trigger_price"] * (1 + s if x.long else 1 - s), f"your trigger price + {x.lim['stop_slip_pct']:g}% slippage"
    q = f_(t.get("best_ask")) if x.long else f_(t.get("best_bid"))
    return fill_price(levels(x.market.get("orderbook"), o["side"]), max(x.o["size"], 1), q, x.mark)


def _order(x, E: float | None) -> None:
    """Typed prices: missing, impossible, post-only crossing (STOP); far from the market (ASK YOU); fill chance."""
    o, lim, mark = x.o, x.lim, x.mark
    ot, side = o["order_type"], o["side"]
    bid, ask = f_(x.ticker.get("best_bid")), f_(x.ticker.get("best_ask"))
    lp = o["limit_price"]
    x.crossing = bool(lp) and ot in ("limit", "stop_limit") and (lp >= (ask or mark) if x.long else lp <= (bid or mark))
    maths = {"order_type": ot, "entry_price": E, "mark_price": mark, "best_bid": bid, "best_ask": ask,
             "limit_price": lp, "trigger_price": o["trigger_price"], "stop_loss": o["stop_loss"],
             "take_profit": o["take_profit"], "post_only": o["post_only"], "time_in_force": o["time_in_force"]}
    lim_txt = f"typed prices within {lim['price_far_pct']:g}% of the market"
    rej = "Not GO because Delta would reject it."

    def stop(val, why_not, say, short, fixable=False):
        x.ck.add(Card("order", "Your order", FAIL, val, lim_txt, "Delta would reject or cancel this order.", STOP,
                      SRC_CALC, maths, why_not, ""), say, rej, short)
        x.unfixable = x.unfixable or not fixable

    below, above = ("below", "above") if x.long else ("above", "below")
    if ot in ("limit", "stop_limit") and not lp:
        return stop("no limit price", "Enter a limit price.", "This limit order has no limit price.", "no limit price")
    if ot.startswith("stop_") and not o["trigger_price"]:
        return stop("no trigger price", "Enter a trigger price.", "This stop order has no trigger price.",
                    "no trigger price")
    if o["post_only"] and (ot != "limit" or o["time_in_force"] != "gtc"):
        return stop("post-only on an order that can't rest", "Use a limit order with GTC, or turn off post-only.",
                    "Post-only works only on a limit order that rests in the book (GTC).", "post-only not allowed")
    if o["post_only"] and x.crossing:
        q = ask if x.long else bid
        return stop(f"post-only {side} at {price_txt(lp)} would trade at once against {price_txt(q)}",
                    f"{'Lower your buy' if x.long else 'Raise your sell'} price {below} {price_txt(q)}, or turn off post-only.",
                    f"Your post-only {side} at {price_txt(lp)} crosses the best {'ask' if x.long else 'bid'} "
                    f"{price_txt(q)}, so Delta would cancel it.", "post-only would cross")
    if not x.closing and E:
        S, T = o["stop_loss"], o["take_profit"]
        if S and (S >= E if x.long else S <= E):
            return stop(f"stop {price_txt(S)} is {above} your entry {price_txt(E)}",
                        f"Put the stop {below} your entry for a {side}.",
                        f"Your stop at {price_txt(S)} is on the wrong side of your entry {price_txt(E)}; it would fire at once.",
                        "stop on the wrong side", fixable=True)
        if T and (T <= E if x.long else T >= E):
            return stop(f"target {price_txt(T)} is {below} your entry {price_txt(E)}",
                        f"Put the target {above} your entry for a {side}.",
                        f"Your target at {price_txt(T)} is on the wrong side of your entry {price_txt(E)}.",
                        "target on the wrong side", fixable=True)
    tp_ = o["trigger_price"]
    if ot == "stop_limit" and lp and tp_ and (lp < tp_ * (1 - lim["price_far_pct"] / 100) if x.long
                                               else lp > tp_ * (1 + lim["price_far_pct"] / 100)):
        x.ck.add(Card("order", "Your order", WARN, f"limit {price_txt(lp)} is {abs(lp - tp_) / tp_ * 100:.1f}% "
                      f"{'below' if x.long else 'above'} your trigger {price_txt(tp_)}", lim_txt,
                      "Once triggered, the price may already be past your limit, so it may never fill.", ASK,
                      SRC_CALC, maths, f"Put the limit within {lim['price_far_pct']:g}% of the trigger, or use SL-M.",
                      f"|{lp:g} − {tp_:g}| ÷ {tp_:g} = {abs(lp - tp_) / tp_ * 100:.1f}%"),
                 f"Your limit {price_txt(lp)} is far from your trigger {price_txt(tp_)}, so the order may never fill "
                 f"after it triggers.", None, "limit far from trigger")
    typed = [(n, p) for n, p in (("limit", lp), ("trigger", o["trigger_price"])) if p]
    far = [(n, p, (p - mark) / mark * 100) for n, p in typed if abs(p - mark) / mark * 100 > lim["price_far_pct"]]
    if far:
        n, p, d = far[0]
        x.ck.add(Card("order", "Your order", WARN, f"{n} price {price_txt(p)} is {abs(d):.1f}% "
                      f"{'above' if d > 0 else 'below'} the market", lim_txt,
                      "A price this far from the market is often a typo.", ASK, SRC_CALC, maths,
                      f"Did you mean about {price_txt(mark)}? GO within {lim['price_far_pct']:g}%.",
                      f"|{p:g} − {mark:g}| ÷ {mark:g} = {abs(d):.1f}% (limit {lim['price_far_pct']:g}%)"),
                 f"Your {n} price {price_txt(p)} is {abs(d):.1f}% from the market {price_txt(mark)}; "
                 f"your limit is {lim['price_far_pct']:g}%.", _ALT_ASK, f"{n} price {abs(d):.1f}% from market")
        return
    formula = ""
    if ot == "market":
        val = f"market {side}: fills now at about {price_txt(E)}"
    elif ot == "limit" and not x.crossing:
        d = abs(lp - mark) / mark * 100
        val = f"limit {side} at {price_txt(lp)}, {d:.1f}% {'below' if lp < mark else 'above'} the market; waits to fill"
        if x.sig_T and x.product.get("kind") != "option":
            pf = rk.p_fill(mark, lp, x.sig_T, x.long)
            x.extra["p_fill"] = pf
            maths["p_fill"] = pf
            val += f"; chance it fills within a day ≈ {pf * 100:.0f}%"
            formula = (f"chance of fill = 2 × (1 − Φ(|ln({mark:g} ÷ {lp:g})| ÷ (k × {x.sig_T * 100:.2f}%))) "
                       f"= {pf * 100:.0f}% (no-drift random walk, k = fat-tail factor)")
    elif ot == "limit":
        val = f"limit {side} at {price_txt(lp)}: crosses the market, fills now at your price or better"
    else:
        tp = o["trigger_price"]
        val = f"waits until the price touches {price_txt(tp)} ({abs(tp - mark) / mark * 100:.1f}% away), then " + \
              ("buys" if x.long else "sells") + (" at market" if ot == "stop_market" else f" with limit {price_txt(lp)}")
    x.ck.add(Card("order", "Your order", PASS_, val, lim_txt, "Every price you typed is valid and near the market.", "",
                  SRC_CALC, maths, f"Would ASK YOU if a typed price were more than {lim['price_far_pct']:g}% from the market.",
                  formula))


# =========================================================================================== perpetual
def _perp(x) -> dict:
    o, lim, p = x.o, x.lim, x.product
    cv = f_(p.get("contract_value"))
    if not cv:
        raise ValueError(f"{x.sym}: product has no contract_value")
    mark, opn, red, eq = x.mark, x.opn, x.red, x.eq
    mm = (f_(p.get("maintenance_margin_pct")) or 0.0) / 100
    im = f_(p.get("initial_margin_pct"))
    tick = f_(p.get("tick_size"))
    taker = f_(p.get("taker_fee")) or 0.0
    maker = f_(p.get("maker_fee"))
    maker = taker if maker is None else maker
    lev, slip, b, q = o["leverage"], lim["stop_slip_pct"], lim["liq_buffer_pct"], lim["liq_prob_max_pct"]
    cross = (x.account.get("margin_mode") or "cross") == "cross" and x.acc_ok
    E, ebasis = _entry(x)
    _order(x, E)
    if E is None:
        return {}
    f_in = maker if (o["post_only"] or (o["order_type"] == "limit" and not x.crossing)) else taker
    f_out = taker
    max_lev = 100 / im if im else 100.0
    mln = f_(p.get("max_leverage_notional"))
    if mln and opn * cv * E > mln:          # Delta asks for more margin above this position value
        max_lev = max(1.0, max_lev * mln / (opn * cv * E))
    max_lev = float(math.floor(max_lev + 1e-9))
    S = o["stop_loss"] if o["stop_loss"] and (o["stop_loss"] < E if x.long else o["stop_loss"] > E) else None
    T = o["take_profit"] if o["take_profit"] and (o["take_profit"] > E if x.long else o["take_profit"] < E) else None
    R = eq * lim["risk_pct"] / 100 if x.acc_ok else None
    sig = x.sig_T
    S_sug = rk.snap(E * (1 - sig) if x.long else E * (1 + sig), tick) if (sig and not x.closing) else None
    x.extra["suggested_stop"] = S_sug if not S else None

    same = [q_ for q_ in x.positions if q_.get("symbol") == x.sym]
    p0 = same[0] if same else {}
    base_abs = abs(x.pos) - red
    others = sum(abs(f_(q_.get("notional_usd")) if f_(q_.get("notional_usd")) is not None else
                     abs(f_(q_.get("size")) or 0) * (f_(q_.get("contract_value")) or 0) * (f_(q_.get("mark_price")) or 0))
                 for q_ in x.positions if q_.get("symbol") != x.sym)

    def liq_for(n: int, L: float) -> float | None:
        """Liquidation of the position after opening n contracts at leverage L (adds combine with the old one)."""
        q_old = base_abs * cv if n else 0.0
        e_old = f_(p0.get("entry_price")) or mark
        m_old = (f_(p0.get("margin_usd")) * base_abs / abs(x.pos)) if (q_old and f_(p0.get("margin_usd"))) \
            else q_old * e_old / L
        qty = q_old + n * cv
        if qty <= 0:
            return None
        avg = (q_old * e_old + n * cv * E) / qty
        if cross:
            liq = rk.liq_price_cross(avg, qty, eq, mm * (qty * avg + others), x.long)
        else:
            margin = m_old + n * cv * E / L
            liq = avg - (margin - mm * qty * avg) / qty if x.long else avg + (margin - mm * qty * avg) / qty
        return liq if liq and liq > 0 else None

    def p_liq(liq: float | None) -> float | None:
        if liq is None:
            return 0.0
        if (liq >= E) if x.long else (liq <= E):
            return 1.0
        return rk.p_liquidation(E, liq, sig) if sig else None

    def risk_of(stop, L):
        return rk.risk_per_contract(E, cv, f_in, f_out, stop=stop, slip_pct=slip, lev=L, sig_T=sig, cross=cross)

    ri = risk_of(S, lev)
    r = ri["r"]
    risk_usd = opn * r
    share = risk_usd / eq * 100 if x.acc_ok else None
    if x.closing:
        liq = f_(p0.get("liquidation_price")) if x.pos + (o["size"] if x.long else -o["size"]) != 0 else None
        pl = None
    else:
        liq = liq_for(opn, lev)
        pl = p_liq(liq)
    x.extra["p_liquidation"] = pl
    liq_long = (x.pos > 0) if x.closing else x.long          # direction of the position that can be liquidated
    dist = ((mark - liq) / mark * 100 if liq_long else (liq - mark) / mark * 100) if liq else None
    common = {"entry_price": E, "entry_basis": ebasis, "mark_price": mark, "contract_value": cv, "leverage": lev,
              "max_leverage": max_lev, "maintenance_margin_pct": mm * 100, "fee_in": f_in, "fee_out": f_out,
              "margin_mode": "cross" if cross else "isolated", "sigma_daily_pct": sig * 100 if sig else None}

    # ---- size: money at risk against the budget ---------------------------------------------------
    lim_r = f"{lim['risk_pct']:g}% of your money" + (f" ({amount(R, x.usd_inr)})" if R else "")
    smaths = {**common, **{k: v for k, v in ri.items() if k != "formula"}, "risk_per_contract_usd": r,
              "new_contracts": opn, "risk_usd": risk_usd, "equity_usd": eq, "budget_usd": R}
    rf = (f"{opn} × {money(r, None)} = {money(risk_usd, None)} at risk"
          + (f"; budget {lim['risk_pct']:g}% × {money(eq, None)} = {money(R, None)}" if R else ""))
    how = f"Risk per contract = {ri['formula']}. Money at risk = contracts × that."
    n_fit = rk.fit_size(R, r) if R else 0
    if S:
        basis = f"{amount(risk_usd, x.usd_inr)} lost if {x.u} {'falls' if x.long else 'rises'} to your stop at {price_txt(S)}"
    elif ri["basis"] == "bad_day":
        basis = (f"{amount(risk_usd, x.usd_inr)} lost if {x.u} {'falls' if x.long else 'rises'} "
                 f"{ri['bad_day_move_pct']:.1f}% (a bad day: 3 × the typical daily move)")
    else:
        basis = f"{amount(risk_usd, x.usd_inr)} lost if you are liquidated (the whole margin)"
    if not x.acc_ok and not x.closing:
        x.ck.add(Card("size", "Money at risk", FAIL, f"{money(r, x.usd_inr)} per contract; your balance is unknown",
                      lim_r, "Can't size the order without your balance.", STOP, SRC_TEST,
                      {**smaths, "account_error": x.account.get("error")}, "Fix the account connection.", rf),
                 "Tripwire can't read your testnet account, so it can't size this order safely.",
                 "Not GO because the order can't be sized without your balance.", "balance unreadable")
        x.unfixable = True
    elif x.closing:
        x.ck.add(Card("size", "Money at risk", PASS_, "closes or shrinks a position: adds no new risk", lim_r,
                      "Closing a position lowers the money at risk.", "", SRC_CALC, smaths, "It lowers your risk.", ""))
    else:
        smaths["contracts_that_fit"] = n_fit
        rf += f"; fits floor({money(R, None)} ÷ {money(r, None)}) = {n_fit}"
        val = f"{money(risk_usd, x.usd_inr)} at risk = {pct(share)} of your money"
        say = f"This order risks {amount(risk_usd, x.usd_inr)}, {pct(share)} of your money; your limit is {lim['risk_pct']:g}%."
        why = "Stops one trade from taking a big bite out of your money."

        def budget_stop(n):
            s2 = rk.stop_for_budget(E, cv, n, R, f_in, f_out, slip, x.long)
            if s2 is None or not tick:
                return s2 if s2 and (s2 < E if x.long else s2 > E) else None
            s2 = math.ceil(s2 / tick) * tick if x.long else math.floor(s2 / tick) * tick
            return round(s2, 10) if (s2 < E if x.long else s2 > E) else None
        if risk_usd <= R + 1e-9:
            x.ck.add(Card("size", "Money at risk", PASS_, val, lim_r, why, "", SRC_CALC, smaths,
                          f"You're at {risk_usd / R * 100:.0f}% of your limit; {red + n_fit + 1} contracts would REDUCE.",
                          rf), say, None, f"risks {pct(share)} of your money")
        elif n_fit >= 1:
            s2 = budget_stop(opn)
            x.ck.add(Card("size", "Money at risk", FAIL, val, lim_r, why + " This order is over it.", REDUCE, SRC_CALC,
                          smaths, f"GO at ≤ {red + n_fit} contracts" + (f", or all {opn} with a stop at {price_txt(s2)}." if s2 else "."),
                          rf), say, f"Not STOP because {red + n_fit} contracts fit your limit.",
                     f"risks {pct(share)} of your money")
        else:
            s1 = budget_stop(1)
            x.ck.add(Card("size", "Money at risk", FAIL, val, lim_r, "Even one contract risks more than your limit.",
                          ASK, SRC_CALC, smaths,
                          f"Even 1 contract risks {pct(r / eq * 100)} > your {lim['risk_pct']:g}%"
                          + (f"; a stop at {price_txt(s1)} would fit." if s1 else "."), rf),
                     (f"This order risks {amount(risk_usd, x.usd_inr)} ({pct(share)}); even one contract risks "
                      f"{amount(r, x.usd_inr)}, {pct(r / eq * 100)} of your money; your limit is {lim['risk_pct']:g}%."
                      if opn > 1 else
                      f"Even one contract risks {amount(r, x.usd_inr)}, {pct(r / eq * 100)} of your money; "
                      f"your limit is {lim['risk_pct']:g}%."), _ALT_ASK, "one contract over your limit")

    # ---- liquidation: Delta's maximum, R1 (stop before liquidation), R2 (no stop: chance of touching) -------------
    lmaths = {**common, "liquidation_price": liq, "distance_pct": dist, "p_liquidation": pl, "limit_prob_pct": q,
              "buffer_pct": b, "stop_loss": S}
    lim_l = f"at most {max_lev:g}× on Delta; no stop: chance of liquidation within a day ≤ {q:g}%"
    liq_line = f"liquidation at {price_txt(liq)}, {dist:.1f}% away" if liq else "no liquidation price within reach"
    L1 = rk.max_lev_for_stop(E, S, mm, b) if S else None
    L2 = (rk.max_lev_for_prob(E, mm, sig, q / 100, x.long, max_lev) if (sig and not cross and not x.closing) else None)
    why_l = "Liquidation closes your position and keeps your margin."
    if x.closing:
        x.ck.add(Card("liquidation", "Liquidation", PASS_, liq_line if liq else "position closed", lim_l,
                      "Shrinking a position never brings liquidation closer.", "", SRC_CALC, lmaths,
                      "It lowers your risk.", ""))
    elif lev > max_lev:
        x.ck.add(Card("liquidation", "Liquidation", FAIL, f"{lev_txt(lev)} asked; Delta allows at most {lev_txt(max_lev)}",
                      lim_l, "Delta would refuse this leverage.", STOP, SRC_PROD, lmaths, f"Use ≤ {max_lev:g}×.",
                      f"Delta maximum = 100 ÷ initial margin {im:g}% = {100 / im:g}×" if im else ""),
                 f"Delta allows at most {max_lev:g}× leverage on {x.sym}; you asked for {lev:g}×.",
                 "Not GO because Delta would reject it.", f"leverage above Delta's {max_lev:g}×")
        x.extra["unfillable"] = True
    elif S and liq and not rk.stop_before_liq(S, liq, b, x.long):
        edge = liq * (1 + b / 100) if x.long else liq * (1 - b / 100)
        x.ck.add(Card("liquidation", "Liquidation", FAIL, f"{liq_line}; your stop at {price_txt(S)} is past it", lim_l,
                      "You would be liquidated before your stop could fire.", STOP, SRC_CALC, lmaths,
                      f"Use ≤ {L1}×, or keep the stop {'above' if x.long else 'below'} {price_txt(edge)}.",
                      f"safe leverage = 1 ÷ (|E − S| ÷ E + maintenance + buffer) = 1 ÷ ({abs(E - S) / E:.4f} + "
                      f"{mm:.4f} + {b / 100:.4f}) = {L1}×"),
                 f"At {lev:g}× you would be liquidated at {price_txt(liq)}, before your stop at {price_txt(S)} fires.",
                 "Not GO because the stop could never protect you.", "liquidation before your stop")
    elif S:
        x.ck.add(Card("liquidation", "Liquidation", PASS_, f"{liq_line}; your stop fires first", lim_l, why_l, "",
                      SRC_CALC, lmaths, f"Above {L1}× liquidation would come before your stop (STOP).",
                      f"safe leverage = 1 ÷ ({abs(E - S) / E:.4f} + {mm:.4f} + {b / 100:.4f}) = {L1}×; you use {lev:g}×"))
    elif pl is None:
        x.ck.add(Card("liquidation", "Liquidation", WARN, f"{liq_line}; no price history to measure the chance", lim_l,
                      "Without a stop or price history Tripwire can't size the danger.", ASK, SRC_CALC, lmaths,
                      "Add a stop.", ""),
                 "There is no stop and not enough price history to measure the chance of liquidation.", _ALT_ASK,
                 "no stop, no history")
    else:
        pf = (f"chance = 2 × (1 − Φ(ln(E ÷ L) ÷ (k × σ))) = 2 × (1 − Φ({abs(math.log(E / liq)):.4f} ÷ "
              f"({rk.fat_tail_k(abs(math.log(E / liq)), sig):.2f} × {sig:.4f}))) = {pl * 100:.2f}%"
              if (liq and sig and 0 < pl < 1) else f"chance = {pl * 100:.2f}%")
        val = f"{liq_line}; chance of touching it within a day {pl * 100:.1f}%"
        lev_fix = None
        if liq and pl >= 1.0:
            x.ck.add(Card("liquidation", "Liquidation", FAIL, f"liquidation at {price_txt(liq)} is already past your "
                          f"entry {price_txt(E)}", lim_l, "Delta would liquidate it the moment it filled.", STOP,
                          SRC_CALC, lmaths, (f"GO at ≤ {L2}×." if L2 else "Use fewer contracts or less leverage."),
                          ""), f"This order would be liquidated the moment it filled (liquidation {price_txt(liq)}).",
                     None, "liquidated on opening")
            x.extra["unfillable"] = True
        elif pl > q / 100:
            if cross:
                n2 = largest(lambda n: (p_liq(liq_for(n, lev)) or 0) <= q / 100, opn)
                lev_fix = f"GO at ≤ {red + n2} contracts"
            elif L2:
                lev_fix = (f"GO at ≤ {L2}× (chance {p_liq(liq_for(opn, L2)) * 100:.1f}% ≤ your {q:g}%)")
            fix = " or ".join(filter(None, [lev_fix, f"with a stop at {price_txt(S_sug)}" if S_sug else "add a stop"]))
            x.ck.add(Card("liquidation", "Liquidation", FAIL, val, lim_l,
                          "With no stop, a normal day could liquidate you.", ASK, SRC_CALC, lmaths, fix + ".", pf),
                     f"With no stop there is a {pl * 100:.1f}% chance of being liquidated within a day; "
                     f"your limit is {q:g}%.", "Not STOP because a stop or lower leverage fixes it.",
                     f"{pl * 100:.1f}% chance of liquidation")
        else:
            x.ck.add(Card("liquidation", "Liquidation", PASS_, val, lim_l, why_l, "", SRC_CALC, lmaths,
                          (f"ASK YOU above {L2}× (chance over your {q:g}%)." if L2 else
                           f"ASK YOU if the chance passed your {q:g}%.") +
                          (f" A stop at {price_txt(S_sug)} would cap the loss." if S_sug else ""), pf))

    # ---- all positions together: total leverage --------------------------------------------------------
    n_max_total = None
    if x.acc_ok:
        mx = lim["max_total_leverage"]
        after = x.pos + (o["size"] if x.long else -o["size"])
        tot = (others + abs(after) * cv * mark) / eq
        allowed = int(math.floor(max(mx * eq - others, 0) / (cv * mark) + 1e-9))
        n_max_total = max(allowed - abs(x.pos) if (x.pos == 0 or (x.pos > 0) == x.long) else abs(x.pos) + allowed, 0)
        pm = {"other_positions_value_usd": others, "this_market_after_usd": abs(after) * cv * mark, "equity_usd": eq,
              "times_your_money": tot, "limit": mx, "largest_size_within_limit": n_max_total}
        pf = (f"({money(others, None)} + {abs(after)} × {cv:g} × {mark:,.2f}) ÷ {money(eq, None)} = {tot:.2f}× "
              f"(limit {mx:g}×)")
        val = f"all open positions after this order = {tot:.2f}× your money"
        lim_p = f"up to {mx:g}× your money"
        if x.closing or tot <= mx + 1e-9:
            x.ck.add(Card("portfolio", "All your positions together", PASS_, val, lim_p,
                          "Your trades together stay within what your money can carry.", "", SRC_CALC + " + " + SRC_TEST,
                          pm, "It lowers your risk." if x.closing else f"{n_max_total + 1} contracts would ASK YOU.", pf))
        else:
            x.ck.add(Card("portfolio", "All your positions together", WARN, val, lim_p,
                          "All your trades together would be large for your money.", ASK, SRC_CALC + " + " + SRC_TEST, pm,
                          f"GO at ≤ {n_max_total} contracts." if n_max_total > red else
                          "Close other positions first: even one more contract goes over.", pf),
                     f"With this order all your positions together would be {tot:.1f}× your money; "
                     f"your limit is {mx:g}×.", _ALT_ASK, f"all positions {tot:.1f}× your money")

    # ---- reward (information) -------------------------------------------------------------------------
    if S and T and not x.closing:
        rw = rk.reward(E, S, T, cv, f_in, f_out, r)
        x.extra["reward"] = {k: rw[k] for k in ("rr", "breakeven_win_pct", "p_target_first_no_edge",
                                                "ev_per_contract_no_edge")}
        rr, be = rw["rr"] or 0.0, rw["breakeven_win_pct"]
        x.ck.add(Card("reward", "Reward against risk", WARN if rr < 1 else INFO,
                      f"win {money(rw['gain_per_contract'] * opn, x.usd_inr)} at {price_txt(T)} or lose "
                      f"{money(risk_usd, x.usd_inr)} at {price_txt(S)}: {rr:.1f}× the risk"
                      + (f"; you must be right {be:.0f}% of the time to break even" if be else ""),
                      "for information", "Below 1× you win less than you risk.", "", SRC_CALC,
                      {**rw, "formula": None}, _INFO_ONLY,
                      f"RR = (|{T:g} − {E:g}| × {cv:g} − fees) ÷ {r:.4f} = {rr:.2f}; break-even = 1 ÷ (1 + RR)"
                      + (f" = {be:.0f}%" if be else "")))

    # ---- safer order, before/after ------------------------------------------------------------------------
    safer = None
    if x.acc_ok and not x.closing and not x.unfixable and opn > 0:
        S2 = S or S_sug
        if not S and R and (not S_sug or rk.fit_size(R, risk_of(S_sug, lev)["r"]) < 1):
            s1 = rk.stop_for_budget(E, cv, 1, R, f_in, f_out, slip, x.long)
            if s1 and tick:
                s1 = math.ceil(s1 / tick) * tick if x.long else math.floor(s1 / tick) * tick
            S2 = s1 if s1 and (s1 < E if x.long else s1 > E) else S_sug
        Ls = min(lev, max_lev)
        if S2 and not cross:
            Ls = min(Ls, rk.max_lev_for_stop(E, S2, mm, b))
        elif not S2 and L2:
            Ls = min(Ls, L2)
        r2 = risk_of(S2, Ls)["r"]
        n2 = min(opn, rk.fit_size(R, r2), max((n_max_total or 0) - red, 0) if n_max_total is not None else opn)
        if n2 >= 1 and (red + n2, Ls, S2) != (o["size"], lev, S):
            liq2 = liq_for(n2, Ls)
            d2 = ((mark - liq2) / mark * 100 if x.long else (liq2 - mark) / mark * 100) if liq2 else None
            parts = [n_txt(red + n2)] + ([f"at {lev_txt(Ls)}"] if Ls != lev else []) + \
                    ([f"with a stop at {price_txt(S2)}"] if S2 != S else [])
            safer = {**{k: v for k, v in o.items() if k != "what_if_drop_pct"}, "symbol": x.sym, "size": red + n2,
                     "leverage": Ls, "stop_loss": S2, "take_profit": T, "risk_usd": n2 * r2,
                     "share_pct": n2 * r2 / eq * 100, "liquidation_price": liq2,
                     "sentence": f"Trade {' '.join(parts)} instead: it risks {amount(n2 * r2, x.usd_inr)} "
                                 f"({pct(n2 * r2 / eq * 100)} of your money)"
                                 + (f" and liquidation is {d2:.1f}% away." if d2 else ".")}
    run = lambda size, L, risk_, liq_, stop_: [pos_txt(size, cv, p), money(risk_, x.usd_inr),
                                               pct(risk_ / eq * 100) if x.acc_ok else "unknown",
                                               liq_txt(liq_, mark, x.long), lev_txt(L), price_txt(stop_) if stop_ else "none"]
    after = x.pos + (o["size"] if x.long else -o["size"]) if x.acc_ok else (o["size"] if x.long else -o["size"])
    cols = {"Before": [pos_txt(x.pos, cv, p), money(0.0, x.usd_inr), pct(0.0) if x.acc_ok else "unknown",
                       liq_txt(f_(p0.get("liquidation_price")), mark, x.pos > 0) if x.pos else "no position",
                       "no position" if not x.pos else "as set on Delta", "none"],
            "After your order": run(after, lev, risk_usd, liq, S)}
    if x.closing:
        cols["After your order"][3] = liq_txt(liq, mark, after > 0)
    if safer:
        cols["Safer order"] = run(x.pos + (safer["size"] if x.long else -safer["size"]), safer["leverage"],
                                  safer["risk_usd"], safer["liquidation_price"], safer["stop_loss"])
    return {"risk": {"money_at_risk_usd": risk_usd, "money_at_risk_inr": risk_usd * x.usd_inr if x.usd_inr else None,
                     "share_pct": share, "limit_pct": lim["risk_pct"], "budget_usd": R, "per_contract_usd": r,
                     "how": how, "basis": "This order adds no new risk." if x.closing else basis},
            "liquidation": ({"price": round(liq, 2), "distance_pct": round(dist, 1) if dist is not None else None,
                             "p_liquidation_pct": pl * 100 if pl is not None else None, "limit_pct": q}
                            if liq else None),
            "safer": safer, "columns": cols, "entry": E}


# ============================================================================================= option
def _option(x) -> dict:
    o, p = x.o, x.product
    cv = f_(p.get("contract_value")) or 0.0
    E, ebasis = _entry(x)
    if o["order_type"] == "market":
        E = (f_(x.ticker.get("best_ask")) if x.long else f_(x.ticker.get("best_bid"))) or x.mark
    _order(x, E)
    risk_usd, basis, safer = 0.0, "This order adds no new risk.", None
    lim_r = f"{x.lim['risk_pct']:g}% of your money"
    if not x.acc_ok and not x.closing:
        if x.long:
            val = f"costs {money((E or x.mark) * cv * x.opn, x.usd_inr)}; your balance is unknown"
        elif p.get("option_type") == "put" and f_(p.get("strike")):
            ml = max(f_(p["strike"]) * cv * x.opn - (E or x.mark) * cv * x.opn, 0.0)
            val = f"could lose up to {money(ml, x.usd_inr)}; your balance is unknown"
        else:
            val = "no upper limit on loss; your balance is unknown"
        x.ck.add(Card("size", "What you can lose", FAIL, val, lim_r, "Can't size the order without your balance.", STOP,
                      SRC_TEST, {"account_error": x.account.get("error")}, "Fix the account connection.", ""),
                 "Tripwire can't read your testnet account, so it can't size this order safely.",
                 "Not GO because the order can't be sized without your balance.", "balance unreadable")
        x.unfixable = True
        risk_usd = None
    elif x.closing:
        x.ck.add(Card("size", "What you can lose", PASS_, "this order closes or shrinks a position", lim_r,
                      "Closing lowers what you can lose.", "", SRC_CALC, {"position_before": x.pos},
                      "It lowers your risk.", ""))
    elif E is not None:
        items, s = option_checks(o, E, p, x.ticker, x.positions, x.eq, x.lim, x.now, x.usd_inr, x.red, x.opn)
        for it in items:
            x.ck.add(*it)
        risk_usd, basis = s["risk_usd"], s["basis"]
        if x.long and s["fit"] is not None and 1 <= s["fit"] < x.opn and not x.unfixable:
            n = s["fit"]
            new = n * s["per_contract_usd"]
            safer = {**{k: v for k, v in o.items() if k != "what_if_drop_pct"}, "symbol": x.sym, "size": x.red + n,
                     "leverage": 1.0, "risk_usd": new, "share_pct": new / x.eq * 100,
                     "sentence": f"Buy {n_txt(x.red + n)} instead: it costs {amount(new, x.usd_inr)} "
                                 f"({pct(new / x.eq * 100)} of your money)."}
    share = risk_usd / x.eq * 100 if (x.acc_ok and risk_usd is not None) else None
    signed = o["size"] if x.long else -o["size"]

    def col(size, risk_):
        return [pos_txt(size, cv, p), money(risk_, x.usd_inr) if risk_ is not None else "no upper limit",
                pct(risk_ / x.eq * 100) if (x.acc_ok and risk_ is not None) else "unknown",
                "none (bought option)" if size > 0 else "not estimated" if size < 0 else "no position", "not used", "none"]
    cols = {"Before": col(x.pos, 0.0), "After your order": col(x.pos + signed, risk_usd)}
    if safer:
        cols["Safer order"] = col(x.pos + safer["size"], safer["risk_usd"])
    how = ("Buying an option: the most you can lose is the price you pay (price × contract size × contracts). "
           "Selling: a put can lose up to strike × contract size × contracts minus what you collect; a call has "
           "no upper limit.")
    return {"risk": {"money_at_risk_usd": risk_usd,
                     "money_at_risk_inr": risk_usd * x.usd_inr if (risk_usd is not None and x.usd_inr) else None,
                     "share_pct": share, "limit_pct": x.lim["risk_pct"], "how": how, "basis": basis,
                     "budget_usd": x.eq * x.lim["risk_pct"] / 100 if x.acc_ok else None},
            "liquidation": None, "safer": safer, "columns": cols, "entry": E}


# ============================================================================================= finish
def _finish(x, res: dict, what_if: dict | None) -> dict:
    items = sorted(x.ck, key=lambda it: (-RANK[_eff(it[0])], _ORDER.index(it[0].key) if it[0].key in _ORDER else 99))
    verdict = _eff(items[0][0]) if items else GO
    price_ok = not any(c.key == "price" and c.effect == STOP for c, *_ in items)
    if x.closing and price_ok and verdict != STOP:
        verdict = GO
    bad = [it for it in items if _eff(it[0]) != GO]
    if verdict == GO:
        go_say = next((say for c, say, *_ in items if c.key == "size" and say), None)
        sentence = ("This order closes or shrinks your position, so it lowers your risk." if x.closing
                    else go_say or "Every check is within your limits.")
        short = "closes or shrinks a position" if x.closing else next(
            (s for c, say, a, s in items if c.key == "size" and s), "within your limits")
        reasons = []
    else:
        c0, say, alt, short = bad[0]
        sentence = say or c0.why
        reasons = list(dict.fromkeys(say or c.why for c, say, *_ in bad))
        short = short or c0.title.lower()
    cards = []
    for c, *_ in sorted(items, key=lambda it: ({"fail": 0, "warn": 1, "info": 2, "pass": 3}.get(it[0].status, 9))):
        d = c.to_dict()
        d["maths"] = tidy(c.maths, x.now)
        cards.append(d)
    cols = res.get("columns")
    comparison = before_after = None
    if cols:
        labels = ["Size", "Money at risk", "Share of your money", "Liquidation", "Leverage", "Stop-loss"]
        comparison = {"columns": list(cols), "rows": [{"label": lab, "values": [v[i] for v in cols.values()]}
                                                      for i, lab in enumerate(labels)]}
        before_after = [{"label": lab, "before": cols["Before"][i], "after": cols["After your order"][i]}
                        for i, lab in enumerate(labels)]
    if what_if is not None:
        what_if = {**what_if, "maths": tidy(what_if.get("maths") or {}, x.now)}
        blocked = "simulation: never sent"
    else:
        blocked = short if verdict == STOP else None
    risk = res.get("risk") or {"money_at_risk_usd": None, "money_at_risk_inr": None, "share_pct": None,
                               "limit_pct": x.lim["risk_pct"], "how": "no live price: nothing can be computed",
                               "basis": "no live price, so nothing can be computed"}
    order_out = {**x.o, "symbol": x.sym, "entry_price": res.get("entry")}
    return {"verdict": verdict, "sentence": sentence, "reasons": reasons, "reason_short": short,
            "risk": risk, "liquidation": res.get("liquidation"), "cards": cards,
            "safer": res.get("safer") if verdict != GO else None,
            "comparison": comparison, "before_after": before_after, "what_if": what_if,
            "can_place": verdict != STOP and what_if is None, "blocked_reason": blocked, "closing": bool(x.closing),
            "limits": x.lim, "limit_help": LIMIT_HELP, "order": order_out, "reward": x.extra["reward"],
            "p_fill": x.extra["p_fill"], "p_liquidation": x.extra["p_liquidation"],
            "suggested_stop": x.extra["suggested_stop"], "sigma_daily_pct": x.extra.get("sigma_daily_pct"),
            "fillable": not (x.extra.get("unfillable") or any(c.effect == STOP and c.key in ("order", "margin")
                                                               for c, *_ in items)),
            "margin_mode": (x.account.get("margin_mode") or "cross") if x.acc_ok else None}
