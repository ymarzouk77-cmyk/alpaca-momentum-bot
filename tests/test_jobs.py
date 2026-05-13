"""End-to-end-ish tests for the trade and report jobs with mocked Alpaca/yfinance/Discord."""
from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from mybot.config import Config
from mybot.jobs import _convert_to_intents, run_report_job, run_trade_job
from mybot.state import save_state, state_path
from mybot.state import BotState


def _cfg():
    return Config(
        alpaca_api_key="k",
        alpaca_secret_key="s",
        alpaca_base_url="https://paper-api.alpaca.markets",
        discord_report_webhook="https://discord/r",
        discord_alert_webhook="https://discord/a",
    )


def _state_for(tmp_path: pd.Timestamp):
    return BotState(
        inception_date="2026-05-01",
        inception_equity=100_000.0,
        inception_spy_close=590.0,
    )


def _yf_bars(symbol, days=420, base=100.0):
    dates = pd.bdate_range(end=pd.Timestamp.today().normalize() - pd.Timedelta(days=1), periods=days)
    return pd.DataFrame({
        "date": dates,
        "open": [base + i * 0.01 for i in range(days)],
        "high": [base + i * 0.01 for i in range(days)],
        "low": [base + i * 0.01 for i in range(days)],
        "close": [base + i * 0.01 for i in range(days)],
        "volume": [1000] * days,
    })


def test_convert_to_intents_sell_notional_buy_notional():
    from mybot.backtest import Order, Portfolio
    client = MagicMock()
    client.get_latest_bar_close.side_effect = lambda s: {"SPY": 500.0, "AGG": 100.0}[s]

    portfolio = Portfolio(cash=0.0, positions={"SPY": 200.0})
    orders = [
        Order(symbol="SPY", qty=-200.0),
        Order(symbol="AGG", notional=100_000.0),
    ]
    intents = _convert_to_intents(client, orders, portfolio)
    assert len(intents) == 2
    assert intents[0].symbol == "SPY"
    assert intents[0].qty == -200
    assert intents[1].symbol == "AGG"
    assert intents[1].qty == 990  # floor(100000 * 0.99 / 100)


def test_trade_job_initializes_state_on_first_run(tmp_path):
    client = MagicMock()
    client.get_account.return_value = MagicMock(
        equity=100_000.0, last_equity=100_000.0, cash=100_000.0,
    )
    client.get_positions.return_value = []
    client.get_latest_bar_close.return_value = 500.0
    client.submit_moc_order.return_value = MagicMock(id="o-1")

    spy_bars = _yf_bars("SPY", days=14, base=500.0)
    universe_bars = {sym: _yf_bars(sym) for sym in ("SPY", "EFA", "AGG")}

    def fake_fetch(symbol, *args, **kwargs):
        # _ensure_state asks for ~10 days of SPY; jobs._history_for_live asks for ~420
        return universe_bars.get(symbol, spy_bars)

    with patch("mybot.jobs.fetch_daily_bars_yfinance", side_effect=fake_fetch):
        class _NoTradeStrategy:
            name = "noop"
            def on_bar(self, *a, **kw):
                return []
        result = run_trade_job(tmp_path, client, _cfg(), strategy=_NoTradeStrategy())

    assert result["halted"] is False
    saved = state_path(tmp_path)
    assert saved.exists()


def test_trade_job_trips_kill_switch_and_alerts(tmp_path):
    save_state(state_path(tmp_path), _state_for(tmp_path))
    client = MagicMock()
    # 7% loss today triggers the -5% kill switch
    client.get_account.return_value = MagicMock(
        equity=93_000.0, last_equity=100_000.0, cash=0.0,
    )
    client.get_positions.return_value = []

    with patch("mybot.jobs.discord_webhook.post", return_value=204) as post_mock:
        result = run_trade_job(tmp_path, client, _cfg())

    assert result["halted"] is True
    assert post_mock.called
    posted_url = post_mock.call_args[0][0]
    assert posted_url == _cfg().discord_alert_webhook  # alert webhook, not report


def test_report_job_posts_to_report_webhook(tmp_path):
    save_state(state_path(tmp_path), _state_for(tmp_path))
    client = MagicMock()
    client.get_account.return_value = MagicMock(
        equity=101_000.0, last_equity=100_500.0, cash=500.0,
    )
    client.get_positions.return_value = [
        MagicMock(symbol="SPY", qty=200.0, market_value=100_500.0),
    ]
    # _trades_today catches its exception and returns []
    client._trading.get_orders.side_effect = RuntimeError("not mocked")

    spy_bars = _yf_bars("SPY", days=10, base=595.0)

    with patch("mybot.jobs.fetch_daily_bars_yfinance", return_value=spy_bars), \
         patch("mybot.jobs.discord_webhook.post", return_value=204) as post_mock:
        status = run_report_job(tmp_path, client, _cfg())

    assert status == 204
    posted_url = post_mock.call_args[0][0]
    assert posted_url == _cfg().discord_report_webhook  # report webhook, not alert
    posted_payload = post_mock.call_args[1]["json"] if "json" in post_mock.call_args[1] \
        else post_mock.call_args[0][1]
    assert posted_payload["embeds"][0]["title"].startswith("Daily report")
