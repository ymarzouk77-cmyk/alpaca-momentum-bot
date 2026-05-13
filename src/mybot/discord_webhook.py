"""Discord webhook posting for daily reports and alerts.

Uses Discord's embed format: https://discord.com/developers/docs/resources/channel#embed-object
The two webhook URLs come from env (.env). Posting is synchronous via httpx.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import structlog


_runtime_log = structlog.get_logger("mybot.runtime").bind(component="discord")


GREEN = 0x2ECC71
RED = 0xE74C3C
GRAY = 0x95A5A6
AMBER = 0xF39C12


@dataclass
class DailyReportInputs:
    timestamp_et: datetime
    equity: float
    cash: float
    day_pnl_dollars: float
    day_pnl_pct: float
    inception_equity: float
    total_return_pct: float
    spy_today_pct: float
    spy_total_return_pct: float
    positions: list[tuple[str, float, float]]  # (symbol, qty, market_value)
    trades_today: list[str]                    # human-readable trade strings
    health: list[str]                          # bullet lines
    halted: bool
    halt_reason: str | None


def _money(v: float) -> str:
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,.2f}"


def _signed_pct(v: float) -> str:
    return f"{v * 100:+.2f}%"


def build_report_embed(r: DailyReportInputs) -> dict:
    if r.halted:
        color = AMBER
        title = "Daily report — HALTED"
    elif not r.trades_today and r.day_pnl_pct == 0:
        color = GRAY
        title = "Daily report"
    else:
        color = GREEN if r.day_pnl_pct >= 0 else RED
        title = "Daily report"

    description_lines = [
        f"**Equity:** {_money(r.equity)}  •  **Cash:** {_money(r.cash)}",
        f"**Day P&L:** {_money(r.day_pnl_dollars)}  ({_signed_pct(r.day_pnl_pct)})",
        f"**Since inception:** {_signed_pct(r.total_return_pct)}  •  "
        f"**SPY:** {_signed_pct(r.spy_total_return_pct)}",
    ]
    if r.halted:
        description_lines.append(f"\n⚠️ **Halted:** {r.halt_reason or 'unknown'}")

    positions_block = (
        "\n".join(f"`{sym:5s}` {qty:>10.2f} sh   {_money(value)}"
                  for sym, qty, value in r.positions)
        if r.positions else "_no positions_"
    )
    trades_block = "\n".join(f"• {t}" for t in r.trades_today) if r.trades_today else "_no trades today_"
    health_block = "\n".join(f"• {h}" for h in r.health) if r.health else "_n/a_"

    return {
        "username": "alpaca-momentum-bot",
        "embeds": [
            {
                "title": title,
                "color": color,
                "description": "\n".join(description_lines),
                "fields": [
                    {"name": "Positions", "value": positions_block, "inline": False},
                    {"name": f"Trades today (SPY today: {_signed_pct(r.spy_today_pct)})",
                     "value": trades_block, "inline": False},
                    {"name": "Health", "value": health_block, "inline": False},
                ],
                "footer": {"text": r.timestamp_et.strftime("%Y-%m-%d %H:%M ET")},
            }
        ],
    }


def build_alert_embed(title: str, message: str, level: str = "error") -> dict:
    color = RED if level == "error" else AMBER
    et_now = datetime.now(ZoneInfo("America/New_York"))
    return {
        "username": "alpaca-momentum-bot",
        "embeds": [
            {
                "title": f"⚠️ {title}",
                "color": color,
                "description": message,
                "footer": {"text": et_now.strftime("%Y-%m-%d %H:%M ET")},
            }
        ],
    }


def post(webhook_url: str, payload: dict, *, client: httpx.Client | None = None,
         timeout: float = 10.0) -> int:
    """POST `payload` to a Discord webhook. Returns the HTTP status code."""
    own_client = client is None
    c = client or httpx.Client(timeout=timeout)
    try:
        resp = c.post(webhook_url, json=payload)
        _runtime_log.info("discord_post", status=resp.status_code,
                          title=_extract_title(payload))
        return resp.status_code
    finally:
        if own_client:
            c.close()


def _extract_title(payload: dict) -> str:
    embeds = payload.get("embeds") or []
    return embeds[0].get("title", "") if embeds else ""
