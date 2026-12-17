"""Order types end to end, without ever reaching Delta: the exact JSON for every order type (docs.delta.exchange
CreateOrderRequest / CreateBracketOrderRequest), sent through a fake HTTP transport, and the /api/place and
/api/protect flows with Delta and the verdict engine replaced by fakes."""
import asyncio
import json
import os
import tempfile
import time
import uuid

import httpx
import pytest

os.environ.setdefault("TRIPWIRE_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.delta import (DeltaClient, DeltaError, order_body, plain_error, position_bracket_body,  # noqa: E402
                       price_str, stop_kind)

TESTNET = "https://cdn-ind.testnet.deltaex.org"
c = TestClient(main.app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------------------------- pure JSON
def test_price_strings_snap_to_tick_without_exponent():
    assert price_str(60000.3, 0.5) == "60000.5"
    assert price_str(60000.2, 0.5) == "60000"
    assert price_str(0.123456, 0.0001) == "0.1235"
    assert price_str(0.00001234, 0.000001) == "0.000012"
    assert price_str(0.0001, 0.5) == "0.5"            # never 0
    assert price_str(123.456) == "123.456"            # no tick known: unchanged


def test_market_order_json():
    b = order_body(27, "buy", 3, "tw-x", {"order_type": "market"})
    assert b == {"product_id": 27, "size": 3, "side": "buy", "order_type": "market_order", "client_order_id": "tw-x",
                 "time_in_force": "gtc", "post_only": False, "reduce_only": False}
    assert order_body(27, "sell", 1, "tw-x") == {**b, "side": "sell", "size": 1}   # no spec = market


def test_limit_order_json_post_only():
    b = order_body(27, "buy", 2, "tw-l", {"order_type": "limit", "limit_price": 59000.26, "post_only": True},
                   tick_size=0.5)
    assert b["order_type"] == "limit_order" and b["limit_price"] == "59000.5"
    assert b["post_only"] is True and b["time_in_force"] == "gtc" and "stop_price" not in b


def test_limit_ioc_reduce_only():
    b = order_body(27, "sell", 2, "tw-l", {"order_type": "limit", "limit_price": 61000, "time_in_force": "ioc",
                                           "reduce_only": True}, tick_size=0.5)
    assert b["time_in_force"] == "ioc" and b["reduce_only"] is True and b["limit_price"] == "61000"


def test_stop_market_json():
    b = order_body(27, "buy", 1, "tw-s", {"order_type": "stop_market", "trigger_price": 62000}, 0.5, mark=60000)
    assert b["order_type"] == "market_order" and "limit_price" not in b
    assert b["stop_order_type"] == "stop_loss_order" and b["stop_price"] == "62000"
    assert b["stop_trigger_method"] == "mark_price"


def test_stop_limit_json():
    b = order_body(27, "sell", 1, "tw-s", {"order_type": "stop_limit", "trigger_price": 58000,
                                           "limit_price": 57900}, 0.5, mark=60000)
    assert b["order_type"] == "limit_order" and b["limit_price"] == "57900" and b["stop_price"] == "58000"
    assert b["stop_order_type"] == "stop_loss_order" and b["stop_trigger_method"] == "mark_price"


def test_stop_trigger_on_the_other_side_is_a_take_profit_type():
    assert stop_kind("buy", 58000, 60000) == "take_profit_order"     # buy the dip
    assert stop_kind("sell", 62000, 60000) == "take_profit_order"
    assert stop_kind("buy", 62000, None) == "stop_loss_order"        # mark unknown: contract default


def test_bracket_on_entry_json():
    b = order_body(27, "buy", 1, "tw-b", {"order_type": "market", "stop_loss": 58000.2, "take_profit": 64000},
                   tick_size=0.5)
    assert b["bracket_stop_loss_price"] == "58000" and b["bracket_take_profit_price"] == "64000"
    assert b["bracket_stop_trigger_method"] == "mark_price"
    only_sl = order_body(27, "buy", 1, "tw-b", {"stop_loss": 58000})
    assert "bracket_take_profit_price" not in only_sl and only_sl["bracket_stop_trigger_method"] == "mark_price"


def test_bad_specs_raise_before_any_request():
    for spec in ({"order_type": "limit"}, {"order_type": "stop_market"}, {"order_type": "fok"},
                 {"time_in_force": "fok"}):
        with pytest.raises(ValueError):
            order_body(27, "buy", 1, "x", spec)


def test_position_bracket_json():
    b = position_bracket_body(27, 58000.3, 64000, 0.5)
    assert b == {"product_id": 27, "stop_loss_order": {"order_type": "market_order", "stop_price": "58000.5"},
                 "take_profit_order": {"order_type": "market_order", "stop_price": "64000"},
                 "bracket_stop_trigger_method": "mark_price"}
    assert "take_profit_order" not in position_bracket_body(27, 58000, None)
    with pytest.raises(ValueError):
        position_bracket_body(27, None, None)


# ---------------------------------------------------------------------------------------------- fake transport
def _client(handler) -> DeltaClient:
    d = DeltaClient(TESTNET, "https://api.india.delta.exchange", "key", "secret")
    d._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return d


def test_place_order_sends_exact_signed_json():
    seen = {}

    def handler(req: httpx.Request):
        seen["path"], seen["body"], seen["h"] = req.url.path, json.loads(req.content), req.headers
        return httpx.Response(200, json={"success": True, "result": {"id": 7, "state": "open"}})

    d = _client(handler)
    spec = {"order_type": "limit", "limit_price": 59000.3, "stop_loss": 58000, "take_profit": 61000}
    r = asyncio.run(d.place_order(27, "buy", 2, "tw-abc", spec, tick_size=0.5))
    assert r["id"] == 7 and seen["path"] == "/v2/orders"
    assert seen["body"] == order_body(27, "buy", 2, "tw-abc", spec, 0.5)
    assert seen["h"]["api-key"] == "key" and seen["h"]["signature"] and seen["h"]["timestamp"]


def test_position_bracket_goes_to_orders_bracket():
    seen = {}

    def handler(req):
        seen["path"], seen["body"] = req.url.path, json.loads(req.content)
        return httpx.Response(200, json={"success": True})

    asyncio.run(_client(handler).create_position_bracket(27, 58000, None, 0.5))
    assert seen["path"] == "/v2/orders/bracket" and seen["body"]["stop_loss_order"]["stop_price"] == "58000"


@pytest.mark.parametrize("payload,code", [
    ({"success": False, "error": {"code": "insufficient_margin", "context": {}}}, "insufficient_margin"),
    ({"success": False, "error": {"code": "immediate_execution_post_only"}}, "immediate_execution_post_only"),
    ({"success": False, "error": {"code": "ip_not_whitelisted_for_api_key"}}, "ip_not_whitelisted_for_api_key"),
    ({"error": "SignatureExpired", "message": "your signature has expired"}, "SignatureExpired"),
])
def test_delta_errors_become_plain_sentences(payload, code):
    d = _client(lambda req: httpx.Response(400 if "success" in payload else 401, json=payload))
    with pytest.raises(DeltaError) as e:
        asyncio.run(d.place_order(27, "buy", 1, "x"))
    assert e.value.code == code
    text = plain_error(e.value)
    assert text and code not in text and "_" not in text


def test_every_required_code_has_a_sentence():
    for code in ("insufficient_margin", "immediate_liquidation", "max_leverage_exceeded", "risk_limits_breached",
                 "out_of_bankruptcy", "immediate_execution_post_only", "no_position_for_reduce_only",
                 "no_position_left_for_reduce_only", "ip_not_whitelisted_for_api_key", "SignatureExpired"):
        assert "Delta said" not in plain_error(DeltaError(code))
    assert plain_error(DeltaError("weird_code", "x")) == "Delta said: weird_code x"


# ---------------------------------------------------------------------------------------------- /api/check input
@pytest.mark.parametrize("extra,word", [
    ({"order_type": "limit"}, "limit price"),
    ({"order_type": "stop_limit", "limit_price": 100}, "trigger price"),
    ({"order_type": "stop_market"}, "trigger price"),
    ({"order_type": "market", "post_only": True}, "post-only"),
    ({"order_type": "limit", "limit_price": 100, "post_only": True, "time_in_force": "ioc"}, "post-only"),
    ({"order_type": "limit", "limit_price": -5}, "limit_price"),
    ({"time_in_force": "fok"}, "time_in_force"),
    ({"order_type": "iceberg"}, "order_type"),
])
def test_check_rejects_inconsistent_orders(extra, word):
    r = c.post("/api/check", json={"symbol": "BTCUSD", "side": "buy", "size": 1, **extra})
    assert r.status_code == 422 and word in r.json()["detail"]


def test_spec_normalization_and_hash():
    o = main.CheckIn(symbol="btcusd", side="buy", size=1, limit_price=50000, trigger_price=49000)
    s = main.order_spec(o)
    assert o.leverage == 1 and s["order_type"] == "market" and s["limit_price"] is None and s["trigger_price"] is None
    o2 = main.CheckIn(**s)
    assert main.spec_hash(main.order_spec(o2)) == main.spec_hash(s)
    assert main.spec_hash({**s, "stop_loss": 1.0}) != main.spec_hash(s)


# ---------------------------------------------------------------------------------------------- /api/place flow
def _check(spec: dict, **kw) -> str:
    o = main.CheckIn(**spec)
    sp = main.order_spec(o)
    rid = "ord" + uuid.uuid4().hex[:9]
    rec = {"id": rid, "at": time.time(), "symbol": o.symbol, "side": o.side, "size": o.size, "leverage": o.leverage,
           "verdict": "GO", "kind": "crypto_perp", "market_snapshot": {"mark": 60000.0}, "safer": None,
           "what_if": None, "can_place": True, "order_spec": sp, "spec_hash": main.spec_hash(sp)}
    rec.update(kw)
    main.history.insert(rec)
    return rid


@pytest.fixture
def fake_delta(monkeypatch):
    """Delta testnet and the verdict engine replaced: records what would be sent."""
    calls = {"rechecked": [], "placed": [], "leverage": []}

    async def run_check(o):
        calls["rechecked"].append(main.order_spec(o))
        return {"id": "re" + uuid.uuid4().hex[:8], "verdict": "GO", "can_place": True,
                "spec_hash": main.spec_hash(main.order_spec(o)),
                "market_snapshot": {"mark": 60000.0, "testnet_mark": 60010.0}}

    async def products():
        return {"BTCUSD": {"id": 84, "tick_size": "0.5", "contract_type": "perpetual_futures"}}

    async def set_lev(pid, lev):
        calls["leverage"].append(lev)

    async def get_lev(pid):
        return calls["leverage"][-1]

    async def place(pid, side, size, cid, spec, tick, mark):
        calls["placed"].append(order_body(pid, side, size, cid, spec, tick, mark))
        if calls.get("fail"):
            raise calls["fail"]
        return {"id": 991, "state": "open"}

    monkeypatch.setattr(main, "verdictlib", main.verdictlib or object())
    monkeypatch.setattr(main, "run_check", run_check)
    monkeypatch.setattr(main.account, "testnet_products", products)
    monkeypatch.setattr(main.client, "set_order_leverage", set_lev)
    monkeypatch.setattr(main.client, "order_leverage", get_lev)
    monkeypatch.setattr(main.client, "place_order", place)
    return calls


def test_place_rechecks_and_sends_the_full_spec(fake_delta):
    spec = {"symbol": "BTCUSD", "side": "buy", "size": 2, "leverage": 3, "order_type": "limit",
            "limit_price": 59000.3, "stop_loss": 57000, "take_profit": 63000, "post_only": True}
    rid = _check(spec)
    r = c.post("/api/place", json={"check_id": rid, "choice": "mine"}).json()
    assert r["ok"] and r["status"] == "sent" and r["order_id"] == "991"
    re = fake_delta["rechecked"][0]
    assert re["order_type"] == "limit" and re["limit_price"] == 59000.3 and re["stop_loss"] == 57000
    body = fake_delta["placed"][0]
    assert body["limit_price"] == "59000.5" and body["bracket_stop_loss_price"] == "57000" and body["post_only"]
    assert fake_delta["leverage"] == [3.0] and r["body"] == body
    assert main.history.get(rid)["placement"]["status"] == "sent"


def test_place_safer_uses_the_engines_safer_spec(fake_delta):
    rid = _check({"symbol": "BTCUSD", "side": "buy", "size": 50, "leverage": 20}, verdict="REDUCE",
                 safer={"size": 5, "leverage": 4, "stop_loss": 58000, "sentence": "x"})
    r = c.post("/api/place", json={"check_id": rid, "choice": "safer"}).json()
    assert r["ok"]
    body = fake_delta["placed"][0]
    assert body["size"] == 5 and body["bracket_stop_loss_price"] == "58000" and fake_delta["leverage"] == [4.0]


def test_refusal_is_plain_and_frees_the_check(fake_delta):
    fake_delta["fail"] = DeltaError("insufficient_margin", "", 400)
    rid = _check({"symbol": "BTCUSD", "side": "buy", "size": 1})
    r = c.post("/api/place", json={"check_id": rid, "choice": "mine"}).json()
    assert not r["ok"] and r["status"] == "refused" and r["code"] == "insufficient_margin"
    assert "margin" in r["error"] and "insufficient_margin" not in r["error"]
    assert main.history.get(rid)["placement"]["status"] == "refused"
    assert main.history.claim_order(rid) is True          # may be tried again


def test_timeout_then_not_found_is_unknown_and_keeps_the_claim(fake_delta, monkeypatch):
    fake_delta["fail"] = DeltaError("timeout", "POST /v2/orders timed out")

    async def lookup(cid):
        raise DeltaError("http_404", "", 404)
    monkeypatch.setattr(main.client, "order_by_client_id", lookup)
    rid = _check({"symbol": "BTCUSD", "side": "sell", "size": 1})
    r = c.post("/api/place", json={"check_id": rid, "choice": "mine"}).json()
    assert r["status"] == "unknown" and "Check your open orders" in r["error"]
    assert main.history.get(rid)["placement"]["status"] == "unknown"
    assert main.history.claim_order(rid) is False         # never resent blindly


def test_timeout_then_found_counts_as_sent(fake_delta, monkeypatch):
    fake_delta["fail"] = DeltaError("network_error", "x")

    async def lookup(cid):
        return {"id": 555, "state": "filled"}
    monkeypatch.setattr(main.client, "order_by_client_id", lookup)
    rid = _check({"symbol": "BTCUSD", "side": "buy", "size": 1})
    r = c.post("/api/place", json={"check_id": rid, "choice": "mine"}).json()
    assert r["ok"] and r["order_id"] == "555"


def test_unexpected_error_releases_the_claim(fake_delta, monkeypatch):
    async def broken():
        raise KeyError("id")
    monkeypatch.setattr(main.account, "testnet_products", broken)
    rid = _check({"symbol": "BTCUSD", "side": "buy", "size": 1})
    r = c.post("/api/place", json={"check_id": rid, "choice": "mine"})
    assert r.status_code == 500 and not fake_delta["placed"]
    assert main.history.claim_order(rid) is True


def test_tampered_spec_is_refused(fake_delta):
    rid = _check({"symbol": "BTCUSD", "side": "buy", "size": 1})
    rec = main.history.get(rid)
    main.history._db.execute("UPDATE checks SET payload=? WHERE id=?",
                             (json.dumps({**rec, "order_spec": {**rec["order_spec"], "size": 99}}), rid))
    r = c.post("/api/place", json={"check_id": rid, "choice": "mine"})
    assert r.status_code == 409 and not fake_delta["placed"]


# ---------------------------------------------------------------------------------------------- /api/protect
@pytest.fixture
def long_position(monkeypatch):
    sent = []

    async def read(max_age_s=2.0):
        return {"ok": True, "positions": [{"symbol": "BTCUSD", "size": 10, "entry_price": 60000, "mark_price": 61000,
                                           "liquidation_price": 50000, "product_id": 84}]}

    async def products():
        return {"BTCUSD": {"id": 84, "tick_size": "0.5"}}

    async def bracket(pid, sl, tp, tick):
        sent.append(position_bracket_body(pid, sl, tp, tick))
        return {}
    monkeypatch.setattr(main.account, "read", read)
    monkeypatch.setattr(main.account, "testnet_products", products)
    monkeypatch.setattr(main.client, "create_position_bracket", bracket)
    return sent


def test_protect_sends_bracket_for_open_position(long_position):
    r = c.post("/api/protect", json={"symbol": "btcusd", "stop_loss": 59000.2, "take_profit": 65000}).json()
    assert r["ok"] and r["stop_loss"] == 59000.0 and r["take_profit"] == 65000.0
    assert long_position[0]["product_id"] == 84 and long_position[0]["bracket_stop_trigger_method"] == "mark_price"


@pytest.mark.parametrize("body,word", [
    ({"stop_loss": 62000}, "below the price now"),
    ({"stop_loss": 49000}, "liquidation"),
    ({"take_profit": 60500}, "above the price now"),
    ({}, "stop-loss, a target"),
])
def test_protect_refuses_wrong_side(long_position, body, word):
    r = c.post("/api/protect", json={"symbol": "BTCUSD", **body})
    assert r.status_code in (400, 422) and word in r.json()["detail"] and not long_position


def test_protect_needs_a_position(long_position):
    r = c.post("/api/protect", json={"symbol": "ETHUSD", "stop_loss": 1000})
    assert r.status_code == 400 and "no open ETHUSD position" in r.json()["detail"]


def test_limits_endpoint_has_help():
    r = c.get("/api/limits").json()
    assert {"limits", "defaults", "bounds", "help"} <= set(r)
