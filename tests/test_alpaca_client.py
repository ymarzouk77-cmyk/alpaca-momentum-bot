import pytest

from mybot.alpaca_client import AlpacaClient
from mybot.config import Config


def _paper_cfg() -> Config:
    return Config(
        alpaca_api_key="k",
        alpaca_secret_key="s",
        alpaca_base_url="https://paper-api.alpaca.markets",
        discord_report_webhook="https://discord/r",
        discord_alert_webhook="https://discord/a",
    )


def _live_cfg() -> Config:
    return Config(
        alpaca_api_key="k",
        alpaca_secret_key="s",
        alpaca_base_url="https://api.alpaca.markets",
        discord_report_webhook="https://discord/r",
        discord_alert_webhook="https://discord/a",
    )


def test_rejects_non_paper_url():
    with pytest.raises(ValueError, match="paper"):
        AlpacaClient(_live_cfg())


def test_constructs_paper_clients(mocker):
    trading = mocker.patch("mybot.alpaca_client.TradingClient")
    data = mocker.patch("mybot.alpaca_client.StockHistoricalDataClient")
    AlpacaClient(_paper_cfg())
    trading.assert_called_once_with(api_key="k", secret_key="s", paper=True)
    data.assert_called_once_with(api_key="k", secret_key="s")


def test_get_account_delegates(mocker):
    trading = mocker.patch("mybot.alpaca_client.TradingClient")
    mocker.patch("mybot.alpaca_client.StockHistoricalDataClient")
    sentinel = object()
    trading.return_value.get_account.return_value = sentinel
    client = AlpacaClient(_paper_cfg())
    assert client.get_account() is sentinel


def test_auth_error_propagates(mocker):
    trading = mocker.patch("mybot.alpaca_client.TradingClient")
    mocker.patch("mybot.alpaca_client.StockHistoricalDataClient")
    trading.return_value.get_account.side_effect = RuntimeError("unauthorized")
    client = AlpacaClient(_paper_cfg())
    with pytest.raises(RuntimeError, match="unauthorized"):
        client.get_account()


def test_get_recent_daily_bars_uses_data_client(mocker):
    mocker.patch("mybot.alpaca_client.TradingClient")
    data = mocker.patch("mybot.alpaca_client.StockHistoricalDataClient")
    sentinel = object()
    data.return_value.get_stock_bars.return_value = sentinel
    client = AlpacaClient(_paper_cfg())
    assert client.get_recent_daily_bars("SPY", days=3) is sentinel
    assert data.return_value.get_stock_bars.call_count == 1
