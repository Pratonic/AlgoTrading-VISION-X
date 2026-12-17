"""Option checks (pure, no I/O). Inputs are the normalized shapes from app/market.py.

Units (verified on live Delta India production data, 2026-12-17): mark_price, best_bid, best_ask are USD per
1 unit of the underlying; one contract covers contract_value units, so premium per contract = price × cv.
Greeks are per 1 unit of underlying.

v5 rules (docs/CONTRACT_V5.md): buying more than the risk budget → REDUCE to floor(R / premium); even one
contract over → ASK YOU; close to expiry, wide spread, selling an option uncovered → ASK YOU. No option check
is a hard STOP: none of them means the order is certainly wrong.
"""
from __future__ import annotations

import math
from datetime import datetime

from .cards import Card, PASS_, WARN, INFO
from .checks import f_, amount, money, pct, hours_txt

SRC_P, SRC_C = "Delta India production", "Tripwire calculation"
ASK, REDUCE = "ASK YOU", "REDUCE"
_ALT_ASK = "Not STOP because nothing here is certainly a mistake; it's your call."


def classify(pos: int, side: str, size: int) -> tuple[int, int]:
    """Split an order into (reduce_qty, open_qty) against the signed position `pos` (+ long)."""
    if size <= 0:
        return 0, 0
    if (side == "buy" and pos < 0) or (side == "sell" and pos > 0):
        r = min(size, abs(pos))
        return r, size - r
    return 0, size


def underlying_of(p: dict) -> str:
    """Underlying from a position/product dict, else from the symbol (C-BTC-45000-251226 -> BTC, BTCUSD -> BTC)."""
    if p.get("underlying"):
        return p["underlying"]
    sym = p.get("symbol") or ""
    parts = sym.split("-")
    if len(parts) >= 4:
        return parts[1]
    return sym[:-3] if sym.endswith("USD") else sym


def book_delta(positions: list[dict], underlying: str) -> tuple[float, list[dict], list[str]]:
    """Net exposure to the underlying in underlying units: Σ delta × size × cv (perpetuals count delta 1).
    Option positions without published Greeks are listed as missing."""
    total, rows, missing = 0.0, [], []
    for p in positions or []:
        if underlying_of(p) != underlying:
            continue
        size, cv = f_(p.get("size")) or 0.0, f_(p.get("contract_value")) or 0.0
        k = p.get("kind") or ""
        if "option" in k or k in ("call", "put"):
            d = f_((p.get("greeks") or {}).get("delta"))
            if d is None:
                missing.append(p.get("symbol", "?"))
                continue
        else:
            d = 1.0
        total += d * size * cv
        rows.append({"symbol": p.get("symbol"), "size": size, "contract_value": cv, "delta": d, "units": d * size * cv})
    return total, rows, missing


def option_checks(o: dict, entry: float | None, product: dict, ticker: dict, positions: list[dict],
                  equity: float, lim: dict, now: float, usd_inr: float | None,
                  reduce_qty: int, open_qty: int) -> tuple[list, dict]:
    """Cards for an opening option order, as (Card, sentence, not-clause, short) tuples, plus a summary
    {risk_usd (None = no upper limit), received_usd, per_contract_usd, fit, basis}. Needs a readable balance."""
    side, size = o["side"], o["size"]
    cv = f_(product.get("contract_value"))
    if not cv or cv <= 0:
        raise ValueError("product has no contract_value")
    is_put = product.get("option_type") == "put"
    strike = f_(product.get("strike"))
    u = underlying_of(product)
    bid, ask, mark = (f_(ticker.get("best_bid")), f_(ticker.get("best_ask")), f_(ticker.get("mark_price")))
    bid, ask = (bid if bid and bid > 0 else None), (ask if ask and ask > 0 else None)
    greeks = ticker.get("greeks") or {}
    R = equity * lim["risk_pct"] / 100
    lim_r = f"{lim['risk_pct']:g}% of your money ({amount(R, usd_inr)})"
    items: list = []
    out = {"risk_usd": 0.0, "received_usd": 0.0, "per_contract_usd": None, "fit": None, "basis": ""}

    # 1. what you can lose ---------------------------------------------------------------------------
    if side == "buy":
        px = entry or ask or mark
        per = px * cv
        risk = per * open_qty
        fit = int(math.floor(R / per + 1e-9)) if per > 0 else open_qty
        share = risk / equity * 100
        out.update(risk_usd=risk, per_contract_usd=per, fit=fit,
                   basis=f"{amount(risk, usd_inr)} if the option expires worthless")
        maths = {"price_usd_per_unit": px, "contract_value": cv, "premium_per_contract_usd": per,
                 "new_contracts": open_qty, "premium_usd": risk, "equity_usd": equity, "budget_usd": R,
                 "contracts_that_fit": fit}
        formula = (f"{open_qty} × {money(per, None)} = {money(risk, None)} paid; your budget "
                   f"{lim['risk_pct']:g}% × {money(equity, None)} = {money(R, None)}; fits floor({money(R, None)} ÷ "
                   f"{money(per, None)}) = {fit}")
        say = (f"This order risks {amount(risk, usd_inr)}, {pct(share)} of your money; "
               f"your limit is {lim['risk_pct']:g}%.")
        val = f"{money(risk, usd_inr)} paid = {pct(share)} of your money; that is the most you can lose"
        why = "Buying an option, the most you can lose is the price you pay."
        if risk <= R + 1e-9:
            items.append((Card("size", "What you can lose", PASS_, val, lim_r, why, "", SRC_P + " + " + SRC_C, maths,
                               f"You're at {risk / R * 100:.0f}% of your limit; {reduce_qty + fit + 1} contracts "
                               f"would REDUCE.", formula), say, None, f"risks {pct(share)} of your money"))
        elif fit >= 1:
            items.append((Card("size", "What you can lose", WARN, val, lim_r, why + " This is more than your limit.",
                               REDUCE, SRC_P + " + " + SRC_C, maths, f"GO at ≤ {reduce_qty + fit} contracts.", formula),
                          say, f"Not STOP because {reduce_qty + fit} contracts fit your limit.",
                          f"risks {pct(share)} of your money"))
        else:
            items.append((Card("size", "What you can lose", WARN, val, lim_r,
                               "Even one contract costs more than your limit.", ASK, SRC_P + " + " + SRC_C, maths,
                               f"Even 1 contract risks {pct(per / equity * 100)} > your {lim['risk_pct']:g}%.",
                               formula),
                          f"Even one contract costs {amount(per, usd_inr)}, {pct(per / equity * 100)} of your money; "
                          f"your limit is {lim['risk_pct']:g}%.", _ALT_ASK, "one contract over your limit"))
    else:   # selling to open: nothing held covers it
        px = entry or bid or mark or 0.0
        received = px * cv * open_qty
        max_loss = max(strike * cv * open_qty - received, 0.0) if (is_put and strike) else None
        out.update(risk_usd=max_loss, received_usd=received,
                   basis=(f"no upper limit if {u} keeps rising" if max_loss is None
                          else f"{amount(max_loss, usd_inr)} if {u} falls to zero by expiry"))
        maths = {"price_usd_per_unit": px, "contract_value": cv, "new_contracts": open_qty, "strike": strike,
                 "premium_received_usd": received, "max_loss_usd": max_loss, "equity_usd": equity}
        if max_loss is None:
            val = f"no upper limit on loss; you collect {money(received, usd_inr)}"
            say = f"Selling this call has no upper limit on what you can lose; you collect only {amount(received, usd_inr)}."
            formula = "sold call: loss = (price at expiry − strike) × cv × contracts, with no ceiling"
        else:
            val = f"could lose up to {money(max_loss, usd_inr)} ({pct(max_loss / equity * 100)} of your money)"
            say = (f"Selling this put could lose up to {amount(max_loss, usd_inr)}, {pct(max_loss / equity * 100)} "
                   f"of your money; you collect {amount(received, usd_inr)}.")
            formula = (f"strike {money(strike, None)} × {cv:g} × {open_qty} − {money(received, None)} collected "
                       f"= {money(max_loss, None)}")
        items.append((Card("size", "What you can lose", WARN, val, lim_r,
                           "A sold option's loss can be far larger than what you collect.", ASK,
                           SRC_P + " + " + SRC_C, maths, "GO when buying options; a sold option always asks you.",
                           formula), say, _ALT_ASK, "sold option: loss not capped"))

    # 2. time to expiry ------------------------------------------------------------------------------
    ask_h = lim["option_expiry_ask_h"]
    try:
        exp = datetime.fromisoformat(str(product.get("expiry")).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        exp = None
    lim_e = f"asks you under {ask_h:g} hours"
    if exp is None:
        items.append((Card("option_expiry", "Time to expiry", WARN, "expiry date not published", lim_e,
                           "Can't tell how long this option has left.", ASK, SRC_P, {"expiry": product.get("expiry")},
                           "GO once Delta publishes the expiry.", "hours left = (expiry − now) ÷ 3600"),
                      "Tripwire can't tell when this option expires.", _ALT_ASK, "expiry unknown"))
    else:
        h = (exp - now) / 3600
        maths = {"settlement_epoch_s": exp, "now": now, "hours_left": h,
                 "theta_usd_per_unit_per_day": f_(greeks.get("theta"))}
        formula = f"hours left = (expiry − now) ÷ 3600 = {h:.1f}; you're asked under {ask_h:g}"
        if h < ask_h:
            items.append((Card("option_expiry", "Time to expiry", WARN, f"{hours_txt(h)} left", lim_e,
                               "Close to expiry the price can drop to zero within hours.", ASK, SRC_P, maths,
                               f"GO for an option with more than {ask_h:g} hours left.", formula),
                          f"This option expires in {hours_txt(h)}, so its value can vanish fast; "
                          f"you're asked under {ask_h:g} hours.", _ALT_ASK, f"expires in {hours_txt(h)}"))
        else:
            items.append((Card("option_expiry", "Time to expiry", PASS_, f"{hours_txt(h)} left", lim_e,
                               "Enough time left for the price to move your way.", "", SRC_P, maths,
                               f"Would ASK YOU in {hours_txt(h - ask_h)}, when under {ask_h:g} hours are left.",
                               formula), None, None, None))

    # 3. can you get out later (spread) -------------------------------------------------------------
    smax = lim["spread_max_pct"]
    lim_s = f"gap under {smax:g}%"
    if bid is None or ask is None:
        side_missing = "buyer" if bid is None else "seller"
        items.append((Card("option_spread", "Can you get out later", WARN, f"no {side_missing} in the order book",
                           lim_s, f"No {side_missing} right now to trade back with.", ASK, SRC_P,
                           {"best_bid": bid, "best_ask": ask}, "GO when both buyers and sellers are quoting.",
                           "gap = (ask − bid) ÷ middle price"),
                      f"Nobody is quoting on one side of this option's order book right now.", _ALT_ASK,
                      "no buyer or seller"))
    else:
        mid = (bid + ask) / 2
        sp = (ask - bid) / mid * 100
        maths = {"best_bid": bid, "best_ask": ask, "mid": mid, "spread_pct": sp}
        formula = f"gap = ({ask:g} − {bid:g}) ÷ {mid:g} = {sp:.1f}%; your limit {smax:g}%"
        if sp > smax:
            items.append((Card("option_spread", "Can you get out later", WARN, f"buy/sell gap {sp:.1f}%", lim_s,
                               "A wide gap costs money just to get in and out.", ASK, SRC_P, maths,
                               f"GO when the gap is under {smax:g}% (now {sp:.1f}%).", formula),
                          f"The gap between buyers and sellers is {sp:.1f}%, so getting out costs money; "
                          f"your limit is {smax:g}%.", _ALT_ASK, f"buy/sell gap {sp:.1f}%"))
        else:
            items.append((Card("option_spread", "Can you get out later", PASS_, f"buy/sell gap {sp:.1f}%", lim_s,
                               "A tight gap: easy to get out at a fair price.", "", SRC_P, maths,
                               f"Would ASK YOU if the gap widened past {smax:g}%.", formula), None, None, None))

    # 4. all your positions in this coin, against max_total_leverage ---------------------------------
    d = f_(greeks.get("delta"))
    spot = f_(ticker.get("spot_price"))
    mx = lim["max_total_leverage"]
    lim_p = f"all positions up to {mx:g}× your money"
    if d is None or not spot:
        items.append((Card("portfolio", "All your positions in this coin", INFO,
                           "Delta did not publish how this option moves with the coin", lim_p,
                           "Can't add this option to your total exposure.", "", SRC_P, {}, "Information only.", ""),
                      None, None, None))
    else:
        before, rows, missing = book_delta(positions, u)
        step = d * cv * (1 if side == "buy" else -1)
        after = before + step * size
        x_after = abs(after) * spot / equity
        cap_units = mx * equity / spot
        same = (before == 0) or (before > 0) == (step > 0)
        n_max = int(math.floor((cap_units - abs(before) if same else cap_units + abs(before)) / abs(step))) if step else size
        maths = {"underlying": u, "spot": spot, "order_delta_per_unit": d, "units_before": before,
                 "units_after": after, "positions": rows, "positions_missing_delta": missing,
                 "times_your_money_after": x_after, "limit": mx}
        formula = (f"|{after:+.4f} {u}| × {money(spot, None)} ÷ {money(equity, None)} = {x_after:.2f}× "
                   f"(limit {mx:g}×)")
        val = f"acts like {after:+.4f} {u} in total = {x_after:.2f}× your money"
        if x_after > mx and abs(after) > abs(before):
            items.append((Card("portfolio", "All your positions in this coin", WARN, val, lim_p,
                               "Together your positions move more than your money can carry.", ASK, SRC_P + " + " + SRC_C,
                               maths, f"GO at ≤ {max(n_max, 0)} contracts.", formula),
                          f"With this order your positions in {u} act like {x_after:.1f}× your money; "
                          f"your limit is {mx:g}×.", _ALT_ASK, f"all positions {x_after:.1f}× your money"))
        else:
            items.append((Card("portfolio", "All your positions in this coin", PASS_, val, lim_p,
                               "Shows how much all your positions move with the coin together.", "",
                               SRC_P + " + " + SRC_C, maths, f"{max(n_max, 0) + 1} contracts would ASK YOU.", formula),
                          None, None, None))
    return items, out
