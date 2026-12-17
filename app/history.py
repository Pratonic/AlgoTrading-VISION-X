"""Every check is stored as it was shown, so any past verdict can be replayed exactly (SQLite, one file)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time


def _status(order_id, choice, error) -> str | None:
    """sent | recheck (an automatic re-check, never placeable) | unknown (timed out; check Delta) | refused | sending | None (nothing sent)."""
    if order_id:
        return "sent"
    if choice == "recheck":
        return "recheck"
    if error and error.startswith("unknown"):
        return "unknown"
    if choice == "sending":
        return "sending"
    if error:
        return "refused"
    return None


class History:
    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("""CREATE TABLE IF NOT EXISTS checks (
                id TEXT PRIMARY KEY, at REAL, symbol TEXT, side TEXT, size INTEGER, verdict TEXT,
                simulated INTEGER, mark REAL, kind TEXT, payload TEXT,
                order_id TEXT, order_choice TEXT, order_size INTEGER, order_at REAL, order_error TEXT)""")
            self._db.commit()

    def insert(self, rec: dict) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO checks (id, at, symbol, side, size, verdict, simulated, mark, kind, payload) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (rec["id"], rec["at"], rec["symbol"], rec["side"], rec["size"], rec["verdict"],
                 1 if rec.get("what_if") else (2 if rec.get("auto") else 0),   # 2 = automatic check while typing
                 (rec.get("market_snapshot") or {}).get("mark"), rec.get("kind"),
                 json.dumps(rec, default=str)))
            self._db.commit()

    def get(self, cid: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT payload, order_id, order_choice, order_size, order_at, order_error "
                                   "FROM checks WHERE id=?", (cid,)).fetchone()
        if not row:
            return None
        rec = json.loads(row[0])
        # "placement" = what was sent to Delta for this check; "order" stays the order spec that was checked.
        rec["placement"] = {"order_id": row[1], "choice": row[2], "size": row[3], "at": row[4], "error": row[5],
                            "status": _status(row[1], row[2], row[5])} if (row[1] or row[5]) else None
        return rec

    def set_order(self, cid: str, order_id: str | None, choice: str, size: int | None, error: str | None) -> None:
        with self._lock:
            self._db.execute("UPDATE checks SET order_id=?, order_choice=?, order_size=?, order_at=?, order_error=? "
                             "WHERE id=?", (order_id, choice, size, time.time(), error, cid))
            self._db.commit()

    def record_refusal(self, cid: str, choice: str, size: int | None, error: str) -> None:
        """Delta refused (nothing was sent): keep the reason and free the check so it can be tried again."""
        with self._lock:
            self._db.execute("UPDATE checks SET order_id=NULL, order_choice=NULL, order_size=?, order_at=?, "
                             "order_error=? WHERE id=?", (size, time.time(), f"refused: {error}", cid))
            self._db.commit()

    def claim_order(self, cid: str) -> bool:
        """One order per check: returns False if an order was already sent (or is being sent) for it."""
        with self._lock:
            cur = self._db.execute("UPDATE checks SET order_choice='sending' WHERE id=? AND order_choice IS NULL",
                                   (cid,))
            self._db.commit()
            return cur.rowcount == 1

    def release(self, cid: str) -> None:
        with self._lock:
            self._db.execute("UPDATE checks SET order_choice=NULL WHERE id=? AND order_choice='sending'", (cid,))
            self._db.commit()

    def recent(self, limit: int = 50, include_simulated: bool = False) -> list[dict]:
        q = ("SELECT id, at, symbol, side, size, verdict, simulated, mark, kind, order_id, order_choice, order_size, "
             "order_error, payload FROM checks ")
        if not include_simulated:
            # typing-time checks are listed only if an order was sent from them
            q += ("WHERE simulated=0 OR (simulated=2 AND order_choice IS NOT NULL AND order_choice NOT IN "
                  "('recheck','sending')) ")
        q += "ORDER BY at DESC LIMIT ?"
        with self._lock:
            rows = self._db.execute(q, (max(1, min(limit, 500)),)).fetchall()
        keys = ["id", "at", "symbol", "side", "size", "verdict", "simulated", "mark", "kind", "order_id",
                "order_choice", "order_size", "order_error"]
        out = []
        for r in rows:
            item = dict(zip(keys, r[:-1]))
            try:
                pl = json.loads(r[-1])
            except ValueError:
                pl = {}
            item["why"] = pl.get("reason_short") or pl.get("sentence")   # one line, as shown at the time
            item["leverage"] = pl.get("leverage")
            item["order_type"] = (pl.get("order_spec") or {}).get("order_type", "market")
            item["order_status"] = _status(item["order_id"], item["order_choice"], item["order_error"])
            out.append(item)
        return out

    def payloads(self, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT payload, order_id, order_choice, order_size FROM checks "
                                    "WHERE simulated=0 ORDER BY at DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for p, oid, ch, osz in rows:
            rec = json.loads(p)
            rec["placement"] = {"order_id": oid, "choice": ch, "size": osz}
            out.append(rec)
        return out
