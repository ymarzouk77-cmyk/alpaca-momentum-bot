import pytest

from mybot.config import REQUIRED_ENV_VARS, Config


def _set_all(monkeypatch) -> None:
    monkeypatch.setenv("ALPACA_API_KEY", "k")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "s")
    monkeypatch.setenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")
    monkeypatch.setenv("DISCORD_REPORT_WEBHOOK", "https://discord/r")
    monkeypatch.setenv("DISCORD_ALERT_WEBHOOK", "https://discord/a")


def test_loads_from_env(monkeypatch):
    _set_all(monkeypatch)
    cfg = Config.from_env(load_env=False)
    assert cfg.alpaca_api_key == "k"
    assert cfg.alpaca_secret_key == "s"
    assert cfg.alpaca_base_url == "https://paper-api.alpaca.markets"
    assert cfg.discord_report_webhook == "https://discord/r"
    assert cfg.discord_alert_webhook == "https://discord/a"


@pytest.mark.parametrize("missing_var", REQUIRED_ENV_VARS)
def test_missing_var_raises(monkeypatch, missing_var):
    _set_all(monkeypatch)
    monkeypatch.delenv(missing_var)
    with pytest.raises(RuntimeError, match=missing_var):
        Config.from_env(load_env=False)
