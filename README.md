# Alpaca Momentum Bot

Automated paper-trading bot on Alpaca with a dual momentum strategy. **Paper-only.** No live trading code path exists.

## Status

Phase 4 (Paper deployment, local) — APScheduler with trade job at 3:45 PM ET and report job at 4:30 PM ET. RiskManager is the single chokepoint for all live order placement; auto-resetting kill switch at −5% daily loss. Daily Discord reports + immediate alerts on a separate webhook. Live execution uses Market-on-Close orders (whole shares only); backtest engine continues to use fractional shares.

## Setup

```bash
uv sync --all-extras
cp .env.example .env
```

Then open `.env` in your editor and fill in `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `DISCORD_REPORT_WEBHOOK`, `DISCORD_ALERT_WEBHOOK`. Leave `ALPACA_BASE_URL` as the paper endpoint.

`uv sync` will fetch a Python 3.11 interpreter into the project venv automatically.

## CLI

```bash
# read-only
uv run mybot account
uv run mybot bars SPY
uv run mybot health
uv run mybot status              # account + positions + bot state

# live actions (Phase 4)
uv run mybot trade-now           # run today's decide-and-trade cycle once
uv run mybot report --send       # post today's Discord report immediately
uv run mybot run                 # start the long-running scheduler

# backtests (Phase 2-3)
uv run mybot backtest dual-momentum --start 2010-01-01 --end 2024-12-31
uv run mybot backtest buy-and-hold SPY --start 2023-01-01 --end 2024-12-31
```

Every command writes structured JSON to `logs/runtime.log`. Errors also go to `logs/errors.log`. Orders go to `logs/orders.log`. Strategy signals go to `logs/signals.log`.

## Backtests

```bash
uv run python -m mybot.cli backtest dual-momentum --start 2010-01-01 --end 2024-12-31
uv run python -m mybot.cli backtest buy-and-hold SPY --start 2023-01-01 --end 2024-12-31
```

**Backtests default to yfinance** as the data source — adjusted (split + dividend) closes, decades of history, what every dual-momentum study uses. Live trading uses Alpaca; this isolation is deliberate. Pass `--source alpaca` to read from the IEX cache instead (not recommended for momentum-style strategies because IEX-only closes diverge from official closes for thinly-traded ETFs).

Daily bars are cached to `data/bars/{symbol}_1d_{source}.parquet` on first fetch; subsequent runs of the same range are network-free.

The canary report prints three returns side-by-side: the strategy's return, the engine's passive-holder benchmark (same fill convention), and a raw first-close-to-last-close return for cross-checking against external sources like Yahoo Finance.

## Tests

```bash
uv run pytest
```

## Log files

All logs are JSON, one event per line.

| file              | contents                                      |
|-------------------|-----------------------------------------------|
| `orders.log`      | order placements (later phases)               |
| `signals.log`     | strategy signals (later phases)               |
| `runtime.log`     | startup, CLI runs, scheduler ticks            |
| `errors.log`      | every ERROR-level event from any logger       |

## Paper-only enforcement

`ALPACA_BASE_URL` must be `https://paper-api.alpaca.markets`. `AlpacaClient` refuses to construct against a live endpoint. A live-trading path will not be added until explicitly approved.
