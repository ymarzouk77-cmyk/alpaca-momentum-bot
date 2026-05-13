import json
from datetime import date

from mybot.state import BotState, load_state, maybe_reset_halt, save_state


def test_save_and_load_roundtrip(tmp_path):
    path = tmp_path / "state.json"
    s = BotState(
        inception_date="2026-05-13",
        inception_equity=100_000.0,
        inception_spy_close=590.0,
    )
    save_state(path, s)
    loaded = load_state(path)
    assert loaded is not None
    assert loaded.inception_date == "2026-05-13"
    assert loaded.inception_equity == 100_000.0
    assert loaded.inception_spy_close == 590.0
    assert loaded.halted is False


def test_load_missing_returns_none(tmp_path):
    assert load_state(tmp_path / "missing.json") is None


def test_halted_state_persists(tmp_path):
    path = tmp_path / "state.json"
    s = BotState(
        inception_date="2026-05-13",
        inception_equity=100_000,
        inception_spy_close=590,
        halted=True,
        halt_date="2026-05-13",
        halt_reason="kill switch",
    )
    save_state(path, s)
    raw = json.loads(path.read_text())
    assert raw["halted"] is True
    assert raw["halt_reason"] == "kill switch"

    loaded = load_state(path)
    assert loaded.halted is True
    assert loaded.halt_date == "2026-05-13"


def test_auto_reset_clears_halt_when_today_is_after():
    s = BotState(
        inception_date="2026-05-13",
        inception_equity=100_000,
        inception_spy_close=590,
        halted=True,
        halt_date="2026-05-13",
        halt_reason="kill switch",
    )
    reset = maybe_reset_halt(s, date(2026, 5, 14))
    assert reset is True
    assert s.halted is False
    assert s.halt_date is None


def test_auto_reset_no_op_same_day():
    s = BotState(
        inception_date="2026-05-13",
        inception_equity=100_000,
        inception_spy_close=590,
        halted=True,
        halt_date="2026-05-13",
        halt_reason="kill switch",
    )
    reset = maybe_reset_halt(s, date(2026, 5, 13))
    assert reset is False
    assert s.halted is True
