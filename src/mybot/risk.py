"""RiskManager: the single chokepoint for all live order placement.

Enforces three things:
    1. Position size cap: each order's notional value <= max_position_pct * equity.
    2. Concentration cap: after the order, no symbol exceeds max_concentration_pct * equity.
    3. Daily-loss kill switch: if day P&L <= -daily_loss_kill_pct, halt and alert.

Caps are deliberately set to 1.0 (100%) by default since our strategy is a
single-asset rotation. They exist as bug guardrails: a math error that produces
an order for 10x equity gets blocked here, not at Alpaca.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

import structlog


_orders_log = structlog.get_logger("mybot.orders")


@dataclass
class OrderIntent:
    """What the LiveExecutor wants to do, BEFORE risk checks. Signed by side."""
    symbol: str
    qty: int  # >0 buy, <0 sell. Whole shares only (MOC restriction).
    estimated_price: float  # for notional/concentration math


@dataclass
class OrderResult:
    intent: OrderIntent
    outcome: Literal["submitted", "rejected_size", "rejected_concentration", "rejected_halted", "rejected_qty_zero"]
    reason: str
    alpaca_order_id: str | None = None


class RiskManager:
    def __init__(
        self,
        client,
        state,
        *,
        max_position_pct: float = 1.0,
        max_concentration_pct: float = 1.0,
        daily_loss_kill_pct: float = -0.05,
    ) -> None:
        self.client = client
        self.state = state
        self.max_position_pct = max_position_pct
        self.max_concentration_pct = max_concentration_pct
        self.daily_loss_kill_pct = daily_loss_kill_pct

    def check_kill_switch(self) -> tuple[bool, float, str]:
        """Returns (tripped, daily_pnl_pct, reason)."""
        account = self.client.get_account()
        last_eq = float(account.last_equity)
        cur_eq = float(account.equity)
        if last_eq <= 0:
            return False, 0.0, "last_equity nonpositive"
        daily_pnl = cur_eq / last_eq - 1
        tripped = daily_pnl <= self.daily_loss_kill_pct
        reason = (
            f"daily P&L {daily_pnl * 100:+.2f}% <= threshold "
            f"{self.daily_loss_kill_pct * 100:+.2f}%"
            if tripped else f"daily P&L {daily_pnl * 100:+.2f}% within bounds"
        )
        return tripped, daily_pnl, reason

    def trip_kill_switch(self, today: date, reason: str) -> None:
        self.state.halted = True
        self.state.halt_date = today.isoformat()
        self.state.halt_reason = reason
        _orders_log.error("kill_switch_tripped", date=today.isoformat(), reason=reason)

    def place_order(self, intent: OrderIntent) -> OrderResult:
        """Submit `intent` to Alpaca after risk checks. Logs every outcome."""
        if self.state.halted:
            result = OrderResult(intent, "rejected_halted",
                                 f"bot halted ({self.state.halt_reason})")
            _orders_log.warning("order_rejected", **_intent_fields(intent),
                                outcome=result.outcome, reason=result.reason)
            return result

        if intent.qty == 0:
            result = OrderResult(intent, "rejected_qty_zero", "qty is zero")
            _orders_log.warning("order_rejected", **_intent_fields(intent),
                                outcome=result.outcome, reason=result.reason)
            return result

        account = self.client.get_account()
        equity = float(account.equity)
        notional = abs(intent.qty) * intent.estimated_price

        if notional > equity * self.max_position_pct:
            result = OrderResult(intent, "rejected_size",
                                 f"notional ${notional:,.2f} > cap "
                                 f"${equity * self.max_position_pct:,.2f}")
            _orders_log.error("order_rejected", **_intent_fields(intent),
                              outcome=result.outcome, reason=result.reason,
                              equity=equity)
            return result

        # Concentration check: after this fill, what's the held value of `symbol`?
        existing = 0.0
        for p in self.client.get_positions():
            if p.symbol == intent.symbol:
                existing = float(p.qty) * intent.estimated_price
                break
        post_value = existing + intent.qty * intent.estimated_price  # qty is signed
        if abs(post_value) > equity * self.max_concentration_pct + 1e-6:
            result = OrderResult(intent, "rejected_concentration",
                                 f"post-fill {intent.symbol} value "
                                 f"${abs(post_value):,.2f} > cap "
                                 f"${equity * self.max_concentration_pct:,.2f}")
            _orders_log.error("order_rejected", **_intent_fields(intent),
                              outcome=result.outcome, reason=result.reason)
            return result

        side = "buy" if intent.qty > 0 else "sell"
        order = self.client.submit_moc_order(intent.symbol, abs(intent.qty), side)
        order_id = str(getattr(order, "id", "") or "")
        _orders_log.info("order_submitted", **_intent_fields(intent),
                         side=side, alpaca_order_id=order_id,
                         estimated_notional=notional)
        return OrderResult(intent, "submitted", "ok", alpaca_order_id=order_id)


def _intent_fields(intent: OrderIntent) -> dict:
    return {
        "symbol": intent.symbol,
        "qty": intent.qty,
        "estimated_price": intent.estimated_price,
    }
