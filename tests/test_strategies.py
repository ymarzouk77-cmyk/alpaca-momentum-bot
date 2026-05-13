import pandas as pd
import pytest

from mybot.backtest import Portfolio, run_backtest
from mybot.strategies import BuyAndHold, DualMomentum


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


# ---- DualMomentum ----------------------------------------------------------

def _const_bars(dates, price: float) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime(dates),
            "open": [price] * len(dates),
            "high": [price] * len(dates),
            "low": [price] * len(dates),
            "close": [price] * len(dates),
            "volume": [1_000] * len(dates),
        }
    )


def _linear_bars(dates, start_price: float, end_price: float) -> pd.DataFrame:
    n = len(dates)
    if n == 1:
        prices = [end_price]
    else:
        step = (end_price - start_price) / (n - 1)
        prices = [start_price + i * step for i in range(n)]
    return pd.DataFrame(
        {
            "date": pd.to_datetime(dates),
            "open": prices,
            "high": prices,
            "low": prices,
            "close": prices,
            "volume": [1_000] * n,
        }
    )


def _build_universe(spy_end: float, efa_end: float, agg_end: float,
                    start_date: str = "2022-01-03",
                    months: int = 14) -> dict[str, pd.DataFrame]:
    """Make 3-ETF synthetic data of `months` business days where each asset
    moves linearly from $100 to its target end price.
    """
    dates = pd.bdate_range(start_date, periods=months * 21)
    return {
        "SPY": _linear_bars(dates, 100.0, spy_end),
        "EFA": _linear_bars(dates, 100.0, efa_end),
        "AGG": _linear_bars(dates, 100.0, agg_end),
    }


def test_dual_momentum_picks_spy_when_spy_leads():
    # SPY +20%, EFA +10%, AGG +2% over the lookback → equity winner = SPY,
    # SPY > AGG → hold SPY
    data = _build_universe(spy_end=120, efa_end=110, agg_end=102)
    result = run_backtest(DualMomentum(), data, initial_cash=10_000)
    bought_symbols = {f.symbol for f in result.fills if f.qty > 0}
    assert bought_symbols == {"SPY"}


def test_dual_momentum_picks_efa_when_efa_leads():
    # SPY +5%, EFA +15%, AGG +2% → equity winner = EFA, SPY > AGG → hold EFA
    data = _build_universe(spy_end=105, efa_end=115, agg_end=102)
    result = run_backtest(DualMomentum(), data, initial_cash=10_000)
    bought_symbols = {f.symbol for f in result.fills if f.qty > 0}
    assert bought_symbols == {"EFA"}


def test_dual_momentum_goes_to_agg_when_absolute_momentum_fails():
    # SPY -10%, EFA -5%, AGG +2% → SPY < AGG → go to AGG even though EFA outperforms SPY
    data = _build_universe(spy_end=90, efa_end=95, agg_end=102)
    result = run_backtest(DualMomentum(), data, initial_cash=10_000)
    bought_symbols = {f.symbol for f in result.fills if f.qty > 0}
    assert bought_symbols == {"AGG"}


def test_dual_momentum_rebalances_only_on_month_change():
    # 14 months of data: lookback period of ~12 months means rebalances start
    # in month ~13. Over the run we expect roughly one rebalance per month.
    data = _build_universe(spy_end=120, efa_end=110, agg_end=102, months=14)
    result = run_backtest(DualMomentum(), data, initial_cash=10_000)
    # All fills should be on the first trading day of some month.
    for fill in result.fills:
        # Fill happens on the bar AFTER the strategy submits. Strategy submits on
        # first bar of new month, so the fill is on bar 2 of new month.
        # The assertion: the fill date's day-of-month is small (early in month).
        assert fill.date.day <= 7, f"fill on {fill.date.date()} is not early in month"


def test_dual_momentum_no_lookahead_via_engine():
    """Mutate future bars; assert that decisions UP TO that point are unchanged.

    The engine slices history by date, so the strategy cannot read future bars.
    This test corrupts data after a cutoff and verifies the strategy's pre-cutoff
    decisions are byte-identical.
    """
    # 18 months: data starts 2022-01, first rebalance ~2023-01-03 (need 12mo lookback),
    # cutoff 2023-03-01 — gives us ≥1 pre-cutoff fill to actually compare.
    full_data = _build_universe(spy_end=120, efa_end=110, agg_end=102, months=18)
    full_result = run_backtest(DualMomentum(), full_data, initial_cash=10_000)
    cut = pd.Timestamp("2023-03-01")
    full_fills_before_cut = [(f.date, f.symbol, f.qty) for f in full_result.fills if f.date < cut]
    assert len(full_fills_before_cut) >= 1, "test setup must produce at least one pre-cutoff fill"

    corrupted = {}
    for sym, df in full_data.items():
        df = df.copy()
        mask = df["date"] >= cut
        df.loc[mask, ["open", "high", "low", "close"]] = -9999.0
        corrupted[sym] = df
    corrupted_result = run_backtest(DualMomentum(), corrupted, initial_cash=10_000)
    corrupted_fills_before_cut = [(f.date, f.symbol, f.qty) for f in corrupted_result.fills if f.date < cut]

    assert full_fills_before_cut == corrupted_fills_before_cut


def test_dual_momentum_waits_for_full_lookback():
    # Only 6 months of data; strategy should produce zero fills (not enough lookback)
    data = _build_universe(spy_end=120, efa_end=110, agg_end=102, months=6)
    result = run_backtest(DualMomentum(lookback_months=12), data, initial_cash=10_000)
    assert result.fills == []


def test_dual_momentum_bootstraps_uninvested_portfolio_mid_month():
    """An uninvested portfolio rebalances immediately on first call with valid lookback,
    even on a mid-month date that wouldn't normally trigger a rebalance."""
    data = _build_universe(spy_end=120, efa_end=110, agg_end=102, months=14)
    cutoff = pd.Timestamp("2023-01-10")  # mid-January, well past first valid lookback
    sub_history = {sym: df[df["date"] <= cutoff].reset_index(drop=True) for sym, df in data.items()}

    portfolio = Portfolio(cash=10_000)  # 100% cash, no positions
    orders = DualMomentum().on_bar(cutoff, sub_history, portfolio)

    assert len(orders) == 1
    assert orders[0].symbol == "SPY"  # SPY leads in this synthetic data


def test_dual_momentum_does_not_re_bootstrap_when_already_invested_mid_month():
    """Once we hold a position, mid-month calls do nothing — month-end check resumes."""
    data = _build_universe(spy_end=120, efa_end=110, agg_end=102, months=14)
    cutoff = pd.Timestamp("2023-01-10")
    sub_history = {sym: df[df["date"] <= cutoff].reset_index(drop=True) for sym, df in data.items()}

    portfolio = Portfolio(cash=0.0, positions={"SPY": 100.0})
    orders = DualMomentum().on_bar(cutoff, sub_history, portfolio)

    assert orders == []


def test_dual_momentum_holds_position_when_signal_unchanged():
    # Constant prices → no rebalance, but ALSO the strategy's first decision
    # will be to buy AGG (since all assets return 0% and the SPY > AGG check fails).
    # After that, no more trades because the signal doesn't change.
    dates = pd.bdate_range("2022-01-03", periods=14 * 21)
    flat = _const_bars(dates, 100.0)
    data = {"SPY": flat.copy(), "EFA": flat.copy(), "AGG": flat.copy()}
    result = run_backtest(DualMomentum(), data, initial_cash=10_000)
    # Should buy AGG once and never trade again
    buy_count = sum(1 for f in result.fills if f.qty > 0)
    assert buy_count == 1
