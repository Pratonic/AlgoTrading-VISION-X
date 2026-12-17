"""Verdict engine v5 (docs/CONTRACT_V5.md) on hand-computed cases.

Synthetic BTCUSD with the real product numbers (cv 0.001, initial margin 0.5% -> Delta max 200x, maintenance 0.25%,
taker 0.05%, maker 0.02%, tick 0.5). Market: mark 100,050, bid 100,040, ask 100,060. Hourly closes alternate
by +-s with s = 2% / sqrt(24), so the EWMA hourly volatility is exactly s and one day's sigma_T = 2%.
The quant examples A-D are the ones in tests/test_risk.py.
"""
import json
import math
from datetime import datetime
from pathlib import Path

import pytest

from app import risk
from app.market import normalize_product, parse_rest_ticker
from app.verdict import DEFAULT_LIMITS, LIMIT_BOUNDS, LIMIT_HELP, clamp_limits, decide, maths_label, money

CV, MM, TK, MK = 0.001, 0.0025, 0.0005, 0.0002
NOW = 1_797_500_000.0
SIG = 0.02
S_H = SIG / math.sqrt(24)
PROD = {"symbol": "BTCUSD", "kind": "crypto_perp", "contract_value": CV, "contract_unit": "BTC", "underlying": "BTC",
        "tick_size": 0.5, "initial_margin_pct": 0.5, "maintenance_margin_pct": 0.25, "taker_fee": TK, "maker_fee": MK}
TICK = {"symbol": "BTCUSD", "mark_price": 100050.0, "best_bid": 100040.0, "best_ask": 100060.0,
        "received_at": NOW - 0.5, "source": "ws"}
CANDLES = [{"time": NOW - (720 - i) * 3600, "close": 100000 * math.exp(S_H * (i % 2))} for i in range(720)]


def market(**kw):
    m = {"product": PROD, "ticker": dict(TICK), "ticker_age_s": 0.5, "orderbook": None, "candles_1h": CANDLES,
         "testnet_mark": 100050.0, "usd_inr": None}
    m.update(kw)
    return m


def account(equity=1000.0, positions=(), margin_mode="isolated"):
    return {"ok": True, "error": None, "equity_usd": equity, "available_usd": equity, "positions": list(positions),
            "margin_mode": margin_mode}


def order(**kw):
    o = {"symbol": "BTCUSD", "side": "buy", "size": 1, "leverage": 10}
    o.update(kw)
    return o


def cards(r):
    return {c["key"]: c for c in r["cards"]}


def limit_A(size=6):
    return order(size=size, order_type="limit", limit_price=100000, stop_loss=98500, take_profit=103000)


# ------------------------------------------------------------------------------------------- limits
def test_limits_table_and_help():
    assert DEFAULT_LIMITS == {"risk_pct": 2.0, "liq_prob_max_pct": 2.0, "max_total_leverage": 5.0, "max_age_s": 5.0,
                              "testnet_gap_pct": 1.0, "price_far_pct": 3.0, "stop_slip_pct": 0.02,
                              "liq_buffer_pct": 0.1, "option_expiry_ask_h": 24.0, "spread_max_pct": 10.0}
    assert set(LIMIT_HELP) == set(DEFAULT_LIMITS) == set(LIMIT_BOUNDS)
    lim = clamp_limits({"risk_pct": 50, "liq_min_pct": 5, "exposure_pct": 300, "max_age_s": "x", "stop_slip_pct": -1})
    assert lim["risk_pct"] == 10 and lim["max_age_s"] == 5 and lim["stop_slip_pct"] == 0
    assert "liq_min_pct" not in lim and "exposure_pct" not in lim      # old saved keys are ignored


def test_volatility_from_candles():
    r = decide(limit_A(), market(), account(), {"risk_pct": 1}, NOW)
    assert r["sigma_daily_pct"] == pytest.approx(2.0)


# ------------------------------------------------------------------------------------------ GO (A)
def test_A_long_limit_with_stop_and_target_is_go_with_reward():
    # resting limit (100,000 < ask) -> maker in; stop exit taker + 0.02% slippage: r = 1.58895 (test_risk A)
    r = decide(limit_A(6), market(), account(), {"risk_pct": 1}, NOW)
    rpc = 1.5 + 0.02 + 0.04925 + 0.0197
    assert r["verdict"] == "GO" and r["can_place"] and r["safer"] is None
    assert r["risk"]["per_contract_usd"] == pytest.approx(rpc)
    assert r["risk"]["money_at_risk_usd"] == pytest.approx(6 * rpc)                # 9.53 <= budget 10
    assert r["sentence"] == "This order risks $9.53, 0.95% of your money; your limit is 1%."
    c = cards(r)
    assert c["size"]["why_not"] == "You're at 95% of your limit; 7 contracts would REDUCE."
    assert r["liquidation"]["price"] == pytest.approx(90250)
    assert c["liquidation"]["why_not"] == "Above 54× liquidation would come before your stop (STOP)."
    rw = risk.reward(100000, 98500, 103000, CV, MK, TK, rpc)
    assert r["reward"]["rr"] == pytest.approx(rw["rr"]) and r["reward"]["rr"] > 1
    assert r["reward"]["breakeven_win_pct"] == pytest.approx(100 / (1 + rw["rr"]))
    assert c["reward"]["effect"] == "" and c["reward"]["status"] == "info"
    assert r["p_fill"] == pytest.approx(risk.p_fill(100050, 100000, SIG, True))
    assert r["order"]["order_type"] == "limit" and r["order"]["entry_price"] == 100000
    assert r["suggested_stop"] is None                                              # the trader set one


def test_every_card_explains_why_not_and_formula():
    for o in (limit_A(6), limit_A(7), order(leverage=20), order(leverage=50, stop_loss=97000)):
        r = decide(o, market(), account(), {"risk_pct": 1}, NOW)
        for c in r["cards"]:
            assert c["why_not"], c
            assert c["why"].count(".") <= 2
            words = set(" ".join([c["title"], c["value"], c["why"]]).lower().replace(".", " ").split())
            assert not words & {"z-score", "ks", "notional", "isolated", "gamma", "theta", "vega", "greeks"}
        assert cards(r)["size"]["formula"] and cards(r)["liquidation"]["formula"]


# -------------------------------------------------------------------------------------- REDUCE
def test_risk_over_budget_reduces_to_floor_R_over_r():
    r = decide(limit_A(7), market(), account(), {"risk_pct": 1}, NOW)        # 7 x 1.58895 = 11.12 > 10
    assert r["verdict"] == "REDUCE" and r["can_place"]
    assert r["safer"]["size"] == 6 == risk.fit_size(10.0, 1.58895)
    assert r["safer"]["stop_loss"] == 98500 and r["safer"]["leverage"] == 10
    assert r["safer"]["order_type"] == "limit" and r["safer"]["limit_price"] == 100000      # placeable spec
    s7 = math.ceil(risk.stop_for_budget(100000, CV, 7, 10.0, MK, TK, 0.02, True) / 0.5) * 0.5
    assert cards(r)["size"]["why_not"] == f"GO at ≤ 6 contracts, or with a stop at ${s7:,.2f}."
    assert r["sentence"].endswith("Not STOP because 6 contracts fit your limit.")
    assert r["comparison"]["columns"] == ["Before", "After your order", "Safer order"]
    assert r["before_after"][0] == {"label": "Size", "before": "no position", "after": "long 7 contracts (0.007 BTC)"}


# ------------------------------------------------------------------------------------------ STOP
def test_C_stop_beyond_liquidation_stops_with_safe_leverage():
    o = order(leverage=50, order_type="limit", limit_price=100000, stop_loss=97000)
    r = decide(o, market(), account(), {}, NOW)
    assert r["verdict"] == "STOP" and not r["can_place"]
    assert r["liquidation"]["price"] == pytest.approx(98250)
    assert cards(r)["liquidation"]["why_not"] == "Use ≤ 29×, or keep the stop above $98,348.25."
    assert r["sentence"] == ("At 50× you would be liquidated at $98,250.00, before your stop at $97,000.00 fires. "
                             "Not GO because the stop could never protect you.")
    assert r["safer"]["leverage"] == 29 and r["safer"]["size"] == 1 and r["safer"]["stop_loss"] == 97000


def test_post_only_crossing_stops():
    o = order(order_type="limit", limit_price=100070, post_only=True, stop_loss=99000)
    r = decide(o, market(), account(), {}, NOW)
    assert r["verdict"] == "STOP" and r["safer"] is None
    assert cards(r)["order"]["why_not"] == "Lower your buy price below $100,060.00, or turn off post-only."


def test_post_only_resting_uses_maker_fee():
    o = order(order_type="limit", limit_price=100000, post_only=True, stop_loss=99000)
    r = decide(o, market(), account(), {}, NOW)
    assert r["verdict"] == "GO"
    assert r["risk"]["per_contract_usd"] == pytest.approx(1.0 + MK * 100 + TK * 99 + 0.0002 * 99)


def test_no_live_price_stops():
    r = decide(order(), market(ticker=None), account(), {}, NOW)
    assert r["verdict"] == "STOP" and r["blocked_reason"] == "no live price"
    assert cards(r)["price"]["why_not"] == "Wait for a live price."
    assert r["sentence"].startswith("There is no live price for BTCUSD")
    assert r["comparison"] is None


def test_stale_price_stops():
    r = decide(order(stop_loss=99000), market(ticker_age_s=12.0), account(), {}, NOW)
    assert r["verdict"] == "STOP" and "12 seconds old" in r["sentence"]


def test_account_unreadable_stops():
    acc = {"ok": False, "error": "no testnet key", "equity_usd": None, "positions": []}
    r = decide(order(stop_loss=99000), market(), acc, {}, NOW)
    assert r["verdict"] == "STOP" and not r["can_place"] and r["blocked_reason"] == "balance unreadable"
    assert cards(r)["size"]["why_not"] == "Fix the account connection."


@pytest.mark.parametrize("eq", [0.0, -5.0])
def test_empty_or_negative_balance_fails_closed(eq):
    assert decide(order(stop_loss=99000), market(), account(equity=eq), {}, NOW)["verdict"] == "STOP"


def test_leverage_above_delta_max_stops():
    r = decide(order(leverage=300, stop_loss=99900), market(), account(), {}, NOW)
    assert r["verdict"] == "STOP" and cards(r)["liquidation"]["why_not"] == "Use ≤ 200×."


def test_stop_on_wrong_side_stops_and_safer_uses_suggested_stop():
    r = decide(order(stop_loss=101000), market(), account(), {}, NOW)
    assert r["verdict"] == "STOP"
    assert cards(r)["order"]["why_not"] == "Put the stop below your entry for a buy."
    assert r["safer"]["stop_loss"] == pytest.approx(98059.0)      # 100,060 x (1 - 2%) snapped to 0.5


def test_missing_limit_price_stops():
    r = decide(order(order_type="limit"), market(), account(), {}, NOW)
    assert r["verdict"] == "STOP" and cards(r)["order"]["why_not"] == "Enter a limit price."


# --------------------------------------------------------------------------------------- ASK YOU
def test_D_no_stop_high_leverage_asks_with_safe_leverage():
    r = decide(order(leverage=20), market(), account(), {}, NOW)
    E = 100060.0                                                   # market buy fills at the best ask (no book)
    liq = risk.liq_price_isolated(E, 20, MM, True)
    p = risk.p_liquidation(E, liq, SIG)
    L = risk.max_lev_for_prob(E, MM, SIG, 0.02, True, 200)
    assert p > 0.02 and 1 <= L < 20
    assert r["verdict"] == "ASK YOU" and r["can_place"]
    assert r["p_liquidation"] == pytest.approx(p, rel=1e-6)
    pL = risk.p_liquidation(E, risk.liq_price_isolated(E, L, MM, True), SIG)
    assert cards(r)["liquidation"]["why_not"] == (f"GO at ≤ {L}× (chance {pL * 100:.1f}% ≤ your 2%) or with a stop "
                                                  f"at $98,059.00.")
    assert r["suggested_stop"] == pytest.approx(98059.0)
    assert r["sentence"].endswith("Not STOP because a stop or lower leverage fixes it.")
    # no stop: risk = a bad day (3 x 2% x E x cv) capped at the margin (E x cv / 20) + fees in and out
    assert r["risk"]["per_contract_usd"] == pytest.approx(min(0.06, 1 / 20) * 100.06 + 2 * TK * 100.06)
    assert r["safer"]["stop_loss"] == pytest.approx(98059.0) and r["safer"]["leverage"] == 20


def test_one_contract_over_budget_asks():
    r = decide(order(), market(), account(equity=100.0), {"risk_pct": 0.25}, NOW)
    assert r["verdict"] == "ASK YOU"
    assert cards(r)["size"]["effect"] == "ASK YOU"
    assert cards(r)["size"]["why_not"].startswith("Even 1 contract risks 6.1% > your 0.25%")


def test_limit_far_from_market_asks():
    r = decide(order(order_type="limit", limit_price=90045), market(), account(), {}, NOW)
    assert r["verdict"] == "ASK YOU"
    assert cards(r)["order"]["why_not"] == "Did you mean about $100,050.00? GO within 3%."
    assert r["sentence"].startswith("Your limit price $90,045.00 is 10.0% from the market")


def test_total_leverage_over_limit_asks():
    other = {"symbol": "ETHUSD", "kind": "perp", "size": 1000, "mark_price": 4500, "contract_value": 0.001,
             "notional_usd": 4500.0}
    r = decide(order(size=10, stop_loss=99000), market(), account(positions=[other]), {}, NOW)
    assert r["verdict"] == "ASK YOU"                       # (4500 + 10 x 100.05) / 1000 = 5.5x > 5x
    assert cards(r)["portfolio"]["why_not"] == "GO at ≤ 4 contracts."      # floor(500 / 100.05) = 4
    assert r["safer"]["size"] == 4


def test_testnet_gap_asks():
    r = decide(order(stop_loss=99000), market(testnet_mark=100050 * 1.02), account(), {}, NOW)
    assert r["verdict"] == "ASK YOU" and r["reason_short"] == "testnet price 2.0% off"


# ------------------------------------------------------------------------------------ closing, info
def test_closing_order_is_go():
    pos = [{"symbol": "BTCUSD", "kind": "perp", "size": 5, "entry_price": 99000, "mark_price": 100050,
            "liquidation_price": 90000, "margin_usd": 50, "contract_value": CV}]
    r = decide(order(side="sell", size=3, leverage=100), market(testnet_mark=103000), account(positions=pos),
               {"risk_pct": 0.25}, NOW)
    assert r["verdict"] == "GO" and r["closing"] and r["risk"]["money_at_risk_usd"] == 0
    assert r["sentence"] == "This order closes or shrinks your position, so it lowers your risk."
    assert "10.0% away" in cards(r)["liquidation"]["value"]
    r2 = decide(order(side="sell", size=3), market(ticker=None), account(positions=pos), {}, NOW)
    assert r2["verdict"] == "STOP"                                     # still needs a live price


def test_stop_market_entry_is_trigger_plus_slippage():
    o = order(side="sell", order_type="stop_market", trigger_price=99000, stop_loss=100500)
    r = decide(o, market(), account(), {}, NOW)
    E = 99000 * (1 - 0.0002)
    assert r["order"]["entry_price"] == pytest.approx(E)
    assert r["risk"]["per_contract_usd"] == pytest.approx(
        (100500 - E) * CV + TK * E * CV + TK * 100500 * CV + 0.0002 * 100500 * CV)
    assert r["verdict"] == "GO"


def test_cross_margin_loss_not_capped_at_margin():
    iso = decide(order(leverage=50), market(), account(margin_mode="isolated"), {}, NOW)
    cross = decide(order(leverage=50), market(), account(margin_mode="cross"), {}, NOW)
    assert cross["risk"]["money_at_risk_usd"] > iso["risk"]["money_at_risk_usd"]


def test_tokenized_market_hours_are_information_only():
    nvda = {**PROD, "symbol": "NVDABUSD", "kind": "stock_perp", "underlying": "NVDA", "contract_value": 0.01}
    t = {**TICK, "symbol": "NVDABUSD", "mark_price": 180.0, "best_bid": 179.98, "best_ask": 180.02}
    sat = datetime.fromisoformat("2026-12-19T15:00:00+00:00").timestamp()
    r = decide(order(symbol="NVDABUSD", leverage=2, stop_loss=176.0),
               market(product=nvda, ticker={**t, "received_at": sat}, testnet_mark=180.0, candles_1h=[]),
               account(), {}, sat)
    c = cards(r)["tokenized"]
    assert c["effect"] == "" and c["value"].startswith("US stock market closed") and r["verdict"] == "GO"


def test_what_if_moves_prices_and_is_never_placeable():
    r = decide(order(stop_loss=98000, what_if_drop_pct=10), market(), account(), {}, NOW)
    assert not r["can_place"] and r["blocked_reason"] == "simulation: never sent"
    assert r["order"]["stop_loss"] == pytest.approx(88200) and r["order"]["entry_price"] == pytest.approx(90054)
    assert r["what_if"]["label"] == "Simulation: price 10% lower"


def test_real_delta_data_book_walk():
    fx = Path(__file__).parent / "fixtures"
    prods = {p["symbol"]: p for p in json.loads((fx / "market_products.json").read_text())["response"]["result"]}
    raw = json.loads((fx / "market_ticker_btcusd.json").read_text())
    now = raw["captured_at_unix"]
    l2 = json.loads((fx / "market_l2_btcusd.json").read_text())["response"]["result"]
    closes = json.loads((fx / "delta_btcusd_1h.json").read_text())[-720:]
    m = {"product": normalize_product(prods["BTCUSD"]), "ticker": parse_rest_ticker(raw["response"]["result"], now - 1),
         "ticker_age_s": 1.0, "orderbook": l2, "candles_1h": [{"time": t, "close": c} for t, c in closes],
         "testnet_mark": 45115.5, "usd_inr": 84.5}
    r = decide(order(size=5, stop_loss=44500), m, account(), {}, now)
    assert r["order"]["entry_price"] >= 45115 and r["sigma_daily_pct"] > 0
    assert r["verdict"] == "GO" and r["sentence"].startswith("This order risks ₹")


# --------------------------------------------------------------------------------------- options
FX = Path(__file__).parent / "fixtures"
OPT_P = normalize_product(json.loads((FX / "option_product.json").read_text())["result"])
OPT_NOW = datetime.fromisoformat("2026-12-17T07:12:46+00:00").timestamp()
OPT_T = parse_rest_ticker(json.loads((FX / "option_ticker.json").read_text())["result"], OPT_NOW - 1)


def opt_market(**kw):
    m = {"product": OPT_P, "ticker": dict(OPT_T), "ticker_age_s": 1.0, "orderbook": None, "candles_1h": [],
         "testnet_mark": OPT_T["mark_price"], "usd_inr": 84.5}
    m.update(kw)
    return m


def test_option_buy_over_budget_reduces():
    # 20 x 1792 x 0.001 = 35.84 > 20 (2% of 1000); floor(20 / 1.792) = 11
    r = decide(order(symbol=OPT_P["symbol"], size=20, leverage=1), opt_market(), account(), {}, OPT_NOW)
    assert r["verdict"] == "REDUCE" and r["safer"]["size"] == 11
    assert r["risk"]["money_at_risk_usd"] == pytest.approx(35.84)
    assert cards(r)["size"]["why_not"] == "GO at ≤ 11 contracts."


def test_option_expiry_one_hour_asks():
    t1 = datetime.fromisoformat("2026-12-25T11:00:00+00:00").timestamp()
    r = decide(order(symbol=OPT_P["symbol"], size=1, leverage=1),
               opt_market(ticker={**OPT_T, "received_at": t1}), account(), {}, t1)
    assert r["verdict"] == "ASK YOU" and r["sentence"].startswith("This option expires in 1.0 hours")
    assert cards(r)["option_expiry"]["why_not"] == "GO for an option with more than 24 hours left."


def test_option_sold_call_asks_not_stops():
    r = decide(order(symbol=OPT_P["symbol"], side="sell", size=5, leverage=1), opt_market(), account(), {}, OPT_NOW)
    assert r["verdict"] == "ASK YOU" and r["risk"]["money_at_risk_usd"] is None
    assert r["risk"]["basis"] == "no upper limit if BTC keeps rising"


def test_option_unreadable_account_says_loss_not_cost():
    acc = {"ok": False, "error": "no key", "equity_usd": None, "positions": []}
    o = order(side="sell", symbol=OPT_P["symbol"], size=5, leverage=1)
    put = {**OPT_P, "option_type": "put"}
    r = decide(o, opt_market(product=put), acc, {}, OPT_NOW)
    assert r["verdict"] == "STOP"
    assert cards(r)["size"]["value"] == "could lose up to ₹18,260 ($216.09); your balance is unknown"


def test_tiny_money_is_not_shown_as_zero():
    assert money(0.004, None) == "$0.004"
    assert money(0.004, 84.5) == "₹0.34 ($0.004)"
    assert money(1e-13, 84.5) == "under ₹0.01 (under $0.001)"


def test_maths_labels_are_plain():
    assert maths_label("risk_usd") == "risk ($)" and maths_label("now") == "checked at"
