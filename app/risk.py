"""Tripwire v5 risk maths. Pure, closed form, no thresholds: every function returns numbers and the formula used.

See docs/CONTRACT_V5.md. All prices in USD, sizes in contracts, cv = contract value (underlying per contract).
"""
from __future__ import annotations

import math
from statistics import NormalDist

_N = NormalDist()
HOURS_T = 24.0            # horizon for volatility and probabilities
BAD_DAY_K = 3.0           # a "bad day" = 3 sigma_T (Delta BTC/ETH: exceeded on ~2.3% of days; ML review)
EWMA_LAMBDA = 0.99        # half-life ~69 h


# ---------------------------------------------------------------------------------- volatility
def ewma_sigma_hourly(closes: list[float], lam: float = EWMA_LAMBDA) -> float | None:
    """EWMA standard deviation of hourly log returns (oldest first). None if fewer than 48 returns."""
    xs = [c for c in closes if c and c > 0]
    rets = [math.log(b / a) for a, b in zip(xs, xs[1:])]
    if len(rets) < 48:
        return None
    var = sum(r * r for r in rets[:24]) / 24          # seed with the first day
    for r in rets[24:]:
        var = lam * var + (1 - lam) * r * r
    return math.sqrt(var)


def sigma_T(sigma_h: float, hours: float = HOURS_T) -> float:
    return sigma_h * math.sqrt(hours)


# ---------------------------------------------------------------------------------- prices
def snap(price: float, tick: float | None) -> float:
    if not tick or tick <= 0:
        return price
    return round(round(price / tick) * tick, 10)


def liq_price_isolated(entry: float, lev: float, mm: float, long: bool) -> float:
    """Delta isolated-margin liquidation estimate (no penalty/tiers): entry·(1 ∓ 1/lev ± mm)."""
    return entry * (1 - 1 / lev + mm) if long else entry * (1 + 1 / lev - mm)


def liq_price_cross(entry: float, qty_cv: float, balance: float, maint_total: float, long: bool) -> float | None:
    """Account-level: the move that uses up (balance − total maintenance) on this position alone."""
    if qty_cv <= 0:
        return None
    room = (balance - maint_total) / qty_cv
    return entry - room if long else entry + room


# ---------------------------------------------------------------------------------- risk per contract
def risk_per_contract(entry: float, cv: float, f_in: float, f_out: float, *, stop: float | None = None,
                      slip_pct: float = 0.02, lev: float | None = None, sig_T: float | None = None,
                      cross: bool = False) -> dict:
    """Money lost per contract if the order goes wrong. With a stop: exact by the stop. Without: a bad day
    (3·σ_T move), capped at the margin on isolated margin; whole margin if no volatility is known."""
    fee_in = f_in * entry * cv
    if stop is not None:
        fee_out = f_out * stop * cv
        slip = slip_pct / 100 * stop * cv
        move = abs(entry - stop) * cv
        return {"r": move + fee_in + fee_out + slip, "move": move, "fee_in": fee_in, "fee_out": fee_out,
                "slippage": slip, "basis": "stop",
                "formula": "|entry − stop| × cv + entry fee + exit fee + stop slippage"}
    fee_out = f_out * entry * cv
    margin = entry * cv / lev if lev else entry * cv
    if sig_T is None:
        return {"r": margin + fee_in + fee_out, "move": margin, "fee_in": fee_in, "fee_out": fee_out,
                "slippage": 0.0, "basis": "margin",
                "formula": "no volatility known: the whole margin (entry × cv ÷ leverage) + fees"}
    bad = BAD_DAY_K * sig_T * entry * cv
    move = bad if cross else min(bad, margin)
    return {"r": move + fee_in + fee_out, "move": move, "fee_in": fee_in, "fee_out": fee_out, "slippage": 0.0,
            "basis": "bad_day" if move == bad else "margin", "bad_day_move_pct": BAD_DAY_K * sig_T * 100,
            "formula": ("a bad-day move (3 × daily volatility) × entry × cv" + ("" if cross else ", at most the margin")
                        + " + fees")}


def fit_size(budget: float, r: float) -> int:
    """Largest whole number of contracts whose risk fits the budget: floor(R / r)."""
    if r <= 0:
        return 10**9
    return max(0, int(math.floor(budget / r + 1e-9)))


def stop_for_budget(entry: float, cv: float, qty: int, budget: float, f_in: float, f_out: float,
                    slip_pct: float, long: bool) -> float | None:
    """Furthest stop at which `qty` contracts still risk ≤ budget (inverts risk_per_contract)."""
    if qty <= 0:
        return None
    k = cv * (1 + (f_out + slip_pct / 100) * (-1 if long else 1))    # d(r)/d(stop distance), approximately
    room = budget / qty - f_in * entry * cv - (f_out + slip_pct / 100) * entry * cv
    if room <= 0:
        return None
    d = room / max(k, 1e-12)
    return entry - d if long else entry + d


# ---------------------------------------------------------------------------------- rules R1 / R2
def stop_before_liq(stop: float, liq: float, buffer_pct: float, long: bool) -> bool:
    b = buffer_pct / 100
    return stop > liq * (1 + b) if long else stop < liq * (1 - b)


def max_lev_for_stop(entry: float, stop: float, mm: float, buffer_pct: float) -> int:
    """Highest leverage whose liquidation stays beyond the stop: floor(1 / (|E−S|/E + MM + b))."""
    return max(1, int(math.floor(1 / (abs(entry - stop) / entry + mm + buffer_pct / 100) + 1e-9)))


def fat_tail_k(d: float, sig_T: float) -> float:
    return 1 + 0.25 * min(1.0, d / (3 * sig_T)) if sig_T > 0 else 1.0


def p_touch(d: float, sig_T: float) -> float:
    """Chance a driftless price touches a level d (log distance) away within T: 2·(1 − Φ(d / (k·σ_T)))."""
    if d <= 0:
        return 1.0
    if sig_T <= 0:
        return 0.0
    k = fat_tail_k(d, sig_T)
    return min(1.0, 2 * (1 - _N.cdf(d / (k * sig_T))))


def p_liquidation(entry: float, liq: float | None, sig_T: float) -> float | None:
    if liq is None or liq <= 0:
        return None
    return p_touch(abs(math.log(entry / liq)), sig_T)


def max_lev_for_prob(entry: float, mm: float, sig_T: float, p_max: float, long: bool, lev_cap: float) -> int:
    """Largest leverage whose chance of touching liquidation within T is ≤ p_max (bisection on whole numbers)."""
    lo, hi = 1, max(1, int(lev_cap))
    if p_liquidation(entry, liq_price_isolated(entry, 1, mm, long), sig_T) > p_max:
        return 0
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if p_liquidation(entry, liq_price_isolated(entry, mid, mm, long), sig_T) <= p_max:
            lo = mid
        else:
            hi = mid - 1
    return lo


def p_fill(mark: float, limit: float, sig_T: float, long: bool) -> float:
    """Chance a resting limit fills within T. Marketable limits (buy ≥ mark, sell ≤ mark) fill now: 1."""
    if (long and limit >= mark) or (not long and limit <= mark):
        return 1.0
    return p_touch(abs(math.log(mark / limit)), sig_T)


# ---------------------------------------------------------------------------------- reward
def reward(entry: float, stop: float, target: float, cv: float, f_in: float, f_out: float, r: float) -> dict:
    gain = abs(target - entry) * cv - f_in * entry * cv - f_out * target * cv
    rr = gain / r if r > 0 else None
    d_sl, d_tp = abs(math.log(entry / stop)), abs(math.log(target / entry))
    p_tp = d_sl / (d_sl + d_tp) if d_sl + d_tp > 0 else None
    ev = p_tp * gain - (1 - p_tp) * r if p_tp is not None else None
    return {"gain_per_contract": gain, "rr": rr, "breakeven_win_pct": 100 / (1 + rr) if rr and rr > 0 else None,
            "p_target_first_no_edge": p_tp, "ev_per_contract_no_edge": ev,
            "formula": "RR = (|target − entry| × cv − fees) ÷ risk; break-even = 1 ÷ (1 + RR); "
                       "P(target first, no edge) = d_stop ÷ (d_stop + d_target)"}
