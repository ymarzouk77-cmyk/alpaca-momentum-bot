"""Discord alert posting with in-memory rate-limit/dedup.

A repeating failure that fires every 10 minutes (e.g., a hung API) would spam
the alert channel. We keep the last-sent timestamp per (title, message) hash
and skip resends within `dedup_window`. Process restarts clear the dedup state
— if the process is dying repeatedly, healthchecks.io is the safety net.
"""
from __future__ import annotations

import hashlib
import time
from datetime import datetime, timedelta

import structlog

from . import discord_webhook


_runtime_log = structlog.get_logger("mybot.runtime").bind(component="alerts")

# Map of fingerprint -> (last_sent_monotonic, repeat_count_since_first_sent)
_last_sent: dict[str, tuple[float, int]] = {}

DEFAULT_DEDUP_SECONDS = 3600  # 1 hour


def _fingerprint(title: str, message: str) -> str:
    return hashlib.sha256(f"{title}\n{message}".encode()).hexdigest()[:16]


def post_alert(
    webhook_url: str,
    title: str,
    message: str,
    *,
    level: str = "error",
    dedup_window: int = DEFAULT_DEDUP_SECONDS,
    now_monotonic=None,
) -> tuple[bool, int]:
    """Post an alert if not deduplicated. Returns (posted, http_status_or_-1).

    `now_monotonic` is injectable so tests can advance time deterministically.
    """
    clock = now_monotonic or time.monotonic
    now = clock()
    fp = _fingerprint(title, message)

    if fp in _last_sent:
        last_sent, repeat_count = _last_sent[fp]
        if now - last_sent < dedup_window:
            _last_sent[fp] = (last_sent, repeat_count + 1)
            _runtime_log.info(
                "alert_deduplicated",
                title=title,
                fingerprint=fp,
                seconds_since_last=int(now - last_sent),
                repeat_count=repeat_count + 1,
            )
            return False, -1

    payload = discord_webhook.build_alert_embed(title, message, level=level)
    try:
        status = discord_webhook.post(webhook_url, payload)
    except Exception as exc:
        _runtime_log.error("alert_post_failed", title=title, error=str(exc))
        return False, -1

    _last_sent[fp] = (now, 0)
    _runtime_log.info("alert_posted", title=title, fingerprint=fp, status=status)
    return True, status


def reset_dedup_state() -> None:
    """For tests."""
    _last_sent.clear()
