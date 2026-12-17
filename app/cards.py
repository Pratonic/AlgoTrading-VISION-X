"""The "why" of every verdict: one card per check. Shared by verdict.py, options.py and the UI.

Every number on a card is computed by code from a named source. An LLM may only rephrase text.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

PASS_, WARN, FAIL, INFO = "pass", "warn", "fail", "info"


@dataclass
class Card:
    key: str            # price | order | size | liquidation | portfolio | reward | option_expiry | option_spread | ...
    title: str          # plain title, e.g. "Price freshness"
    status: str         # pass | warn | fail | info
    value: str          # the live value, plain words and numbers
    limit: str          # the trader's own setting it is compared with
    why: str            # why it matters, at most two short sentences
    effect: str = ""    # what it did to the order: "", "REDUCE", "ASK YOU", "STOP"
    source: str = ""    # Delta India production | Delta testnet | Tripwire calculation
    maths: dict = field(default_factory=dict)   # raw inputs ("show the maths")
    why_not: str = ""   # the smallest change that would flip the result
    formula: str = ""   # plain formula with the numbers plugged in

    def to_dict(self) -> dict:
        return asdict(self)
