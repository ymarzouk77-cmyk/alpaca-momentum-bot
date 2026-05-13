import pandas as pd

from mybot.backtest import Portfolio
from mybot.strategies import BuyAndHold


def _bars(prices: list[float]) -> pd.DataFrame:
    dates = pd.date_range("2023-01-02", periods=len(prices), freq="B")
    return pd.DataFrame(
        {
            "date": dates,
            "open": prices,
            "high": prices,
            "low": prices,
            "close": prices,
            "volume": [1_000] * len(prices),
        }
    )


def test_buy_and_hold_orders_once_then_holds():
    strategy = BuyAndHold("SPY")
    portfolio = Portfolio(cash=10_000)
    bars = _bars([100, 101, 102, 103, 104])

    orders_day_1 = strategy.on_bar(bars["date"].iloc[0], {"SPY": bars.iloc[:1]}, portfolio)
    assert len(orders_day_1) == 1
    assert orders_day_1[0].symbol == "SPY"
    assert orders_day_1[0].notional == 10_000

    orders_day_2 = strategy.on_bar(bars["date"].iloc[1], {"SPY": bars.iloc[:2]}, portfolio)
    assert orders_day_2 == []


def test_buy_and_hold_waits_for_data():
    strategy = BuyAndHold("SPY")
    portfolio = Portfolio(cash=10_000)
    empty_history = {"SPY": pd.DataFrame(
        {"date": pd.to_datetime([]), "open": [], "high": [], "low": [], "close": [], "volume": []}
    )}
    assert strategy.on_bar(pd.Timestamp("2023-01-02"), empty_history, portfolio) == []
