"""Trade job (3:45 PM ET) and report job (4:30 PM ET).

Both are pure functions that take their dependencies as arguments. The scheduler
and the CLI both call them; tests inject mocks.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import structlog

from . import alerts, discord_webhook, healthchecks
from .backtest import Order, Portfolio
from .config import Config
from .data_fetcher import data_cache_dir, fetch_daily_bars_yfinance
from .risk import OrderIntent, RiskManager
from .state import BotState, load_state, maybe_reset_halt, save_state, state_path
from .strategies import DualMomentum


UNIVERSE = ("SPY", "EFA", "AGG")
ET = ZoneInfo("America/New_York")
MOC_BUY_BUFFER = 0.99  # leave 1% headroom on buys for close-vs-IEX-latest drift


_runtime_log = structlog.get_logger("mybot.runtime").bind(component="jobs")
_orders_log = structlog.get_logger("mybot.orders")
_signals_log = structlog.get_logger("mybot.signals")


# ---- shared helpers --------------------------------------------------------

def _ensure_state(project_root: Path, client, cfg: Config) -> BotState:
    path = state_path(project_root)
    state = load_state(path)
    if state is not None:
        return state

    _runtime_log.info("state_init_first_run")
    account = client.get_account()
    spy_bars = fetch_daily_bars_yfinance(
        "SPY",
        pd.Timestamp.now(tz=ET).normalize() - pd.Timedelta(days=10),
        pd.Timestamp.now(tz=ET).normalize(),
        data_cache_dir(project_root),
    )
    if spy_bars.empty:
        raise RuntimeError("Cannot initialize state: no SPY bars available from yfinance")

    state = BotState(
        inception_date=datetime.now(ET).date().isoformat(),
        inception_equity=float(account.equity),
        inception_spy_close=float(spy_bars.iloc[-1]["close"]),
    )
    save_state(path, state)
    _runtime_log.info(
        "state_initialized",
        inception_date=state.inception_date,
        inception_equity=state.inception_equity,
        inception_spy_close=state.inception_spy_close,
    )
    return state


def _today_et() -> date:
    return datetime.now(ET).date()


def _portfolio_from_alpaca(client) -> Portfolio:
    account = client.get_account()
    positions = client.get_positions()
    return Portfolio(
        cash=float(account.cash),
        positions={p.symbol: float(p.qty) for p in positions if float(p.qty) != 0},
    )


def _history_for_live(
    project_root: Path,
    today: pd.Timestamp,
    lookback_days: int = 420,
) -> dict[str, pd.DataFrame]:
    """Fetch yfinance bars through yesterday and append a stub for today.

    The stub bar gives the strategy a `last_bar_date == today` so its month-change
    rebalance trigger fires correctly. The stub's close isn't used by DualMomentum's
    decision math (it only uses prev_bar_date's close), so any reasonable value works.
    """
    cache = data_cache_dir(project_root)
    fetch_start = today - pd.Timedelta(days=lookback_days)
    fetch_end = today - pd.Timedelta(days=1)
    history: dict[str, pd.DataFrame] = {}
    for sym in UNIVERSE:
        bars = fetch_daily_bars_yfinance(sym, fetch_start, fetch_end, cache)
        if bars.empty:
            raise RuntimeError(f"no yfinance bars for {sym}")
        stub = pd.DataFrame([{
            "date": today,
            "open": float(bars.iloc[-1]["close"]),
            "high": float(bars.iloc[-1]["close"]),
            "low": float(bars.iloc[-1]["close"]),
            "close": float(bars.iloc[-1]["close"]),
            "volume": 0,
        }])
        history[sym] = pd.concat([bars, stub], ignore_index=True)
    return history


# ---- trade job -------------------------------------------------------------

def _convert_to_intents(
    client,
    orders: list[Order],
    portfolio: Portfolio,
) -> list[OrderIntent]:
    """Translate strategy orders into whole-share OrderIntents priced from latest IEX bars."""
    intents: list[OrderIntent] = []
    # Cache estimated prices to avoid repeat API calls when both sell+buy on same symbol.
    price_cache: dict[str, float] = {}

    def price_of(sym: str) -> float:
        if sym not in price_cache:
            price_cache[sym] = client.get_latest_bar_close(sym)
        return price_cache[sym]

    for order in orders:
        symbol = order.symbol
        est_price = price_of(symbol)
        if order.qty is not None:
            qty = int(order.qty)  # whole shares; floor toward zero
            if qty == 0:
                continue
            intents.append(OrderIntent(symbol=symbol, qty=qty, estimated_price=est_price))
            continue
        assert order.notional is not None
        if order.notional > 0:
            target_qty = math.floor(order.notional * MOC_BUY_BUFFER / est_price)
            if target_qty <= 0:
                continue
            intents.append(OrderIntent(symbol=symbol, qty=target_qty, estimated_price=est_price))
        else:
            target_qty = -math.floor(abs(order.notional) / est_price)
            if target_qty == 0:
                continue
            intents.append(OrderIntent(symbol=symbol, qty=target_qty, estimated_price=est_price))
    return intents


def run_trade_job(
    project_root: Path,
    client,
    cfg: Config,
    *,
    strategy=None,
) -> dict:
    """Execute the full daily decision-and-trade cycle. Returns a result summary."""
    strategy = strategy or DualMomentum()
    state = _ensure_state(project_root, client, cfg)
    today = _today_et()
    if maybe_reset_halt(state, today):
        save_state(state_path(project_root), state)
        _runtime_log.info("kill_switch_auto_reset")

    risk = RiskManager(client, state)
    tripped, daily_pnl, reason = risk.check_kill_switch()
    if tripped:
        risk.trip_kill_switch(today, reason)
        save_state(state_path(project_root), state)
        _alert(cfg, "Kill switch tripped", reason)
        return {"halted": True, "reason": reason, "daily_pnl": daily_pnl, "submitted": []}

    if state.halted:
        return {"halted": True, "reason": state.halt_reason, "daily_pnl": daily_pnl, "submitted": []}

    portfolio = _portfolio_from_alpaca(client)
    today_ts = pd.Timestamp(today)
    history = _history_for_live(project_root, today_ts)
    orders = strategy.on_bar(today_ts, history, portfolio)
    _runtime_log.info(
        "trade_job_decision",
        today=today.isoformat(),
        portfolio_cash=portfolio.cash,
        portfolio_positions=portfolio.positions,
        order_count=len(orders),
    )
    if not orders:
        healthchecks.ping_success("trade_job")
        return {"halted": False, "submitted": [], "daily_pnl": daily_pnl}

    intents = _convert_to_intents(client, orders, portfolio)
    results = [risk.place_order(intent) for intent in intents]
    save_state(state_path(project_root), state)
    healthchecks.ping_success("trade_job")
    return {
        "halted": False,
        "submitted": [r.outcome for r in results],
        "results": results,
        "daily_pnl": daily_pnl,
    }


def _alert(cfg: Config, title: str, message: str) -> None:
    alerts.post_alert(cfg.discord_alert_webhook, title, message)


# ---- report job ------------------------------------------------------------

def _spy_today_and_inception(project_root: Path,
                              today: pd.Timestamp,
                              inception_close: float) -> tuple[float, float]:
    bars = fetch_daily_bars_yfinance(
        "SPY",
        today - pd.Timedelta(days=10),
        today,
        data_cache_dir(project_root),
    )
    if len(bars) < 2:
        return 0.0, 0.0
    today_close = float(bars.iloc[-1]["close"])
    prev_close = float(bars.iloc[-2]["close"])
    today_pct = today_close / prev_close - 1
    total_pct = today_close / inception_close - 1
    return today_pct, total_pct


def _trades_today(client, today: date) -> list[str]:
    """Best-effort: list trades from Alpaca's orders endpoint for today (ET)."""
    try:
        from alpaca.trading.requests import GetOrdersRequest
        from alpaca.trading.enums import QueryOrderStatus
        after = datetime.combine(today, datetime.min.time(), tzinfo=ET)
        req = GetOrdersRequest(status=QueryOrderStatus.ALL, after=after, limit=100)
        orders = client._trading.get_orders(filter=req)
    except Exception as exc:
        _runtime_log.warning("trades_today_fetch_failed", error=str(exc))
        return []
    out: list[str] = []
    for o in orders:
        side = str(o.side).split(".")[-1].lower()
        qty = float(o.filled_qty or 0)
        if qty == 0:
            continue
        px = float(o.filled_avg_price or 0)
        out.append(f"{side.upper()} {qty:g} {o.symbol} @ ${px:,.2f}")
    return out


def run_report_job(
    project_root: Path,
    client,
    cfg: Config,
) -> int:
    """Compose and post today's Discord report. Returns Discord HTTP status code."""
    state = _ensure_state(project_root, client, cfg)
    today = _today_et()
    today_ts = pd.Timestamp(today)
    account = client.get_account()
    equity = float(account.equity)
    last_eq = float(account.last_equity)
    cash = float(account.cash)

    day_pnl_dollars = equity - last_eq
    day_pnl_pct = (equity / last_eq - 1) if last_eq > 0 else 0.0
    total_return_pct = (equity / state.inception_equity - 1) if state.inception_equity > 0 else 0.0

    spy_today_pct, spy_total_pct = _spy_today_and_inception(
        project_root, today_ts, state.inception_spy_close,
    )

    positions = []
    for p in client.get_positions():
        positions.append((p.symbol, float(p.qty), float(p.market_value)))

    trades = _trades_today(client, today)

    health = [f"Inception: {state.inception_date}"]
    if state.halted:
        health.append(f"HALTED: {state.halt_reason}")
    else:
        health.append("Healthy")

    inputs = discord_webhook.DailyReportInputs(
        timestamp_et=datetime.now(ET),
        equity=equity,
        cash=cash,
        day_pnl_dollars=day_pnl_dollars,
        day_pnl_pct=day_pnl_pct,
        inception_equity=state.inception_equity,
        total_return_pct=total_return_pct,
        spy_today_pct=spy_today_pct,
        spy_total_return_pct=spy_total_pct,
        positions=positions,
        trades_today=trades,
        health=health,
        halted=state.halted,
        halt_reason=state.halt_reason,
    )
    status = discord_webhook.post(cfg.discord_report_webhook,
                                  discord_webhook.build_report_embed(inputs))
    _runtime_log.info("report_posted", status=status, equity=equity,
                      day_pnl_pct=day_pnl_pct, total_return_pct=total_return_pct)
    if 200 <= status < 300:
        healthchecks.ping_success("report_job")
    return status
