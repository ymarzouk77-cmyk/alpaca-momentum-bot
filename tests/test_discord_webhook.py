from datetime import datetime
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

from mybot import discord_webhook as dw


def _inputs(**overrides):
    base = dict(
        timestamp_et=datetime(2026, 5, 13, 16, 30, tzinfo=ZoneInfo("America/New_York")),
        equity=100_500.0,
        cash=500.0,
        day_pnl_dollars=500.0,
        day_pnl_pct=0.005,
        inception_equity=100_000.0,
        total_return_pct=0.005,
        spy_today_pct=0.003,
        spy_total_return_pct=0.01,
        positions=[("SPY", 200.0, 100_000.0)],
        trades_today=[],
        health=["Inception: 2026-05-13", "Healthy"],
        halted=False,
        halt_reason=None,
    )
    base.update(overrides)
    return dw.DailyReportInputs(**base)


def test_green_color_when_positive_day():
    payload = dw.build_report_embed(_inputs(day_pnl_pct=0.005))
    assert payload["embeds"][0]["color"] == dw.GREEN


def test_red_color_when_negative_day():
    payload = dw.build_report_embed(_inputs(day_pnl_pct=-0.005))
    assert payload["embeds"][0]["color"] == dw.RED


def test_gray_color_when_no_trades_and_flat():
    payload = dw.build_report_embed(_inputs(day_pnl_pct=0.0, trades_today=[]))
    assert payload["embeds"][0]["color"] == dw.GRAY


def test_amber_color_when_halted():
    payload = dw.build_report_embed(_inputs(halted=True, halt_reason="kill switch"))
    embed = payload["embeds"][0]
    assert embed["color"] == dw.AMBER
    assert "HALTED" in embed["title"]


def test_report_includes_required_fields():
    payload = dw.build_report_embed(_inputs())
    embed = payload["embeds"][0]
    field_names = [f["name"] for f in embed["fields"]]
    assert any("Positions" in n for n in field_names)
    assert any("Trades today" in n for n in field_names)
    assert any("Health" in n for n in field_names)
    assert "ET" in embed["footer"]["text"]


def test_alert_embed_red_for_error():
    payload = dw.build_alert_embed("boom", "details", level="error")
    embed = payload["embeds"][0]
    assert embed["color"] == dw.RED
    assert "boom" in embed["title"]


def test_post_calls_webhook_url():
    http = MagicMock()
    http.post.return_value = MagicMock(status_code=204)
    payload = dw.build_alert_embed("title", "body")
    status = dw.post("https://discord/webhook/x", payload, client=http)
    assert status == 204
    http.post.assert_called_once_with("https://discord/webhook/x", json=payload)
