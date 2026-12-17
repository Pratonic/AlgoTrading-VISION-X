"""Option checks (v5) against a real Delta India ticker/product captured 2026-12-17T07:12:46Z.

Fixture: C-BTC-45000-251226, best_bid 1782, best_ask 1792, mark 1786.76, delta 0.52939043,
contract_value 0.001 BTC, spot 45112.3, settlement 2026-12-25T12:00:00Z.
No option check is a hard STOP in v5: over budget -> REDUCE (or ASK YOU when even one contract is over),
near expiry / wide spread / sold option / too much total exposure -> ASK YOU.
"""
import json
from datetime import datetime
from pathlib import Path

import pytest

from app.market import normalize_product, parse_rest_ticker
from app.options import book_delta, classify, option_checks
from app.verdict import DEFAULT_LIMITS

FX = Path(__file__).parent / "fixtures"
NOW = datetime.fromisoformat("2026-12-17T07:12:46+00:00").timestamp()
TICKER = parse_rest_ticker(json.loads((FX / "option_ticker.json").read_text())["result"], NOW)
PRODUCT = normalize_product(json.loads((FX / "option_product.json").read_text())["result"])
LIM = dict(DEFAULT_LIMITS)      # risk 2%, max total leverage 5x, expiry ask 24 h, spread 10%
EQ = 1000.0                     # budget = $20


def run(side="buy", size=1, positions=(), equity=EQ, now=NOW, ticker=TICKER, product=PRODUCT, entry=None):
    pos = sum(int(p["size"]) for p in positions if p.get("symbol") == product["symbol"])
    red, opn = classify(pos, side, size)
    o = {"side": side, "size": size}
    E = entry or (ticker["best_ask"] if side == "buy" else ticker["best_bid"])
    items, s = option_checks(o, E, product, ticker, list(positions), equity, LIM, now, None, red, opn)
    return {c.key: (c, say) for c, say, _alt, _short in items}, s


def test_fixture_shape():
    assert PRODUCT["contract_value"] == 0.001 and PRODUCT["option_type"] == "call" and PRODUCT["strike"] == 45000
    assert TICKER["best_bid"] == 1782 and TICKER["best_ask"] == 1792


def test_buy_within_budget_passes():
    c, s = run("buy", 10)                                    # 10 x 0.001 x 1792 = 17.92 <= 20
    assert s["risk_usd"] == pytest.approx(17.92) and s["fit"] == 11
    assert c["size"][0].effect == "" and c["size"][0].why_not == "You're at 90% of your limit; 12 contracts would REDUCE."


def test_buy_over_budget_reduces():
    c, s = run("buy", 20)                                    # 35.84 > 20; floor(20 / 1.792) = 11
    assert c["size"][0].effect == "REDUCE" and c["size"][0].why_not == "GO at ≤ 11 contracts."


def test_limit_price_sets_the_premium():
    _, s = run("buy", 20, entry=900.0)                       # 20 x 0.9 = 18 <= 20
    assert s["risk_usd"] == pytest.approx(18.0)


def test_one_contract_over_budget_asks():
    c, _ = run("buy", 1, equity=50.0)                        # budget $1 < $1.792
    assert c["size"][0].effect == "ASK YOU"
    assert c["size"][0].why_not == "Even 1 contract risks 3.6% > your 2%."


def test_sold_call_asks_unlimited():
    c, s = run("sell", 5)
    assert s["risk_usd"] is None and s["received_usd"] == pytest.approx(5 * 1.782)
    assert c["size"][0].effect == "ASK YOU" and c["size"][0].value.startswith("no upper limit")


def test_sold_put_bounded_loss_asks():
    put = {**PRODUCT, "option_type": "put"}
    c, s = run("sell", 5, product=put)
    assert s["risk_usd"] == pytest.approx(45000 * 0.001 * 5 - 5 * 1.782)        # 216.09
    assert c["size"][0].effect == "ASK YOU"


def test_expiry_one_hour_asks_not_stops():
    t = datetime.fromisoformat("2026-12-25T11:00:00+00:00").timestamp()
    c, _ = run("buy", 1, now=t)
    assert c["option_expiry"][0].effect == "ASK YOU" and c["option_expiry"][0].value == "1.0 hours left"


def test_expiry_far_passes_and_says_when_it_would_ask():
    c, _ = run("buy", 1)
    card = c["option_expiry"][0]
    assert card.effect == "" and card.why_not.startswith("Would ASK YOU in 7.2 days")


def test_wide_spread_asks():
    c, _ = run("buy", 1, ticker={**TICKER, "best_bid": 1500.0, "best_ask": 1792.0})   # 292 / 1646 = 17.7 %
    assert c["option_spread"][0].effect == "ASK YOU" and c["option_spread"][0].value == "buy/sell gap 17.7%"


def test_no_bid_asks():
    c, _ = run("buy", 1, ticker={**TICKER, "best_bid": None})
    assert c["option_spread"][0].effect == "ASK YOU" and "no buyer" in c["option_spread"][0].value


def test_book_delta_arithmetic():
    pos = [
        {"symbol": "BTCUSD", "size": -10, "contract_value": 0.001, "kind": "perpetual_futures", "underlying": "BTC"},
        {"symbol": "P-BTC-44000-251226", "size": 4, "contract_value": 0.001, "kind": "put_options",
         "greeks": {"delta": "-0.4"}, "underlying": "BTC"},
        {"symbol": "ETHUSD", "size": 50, "contract_value": 0.01, "kind": "perpetual_futures", "underlying": "ETH"},
    ]
    before, _, missing = book_delta(pos, "BTC")
    assert before == pytest.approx(-0.0116) and missing == []


def test_total_exposure_over_limit_asks():
    # cap = 5 x 1000 / 45112.3 = 0.11083 BTC; each contract adds 0.52939 x 0.001 = 0.000529 BTC -> 209 contracts
    c, _ = run("buy", 300, equity=EQ)
    card = c["portfolio"][0]
    assert card.effect == "ASK YOU" and card.why_not == "GO at ≤ 209 contracts."


def test_no_jargon_on_card_face():
    c, _ = run("buy", 1)
    for card, _ in c.values():
        words = set(" ".join([card.title, card.value, card.why]).lower().split())
        assert not words & {"delta", "gamma", "theta", "vega", "greeks", "iv", "notional"}
