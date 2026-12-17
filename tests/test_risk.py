"""Hand-computed examples from the quant review (BTCUSD: cv 0.001, MM 0.25%, taker 0.05%, maker 0.02%)."""
import math

import pytest

from app import risk

CV, MM, TK, MK = 0.001, 0.0025, 0.0005, 0.0002


def test_A_long_limit_with_stop_and_target():
    # E 100,000 limit (maker in), SL 98,500 (taker out + 0.02% slip): r = 1.5 + 0.02 + 0.04925 + 0.0197 = 1.58895
    r = risk.risk_per_contract(100000, CV, MK, TK, stop=98500, slip_pct=0.02)
    assert r["r"] == pytest.approx(1.58895)
    assert risk.fit_size(10.0, r["r"]) == 6                      # R = 1% of $1,000
    liq = risk.liq_price_isolated(100000, 10, MM, True)
    assert liq == pytest.approx(90250)
    assert risk.stop_before_liq(98500, liq, 0.1, True)
    assert risk.max_lev_for_stop(100000, 98500, MM, 0.1) == 54
    rw = risk.reward(100000, 98500, 103000, CV, MK, MK, r["r"])  # maker exit at target
    assert rw["gain_per_contract"] == pytest.approx(2.9594)
    assert rw["rr"] == pytest.approx(2.9594 / 1.58895)
    assert rw["breakeven_win_pct"] == pytest.approx(100 / (1 + 2.9594 / 1.58895))


def test_B_short_market_with_stop():
    r = risk.risk_per_contract(99990, CV, TK, TK, stop=101000, slip_pct=0.02)
    assert r["r"] == pytest.approx(1.01 + 0.049995 + 0.0505 + 0.0202)
    assert risk.fit_size(20.0, r["r"]) == 17
    liq = risk.liq_price_isolated(99990, 25, MM, False)
    assert liq == pytest.approx(99990 * (1 + 0.04 - 0.0025))
    assert risk.stop_before_liq(101000, liq, 0.1, False)
    assert risk.max_lev_for_stop(99990, 101000, MM, 0.1) == 73


def test_C_stop_beyond_liquidation_fails_R1():
    liq = risk.liq_price_isolated(100000, 50, MM, True)
    assert liq == pytest.approx(98250)
    assert not risk.stop_before_liq(97000, liq, 0.1, True)
    assert risk.max_lev_for_stop(100000, 97000, MM, 0.1) == 29


def test_D_no_stop_isolated_margin_cap_and_bad_day():
    # 10x, fill 100,010: margin per contract 10.001; bad day 3 x 2% = 6% -> 6.0006 < margin
    r = risk.risk_per_contract(100010, CV, TK, TK, lev=10, sig_T=0.02)
    assert r["move"] == pytest.approx(0.06 * 100.01)
    assert r["basis"] == "bad_day"
    r2 = risk.risk_per_contract(100010, CV, TK, TK, lev=50, sig_T=0.02)      # margin 2.0002 < bad day
    assert r2["move"] == pytest.approx(2.0002) and r2["basis"] == "margin"
    r3 = risk.risk_per_contract(100010, CV, TK, TK, lev=50, sig_T=0.02, cross=True)
    assert r3["move"] == pytest.approx(6.0006)


def test_probability_of_touch_matches_formula_and_leverage_search():
    s = 0.025
    d = math.log(100000 / risk.liq_price_isolated(100000, 10, MM, True))
    k = 1 + 0.25 * min(1, d / (3 * s))
    assert risk.p_touch(d, s) == pytest.approx(2 * (1 - risk._N.cdf(d / (k * s))))
    L = risk.max_lev_for_prob(100000, MM, s, 0.02, True, 200)
    assert risk.p_liquidation(100000, risk.liq_price_isolated(100000, L, MM, True), s) <= 0.02
    assert risk.p_liquidation(100000, risk.liq_price_isolated(100000, L + 1, MM, True), s) > 0.02


def test_fill_probability():
    assert risk.p_fill(100000, 100500, 0.02, True) == 1.0          # marketable buy
    p = risk.p_fill(100000, 99000, 0.02, True)
    assert 0 < p < 1


def test_ewma_sigma_constant_returns():
    closes = [100 * math.exp(0.01 * (i % 2)) for i in range(200)]   # alternating +-1% moves
    s = risk.ewma_sigma_hourly(closes)
    assert s == pytest.approx(0.01, rel=1e-6)
    assert risk.ewma_sigma_hourly(closes[:30]) is None


def test_stop_for_budget_inverts_risk():
    s = risk.stop_for_budget(100000, CV, 6, 10.0, MK, TK, 0.02, True)
    r = risk.risk_per_contract(100000, CV, MK, TK, stop=s, slip_pct=0.02)["r"]
    assert 6 * r == pytest.approx(10.0, rel=1e-3)
