"""Event-driven backtest engine.

Conventions (single source of truth):
    1. One bar per trading day. Engine iterates dates in ascending order.
    2. Order timing: strategies decide AFTER the close of bar T (seeing OHLCV through T).
       Submitted orders fill at the OPEN of bar T+1. This is the lookahead-bias barrier.
    3. Slippage: SLIPPAGE_BPS per side, applied to the fill price.
        - market buy:  fill_price = bar.open * (1 + bps/10000)
        - market sell: fill_price = bar.open * (1 - bps/10000)
    4. Commission: 0 (Alpaca equities).
    5. Orders: either explicit qty (signed) or notional (signed $). Notional uses the
       realized fill price so the cash spent equals the requested notional exactly —
       no "insufficient cash" rejections from slippage drift.
    6. Limit orders are DAY-only: filled if `bar.low <= limit` (buy) or `bar.high >= limit`
       (sell); fill_price = min/max(open, limit) with no extra slippage (limit IS the
       slippage protection).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

import pandas as pd


SLIPPAGE_BPS = 2.0


@dataclass(frozen=True)
class Order:
    symbol: str
    qty: float | None = None
    notional: float | None = None
    order_type: Literal["market", "limit"] = "market"
    limit_price: float | None = None

    def __post_init__(self) -> None:
        if (self.qty is None) == (self.notional is None):
            raise ValueError("Order requires exactly one of `qty` or `notional`")
        if self.order_type == "limit" and self.limit_price is None:
            raise ValueError("limit order requires limit_price")

    @property
    def is_buy(self) -> bool:
        side_value = self.qty if self.qty is not None else self.notional
        assert side_value is not None
        return side_value > 0


@dataclass(frozen=True)
class Fill:
    date: pd.Timestamp
    symbol: str
    qty: float  # signed
    price: float
    notional: float  # signed cash flow: negative for buys, positive for sells


@dataclass
class Portfolio:
    cash: float
    positions: dict[str, float] = field(default_factory=dict)

    def value(self, prices: dict[str, float]) -> float:
        return self.cash + sum(qty * prices[s] for s, qty in self.positions.items() if s in prices)

    def apply_fill(self, fill: Fill) -> None:
        self.cash += fill.notional  # fill.notional is signed: buys are negative
        new_qty = self.positions.get(fill.symbol, 0.0) + fill.qty
        if abs(new_qty) < 1e-9:
            self.positions.pop(fill.symbol, None)
        else:
            self.positions[fill.symbol] = new_qty


class Strategy(Protocol):
    name: str

    def on_bar(
        self,
        current_date: pd.Timestamp,
        history: dict[str, pd.DataFrame],
        portfolio: Portfolio,
    ) -> list[Order]: ...


@dataclass
class BacktestResult:
    name: str
    equity_curve: pd.DataFrame  # columns: date, equity
    fills: list[Fill]
    initial_cash: float

    @property
    def final_equity(self) -> float:
        return float(self.equity_curve["equity"].iloc[-1])

    @property
    def total_return(self) -> float:
        return self.final_equity / self.initial_cash - 1

    @property
    def sharpe(self) -> float:
        returns = self.equity_curve["equity"].pct_change().dropna()
        if returns.empty or returns.std() == 0:
            return 0.0
        return float(returns.mean() / returns.std() * (252 ** 0.5))

    @property
    def max_drawdown(self) -> float:
        eq = self.equity_curve["equity"]
        running_max = eq.cummax()
        drawdown = (eq - running_max) / running_max
        return float(drawdown.min())


def _fill_price(order: Order, bar: pd.Series, slippage_bps: float) -> float | None:
    """Return fill price for `order` against `bar`, or None if a limit order can't fill."""
    if order.order_type == "market":
        side_mult = 1 + (slippage_bps / 10000.0) * (1 if order.is_buy else -1)
        return float(bar.open) * side_mult
    # limit
    limit = order.limit_price
    assert limit is not None
    if order.is_buy and float(bar.low) <= limit:
        return min(float(bar.open), limit)
    if not order.is_buy and float(bar.high) >= limit:
        return max(float(bar.open), limit)
    return None


def _execute(
    order: Order,
    bar: pd.Series,
    current_date: pd.Timestamp,
    slippage_bps: float,
    portfolio: Portfolio,
) -> Fill | None:
    """Resolve `order` against `bar` and `portfolio`. Clamps to cash and position.

    Buys are clamped to available cash; sells are clamped to held position. This makes
    "sell A then buy B" rebalances robust to overnight price drift without the strategy
    needing to estimate post-sell cash precisely. As long as the strategy submits the
    sell BEFORE the buy in its returned list, the engine processes them in order and
    the buy sees the post-sell cash.
    """
    fill_price = _fill_price(order, bar, slippage_bps)
    if fill_price is None or fill_price <= 0:
        return None

    if order.qty is not None:
        qty = order.qty
        if qty > 0:
            max_qty = portfolio.cash / fill_price
            qty = min(qty, max_qty)
        else:
            held = portfolio.positions.get(order.symbol, 0.0)
            qty = max(qty, -held)
        if abs(qty) < 1e-12:
            return None
        notional = -qty * fill_price
    else:
        amt = order.notional
        assert amt is not None
        if amt > 0:
            amt = min(amt, portfolio.cash)
            if amt < 1e-6:
                return None
            qty = amt / fill_price
        else:
            held = portfolio.positions.get(order.symbol, 0.0)
            max_sell_amt = -held * fill_price  # negative
            amt = max(amt, max_sell_amt)
            if abs(amt) < 1e-6:
                return None
            qty = amt / fill_price
        notional = -amt
    return Fill(date=current_date, symbol=order.symbol, qty=qty, price=fill_price, notional=notional)


def run_backtest(
    strategy: Strategy,
    data: dict[str, pd.DataFrame],
    initial_cash: float = 100_000.0,
    slippage_bps: float = SLIPPAGE_BPS,
) -> BacktestResult:
    """Run `strategy` over `data` (symbol -> daily bar frame). See module docstring for conventions."""
    if not data:
        raise ValueError("data is empty")

    all_dates = sorted(set().union(*(set(df["date"]) for df in data.values())))
    if not all_dates:
        raise ValueError("no bars in data")

    indexed: dict[str, pd.DataFrame] = {
        sym: df.set_index("date").sort_index() for sym, df in data.items()
    }

    portfolio = Portfolio(cash=initial_cash)
    equity_records: list[dict] = []
    fills_log: list[Fill] = []
    pending: list[Order] = []

    for current_date in all_dates:
        bars_today: dict[str, pd.Series] = {}
        for sym, df in indexed.items():
            if current_date in df.index:
                bars_today[sym] = df.loc[current_date]

        for order in pending:
            bar = bars_today.get(order.symbol)
            if bar is None:
                continue
            fill = _execute(order, bar, current_date, slippage_bps, portfolio)
            if fill is not None:
                portfolio.apply_fill(fill)
                fills_log.append(fill)
        pending = []

        closes = {sym: float(bar.close) for sym, bar in bars_today.items()}
        equity = portfolio.value(closes)
        equity_records.append({"date": current_date, "equity": equity})

        history = {sym: df.loc[df["date"] <= current_date] for sym, df in data.items()}
        pending.extend(strategy.on_bar(current_date, history, portfolio))

    equity_curve = pd.DataFrame(equity_records)
    return BacktestResult(
        name=strategy.name,
        equity_curve=equity_curve,
        fills=fills_log,
        initial_cash=initial_cash,
    )


def passive_holder_curve(
    bars: pd.DataFrame,
    initial_cash: float = 100_000.0,
    slippage_bps: float = SLIPPAGE_BPS,
) -> pd.DataFrame:
    """Equity curve for "buy at second bar's open, hold through last close".

    Matches the engine's convention A so this can be used as a benchmark to validate the
    engine: the canary BuyAndHold strategy run through `run_backtest` should produce the
    same total return as this function (within floating-point noise).
    """
    if len(bars) < 2:
        raise ValueError("need at least 2 bars for the convention-A buy-and-hold benchmark")
    bars = bars.sort_values("date").reset_index(drop=True)
    buy_price = float(bars.iloc[1]["open"]) * (1 + slippage_bps / 10000.0)
    qty = initial_cash / buy_price
    records = []
    for i, row in enumerate(bars.itertuples(index=False)):
        if i == 0:
            equity = initial_cash
        else:
            equity = qty * float(row.close)
        records.append({"date": row.date, "equity": equity})
    return pd.DataFrame(records)
