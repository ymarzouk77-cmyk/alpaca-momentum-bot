from unittest.mock import MagicMock

from mybot import healthchecks


def test_noop_when_env_unset(monkeypatch):
    monkeypatch.delenv("HEALTHCHECKS_URL", raising=False)
    http = MagicMock()
    healthchecks.ping_success("trade_job", http_client=http)
    assert not http.get.called


def test_pings_when_env_set(monkeypatch):
    monkeypatch.setenv("HEALTHCHECKS_URL", "https://hc-ping.com/test-uuid")
    http = MagicMock()
    http.get.return_value = MagicMock(status_code=200)
    healthchecks.ping_success("trade_job", http_client=http)
    http.get.assert_called_once_with(
        "https://hc-ping.com/test-uuid",
        params={"job": "trade_job"},
    )


def test_network_failure_is_swallowed(monkeypatch):
    monkeypatch.setenv("HEALTHCHECKS_URL", "https://hc-ping.com/test-uuid")
    http = MagicMock()
    http.get.side_effect = RuntimeError("network down")
    # Should NOT raise
    healthchecks.ping_success("trade_job", http_client=http)
