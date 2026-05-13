"""CLI entry points: account, bars, health."""
from __future__ import annotations

import argparse
import sys

import pandas as pd
import structlog

from .alpaca_client import AlpacaClient
from .backtest import BacktestResult, passive_holder_curve, run_backtest
from .config import Config, log_dir, project_root
from .data_fetcher import data_cache_dir, fetch_daily_bars
from .logging_config import configure_logging
from .strategies import BuyAndHold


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


def _cmd_backtest_buy_and_hold(client: AlpacaClient, log, args) -> int:
    symbol = args.symbol.upper()
    start = pd.Timestamp(args.start)
    end = pd.Timestamp(args.end)
    cache_dir = data_cache_dir(project_root())

    log.info("backtest_start", strategy="buy-and-hold", symbol=symbol,
             start=str(start.date()), end=str(end.date()), cash=args.cash)

    bars = fetch_daily_bars(client, symbol, start, end, cache_dir)
    if len(bars) < 2:
        print(f"Need at least 2 bars; got {len(bars)} for {symbol} in [{args.start}, {args.end}]",
              file=sys.stderr)
        return 1

    strategy = BuyAndHold(symbol)
    result = run_backtest(strategy, {symbol: bars}, initial_cash=args.cash)

    benchmark = passive_holder_curve(bars, initial_cash=args.cash)
    benchmark_total = float(benchmark["equity"].iloc[-1]) / args.cash - 1
    diff_bps = (result.total_return - benchmark_total) * 10000

    first_close = float(bars.iloc[0]["close"])
    last_close = float(bars.iloc[-1]["close"])
    raw_return = last_close / first_close - 1

    log.info("backtest_complete",
             strategy=result.name,
             total_return=result.total_return,
             benchmark_total_return=benchmark_total,
             diff_bps=diff_bps,
             fills=len(result.fills),
             sharpe=result.sharpe,
             max_drawdown=result.max_drawdown)

    _print_result(result, bars, benchmark_total, diff_bps, raw_return)
    return 0


def _print_result(result: BacktestResult, bars: pd.DataFrame,
                  benchmark_total: float, diff_bps: float, raw_return: float) -> None:
    print(f"Backtest: {result.name}")
    print(f"  Period:        {bars.iloc[0]['date'].date()} to {bars.iloc[-1]['date'].date()}  ({len(bars)} bars)")
    print(f"  Initial cash:  ${result.initial_cash:>14,.2f}")
    print(f"  Final equity:  ${result.final_equity:>14,.2f}")
    print(f"  Total return:  {result.total_return * 100:>+14.2f}%")
    print(f"  Sharpe (ann):  {result.sharpe:>14.2f}")
    print(f"  Max drawdown:  {result.max_drawdown * 100:>+14.2f}%")
    print(f"  Fills:         {len(result.fills):>14d}")
    print()
    print("Passive-holder benchmark (engine convention: buy next-day open + 2 bps, hold to last close):")
    print(f"  Total return:  {benchmark_total * 100:>+14.2f}%")
    print(f"  Diff (canary - benchmark): {diff_bps:+.2f} bps  (engine validation; target < 50 bps)")
    print()
    print("External cross-check (first close → last close, no slippage):")
    print(f"  Total return:  {raw_return * 100:>+14.2f}%   (compare to e.g. Yahoo Finance SPY for same range)")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mybot", description="Alpaca paper trading bot")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("account", help="show account info")
    bars = sub.add_parser("bars", help="show 5 most recent daily bars for a symbol")
    bars.add_argument("symbol", help="ticker, e.g. SPY")
    sub.add_parser("health", help="connectivity + account status check")

    backtest = sub.add_parser("backtest", help="run a backtest")
    bt_sub = backtest.add_subparsers(dest="strategy", required=True)
    bh = bt_sub.add_parser("buy-and-hold", help="buy-and-hold canary (validates the engine)")
    bh.add_argument("symbol", help="ticker, e.g. SPY")
    bh.add_argument("--start", required=True, help="YYYY-MM-DD")
    bh.add_argument("--end", required=True, help="YYYY-MM-DD")
    bh.add_argument("--cash", type=float, default=100_000.0)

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
        if args.command == "backtest":
            if args.strategy == "buy-and-hold":
                return _cmd_backtest_buy_and_hold(client, log, args)
            print(f"Unknown backtest strategy: {args.strategy}", file=sys.stderr)
            return 2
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
