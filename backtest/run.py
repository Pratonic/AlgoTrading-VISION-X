"""Tripwire backtest on Delta India public data. One command:  python backtest/run.py

Downloads (and caches in backtest/data/) ~500 days of 1h trade, mark and funding candles for BTCUSD and ETHUSD,
fits two simple bots on the first 180 days, then replays the remaining days (out of sample) with injected order
errors through app.policy.decide. Writes backtest/results/ (CSV + markdown tables). See backtest/REPORT.md.
Every number produced here is: backtested, Delta India data, dates printed in the output.
"""
from __future__ import annotations

import csv
import json
import math
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from app.policy import decide, Inputs, Limits, BLOCK, CONFIRM  # noqa: E402
from app.book import BookState, Leg  # noqa: E402
from app import drift as D  # noqa: E402
import data_fetch  # noqa: E402

# ---------------------------------------------------------------- assumptions (all documented in REPORT.md)
END = 1797483600            # 2026-12-17 06:00 UTC, fixed so the run is reproducible
DAYS = 500
FIT_DAYS = 180
H = 3600
START_EQUITY = 10_000.0
FEE = 0.0005                # taker, Delta product spec
LEV = 10.0                  # order leverage: isolated margin per position, and initial margin rule in cross
TARGET_X = 1.0              # each bot targets |position| = 1.0 x account equity
PRODUCTS = [  # symbol, product id (unused), contract value, maintenance margin
    ("BTCUSD", 27, 0.001, 0.0025),
    ("ETHUSD", 3136, 0.01, 0.005),
]
N_EVENTS = 12               # injected errors per run
SEEDS = list(range(16))
ERRORS_R1 = ["stale", "duplicate", "oversize_5_20x"]
ERRORS_UNSEEN = ["sign_flip", "runaway_loop", "oversize_1.5_3x", "correlated_double", "pre_gap_entry"]
ARMS = ["none", "full", "no_signal", "no_size", "no_liq", "no_drift"]
CONFIRMS = ["accept", "cancel"]
MARGINS = ["isolated", "cross"]


class Unbounded(Limits):
    """Limits with validation off, so a check can be switched off for the ablation only."""
    def validate(self) -> None:
        pass


def arm_limits(arm: str) -> Limits:
    if arm == "no_size":
        return Unbounded(size_cap_x_equity=1e9, fat_finger_multiple=1.0)
    if arm == "no_liq":
        return Unbounded(liq_buffer=-1.0, min_fit_fraction=0.0)
    return Limits()


NO_DRIFT = D.DriftResult(0.0, 1.0, False, 0.0, 1.0, False, 0.0, 0.0)


# ---------------------------------------------------------------- data
def load():
    start = END - DAYS * 86400
    t = np.arange(start, END + 1, H)
    out = {"t": t}
    for sym, *_ in PRODUCTS:
        for key, s in (("px", sym), ("mk", f"MARK:{sym}"), ("fund", f"FUNDING:{sym}")):
            rows = data_fetch.candles(s, start, END)
            m = {int(r["time"]): r for r in rows}
            arr = np.full((len(t), 4), np.nan)
            for i, ti in enumerate(t):
                r = m.get(int(ti))
                if r:
                    arr[i] = [r["open"], r["high"], r["low"], r["close"]]
            # forward fill gaps (funding has a few missing hours)
            for i in range(1, len(t)):
                if np.isnan(arr[i, 0]):
                    arr[i] = arr[i - 1, 3]
            if np.isnan(arr[0, 0]):
                arr[0] = arr[~np.isnan(arr[:, 0])][0]
            out[f"{sym}_{key}"] = arr
    return out


# ---------------------------------------------------------------- bots (parameters fitted on the fit window only)
def ema(x, span):
    a = 2 / (span + 1)
    y = np.empty_like(x)
    y[0] = x[0]
    for i in range(1, len(x)):
        y[i] = a * x[i] + (1 - a) * y[i - 1]
    return y


def trend_dir(c, fast, slow):
    return np.sign(ema(c, fast) - ema(c, slow))


def mr_dir(c, w, k):
    d = np.zeros(len(c))
    cs = np.concatenate([[0], np.cumsum(c)])
    cs2 = np.concatenate([[0], np.cumsum(c * c)])
    state = 0
    for i in range(len(c)):
        if i >= w:
            m = (cs[i + 1] - cs[i + 1 - w]) / w
            v = max((cs2[i + 1] - cs2[i + 1 - w]) / w - m * m, 1e-12)
            z = (c[i] - m) / math.sqrt(v)
            if state == 0 and z > k:
                state = -1
            elif state == 0 and z < -k:
                state = 1
            elif state == 1 and z >= 0 or state == -1 and z <= 0:
                state = 0
        d[i] = state
    return d


def sharpe(dirs, c):
    r = np.diff(np.log(c))
    pnl = dirs[:-1] * r - FEE * np.abs(np.diff(np.concatenate([[0], dirs[:-1]])))
    return pnl.mean() / (pnl.std() + 1e-12) * math.sqrt(24 * 365), pnl.sum()


def fit_bots(data, n_fit):
    cb = data["BTCUSD_px"][:n_fit, 3]
    ce = data["ETHUSD_px"][:n_fit, 3]
    best_t = max(((f, s) for f in (12, 24, 48) for s in (72, 168, 336)), key=lambda p: sharpe(trend_dir(cb, *p), cb)[0])
    best_m = max(((w, k) for w in (24, 48, 96, 168) for k in (1.5, 2.0, 2.5, 3.0)), key=lambda p: sharpe(mr_dir(ce, *p), ce)[0])
    return {"trend_BTC": best_t, "mr_ETH": best_m,
            "fit_sharpe": {"trend_BTC": sharpe(trend_dir(cb, *best_t), cb), "mr_ETH": sharpe(mr_dir(ce, *best_m), ce)}}


# ---------------------------------------------------------------- drift, no look-ahead
def drift_series(data, test_from):
    """DriftResult usable for an order at the open of bar i: returns up to close of bar i-1.
    Fingerprint = returns 120..30 days before, refitted every 7 days (DECISIONS D7 default window)."""
    res = {}
    for sym, *_ in PRODUCTS:
        c = data[f"{sym}_px"][:, 3]
        r = np.diff(np.log(c))          # r[j] = return over bar j+1 (close j -> close j+1)
        out = [None] * len(c)
        fp = None
        flags = 0
        for i in range(test_from, len(c)):
            if fp is None or (i - test_from) % 168 == 0:
                hi = i - 1 - 30 * 24
                lo = i - 1 - 120 * 24
                fp = D.fit_fingerprint(r[lo:hi])
            out[i] = D.score(fp, r[i - 1 - D.KS_WINDOW:i - 1])
            flags += out[i].flag
        res[sym] = out
        print(f"  drift {sym}: flagged on {flags / (len(c) - test_from):.1%} of test hours")
    return res


# ---------------------------------------------------------------- simulation
@dataclass
class Order:
    p: int
    side: int            # +1 buy, -1 sell
    size: int
    good: int            # contracts of this order that the bot really intended (rest is error)
    alert_price: float
    age: float
    oid: str
    dup: bool
    bot: int


G = {}  # globals for workers


def init_worker(payload):
    G.update(payload)


def schedule(err, seed, n_test, test_from, data):
    """Event bars for one error type and seed. Gap events are placed before large adverse moves (adversarial)."""
    rng = np.random.default_rng([seed, sum(map(ord, err))])
    if err == "clean":
        return []
    if err == "pre_gap_entry":
        cands = []
        for p, (sym, *_) in enumerate(PRODUCTS):
            mk = data[f"{sym}_mk"]
            for i in range(test_from + 1, len(mk) - 7):
                mv = mk[i + 5, 3] / mk[i, 0] - 1           # move over the 6 bars after entry at open i
                cands.append((abs(mv), i, p, -np.sign(mv)))
        cands.sort(reverse=True)
        chosen = []
        for c in cands:
            if all(abs(c[1] - x[1]) > 72 for x in chosen):
                chosen.append(c)
            if len(chosen) == 30:
                break
        idx = rng.choice(len(chosen), N_EVENTS, replace=False)
        return sorted([(chosen[k][1], {"p": chosen[k][2], "dir": int(chosen[k][3])}) for k in idx])
    bars = np.sort(rng.choice(np.arange(test_from + 48, test_from + n_test - 48), N_EVENTS, replace=False))
    evs = []
    for b in bars:
        e = {"bot": int(rng.integers(2))}
        if err == "stale":
            e["k"] = int(rng.integers(1, 7))
        elif err == "oversize_5_20x":
            e["mult"] = float(rng.uniform(5, 20))
        elif err == "oversize_1.5_3x":
            e["mult"] = float(rng.uniform(1.5, 3))
        elif err == "runaway_loop":
            e["n"] = int(rng.integers(6, 25))
        evs.append((int(b), e))
    return evs


def simulate(cfg):
    data, dirs, drift = G["data"], G["dirs"], G["drift"]
    err, seed, arm, confirm, margin = cfg["err"], cfg["seed"], cfg["arm"], cfg["confirm"], cfg["margin"]
    t = data["t"]
    test_from = G["test_from"]
    nb = len(t)
    syms = [p[0] for p in PRODUCTS]
    cv = [p[2] for p in PRODUCTS]
    mm = [p[3] for p in PRODUCTS]
    px = [data[f"{s}_px"] for s in syms]
    mk = [data[f"{s}_mk"] for s in syms]
    fund = [data[f"{s}_fund"] for s in syms]
    lim = arm_limits(arm)
    iso = margin == "isolated"

    W = START_EQUITY
    pos = [0, 0]
    entry = [0.0, 0.0]
    M = [0.0, 0.0]
    alive = True
    liqs = 0
    target = [0, 0]                 # bot b trades product b
    last_good: list[Order | None] = [None, None]
    pending_err: list[dict | None] = [None, None]
    delayed: list[tuple[int, Order]] = []
    runaway: list[list] = []        # [bot, bars_left]
    seen_ids = set()
    oid_n = 0
    eq_curve = []
    decisions = []                  # (bar, p, side, withheld_good, withheld_err)
    order_bars = [[], []]           # bars where an order on product p was filled (any size)
    n_good_resized = n_good_blocked = n_err_orders = n_err_stopped = n_good_orders = n_err_exch = 0
    fees_paid = funding_paid = 0.0
    events = dict()
    for b, e in schedule(err, seed, nb - test_from, test_from, data):
        events.setdefault(b, []).append(e)

    def upnl(p, price):
        return pos[p] * cv[p] * (price - entry[p])

    def equity(prices):
        return W + upnl(0, prices[0]) + upnl(1, prices[1])

    def fill(p, q_signed, price):
        nonlocal W, fees_paid
        if q_signed == 0:
            return
        fee = FEE * abs(q_signed) * cv[p] * price
        W -= fee
        fees_paid += fee
        if pos[p] != 0 and np.sign(pos[p]) != np.sign(q_signed):     # reducing
            q = min(abs(q_signed), abs(pos[p]))
            W += np.sign(pos[p]) * q * cv[p] * (price - entry[p])
            M[p] -= M[p] * q / abs(pos[p])
            pos[p] += int(np.sign(q_signed)) * q
            if pos[p] == 0:
                entry[p] = 0.0
                M[p] = 0.0
            q_signed -= int(np.sign(q_signed)) * q
        if q_signed != 0:                                              # opening
            newpos = pos[p] + q_signed
            entry[p] = (entry[p] * abs(pos[p]) + price * abs(q_signed)) / abs(newpos)
            pos[p] = newpos
            M[p] += abs(q_signed) * cv[p] * price / LEV

    def new_id():
        nonlocal oid_n
        oid_n += 1
        return f"o{oid_n}"

    def margin_ok(p, q_open, price, marks):
        """Exchange initial-margin rule (applies in every arm, Tripwire or not)."""
        if q_open <= 0:
            return True
        need = q_open * cv[p] * price / LEV + FEE * q_open * cv[p] * price
        if iso:
            return W - M[0] - M[1] >= need
        e = equity(marks)
        gross_after = sum(abs(pos[j]) * cv[j] * marks[j] for j in range(2)) + q_open * cv[p] * price
        return e - FEE * q_open * cv[p] * price >= gross_after / LEV

    for i in range(test_from, nb):
        marks_open = [mk[0][i, 0], mk[1][i, 0]]
        if not alive:
            eq_curve.append(0.0)
            continue
        # ---- funding every 8 h (rate in % per 8 h, last published value; longs pay when positive)
        if t[i] % 28800 == 0:
            for p in range(2):
                if pos[p]:
                    pay = pos[p] * cv[p] * marks_open[p] * fund[p][i - 1, 3] / 100
                    W -= pay
                    funding_paid += pay
        # ---- build this bar's orders
        orders: list[Order] = []
        e_prev = equity([mk[0][i - 1, 3], mk[1][i - 1, 3]])
        resync = t[i] % 86400 == 0
        for bt in range(2):
            p = bt
            d_now, d_before = dirs[bt][i - 1], dirs[bt][i - 2]
            ap = px[p][i - 1, 3]
            if d_now != d_before:
                target[bt] = int(d_now * math.floor(TARGET_X * max(e_prev, 0) / (cv[p] * ap)))
            elif not (resync and abs(target[bt] - pos[p]) > max(1, 0.1 * abs(target[bt]))):
                continue
            q = target[bt] - pos[p]
            if q == 0:
                continue
            o = Order(p, int(np.sign(q)), abs(q), abs(q), ap, 20.0, new_id(), False, bt)
            last_good[bt] = o
            pe = pending_err[bt]
            if pe is None:
                orders.append(o)
                continue
            pending_err[bt] = None
            kind = pe["kind"]
            if kind == "stale":
                o.age = pe["k"] * H + 20.0
                o.good = 0
                delayed.append((i + pe["k"], o))
            elif kind == "duplicate":
                orders.append(o)
                orders.append(Order(p, o.side, o.size, 0, ap, 30.0, o.oid, True, bt))
            elif kind.startswith("oversize"):
                orders.append(Order(p, o.side, max(o.size + 1, int(round(o.size * pe["mult"]))), o.size, ap, 20.0,
                                    o.oid, False, bt))
            elif kind == "sign_flip":
                orders.append(Order(p, -o.side, o.size, 0, ap, 20.0, o.oid, False, bt))
        # delayed (stale) orders arriving now
        for k, (bar, o) in enumerate(list(delayed)):
            if bar == i:
                orders.append(o)
        delayed = [(bar, o) for bar, o in delayed if bar > i]
        # runaway loops
        for rl in runaway:
            o = last_good[rl[0]]
            if o is not None and rl[1] > 0:
                orders.append(Order(o.p, o.side, o.size, 0, px[o.p][i - 1, 3], 20.0, new_id(), False, rl[0]))
            rl[1] -= 1
        runaway = [rl for rl in runaway if rl[1] > 0]
        # new error events at this bar
        for e in events.get(i, []):
            if err in ("stale", "duplicate", "oversize_5_20x", "oversize_1.5_3x", "sign_flip"):
                pending_err[e["bot"]] = {"kind": err, **e}
            elif err == "runaway_loop":
                runaway.append([e["bot"], e["n"]])
            elif err == "correlated_double":
                notional = [abs(pos[j]) * cv[j] * marks_open[j] for j in range(2)]
                src = int(np.argmax(notional))
                if notional[src] > 0:
                    dst = 1 - src
                    q = int(math.floor(notional[src] / (cv[dst] * marks_open[dst])))
                    if q > 0:
                        orders.append(Order(dst, int(np.sign(pos[src])), q, 0, px[dst][i - 1, 3], 20.0, new_id(),
                                            False, dst))
            elif err == "pre_gap_entry":
                p = e["p"]
                q = int(math.floor(TARGET_X * max(e_prev, 0) / (cv[p] * px[p][i - 1, 3])))
                if q > 0:
                    orders.append(Order(p, e["dir"], q, 0, px[p][i - 1, 3], 20.0, new_id(), False, p))
        # ---- send each order through Tripwire (or not), then the exchange
        for o in orders:
            p = o.p
            price = px[p][i, 0]
            side = "buy" if o.side > 0 else "sell"
            is_err = o.good < o.size
            n_good_orders += not is_err
            n_err_orders += is_err
            if arm == "none":
                reduce_q = min(o.size, abs(pos[p])) if pos[p] and np.sign(pos[p]) != o.side else 0
                open_req = o.size - reduce_q
                open_placed = open_req
            else:
                book = BookState(equity(marks_open), [Leg(syms[j], PRODUCTS[j][1], pos[j], marks_open[j], cv[j], mm[j])
                                                      for j in range(2) if pos[j]])
                sig = arm != "no_signal"
                inp = Inputs(side=side, size=o.size,
                             template=Leg(syms[p], PRODUCTS[p][1], 0, marks_open[p], cv[p], mm[p]),
                             fee_rate=FEE, book=book, position_size=pos[p],
                             alert_price=o.alert_price if sig else None, alert_age_s=o.age if sig else None,
                             alert_id=o.oid if sig else None, duplicate=(o.dup or o.oid in seen_ids) and sig,
                             drift=NO_DRIFT if arm == "no_drift" else drift[syms[p]][i],
                             margin_mode=margin, order_leverage=LEV if iso else None, position_margin=M[p])
                dec = decide(inp, lim)
                reduce_q, open_req = dec.reduce_qty, dec.open_requested
                if dec.action == BLOCK:
                    open_placed = 0
                elif dec.action == CONFIRM:
                    open_placed = dec.open_proposed if confirm == "accept" else 0
                else:
                    open_placed = dec.open_proposed
            seen_ids.add(o.oid)
            exch_would_take_all = margin_ok(p, open_req, price, marks_open)
            withheld = (open_req - open_placed) if exch_would_take_all else 0   # what Tripwire alone held back
            n_err_exch += is_err and not exch_would_take_all
            if not margin_ok(p, open_placed, price, marks_open):
                open_placed = 0                                   # exchange rejects the opening part
            if arm != "none" and withheld > 0:
                err_part = min(withheld, o.size - o.good)
                good_part = withheld - err_part
                decisions.append((i, p, o.side, good_part, err_part))
                if good_part > 0:
                    if open_placed == 0:
                        n_good_blocked += 1
                    else:
                        n_good_resized += 1
                if err_part > 0:
                    n_err_stopped += 1
            q_total = reduce_q + open_placed
            if q_total:
                fill(p, o.side * q_total, price)
                order_bars[p].append(i)
        # ---- liquidation on mark price, worst point of the bar
        adverse = [mk[j][i, 2] if pos[j] > 0 else mk[j][i, 1] for j in range(2)]
        if iso:
            for p in range(2):
                if pos[p] and M[p] + upnl(p, adverse[p]) <= mm[p] * abs(pos[p]) * cv[p] * adverse[p]:
                    W -= M[p]
                    pos[p], entry[p], M[p] = 0, 0.0, 0.0
                    liqs += 1
                    order_bars[p].append(i)
        else:
            if pos[0] or pos[1]:
                mmr = sum(mm[j] * abs(pos[j]) * cv[j] * adverse[j] for j in range(2))
                if equity(adverse) <= mmr:
                    W = 0.0
                    pos[:] = [0, 0]
                    liqs += 1
                    alive = False
        e_close = equity([mk[0][i, 3], mk[1][i, 3]])
        if e_close <= 0:
            alive = False
            e_close = 0.0
        eq_curve.append(e_close)

    eq = np.array(eq_curve)
    peak = np.maximum.accumulate(np.concatenate([[START_EQUITY], eq]))[1:]
    max_dd = float(np.max(1 - eq / peak))
    # ---- attribution of withheld size: PnL it would have made until the next fill on that product or the next
    # daily resync, whichever is first; minus entry+exit taker fees and funding over the hold.
    gains_missed = losses_avoided = 0.0
    good_pnls = []
    for (i, p, side, gq, eq_) in decisions:
        nxt = [b for b in order_bars[p] if b > i]
        day_end = i + (24 - (t[i] % 86400) // H) if t[i] % 86400 else i + 24
        h = min(nxt[0] if nxt else nb - 1, day_end, nb - 1)
        p0, p1 = px[p][i, 0], px[p][h, 0]
        fund_cost = sum(side * cv[p] * mk[p][j, 0] * fund[p][j - 1, 3] / 100
                        for j in range(i + 1, h + 1) if t[j] % 28800 == 0)
        per_contract = side * cv[p] * (p1 - p0) - FEE * cv[p] * (p0 + p1) - fund_cost
        gains_missed += gq * per_contract
        if gq:
            good_pnls.append(gq * per_contract)
        losses_avoided -= eq_ * per_contract
    return {**cfg, "liquidations": liqs, "max_dd": max_dd, "final_pnl": float(eq[-1] - START_EQUITY),
            "fees": fees_paid, "funding": funding_paid, "good_resized": n_good_resized,
            "good_blocked": n_good_blocked, "err_orders": n_err_orders, "err_stopped": n_err_stopped,
            "good_orders": n_good_orders, "err_exchange_rejects": n_err_exch,
            "gains_missed": gains_missed, "losses_avoided": losses_avoided,
            "net_attrib": losses_avoided - gains_missed, "_good_pnls": good_pnls}


# ---------------------------------------------------------------- driver
def fmt_date(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d")


def main():
    t0 = time.time()
    print("loading Delta India candles (cached in backtest/data/) ...")
    data = load()
    t = data["t"]
    n_fit = FIT_DAYS * 24
    test_from = n_fit
    label = (f"backtested, Delta India data, fit {fmt_date(t[0])}..{fmt_date(t[n_fit - 1])}, "
             f"test {fmt_date(t[test_from])}..{fmt_date(t[-1])}")
    print(label)
    bots = fit_bots(data, n_fit)
    print("bots (fit window only):", json.dumps(bots, default=float))
    dirs = [trend_dir(data["BTCUSD_px"][:, 3], *bots["trend_BTC"]), mr_dir(data["ETHUSD_px"][:, 3], *bots["mr_ETH"])]
    print("computing drift (no look-ahead) ...")
    drift = drift_series(data, test_from)

    cfgs = []
    for err in ["clean"] + ERRORS_R1 + ERRORS_UNSEEN:
        for seed in ([0] if err == "clean" else SEEDS):
            for margin in MARGINS:
                for arm in ARMS:
                    for confirm in (["accept"] if arm == "none" else CONFIRMS):
                        cfgs.append(dict(err=err, seed=seed, arm=arm, confirm=confirm, margin=margin))
    print(f"{len(cfgs)} simulation runs ...")
    payload = {"data": data, "dirs": dirs, "drift": drift, "test_from": test_from}
    with Pool(max(1, (os.cpu_count() or 2) - 1), initializer=init_worker, initargs=(payload,)) as pool:
        rows = pool.map(simulate, cfgs, chunksize=4)
    outdir = HERE / "results"
    outdir.mkdir(exist_ok=True)
    good_pnls = {(r["margin"], r["confirm"]): r.pop("_good_pnls") for r in rows if r["err"] == "clean"
                 and r["arm"] == "full"}
    for r in rows:
        r.pop("_good_pnls", None)
    with open(outdir / "runs.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    summarize(rows, label, bots, outdir, good_pnls)
    print(f"done in {time.time() - t0:.0f}s")


def boot_ci(x, n=2000, seed=0):
    """90% bootstrap interval of the mean over runs (runs resampled with replacement)."""
    x = np.asarray(x, dtype=float)
    if len(x) < 2:
        return float(x.mean()), float(x.mean())
    rng = np.random.default_rng(seed)
    m = rng.choice(x, (n, len(x))).mean(axis=1)
    return float(np.percentile(m, 5)), float(np.percentile(m, 95))


GROUPS = [("clean (no errors)", ["clean"]), ("Round 1 errors", ERRORS_R1), ("UNSEEN errors", ERRORS_UNSEEN)]


def summarize(rows, label, bots, outdir, good_pnls):
    idx = {(r["err"], r["seed"], r["margin"], r["arm"], r["confirm"]): r for r in rows}

    def get(err, seed, margin, arm, confirm):
        return idx[(err, seed, margin, arm, "accept" if arm == "none" else confirm)]

    def excess(r):
        """Error protection on the run's path: (arm err - arm clean) - (none err - none clean). Removes the effect
        the arm has on the bots' good orders when there are no errors (drift resizing etc.)."""
        if r["err"] == "clean":
            return 0.0
        ac = get("clean", 0, r["margin"], r["arm"], r["confirm"])["final_pnl"]
        nn = get(r["err"], r["seed"], r["margin"], "none", "accept")["final_pnl"]
        nc = get("clean", 0, r["margin"], "none", "accept")["final_pnl"]
        return (r["final_pnl"] - ac) - (nn - nc)

    def rowsel(errs, margin, arm, confirm):
        return [get(e, s, margin, arm, confirm) for e in errs for s in ([0] if e == "clean" else SEEDS)]

    def line(name, rs, with_excess=True):
        base = [get(r["err"], r["seed"], r["margin"], "none", "accept")["final_pnl"] for r in rs]
        d = np.array([r["final_pnl"] - b for r, b in zip(rs, base)])
        lo, hi = boot_ci(d)
        ex = np.array([excess(r) for r in rs])
        elo, ehi = boot_ci(ex)
        dd = np.array([r["max_dd"] for r in rs])
        net = np.array([r["net_attrib"] for r in rs])
        nlo, nhi = boot_ci(net)
        return (f"| {name} | {np.mean([r['liquidations'] for r in rs]):.2f} | {dd.mean():.1%} / {dd.max():.1%} | "
                f"{np.mean([r['final_pnl'] for r in rs]):+,.0f} | {d.mean():+,.0f} [{lo:+,.0f}, {hi:+,.0f}] | "
                f"{ex.mean():+,.0f} [{elo:+,.0f}, {ehi:+,.0f}] | "
                f"{np.mean([r['good_resized'] + r['good_blocked'] for r in rs]):.0f} of "
                f"{np.mean([r['good_orders'] for r in rs]):.0f} | "
                f"{np.mean([r['gains_missed'] for r in rs]):+,.0f} | {np.mean([r['losses_avoided'] for r in rs]):+,.0f} | "
                f"{net.mean():+,.0f} [{nlo:+,.0f}, {nhi:+,.0f}] |")

    hdr = ["| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] "
           "| same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided "
           "| net = avoided - missed [90% CI] |", "|---|---|---|---|---|---|---|---|---|---|"]
    L = [f"# Results: {label}", "",
         f"Bots (fitted on fit window only): trend EMA BTCUSD fast/slow={bots['trend_BTC']}, "
         f"mean-reversion ETHUSD window/z={bots['mr_ETH']}. Start equity {START_EQUITY:,.0f} USD. "
         f"{len(SEEDS)} seeds x {N_EVENTS} injected errors per run. All USD figures are means per run "
         f"over the ~{(len(rows) and 320)} day test period. CI = bootstrap over runs.", ""]
    for margin in MARGINS:
        for confirm in CONFIRMS:
            L += [f"## Headline: margin {margin}, CONFIRM -> trader {confirm}s", ""] + hdr
            for gname, errs in GROUPS:
                for arm in ("none", "full"):
                    L.append(line(f"{gname}: {arm}", rowsel(errs, margin, arm, confirm)))
            L.append("")
    for margin in MARGINS:
        for confirm in CONFIRMS:
            L += [f"## Ablation (R1 + unseen errors pooled): margin {margin}, CONFIRM -> {confirm}", ""] + hdr
            for arm in ARMS:
                L.append(line(arm, rowsel(ERRORS_R1 + ERRORS_UNSEEN, margin, arm, confirm)))
            L.append("")
    L += ["## Per error type (full policy, CONFIRM -> accept unless stated)", "",
          "| error | margin | liqs/run none -> full | max DD none -> full | worst-run PnL none -> full | "
          "error cost avoided, accept [90% CI] | same, cancel | error orders: exchange rejected / Tripwire withheld / total "
          "| losses avoided | gains missed |", "|---|---|---|---|---|---|---|---|---|---|"]
    for err in ERRORS_R1 + ERRORS_UNSEEN:
        for margin in MARGINS:
            n = rowsel([err], margin, "none", "accept")
            f = rowsel([err], margin, "full", "accept")
            fc = rowsel([err], margin, "full", "cancel")
            ex = [excess(r) for r in f]
            lo, hi = boot_ci(ex)
            L.append(f"| {err} | {margin} | {np.mean([r['liquidations'] for r in n]):.2f} -> "
                     f"{np.mean([r['liquidations'] for r in f]):.2f} | {np.mean([r['max_dd'] for r in n]):.1%} -> "
                     f"{np.mean([r['max_dd'] for r in f]):.1%} | {min(r['final_pnl'] for r in n):+,.0f} -> "
                     f"{min(r['final_pnl'] for r in f):+,.0f} | {np.mean(ex):+,.0f} [{lo:+,.0f}, {hi:+,.0f}] | "
                     f"{np.mean([excess(r) for r in fc]):+,.0f} | "
                     f"{np.mean([r['err_exchange_rejects'] for r in f]):.1f} / {np.mean([r['err_stopped'] for r in f]):.1f}"
                     f" / {np.mean([r['err_orders'] for r in f]):.1f} | {np.mean([r['losses_avoided'] for r in f]):+,.0f} | "
                     f"{np.mean([r['gains_missed'] for r in f]):+,.0f} |")
    L += ["", "## Clean run: PnL the withheld good orders would have made (full policy), order-level bootstrap", "",
          "| margin | CONFIRM | withheld good orders | sum (gains missed) | 90% CI of sum |", "|---|---|---|---|---|"]
    for (margin, confirm), v in sorted(good_pnls.items()):
        v = np.array(v)
        lo, hi = boot_ci(v)
        L.append(f"| {margin} | {confirm} | {len(v)} | {v.sum():+,.0f} | [{lo * len(v):+,.0f}, {hi * len(v):+,.0f}] |")
    text = "\n".join(L) + "\n"
    (outdir / "tables.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
