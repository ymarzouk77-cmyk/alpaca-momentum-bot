import json
from unittest.mock import patch

import pandas as pd

from mybot import calibration


def _write_log(tmp_path, events):
    p = tmp_path / "signals.log"
    p.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    return p


def test_load_decisions_ignores_non_decision_events(tmp_path):
    p = _write_log(tmp_path, [
        {"event": "unrelated", "foo": "bar"},
        {
            "event": "dual_momentum_decision",
            "decision_date": "2023-01-31",
            "execution_date": "2023-02-01",
            "spy_return": 0.10,
            "efa_return": 0.05,
            "agg_return": 0.02,
            "equity_choice": "SPY",
            "target": "SPY",
            "current_position": None,
            "will_trade": True,
        },
    ])
    decisions = calibration.load_decisions_from_signals_log(p)
    assert len(decisions) == 1
    d = decisions[0]
    assert d.picked == "SPY"
    assert d.will_trade is True
    assert d.returns_at_decision == {"SPY": 0.10, "EFA": 0.05, "AGG": 0.02}


def test_load_missing_file_returns_empty(tmp_path):
    assert calibration.load_decisions_from_signals_log(tmp_path / "missing.log") == []


def test_score_decisions_picks_realized_best(tmp_path):
    decision = calibration.Decision(
        decision_date=pd.Timestamp("2023-01-31"),
        execution_date=pd.Timestamp("2023-02-01"),
        picked="SPY",
        returns_at_decision={"SPY": 0.10, "EFA": 0.05, "AGG": 0.02},
        will_trade=True,
    )

    # Forward 30 days: SPY goes up 5%, EFA goes up 2%, AGG goes down 1%.
    # → realized_best = SPY → picked_was_best = True
    def fake_fetch(symbol, start, end, cache_dir):
        prices = {"SPY": (100, 105), "EFA": (100, 102), "AGG": (100, 99)}
        s, e = prices[symbol]
        dates = pd.date_range("2023-02-01", periods=45, freq="B")
        # First bar is "2023-02-01" close = s, far-forward = e
        closes = [s] * 22 + [e] * (len(dates) - 22)
        return pd.DataFrame({
            "date": dates,
            "open": closes, "high": closes, "low": closes, "close": closes,
            "volume": [1000] * len(dates),
        })

    with patch("mybot.calibration.fetch_daily_bars_yfinance", side_effect=fake_fetch):
        scored = calibration.score_decisions([decision], tmp_path, forward_days=30)

    assert len(scored) == 1
    s = scored[0]
    assert s.realized_best == "SPY"
    assert s.picked_was_best is True


def test_score_decisions_marks_miss(tmp_path):
    decision = calibration.Decision(
        decision_date=pd.Timestamp("2023-01-31"),
        execution_date=pd.Timestamp("2023-02-01"),
        picked="SPY",
        returns_at_decision={"SPY": 0.10, "EFA": 0.05, "AGG": 0.02},
        will_trade=True,
    )

    def fake_fetch(symbol, start, end, cache_dir):
        # SPY down 5%, EFA up 8%, AGG flat → realized_best = EFA
        prices = {"SPY": (100, 95), "EFA": (100, 108), "AGG": (100, 100)}
        s, e = prices[symbol]
        dates = pd.date_range("2023-02-01", periods=45, freq="B")
        closes = [s] * 22 + [e] * (len(dates) - 22)
        return pd.DataFrame({
            "date": dates,
            "open": closes, "high": closes, "low": closes, "close": closes,
            "volume": [1000] * len(dates),
        })

    with patch("mybot.calibration.fetch_daily_bars_yfinance", side_effect=fake_fetch):
        scored = calibration.score_decisions([decision], tmp_path, forward_days=30)
    assert scored[0].realized_best == "EFA"
    assert scored[0].picked_was_best is False


def test_summarize_computes_hit_rate():
    def _scored(picked, realized_best):
        return calibration.ScoredDecision(
            decision=calibration.Decision(
                decision_date=pd.Timestamp("2023-01-31"),
                execution_date=pd.Timestamp("2023-02-01"),
                picked=picked,
                returns_at_decision={"SPY": 0, "EFA": 0, "AGG": 0},
                will_trade=True,
            ),
            forward_returns={"SPY": 0, "EFA": 0, "AGG": 0},
            realized_best=realized_best,
            picked_was_best=(picked == realized_best),
        )

    scored = [_scored("SPY", "SPY"), _scored("SPY", "EFA"), _scored("AGG", "AGG")]
    summary = calibration.summarize(scored)
    assert summary["count"] == 3
    assert summary["hits"] == 2
    assert summary["hit_rate"] == 2 / 3
