"""app.market: parsing and classification on REAL captured Delta India responses (tests/fixtures/market_*.json,
captured from api.india.delta.exchange and wss://public-socket.india.delta.exchange on 2026-12-17), plus one
live check that is skipped when offline."""
import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest

from app.market import (MarketData, NoLiveData, apply_ws_message, classify, expiry_param, normalize_product,
                        parse_orderbook, parse_rest_ticker)

FX = Path(__file__).parent / "fixtures"


def fx(name):
    return json.loads((FX / f"market_{name}.json").read_text())


PRODUCTS = {p["symbol"]: p for p in fx("products")["response"]["result"]}


def test_classification_uses_real_fields():
    kinds = {s: classify(p) for s, p in PRODUCTS.items()}
    assert kinds["BTCUSD"] == kinds["ETHUSD"] == kinds["DOGEUSD"] == "crypto_perp"
    assert kinds["AAPLBUSD"] == kinds["NVDABUSD"] == "stock_perp"
    assert kinds["SPYBUSD"] == kinds["QQQBUSD"] == kinds["TQQQBUSD"] == "etf_perp"
    assert kinds["XAUTUSD"] == kinds["PAXGUSD"] == kinds["SILVERUSD"] == kinds["OILUSD"] == "commodity_perp"
    assert kinds["C-BTC-47200-191226"] == kinds["P-BTC-47200-191226"] == kinds["C-XAUT-3570-181226"] == "option"
    assert kinds["MV-BTC-45000-171226"] == "other"   # MOVE (straddle) options
    assert kinds["ETH_INR"] == "other"               # spot


def test_normalize_product_fields_and_units():
    b = normalize_product(PRODUCTS["BTCUSD"])
    assert b["id"] == 27 and b["underlying"] == "BTC" and b["contract_value"] == 0.001
    assert b["initial_margin_pct"] == 0.5 and b["maintenance_margin_pct"] == 0.25   # percent of notional
    assert b["taker_fee"] == 0.0005 and b["expiry"] is None and b["option_type"] is None
    c = normalize_product(PRODUCTS["C-BTC-47200-191226"])
    assert c["option_type"] == "call" and c["strike"] == 47200.0 and c["expiry"].startswith("2026-12-19")
    p = normalize_product(PRODUCTS["P-BTC-47200-191226"])
    assert p["option_type"] == "put"
    keys = {"symbol", "id", "kind", "contract_type", "underlying", "description", "contract_value", "contract_unit",
            "tick_size", "maintenance_margin_pct", "initial_margin_pct", "taker_fee", "maker_fee", "expiry",
            "strike", "option_type", "trading_status", "state", "max_leverage_notional", "price_band"}
    assert keys <= set(b)
    assert b["tick_size"] == 0.5 and b["maker_fee"] == 0.0002
    assert b["max_leverage_notional"] == 100000.0 and b["price_band"] == 5.0     # USD; percent from mark


def test_rest_ticker_parse():
    r = fx("ticker_btcusd")["response"]["result"]
    t = parse_rest_ticker(r, 123.0)
    assert t["symbol"] == "BTCUSD" and t["source"] == "rest" and t["received_at"] == 123.0
    assert t["mark_price"] == float(r["mark_price"]) and t["last_price"] == r["close"]
    assert t["best_bid"] == float(r["quotes"]["best_bid"]) < t["best_ask"] == float(r["quotes"]["best_ask"])
    assert t["funding_rate"] == float(r["funding_rate"]) and t["greeks"] is None and t["mark_iv"] is None
    assert abs(t["exchange_ts"] - r["timestamp"] / 1e6) < 1e-6


def test_option_chain_rows_have_greeks():
    for r in fx("chain_btc")["response"]["result"]:
        t = parse_rest_ticker(r, 1.0)
        assert set(t["greeks"]) == {"delta", "gamma", "theta", "vega", "rho"}
        assert t["mark_iv"] is not None and t["strike"] > 0
        assert (t["greeks"]["delta"] > 0) == (r["contract_type"] == "call_options")


def test_ws_messages_merge_into_snapshot():
    msgs = fx("ws")["messages"]
    book: dict = {}
    # quotes and funding alone never create a snapshot (no mark price yet)
    assert apply_ws_message(book, msgs["ob_l1:BTCUSD"], 1.0) == [] and book == {}
    assert apply_ws_message(book, msgs["ticker:BTCUSD"], 2.0) == ["BTCUSD"]
    t = book["BTCUSD"]
    d = msgs["ticker:BTCUSD"]["d"][0]
    assert t["mark_price"] == float(d["m"]) and t["best_ask"] == float(d["q"][0]) and t["best_bid"] == float(d["q"][2])
    assert t["spot_price"] == float(msgs["ticker:BTCUSD"]["sp"]) and t["greeks"] is None and t["source"] == "ws"
    apply_ws_message(book, msgs["mark_price:MARK:BTCUSD"], 3.0)
    assert t["mark_price"] == float(msgs["mark_price:MARK:BTCUSD"]["p"]) and t["received_at"] == 3.0
    apply_ws_message(book, msgs["funding_rate:BTCUSD"], 4.0)
    assert t["funding_rate"] == msgs["funding_rate:BTCUSD"]["fr"] and t["received_at"] == 3.0
    apply_ws_message(book, msgs["ob_l1:BTCUSD"], 5.0)
    assert t["best_ask"] == float(msgs["ob_l1:BTCUSD"]["ap"])


def test_ws_option_ticker_greeks_order():
    msgs = fx("ws")["messages"]
    key = next(k for k in msgs if k.startswith("ticker:C-"))
    book: dict = {}
    apply_ws_message(book, msgs[key], 1.0)
    t = book[key.split(":", 1)[1]]
    g = msgs[key]["d"][0]["g"]  # docs order: delta, gamma, rho, theta, vega
    assert t["greeks"] == {"delta": float(g[0]), "gamma": float(g[1]), "rho": float(g[2]),
                           "theta": float(g[3]), "vega": float(g[4])}
    assert t["mark_iv"] == float(msgs[key]["d"][0]["qiv"][2])
    apply_ws_message(book, msgs["heartbeat:"], 2.0)
    apply_ws_message(book, msgs["subscriptions:"], 2.0)
    assert t["received_at"] == 1.0


def test_orderbook_parse_and_expiry_param():
    ob = parse_orderbook(fx("l2_btcusd")["response"]["result"], 5, 9.0)
    assert len(ob["bids"]) == len(ob["asks"]) == 5
    assert ob["bids"][0][0] < ob["asks"][0][0]
    assert ob["bids"] == sorted(ob["bids"], reverse=True)
    assert expiry_param("2026-12-19") == expiry_param("19-12-2026") == expiry_param("2026-12-19T12:00:00Z") \
        == "19-12-2026"


def _replay_transport():
    """Serve the captured real responses by path, so the REST code paths run without a network."""
    routes = {"/v2/tickers/BTCUSD": fx("ticker_btcusd")["response"],
              "/v2/tickers/NOPEUSD": fx("ticker_unknown")["response"],
              "/v2/l2orderbook/BTCUSD": fx("l2_btcusd")["response"],
              "/v2/history/candles": fx("candles_mark_btcusd_1h")["response"],
              "/v2/products": {"success": True, "result": list(PRODUCTS.values()), "meta": {"after": None}},
              "/v2/tickers": fx("chain_btc")["response"]}
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url)
        if req.url.path == "/v2/tickers/DOWN":
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=routes[req.url.path])
    return httpx.MockTransport(handler), seen


def test_rest_paths_with_replayed_responses():
    async def go():
        tr, seen = _replay_transport()
        md = MarketData(http=httpx.AsyncClient(transport=tr))
        cat = await md.catalog()
        assert len(cat) == len(PRODUCTS) and md.product("SPYBUSD")["kind"] == "etf_perp"
        t = await md.ticker_fresh("BTCUSD")
        assert t["source"] == "rest" and md.ticker("BTCUSD")["mark_price"] == t["mark_price"]
        assert "BTCUSD" in md.status()["subscribed"] and md.status()["fallback"] == "rest"
        with pytest.raises(NoLiveData):
            await md.ticker_fresh("NOPEUSD")   # Delta answers success with result null
        with pytest.raises(NoLiveData):
            await md.ticker_fresh("DOWN")
        ob = await md.orderbook("BTCUSD", 3)
        assert len(ob["bids"]) == 3
        req = fx("candles_mark_btcusd_1h")["request"]
        cs = await md.candles("MARK:BTCUSD", "1h", req["start"], req["end"])
        assert [c["time"] for c in cs] == sorted(c["time"] for c in cs) and len(cs) >= 10
        chain = await md.option_chain("BTC", "2026-12-19")
        assert chain and all(r["option_type"] in ("call", "put") for r in chain)
        assert any(u.params.get("expiry_date") == "19-12-2026" for u in seen)
        gen = md.stream(["BTCUSD", "NOPEUSD"], interval=0)
        snap = await gen.__anext__()
        assert snap["BTCUSD"]["mark_price"] and snap["NOPEUSD"] is None
        await gen.aclose()
    asyncio.run(go())


def test_stale_ws_copy_triggers_rest():
    async def go():
        tr, seen = _replay_transport()
        md = MarketData(http=httpx.AsyncClient(transport=tr))
        md.subscribe(["BTCUSD"])
        apply_ws_message(md._book, fx("ws")["messages"]["ticker:BTCUSD"], time.time() - 60)
        t = await md.ticker_fresh("BTCUSD", max_age_s=5)
        assert t["source"] == "rest" and len(seen) == 1
        apply_ws_message(md._book, fx("ws")["messages"]["mark_price:MARK:BTCUSD"], time.time())
        t = await md.ticker_fresh("BTCUSD", max_age_s=5)
        assert t["source"] == "ws" and len(seen) == 1
    asyncio.run(go())


def test_live_production_feed():
    async def go():
        md = MarketData()
        try:
            try:
                await md.start()
                assert md.status()["catalog_size"] > 100
            except NoLiveData as e:
                pytest.skip(f"offline: {e}")
            t = await md.ticker_fresh("BTCUSD")
            assert t["mark_price"] > 0
            for _ in range(40):            # give the public socket up to ~10 s
                if md.status()["ws_connected"] and (md.ticker("BTCUSD") or {}).get("source") == "ws":
                    break
                await asyncio.sleep(0.25)
            assert md.ticker("BTCUSD")["source"] == "ws", md.status()
        finally:
            await md.stop()
    try:
        httpx.get("https://api.india.delta.exchange/v2/products/BTCUSD", timeout=5)
    except httpx.HTTPError:
        pytest.skip("offline")
    asyncio.run(go())
