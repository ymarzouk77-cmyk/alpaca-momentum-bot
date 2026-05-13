"""APScheduler wiring. Two cron jobs in America/New_York, weekdays only.

Holiday handling: APScheduler doesn't know about US market holidays, so the
wrappers below check Alpaca's calendar at runtime and no-op on closed days.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import structlog
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from . import jobs
from .config import Config


ET = ZoneInfo("America/New_York")
_runtime_log = structlog.get_logger("mybot.runtime").bind(component="scheduler")


def _is_market_day(client, today: date) -> bool:
    from alpaca.trading.requests import GetCalendarRequest
    cal = client._trading.get_calendar(filter=GetCalendarRequest(start=today, end=today))
    return bool(cal)


def build_scheduler(project_root: Path, client, cfg: Config) -> BlockingScheduler:
    def trade_wrapper():
        today = jobs._today_et()
        if not _is_market_day(client, today):
            _runtime_log.info("trade_job_skipped_holiday", date=today.isoformat())
            return
        try:
            result = jobs.run_trade_job(project_root, client, cfg)
            _runtime_log.info("trade_job_complete", **{k: v for k, v in result.items()
                                                       if k != "results"})
        except Exception as exc:
            _runtime_log.error("trade_job_failed", error=str(exc),
                               error_type=type(exc).__name__, exc_info=True)
            try:
                from . import discord_webhook
                discord_webhook.post(
                    cfg.discord_alert_webhook,
                    discord_webhook.build_alert_embed("Trade job failed", str(exc)),
                )
            except Exception:
                pass

    def report_wrapper():
        today = jobs._today_et()
        if not _is_market_day(client, today):
            _runtime_log.info("report_job_skipped_holiday", date=today.isoformat())
            return
        try:
            jobs.run_report_job(project_root, client, cfg)
        except Exception as exc:
            _runtime_log.error("report_job_failed", error=str(exc),
                               error_type=type(exc).__name__, exc_info=True)
            try:
                from . import discord_webhook
                discord_webhook.post(
                    cfg.discord_alert_webhook,
                    discord_webhook.build_alert_embed("Report job failed", str(exc)),
                )
            except Exception:
                pass

    sched = BlockingScheduler(timezone=ET)
    sched.add_job(
        trade_wrapper,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=45, timezone=ET),
        id="trade_job",
        misfire_grace_time=600,  # 10 minutes — must still be before MOC cutoff (3:50 PM)
        coalesce=True,
    )
    sched.add_job(
        report_wrapper,
        CronTrigger(day_of_week="mon-fri", hour=16, minute=30, timezone=ET),
        id="report_job",
        misfire_grace_time=900,  # 15 minutes
        coalesce=True,
    )
    return sched
