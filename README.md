# Alpaca Momentum Bot

Automated paper-trading bot on Alpaca with a dual momentum strategy. **Paper-only.** No live trading code path exists.

## Status

Phase 1 (Foundation) — project scaffold, config, structured logging, Alpaca client wrapper, CLI smoke tests.

## Setup

```bash
uv sync --all-extras
cp .env.example .env
```

Then open `.env` in your editor and fill in `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `DISCORD_REPORT_WEBHOOK`, `DISCORD_ALERT_WEBHOOK`. Leave `ALPACA_BASE_URL` as the paper endpoint.

`uv sync` will fetch a Python 3.11 interpreter into the project venv automatically.

## CLI

```bash
uv run python -m mybot.cli account     # account info
uv run python -m mybot.cli bars SPY    # recent daily bars
uv run python -m mybot.cli health      # connectivity + account status

# equivalent shortcut (entry point):
uv run mybot account
```

Every command writes structured JSON to `logs/runtime.log`. Errors also go to `logs/errors.log`.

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
