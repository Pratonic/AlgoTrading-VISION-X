"""API guards on order placement. These never reach Delta: each is refused before any network call."""
import os
import tempfile
import time

os.environ["TRIPWIRE_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

c = TestClient(main.app)


def _rec(**kw):
    r = {"id": kw.pop("id"), "at": time.time(), "symbol": "BTCUSD", "side": "buy", "size": 10, "leverage": 10,
         "verdict": "GO", "kind": "crypto_perp", "market_snapshot": {"mark": 45000.0}, "safer": None,
         "what_if": None, "can_place": True}
    r.update(kw)
    main.history.insert(r)
    return r


def test_simulation_is_never_sent():
    _rec(id="sim000001", what_if={"drop_pct": 5})
    r = c.post("/api/place", json={"check_id": "sim000001", "choice": "mine"})
    assert r.status_code == 400 and "simulation" in r.json()["detail"].lower()


def test_stop_cannot_be_placed_as_is():
    _rec(id="stop00001", verdict="STOP")
    r = c.post("/api/place", json={"check_id": "stop00001", "choice": "mine"})
    assert r.status_code == 400


def test_old_check_must_be_redone():
    _rec(id="old000001", at=time.time() - 7200)
    r = c.post("/api/place", json={"check_id": "old000001", "choice": "mine"})
    assert r.status_code == 409


def test_safer_needs_a_safer_order():
    _rec(id="nosafer01", verdict="GO", safer=None)
    r = c.post("/api/place", json={"check_id": "nosafer01", "choice": "safer"})
    assert r.status_code == 400


def test_unknown_check_and_bad_input():
    assert c.post("/api/place", json={"check_id": "nope00000", "choice": "mine"}).status_code == 404
    r = c.post("/api/check", json={"symbol": "BTCUSD", "side": "hold", "size": 1})
    assert r.status_code == 422 and "check the order" in r.json()["detail"].lower()


def test_one_order_per_check():
    _rec(id="claim0001")
    assert main.history.claim_order("claim0001") is True
    assert main.history.claim_order("claim0001") is False


def test_nan_never_reaches_json():
    assert main._clean({"a": float("nan"), "b": [float("inf"), 1.0]}) == {"a": None, "b": [None, 1.0]}


def test_validation_message_is_plain():
    r = c.post("/api/check", json={"symbol": "BTCUSD", "side": "hold", "size": 1})
    assert "side must be buy or sell" in r.json()["detail"] and "^(" not in r.json()["detail"]


def test_stop_mine_returns_the_reason():
    _rec(id="stopwhy01", verdict="STOP", sentence="Tripwire can't read your testnet account.")
    r = c.post("/api/place", json={"check_id": "stopwhy01", "choice": "mine"})
    assert r.status_code == 400 and "testnet account" in r.json()["detail"]
