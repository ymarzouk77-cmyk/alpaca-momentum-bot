"""Strategies are plain classes that conform to the `Strategy` protocol in backtest.py.

A strategy MUST only read from `history` and `portfolio` — never from any external mutable
state, never from data outside `history`. Keep them deterministic so the same backtest
produces the same result on every run.
"""
from __future__ import annotations

import pandas as pd

from .backtest import Order, Portfolio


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
