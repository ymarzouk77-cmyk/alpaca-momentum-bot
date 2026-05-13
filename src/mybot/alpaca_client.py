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
from alpaca.data.requests import StockBarsRequest, StockLatestBarRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, TimeInForce
from alpaca.trading.requests import MarketOrderRequest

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

    def get_positions(self):
        """List current Alpaca positions."""
        return self._trading.get_all_positions()

    def get_clock(self):
        """Alpaca market clock: is_open, next_open, next_close."""
        return self._trading.get_clock()

    def get_latest_bar_close(self, symbol: str) -> float:
        """Most recent IEX minute bar's close price. Used for sizing MOC orders.

        Free-tier IEX data is delayed ~15 minutes, so at 3:45 PM ET this returns
        the close around 3:30 PM. Live executor adds a buffer to handle drift.
        """
        req = StockLatestBarRequest(symbol_or_symbols=symbol, feed=DataFeed.IEX)
        response = self._data.get_stock_latest_bar(req)
        bar = response.get(symbol)
        if bar is None:
            raise RuntimeError(f"No latest bar available for {symbol}")
        return float(bar.close)

    def submit_moc_order(self, symbol: str, qty: int, side: str):
        """Submit a Market-on-Close order. side is 'buy' or 'sell'."""
        side_enum = OrderSide.BUY if side == "buy" else OrderSide.SELL
        req = MarketOrderRequest(
            symbol=symbol,
            qty=qty,
            side=side_enum,
            time_in_force=TimeInForce.CLS,  # MOC: fills at the 4:00 PM auction
        )
        return self._trading.submit_order(req)
