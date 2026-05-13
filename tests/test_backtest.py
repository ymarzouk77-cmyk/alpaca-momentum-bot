import pandas as pd
import pytest

from mybot.backtest import (
    SLIPPAGE_BPS,
    Fill,
    Order,
    Portfolio,
    _execute,
    passive_holder_curve,
    run_backtest,
)
from mybot.strategies import BuyAndHold


def _flat_bars(dates, prices):
    return pd.DataFrame(
        {
            "date": pd.to_datetime(dates),
            "open": prices,
            "high": prices,
            "low": prices,
            "close": prices,
            "volume": [1000] * len(prices),
        }
    )


def test_order_requires_exactly_one_sizing():
    with pytest.raises(ValueError):
        Order(symbol="SPY")
    with pytest.raises(ValueError):
        Order(symbol="SPY", qty=1, notional=100)


def test_order_limit_requires_price():
    with pytest.raises(ValueError):
        Order(symbol="SPY", qty=1, order_type="limit")


def test_portfolio_apply_fill_buy_then_sell():
    p = Portfolio(cash=10_000)
    p.apply_fill(Fill(date=pd.Timestamp("2023-01-01"), symbol="SPY",
                      qty=10, price=400, notional=-4_000))
    assert p.cash == 6_000
    assert p.positions == {"SPY": 10}

    p.apply_fill(Fill(date=pd.Timestamp("2023-01-02"), symbol="SPY",
                      qty=-10, price=410, notional=4_100))
    assert p.cash == 10_100
    assert p.positions == {}


def test_portfolio_value_includes_marks():
    p = Portfolio(cash=1_000, positions={"SPY": 10})
    assert p.value({"SPY": 100.0}) == 2_000


def test_canary_matches_passive_holder_within_floating_point():
    bars = _flat_bars(pd.date_range("2023-01-02", periods=10, freq="B"), list(range(100, 110)))

    result = run_backtest(BuyAndHold("SPY"), {"SPY": bars}, initial_cash=10_000)
    benchmark = passive_holder_curve(bars, initial_cash=10_000)

    assert abs(result.final_equity - float(benchmark["equity"].iloc[-1])) < 1e-6


def test_strategy_history_has_no_lookahead():
    captured: list[tuple[pd.Timestamp, pd.Timestamp]] = []

    class Recorder:
        name = "rec"

        def on_bar(self, current_date, history, portfolio):
            for df in history.values():
                if not df.empty:
                    assert df["date"].max() <= current_date
                    captured.append((current_date, df["date"].max()))
            return []

    bars = _flat_bars(pd.date_range("2023-01-02", periods=5, freq="B"), [100, 101, 102, 103, 104])
    run_backtest(Recorder(), {"SPY": bars})

    assert len(captured) == 5


def test_market_buy_applies_slippage_on_open():
    bars = pd.DataFrame(
        {
            "date": pd.to_datetime(["2023-01-02", "2023-01-03"]),
            "open": [100.0, 100.0],
            "high": [100.0, 200.0],
            "low": [100.0, 100.0],
            "close": [100.0, 200.0],
            "volume": [1000, 1000],
        }
    )
    result = run_backtest(BuyAndHold("SPY"), {"SPY": bars}, initial_cash=10_000)
    expected_buy_price = 100 * (1 + SLIPPAGE_BPS / 10_000)
    expected_qty = 10_000 / expected_buy_price
    assert abs(result.fills[0].qty - expected_qty) < 1e-9
    assert result.fills[0].price == pytest.approx(expected_buy_price, abs=1e-9)
    assert result.final_equity == pytest.approx(expected_qty * 200, abs=1e-6)


def test_limit_buy_fills_at_limit_when_low_crosses():
    bar = pd.Series({"open": 100.0, "high": 105.0, "low": 95.0, "close": 100.0, "volume": 1000})
    order = Order(symbol="SPY", qty=10, order_type="limit", limit_price=96.0)
    fill = _execute(order, bar, pd.Timestamp("2023-01-02"), SLIPPAGE_BPS, Portfolio(cash=1_000_000))
    assert fill is not None
    assert fill.price == 96.0


def test_limit_buy_unfilled_when_low_does_not_cross():
    bar = pd.Series({"open": 100.0, "high": 105.0, "low": 99.0, "close": 100.0, "volume": 1000})
    order = Order(symbol="SPY", qty=10, order_type="limit", limit_price=96.0)
    fill = _execute(order, bar, pd.Timestamp("2023-01-02"), SLIPPAGE_BPS, Portfolio(cash=1_000_000))
    assert fill is None


def test_marketable_buy_limit_fills_at_open_not_above_limit():
    # Buy limit at 110, open is 100 → marketable → fills at open (100), not at 110.
    bar = pd.Series({"open": 100.0, "high": 105.0, "low": 99.0, "close": 100.0, "volume": 1000})
    order = Order(symbol="SPY", qty=10, order_type="limit", limit_price=110.0)
    fill = _execute(order, bar, pd.Timestamp("2023-01-02"), SLIPPAGE_BPS, Portfolio(cash=1_000_000))
    assert fill is not None
    assert fill.price == 100.0


def test_run_backtest_rejects_empty_data():
    with pytest.raises(ValueError):
        run_backtest(BuyAndHold("SPY"), {})


def test_buy_clamped_to_available_cash():
    bar = pd.Series({"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1000})
    portfolio = Portfolio(cash=500.0)
    order = Order(symbol="SPY", notional=1_000.0)  # asking to spend $1000 with $500 cash
    fill = _execute(order, bar, pd.Timestamp("2023-01-02"), SLIPPAGE_BPS, portfolio)
    assert fill is not None
    assert fill.notional == -500.0  # clamped


def test_sell_clamped_to_held_position():
    bar = pd.Series({"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1000})
    portfolio = Portfolio(cash=0.0, positions={"SPY": 5.0})
    order = Order(symbol="SPY", qty=-10.0)  # asking to sell 10 shares with 5 held
    fill = _execute(order, bar, pd.Timestamp("2023-01-02"), SLIPPAGE_BPS, portfolio)
    assert fill is not None
    assert fill.qty == -5.0  # clamped


def test_rotation_sell_then_buy_with_overshoot_notional():
    # Hold AGG, rotate to SPY. Buy notional overshoots available cash;
    # engine clamps the buy to actual cash after the sell completes.
    bars3 = pd.DataFrame(
        {
            "date": pd.to_datetime(["2023-01-02", "2023-01-03", "2023-01-04"]),
            "open": [100.0, 100.0, 100.0],
            "high": [100.0, 100.0, 100.0],
            "low": [100.0, 100.0, 100.0],
            "close": [100.0, 100.0, 100.0],
            "volume": [1000, 1000, 1000],
        }
    )

    class BuyThenRotate:
        name = "btr"
        _state = 0

        def on_bar(self, current_date, history, portfolio):
            if self._state == 0:
                self._state = 1
                return [Order(symbol="AGG", notional=10_000.0)]
            if self._state == 1:
                self._state = 2
                held = portfolio.positions.get("AGG", 0.0)
                return [
                    Order(symbol="AGG", qty=-held),
                    Order(symbol="SPY", notional=portfolio.value({"AGG": 100.0, "SPY": 100.0}) * 1.10),
                ]
            return []

    result = run_backtest(BuyThenRotate(), {"AGG": bars3, "SPY": bars3}, initial_cash=10_000.0)
    # After 3 days: should be holding SPY with ~$10k worth (minus 2x slippage drag)
    assert "SPY" in {f.symbol for f in result.fills if f.qty > 0}
    assert "AGG" in {f.symbol for f in result.fills if f.qty < 0}
    assert result.final_equity < 10_000  # slippage drag
    assert result.final_equity > 9_990  # but small


def test_total_return_zero_for_no_trade_strategy():
    class DoNothing:
        name = "noop"

        def on_bar(self, current_date, history, portfolio):
            return []

    bars = _flat_bars(pd.date_range("2023-01-02", periods=5, freq="B"), [100, 101, 102, 103, 104])
    result = run_backtest(DoNothing(), {"SPY": bars}, initial_cash=10_000)
    assert result.total_return == 0.0
    assert result.final_equity == 10_000
