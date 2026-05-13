"""Environment-backed configuration."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


REQUIRED_ENV_VARS = (
    "ALPACA_API_KEY",
    "ALPACA_SECRET_KEY",
    "ALPACA_BASE_URL",
    "DISCORD_REPORT_WEBHOOK",
    "DISCORD_ALERT_WEBHOOK",
)


@dataclass(frozen=True)
class Config:
    alpaca_api_key: str
    alpaca_secret_key: str
    alpaca_base_url: str
    discord_report_webhook: str
    discord_alert_webhook: str

    @classmethod
    def from_env(cls, *, load_env: bool = True) -> "Config":
        if load_env:
            load_dotenv()
        missing = [v for v in REQUIRED_ENV_VARS if not os.environ.get(v)]
        if missing:
            raise RuntimeError(
                f"Missing required environment variables: {', '.join(missing)}. "
                "Copy .env.example to .env and fill in values."
            )
        return cls(
            alpaca_api_key=os.environ["ALPACA_API_KEY"],
            alpaca_secret_key=os.environ["ALPACA_SECRET_KEY"],
            alpaca_base_url=os.environ["ALPACA_BASE_URL"],
            discord_report_webhook=os.environ["DISCORD_REPORT_WEBHOOK"],
            discord_alert_webhook=os.environ["DISCORD_ALERT_WEBHOOK"],
        )


def project_root() -> Path:
    # src/mybot/config.py → repo root is three parents up.
    return Path(__file__).resolve().parent.parent.parent


def log_dir() -> Path:
    return project_root() / "logs"
