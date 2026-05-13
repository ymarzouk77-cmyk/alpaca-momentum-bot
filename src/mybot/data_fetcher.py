"""Daily-bar fetcher with parquet caching.

Cache layout: one parquet file per (symbol, timeframe) at `cache_dir/{symbol}_1d.parquet`.
Each file stores every bar ever fetched for that symbol; on every call we read the
cached range, fetch anything we don't already have, merge, and rewrite. Subsequent
calls within the cached range are network-free, which keeps backtests reproducible
and avoids hammering Alpaca on iteration.
"""
from __future__ import annotations

from datetime import datetime, time, timezone
from pathlib import Path

import pandas as pd

from .alpaca_client import AlpacaClient


BAR_COLUMNS = ["date", "open", "high", "low", "close", "volume"]


def _to_utc_datetime(d: pd.Timestamp | datetime) -> datetime:
    if isinstance(d, pd.Timestamp):
        d = d.to_pydatetime()
    if d.tzinfo is None:
        d = datetime.combine(d.date(), time.min, tzinfo=timezone.utc)
    return d


def _alpaca_to_dataframe(response, symbol: str) -> pd.DataFrame:
    rows = response.data.get(symbol, [])
    if not rows:
        return pd.DataFrame(columns=BAR_COLUMNS).astype({"date": "datetime64[ns]"})
    df = pd.DataFrame(
        {
            "date": [pd.Timestamp(bar.timestamp).normalize().tz_localize(None) for bar in rows],
            "open": [float(bar.open) for bar in rows],
            "high": [float(bar.high) for bar in rows],
            "low": [float(bar.low) for bar in rows],
            "close": [float(bar.close) for bar in rows],
            "volume": [int(bar.volume) for bar in rows],
        }
    )
    return df


def _empty_cache() -> pd.DataFrame:
    return pd.DataFrame(
        {c: pd.Series(dtype="float64") for c in BAR_COLUMNS}
    ).astype({"date": "datetime64[ns]", "volume": "int64"})


def fetch_daily_bars(
    client: AlpacaClient,
    symbol: str,
    start: pd.Timestamp | datetime,
    end: pd.Timestamp | datetime,
    cache_dir: Path,
) -> pd.DataFrame:
    """Return daily bars for `symbol` over [start, end] (inclusive), using parquet cache.

    Both `start` and `end` are treated as dates (time component ignored). The returned
    frame is sorted ascending by date, indexed 0..N-1, with columns:
        date (datetime64[ns]), open, high, low, close (float64), volume (int64).
    """
    symbol = symbol.upper()
    start_ts = pd.Timestamp(start).normalize().tz_localize(None)
    end_ts = pd.Timestamp(end).normalize().tz_localize(None)
    cache_path = cache_dir / f"{symbol}_1d.parquet"

    cached = pd.read_parquet(cache_path) if cache_path.exists() else _empty_cache()

    need_fetch = True
    if not cached.empty:
        if cached["date"].min() <= start_ts and cached["date"].max() >= end_ts:
            need_fetch = False

    if need_fetch:
        fetch_start = min(start_ts, cached["date"].min()) if not cached.empty else start_ts
        fetch_end = max(end_ts, cached["date"].max()) if not cached.empty else end_ts
        # +1 day on end so Alpaca's daily bar timestamped during fetch_end
        # (typically 09:30 ET = 13:30 or 14:30 UTC) isn't excluded by an
        # end filter set to 00:00 UTC. The post-fetch mask still slices to
        # the requested range.
        response = client.get_daily_bars(
            symbol,
            _to_utc_datetime(fetch_start),
            _to_utc_datetime(fetch_end + pd.Timedelta(days=1)),
        )
        fetched = _alpaca_to_dataframe(response, symbol)
        combined = (
            pd.concat([cached, fetched], ignore_index=True)
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date")
            .reset_index(drop=True)
        )
        cache_dir.mkdir(parents=True, exist_ok=True)
        combined.to_parquet(cache_path, index=False)
    else:
        combined = cached

    mask = (combined["date"] >= start_ts) & (combined["date"] <= end_ts)
    return combined.loc[mask].reset_index(drop=True)


def data_cache_dir(project_root: Path) -> Path:
    return project_root / "data" / "bars"
