"""Step-one proof: one signed call and one testnet order, against Delta India TESTNET only.

Run from the project root:  python scripts/prove_testnet.py [--order]
Without --order it only makes the signed wallet call. With --order it buys 1 contract of BTCUSD on testnet and
immediately closes it with a reduce-only sell, printing both order IDs. Keys are read from .env and never printed.
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import TESTNET, Settings  # noqa: E402
from app.delta import DeltaClient, DeltaError  # noqa: E402


async def main(order: bool) -> int:
    s = Settings()
    assert s.trade_base == TESTNET, "refusing: not the testnet base URL"
    print(f"trade base: {s.trade_base}  keys present: {s.has_keys}")
    if not s.has_keys:
        print("FAIL: DELTA_TESTNET_KEY / DELTA_TESTNET_SECRET not found in tripwire/.env")
        return 2
    c = DeltaClient(s.trade_base, s.market_base, s.api_key, s.api_secret)
    try:
        t0 = time.perf_counter()
        w = await c.wallet()
        ms = (time.perf_counter() - t0) * 1000
        usd = [r for r in w.get("result", []) if r.get("asset_symbol") in ("USD", "USDT")]
        print(f"SIGNED CALL OK  GET /v2/wallet/balances  {ms:.0f} ms  net_equity={(w.get('meta') or {}).get('net_equity')}"
              f"  usd_rows={[(r.get('asset_symbol'), r.get('balance')) for r in usd]}")
        if not order:
            return 0
        prod = (await c._request("GET", "/v2/products/BTCUSD"))["result"]
        pid = prod["id"]
        cid = f"tw-proof-{int(time.time())}"
        o = await c.place_order(pid, "buy", 1, cid)
        print(f"TESTNET ORDER OK  id={o.get('id')}  state={o.get('state')}  BTCUSD buy 1 contract (product {pid})")
        o2 = await c.place_order(pid, "sell", 1, cid + "-close", reduce_only=True)
        print(f"TESTNET CLOSE OK  id={o2.get('id')}  state={o2.get('state')}  reduce-only sell 1")
        return 0
    except DeltaError as e:
        print(f"FAIL: {e.code} {e.message} (HTTP {e.status})")
        if e.code in ("ip_not_whitelisted_for_api_key", "unauthorized_ip"):
            print("Whitelist this machine's public IP on the testnet API key (demo.delta.exchange -> API keys).")
        return 1
    finally:
        await c.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main("--order" in sys.argv)))
