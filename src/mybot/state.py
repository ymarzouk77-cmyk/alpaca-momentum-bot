"""Persistent bot state in `data/state.json`.

Two pieces of data we need to survive process restarts:
    1. Inception baseline (equity + SPY close) for since-inception P&L.
    2. Kill-switch halt status (date the switch tripped; auto-resets next market day).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path


@dataclass
class BotState:
    inception_date: str  # ISO date "YYYY-MM-DD"
    inception_equity: float
    inception_spy_close: float
    halted: bool = False
    halt_date: str | None = None
    halt_reason: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "BotState":
        return cls(
            inception_date=d["inception_date"],
            inception_equity=float(d["inception_equity"]),
            inception_spy_close=float(d["inception_spy_close"]),
            halted=bool(d.get("halted", False)),
            halt_date=d.get("halt_date"),
            halt_reason=d.get("halt_reason"),
        )


def state_path(project_root: Path) -> Path:
    return project_root / "data" / "state.json"


def load_state(path: Path) -> BotState | None:
    if not path.exists():
        return None
    return BotState.from_dict(json.loads(path.read_text()))


def save_state(path: Path, state: BotState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state.to_dict(), indent=2))


def maybe_reset_halt(state: BotState, today: date) -> bool:
    """Auto-reset the kill switch when today > halt_date. Returns True if reset happened."""
    if not state.halted or not state.halt_date:
        return False
    halted_on = date.fromisoformat(state.halt_date)
    if today > halted_on:
        state.halted = False
        state.halt_date = None
        state.halt_reason = None
        return True
    return False
