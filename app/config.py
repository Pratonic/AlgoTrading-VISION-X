"""Settings from environment variables. Keys never live in the repo."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

TESTNET = "https://cdn-ind.testnet.deltaex.org"
PRODUCTION = "https://api.india.delta.exchange"


def _load_dotenv() -> None:
    p = Path(__file__).resolve().parent.parent / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


@dataclass
class Settings:
    api_key: str = field(default_factory=lambda: os.environ.get("DELTA_TESTNET_KEY", ""))
    api_secret: str = field(default_factory=lambda: os.environ.get("DELTA_TESTNET_SECRET", ""))
    trade_base: str = field(default_factory=lambda: os.environ.get("DELTA_BASE_URL", TESTNET).rstrip("/"))
    # Public candles for the drift fingerprint. No key is ever sent here.
    market_base: str = field(default_factory=lambda: os.environ.get("MARKET_DATA_BASE_URL", PRODUCTION).rstrip("/"))
    webhook_token: str = field(default_factory=lambda: os.environ.get("WEBHOOK_TOKEN", ""))
    admin_token: str = field(default_factory=lambda: os.environ.get("ADMIN_TOKEN", ""))
    db_path: str = field(default_factory=lambda: os.environ.get(
        "TRIPWIRE_DB", str(Path(__file__).resolve().parent.parent / "tripwire.db")))
    timeout_s: float = float(os.environ.get("DELTA_TIMEOUT_S", "5"))

    def __post_init__(self) -> None:
        if self.trade_base != TESTNET:
            raise RuntimeError(f"Refusing to trade against {self.trade_base}: this prototype is testnet only.")

    @property
    def webhook_enabled(self) -> bool:
        """The webhook stays off unless a real shared secret (16+ chars, not the example) is set."""
        return len(self.webhook_token) >= 16 and self.webhook_token != "change-me"

    @property
    def has_keys(self) -> bool:
        return bool(self.api_key and self.api_secret)


