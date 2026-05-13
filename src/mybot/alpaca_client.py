"""Alpaca API wrapper. PAPER-ONLY in this build.

To add live mode later (Phase 6+ at the earliest, only after explicit approval):
    1. Add an explicit boolean to Config (e.g. `alpaca_live: bool`) read from a
       distinct env var, defaulting False.
    2. Gate `paper=True` below on that flag.
    3. Drop or relax the PAPER_URL_FRAGMENT guard.
    4. Require separate API keys for live so paper credentials cannot be
       accidentally used against the live endpoint.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from alpaca.data.enums import DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.trading.client import TradingClient

from .config import Config


PAPER_URL_FRAGMENT = "paper-api.alpaca.markets"


class AlpacaClient:
    def __init__(self, cfg: Config) -> None:
        if PAPER_URL_FRAGMENT not in cfg.alpaca_base_url:
            raise ValueError(
                f"ALPACA_BASE_URL must point at the paper endpoint "
                f"(must contain '{PAPER_URL_FRAGMENT}'). Got: {cfg.alpaca_base_url}"
            )
        self._trading = TradingClient(
            api_key=cfg.alpaca_api_key,
            secret_key=cfg.alpaca_secret_key,
            paper=True,
        )
        self._data = StockHistoricalDataClient(
            api_key=cfg.alpaca_api_key,
            secret_key=cfg.alpaca_secret_key,
        )

    def get_account(self):
        return self._trading.get_account()

    def get_daily_bars(self, symbol: str, start: datetime, end: datetime):
        """Daily bars for `symbol` over [start, end]. IEX feed (free tier)."""
        req = StockBarsRequest(
            symbol_or_symbols=symbol,
            timeframe=TimeFrame.Day,
            start=start,
            end=end,
            feed=DataFeed.IEX,  # free tier; SIP requires paid subscription
        )
        return self._data.get_stock_bars(req)

    def get_recent_daily_bars(self, symbol: str, days: int = 5):
        """Convenience wrapper for the CLI smoke test."""
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days * 2 + 5)
        return self.get_daily_bars(symbol, start, end)
