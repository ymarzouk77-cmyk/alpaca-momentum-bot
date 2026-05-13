"""CLI entry points: account, bars, health."""
from __future__ import annotations

import argparse
import sys

import structlog

from .alpaca_client import AlpacaClient
from .config import Config, log_dir
from .logging_config import configure_logging


def _cmd_account(client: AlpacaClient, log) -> int:
    account = client.get_account()
    log.info(
        "account_fetched",
        account_id=account.account_number,
        status=str(account.status),
        equity=str(account.equity),
        cash=str(account.cash),
        buying_power=str(account.buying_power),
    )
    print(f"Account:       {account.account_number}")
    print(f"  Status:      {account.status}")
    print(f"  Equity:      ${account.equity}")
    print(f"  Cash:        ${account.cash}")
    print(f"  Buying power:${account.buying_power}")
    return 0


def _cmd_bars(client: AlpacaClient, log, symbol: str) -> int:
    symbol = symbol.upper()
    response = client.get_recent_daily_bars(symbol, days=5)
    rows = response.data.get(symbol, [])
    last_five = rows[-5:]
    log.info("bars_fetched", symbol=symbol, total=len(rows), returned=len(last_five))
    print(f"Recent daily bars for {symbol}:")
    if not last_five:
        print("  (none returned)")
        return 0
    for bar in last_five:
        print(
            f"  {bar.timestamp.date()}  "
            f"o={bar.open}  h={bar.high}  l={bar.low}  c={bar.close}  vol={bar.volume}"
        )
    return 0


def _cmd_health(client: AlpacaClient, log) -> int:
    account = client.get_account()
    status_str = str(account.status)
    ok = status_str.endswith("ACTIVE")
    log.info("health_check", status=status_str, ok=ok, equity=str(account.equity))
    print(f"Health: {'OK' if ok else 'DEGRADED'}")
    print(f"  Alpaca account status: {account.status}")
    print(f"  Equity: ${account.equity}")
    return 0 if ok else 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mybot", description="Alpaca paper trading bot")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("account", help="show account info")
    bars = sub.add_parser("bars", help="show 5 most recent daily bars for a symbol")
    bars.add_argument("symbol", help="ticker, e.g. SPY")
    sub.add_parser("health", help="connectivity + account status check")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_logging(log_dir())
    log = structlog.get_logger("mybot.runtime").bind(component="cli")

    args = _build_parser().parse_args(argv)
    log.info("cli_invoked", command=args.command)

    try:
        cfg = Config.from_env()
        client = AlpacaClient(cfg)
    except Exception as exc:
        log.error("startup_failed", error=str(exc), error_type=type(exc).__name__)
        print(f"Error during startup: {exc}", file=sys.stderr)
        return 2

    try:
        if args.command == "account":
            return _cmd_account(client, log)
        if args.command == "bars":
            return _cmd_bars(client, log, args.symbol)
        if args.command == "health":
            return _cmd_health(client, log)
        print(f"Unknown command: {args.command}", file=sys.stderr)
        return 2
    except Exception as exc:
        log.error(
            "command_failed",
            command=args.command,
            error=str(exc),
            error_type=type(exc).__name__,
            exc_info=True,
        )
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
