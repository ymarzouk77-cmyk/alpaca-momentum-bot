"""Structured JSON logging.

Routing:
    mybot.orders   → orders.log   + errors.log (for ERROR+)
    mybot.signals  → signals.log  + errors.log (for ERROR+)
    everything else under `mybot` (incl. mybot.runtime, mybot.cli, ...)
                   → runtime.log  + errors.log (for ERROR+)

Why this layout: orders and signals are the two audit-critical streams we'll want
to read in isolation later. errors.log is the catch-all for anything broken,
regardless of source.
"""
from __future__ import annotations

import logging
from pathlib import Path

import structlog


_SHARED_PROCESSORS: list = [
    structlog.contextvars.merge_contextvars,
    structlog.processors.add_log_level,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
    structlog.processors.StackInfoRenderer(),
    structlog.processors.format_exc_info,
]


def _make_handler(path: Path, formatter: logging.Formatter, level: int) -> logging.FileHandler:
    handler = logging.FileHandler(path)
    handler.setFormatter(formatter)
    handler.setLevel(level)
    return handler


def configure_logging(log_dir: Path) -> None:
    """Idempotent: clears existing handlers on the target loggers first."""
    log_dir.mkdir(parents=True, exist_ok=True)

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=_SHARED_PROCESSORS,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )

    for name in ("mybot", "mybot.orders", "mybot.signals"):
        logger = logging.getLogger(name)
        for h in list(logger.handlers):
            logger.removeHandler(h)

    errors_handler = _make_handler(log_dir / "errors.log", formatter, logging.ERROR)

    def attach(name: str, filename: str) -> None:
        lg = logging.getLogger(name)
        lg.setLevel(logging.INFO)
        lg.addHandler(_make_handler(log_dir / filename, formatter, logging.INFO))
        lg.addHandler(errors_handler)
        lg.propagate = False

    attach("mybot.orders", "orders.log")
    attach("mybot.signals", "signals.log")
    attach("mybot", "runtime.log")

    structlog.configure(
        processors=_SHARED_PROCESSORS + [structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
