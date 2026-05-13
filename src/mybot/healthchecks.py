"""Optional uptime ping to healthchecks.io (or any URL that expects a GET).

If env var HEALTHCHECKS_URL is unset, ping_success is a no-op. If set, each
successful job GETs the URL with a 5-second timeout. Failures here never
propagate — a transient healthcheck failure shouldn't take down the bot.
"""
from __future__ import annotations

import os

import httpx
import structlog


_runtime_log = structlog.get_logger("mybot.runtime").bind(component="healthchecks")


def ping_success(job_name: str, *, http_client: httpx.Client | None = None) -> None:
    url = os.environ.get("HEALTHCHECKS_URL")
    if not url:
        return
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=5.0)
    try:
        # healthchecks.io convention: append /<slug> to ping a specific check;
        # for our single-URL config we just GET as-is and let the user set up
        # one check per job if they want granularity.
        resp = client.get(url, params={"job": job_name})
        _runtime_log.info("healthcheck_ping", job=job_name, status=resp.status_code)
    except Exception as exc:
        _runtime_log.warning("healthcheck_ping_failed", job=job_name, error=str(exc))
    finally:
        if own_client:
            client.close()
