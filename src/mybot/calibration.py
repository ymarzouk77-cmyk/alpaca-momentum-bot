"""Hit-rate calibration: at each rebalance, did the strategy pick the asset
that ACTUALLY outperformed over the next month?

Data source: `logs/signals.log` — every `dual_momentum_decision` event is the
strategy's full prediction at that point in time, including the picked asset,
all three 12-month trailing returns, and the decision date. We don't write a
separate calibration log; the signals log IS the audit trail.

Scoring: for each decision with `will_trade=True`, fetch the assets' prices on
the decision date and ~30 days forward (via yfinance, same source as the
backtester). Compute realized 1-month returns and check whether the picked
asset was the actual best.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .data_fetcher import data_cache_dir, fetch_daily_bars_yfinance


@dataclass
class Decision:
    decision_date: pd.Timestamp
    execution_date: pd.Timestamp
    picked: str
    returns_at_decision: dict[str, float]
    will_trade: bool


@dataclass
class ScoredDecision:
    decision: Decision
    forward_returns: dict[str, float]
    realized_best: str
    picked_was_best: bool


def load_decisions_from_signals_log(signals_log_path: Path) -> list[Decision]:
    decisions: list[Decision] = []
    if not signals_log_path.exists():
        return decisions
    for raw_line in signals_log_path.read_text().splitlines():
        if not raw_line.strip():
            continue
        try:
            event = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if event.get("event") != "dual_momentum_decision":
            continue
        try:
            decisions.append(Decision(
                decision_date=pd.Timestamp(event["decision_date"]),
                execution_date=pd.Timestamp(event["execution_date"]),
                picked=event["target"],
                returns_at_decision={
                    "SPY": float(event["spy_return"]),
                    "EFA": float(event["efa_return"]),
                    "AGG": float(event["agg_return"]),
                },
                will_trade=bool(event.get("will_trade", False)),
            ))
        except (KeyError, ValueError, TypeError):
            continue
    return decisions


def score_decisions(
    decisions: list[Decision],
    project_root: Path,
    forward_days: int = 30,
) -> list[ScoredDecision]:
    if not decisions:
        return []
    universe = ("SPY", "EFA", "AGG")
    min_date = min(d.execution_date for d in decisions)
    max_date = max(d.execution_date for d in decisions) + pd.Timedelta(days=forward_days + 10)
    bars_by_sym: dict[str, pd.DataFrame] = {}
    cache = data_cache_dir(project_root)
    for sym in universe:
        bars_by_sym[sym] = fetch_daily_bars_yfinance(sym, min_date, max_date, cache)

    scored: list[ScoredDecision] = []
    for d in decisions:
        forward_returns: dict[str, float] = {}
        ok = True
        for sym in universe:
            df = bars_by_sym[sym]
            start_rows = df[df["date"] >= d.execution_date]
            forward_target = d.execution_date + pd.Timedelta(days=forward_days)
            end_rows = df[df["date"] >= forward_target]
            if start_rows.empty or end_rows.empty:
                ok = False
                break
            start_close = float(start_rows.iloc[0]["close"])
            end_close = float(end_rows.iloc[0]["close"])
            if start_close <= 0:
                ok = False
                break
            forward_returns[sym] = end_close / start_close - 1
        if not ok:
            continue
        realized_best = max(forward_returns, key=forward_returns.get)
        scored.append(ScoredDecision(
            decision=d,
            forward_returns=forward_returns,
            realized_best=realized_best,
            picked_was_best=(d.picked == realized_best),
        ))
    return scored


def summarize(scored: list[ScoredDecision]) -> dict:
    if not scored:
        return {"count": 0, "hit_rate": None}
    hits = sum(1 for s in scored if s.picked_was_best)
    return {
        "count": len(scored),
        "hits": hits,
        "hit_rate": hits / len(scored),
        "rows": [
            {
                "decision_date": s.decision.decision_date.date().isoformat(),
                "picked": s.decision.picked,
                "realized_best": s.realized_best,
                "picked_was_best": s.picked_was_best,
                "forward_returns": {k: round(v, 4) for k, v in s.forward_returns.items()},
            }
            for s in scored
        ],
    }
