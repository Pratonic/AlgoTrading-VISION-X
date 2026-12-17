"""Download and cache Delta India public 1h candles (no API key). Cache: backtest/data/<symbol>_<start>_<end>.json"""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

BASE = "https://api.india.delta.exchange/v2/history/candles"
UA = "tripwire-backtest/0.1"
DATA = Path(__file__).resolve().parent / "data"
H = 3600


def _get(symbol: str, start: int, end: int) -> list[dict]:
    url = f"{BASE}?resolution=1h&symbol={symbol}&start={start}&end={end}"
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read())
            if not d.get("success"):
                raise RuntimeError(str(d)[:300])
            return d["result"]
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
    return []


def candles(symbol: str, start: int, end: int) -> list[dict]:
    """Ascending by time, de-duplicated. Cached on disk."""
    DATA.mkdir(exist_ok=True)
    f = DATA / f"{symbol.replace(':', '_')}_{start}_{end}.json"
    if f.exists():
        return json.loads(f.read_text())
    out: dict[int, dict] = {}
    s = start
    while s < end:
        e = min(end, s + 1999 * H)
        for c in _get(symbol, s, e):
            out[int(c["time"])] = c
        s = e
        time.sleep(0.3)
    rows = [out[t] for t in sorted(out)]
    f.write_text(json.dumps(rows))
    return rows
