"""Strategies are plain classes that conform to the `Strategy` protocol in backtest.py.

A strategy MUST only read from `history` and `portfolio` — never from any external mutable
state, never from data outside `history`. Keep them deterministic so the same backtest
produces the same result on every run.
"""
from __future__ import annotations

import pandas as pd
import structlog

from .backtest import Order, Portfolio


_signals_log = structlog.get_logger("mybot.signals")


class DualMomentum:
    """Antonacci-style Global Equities Momentum (GEM) on a 3-ETF universe.

    Reference: Antonacci, Gary. "Risk Premia Harvesting Through Dual Momentum" (2013).
    https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2042750

    Decision rule (run at month boundaries; see `on_bar` for trigger logic):
        1. Compute trailing N-month total return for each asset in the universe.
        2. Equity choice: SPY if SPY_return > EFA_return else EFA  (relative momentum).
        3. If SPY_return > AGG_return: hold equity choice
           Else: hold AGG                                          (absolute momentum).

    AGG plays a dual role here: it's both the safe-asset destination when stocks fail
    the absolute-momentum test AND the hurdle the absolute-momentum test uses (a proxy
    for the cash/T-bill return in classic GEM). This deviates slightly from Antonacci,
    who uses T-bills as the hurdle. We deviate because the bot's data feed is the same
    set of ETFs it trades; introducing a fourth asset (BIL/SHY) just for the hurdle
    isn't worth the complexity for this build.

    Rebalance trigger: the FIRST bar of a new calendar month. Detected by comparing
    `current_date.month` to the previous bar's month. The decision uses data through
    the previous bar's close (i.e., the last trading day of the prior month).
    """

    name = "dual-momentum"

    def __init__(
        self,
        lookback_months: int = 12,
        equity_assets: tuple[str, str] = ("SPY", "EFA"),
        safe_asset: str = "AGG",
    ) -> None:
        self.lookback_months = lookback_months
        self.equity_assets = equity_assets
        self.safe_asset = safe_asset
        self.universe: tuple[str, ...] = (*equity_assets, safe_asset)

    def on_bar(
        self,
        current_date: pd.Timestamp,
        history: dict[str, pd.DataFrame],
        portfolio: Portfolio,
    ) -> list[Order]:
        for sym in self.universe:
            if sym not in history or len(history[sym]) < 2:
                return []

        ref_history = history[self.universe[0]]
        last_bar_date = ref_history["date"].iloc[-1]
        prev_bar_date = ref_history["date"].iloc[-2]

        # Bootstrap exception: if the portfolio holds no positions at all (just
        # cash), rebalance immediately rather than waiting for the next
        # month-end. This makes deploy day produce an actual trade instead of
        # weeks of idle cash. After the first fill the portfolio is no longer
        # uninvested, and the normal calendar-month rebalance trigger resumes.
        is_uninvested = not any(qty > 0 for qty in portfolio.positions.values())
        same_month = (
            last_bar_date.month == prev_bar_date.month
            and last_bar_date.year == prev_bar_date.year
        )
        if same_month and not is_uninvested:
            return []

        lookback_start_date = prev_bar_date - pd.DateOffset(months=self.lookback_months)

        returns: dict[str, float] = {}
        for sym in self.universe:
            df = history[sym]
            end_candidates = df[df["date"] <= prev_bar_date]
            start_candidates = df[df["date"] <= lookback_start_date]
            if end_candidates.empty or start_candidates.empty:
                return []
            end_close = float(end_candidates.iloc[-1]["close"])
            start_close = float(start_candidates.iloc[-1]["close"])
            if start_close <= 0:
                return []
            returns[sym] = end_close / start_close - 1

        spy, efa = self.equity_assets
        agg = self.safe_asset
        equity_choice = spy if returns[spy] > returns[efa] else efa
        target = equity_choice if returns[spy] > returns[agg] else agg

        current_position: str | None = None
        for sym, qty in portfolio.positions.items():
            if qty > 0:
                current_position = sym
                break

        _signals_log.info(
            "dual_momentum_decision",
            decision_date=str(prev_bar_date.date()),
            execution_date=str(current_date.date()),
            spy_return=round(returns[spy], 6),
            efa_return=round(returns[efa], 6),
            agg_return=round(returns[agg], 6),
            equity_choice=equity_choice,
            target=target,
            current_position=current_position,
            will_trade=(current_position != target),
        )

        if current_position == target:
            return []

        orders: list[Order] = []
        if current_position is not None:
            held_qty = portfolio.positions[current_position]
            orders.append(Order(symbol=current_position, qty=-held_qty))

        closes = {sym: float(history[sym].iloc[-1]["close"]) for sym in self.universe}
        equity_estimate = portfolio.value(closes)
        # Overshoot the buy notional by 10%; engine clamps to available cash post-sell,
        # so any overnight gap that reduces the sell proceeds doesn't strand cash.
        orders.append(Order(symbol=target, notional=equity_estimate * 1.10))

        return orders


class BuyAndHold:
    """Buy as much of `symbol` as possible on the first call; hold forever.

    Canary strategy: validates the engine. Its total return should match
    `passive_holder_curve(bars)` within floating-point noise.
    """

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol.upper()
        self.name = f"buy-and-hold-{self.symbol}"
        self._bought = False

    def on_bar(
        self,
        current_date: pd.Timestamp,
        history: dict[str, pd.DataFrame],
        portfolio: Portfolio,
    ) -> list[Order]:
        if self._bought:
            return []
        if self.symbol not in history or history[self.symbol].empty:
            return []
        if portfolio.cash <= 0:
            return []
        self._bought = True
        return [Order(symbol=self.symbol, notional=portfolio.cash)]
