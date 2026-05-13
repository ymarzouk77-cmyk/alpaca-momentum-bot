from unittest.mock import MagicMock

import pandas as pd

from mybot.data_fetcher import fetch_daily_bars


def _mock_bar(date_str: str, close: float):
    bar = MagicMock()
    bar.timestamp = pd.Timestamp(date_str, tz="UTC")
    bar.open = close
    bar.high = close
    bar.low = close
    bar.close = close
    bar.volume = 1_000
    return bar


def _mock_response(symbol: str, rows: list[tuple[str, float]]):
    response = MagicMock()
    response.data = {symbol: [_mock_bar(d, p) for d, p in rows]}
    return response


def test_cache_miss_fetches_and_writes(tmp_path):
    client = MagicMock()
    client.get_daily_bars.return_value = _mock_response(
        "SPY", [("2023-01-03", 100), ("2023-01-04", 101), ("2023-01-05", 102)]
    )

    df = fetch_daily_bars(
        client, "SPY",
        pd.Timestamp("2023-01-03"), pd.Timestamp("2023-01-05"),
        tmp_path,
    )

    assert len(df) == 3
    assert (tmp_path / "SPY_1d.parquet").exists()
    assert client.get_daily_bars.call_count == 1


def test_cache_hit_does_not_call_alpaca(tmp_path):
    client = MagicMock()
    cached = pd.DataFrame(
        {
            "date": pd.to_datetime(["2023-01-03", "2023-01-04", "2023-01-05"]),
            "open": [100.0, 101.0, 102.0],
            "high": [100.0, 101.0, 102.0],
            "low": [100.0, 101.0, 102.0],
            "close": [100.0, 101.0, 102.0],
            "volume": [1_000, 1_000, 1_000],
        }
    )
    cached.to_parquet(tmp_path / "SPY_1d.parquet", index=False)

    result = fetch_daily_bars(
        client, "SPY",
        pd.Timestamp("2023-01-03"), pd.Timestamp("2023-01-05"),
        tmp_path,
    )

    assert len(result) == 3
    assert client.get_daily_bars.call_count == 0


def test_cache_extend_refetches_union(tmp_path):
    client = MagicMock()
    client.get_daily_bars.return_value = _mock_response(
        "SPY", [("2023-01-03", 100), ("2023-01-04", 101), ("2023-01-05", 102)]
    )

    fetch_daily_bars(
        client, "SPY",
        pd.Timestamp("2023-01-03"), pd.Timestamp("2023-01-05"),
        tmp_path,
    )
    assert client.get_daily_bars.call_count == 1

    client.get_daily_bars.return_value = _mock_response(
        "SPY", [("2023-01-03", 100), ("2023-01-04", 101),
                ("2023-01-05", 102), ("2023-01-06", 103)]
    )
    df = fetch_daily_bars(
        client, "SPY",
        pd.Timestamp("2023-01-03"), pd.Timestamp("2023-01-06"),
        tmp_path,
    )
    assert len(df) == 4
    assert client.get_daily_bars.call_count == 2


def test_returns_only_requested_slice(tmp_path):
    client = MagicMock()
    client.get_daily_bars.return_value = _mock_response(
        "SPY", [("2023-01-03", 100), ("2023-01-04", 101),
                ("2023-01-05", 102), ("2023-01-06", 103)]
    )

    df = fetch_daily_bars(
        client, "SPY",
        pd.Timestamp("2023-01-04"), pd.Timestamp("2023-01-05"),
        tmp_path,
    )
    assert len(df) == 2
    assert df["date"].min() == pd.Timestamp("2023-01-04")
    assert df["date"].max() == pd.Timestamp("2023-01-05")
