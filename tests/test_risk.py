from datetime import date
from unittest.mock import MagicMock

from mybot.risk import OrderIntent, RiskManager
from mybot.state import BotState


def _account(equity=100_000.0, last_equity=100_000.0, cash=100_000.0):
    a = MagicMock()
    a.equity = equity
    a.last_equity = last_equity
    a.cash = cash
    return a


def _position(symbol, qty):
    p = MagicMock()
    p.symbol = symbol
    p.qty = qty
    return p


def _state():
    return BotState(
        inception_date="2026-05-13",
        inception_equity=100_000,
        inception_spy_close=590,
    )


def test_submitted_when_within_caps():
    client = MagicMock()
    client.get_account.return_value = _account()
    client.get_positions.return_value = []
    client.submit_moc_order.return_value = MagicMock(id="o-1")

    risk = RiskManager(client, _state())
    result = risk.place_order(OrderIntent("SPY", qty=100, estimated_price=500.0))

    assert result.outcome == "submitted"
    client.submit_moc_order.assert_called_once_with("SPY", 100, "buy")


def test_rejected_when_halted():
    client = MagicMock()
    s = _state()
    s.halted = True
    s.halt_reason = "kill switch"

    risk = RiskManager(client, s)
    result = risk.place_order(OrderIntent("SPY", qty=10, estimated_price=500.0))

    assert result.outcome == "rejected_halted"
    client.submit_moc_order.assert_not_called()


def test_rejected_when_notional_exceeds_position_cap():
    client = MagicMock()
    client.get_account.return_value = _account(equity=10_000.0)
    client.get_positions.return_value = []

    risk = RiskManager(client, _state(), max_position_pct=0.5)
    # Asking to buy $5,000 worth: 10 shares × $1000 = $10,000 > $5,000 cap
    result = risk.place_order(OrderIntent("SPY", qty=10, estimated_price=1000.0))

    assert result.outcome == "rejected_size"
    client.submit_moc_order.assert_not_called()


def test_rejected_when_concentration_would_exceed():
    client = MagicMock()
    client.get_account.return_value = _account(equity=10_000.0)
    client.get_positions.return_value = [_position("SPY", 5)]  # already holding 5 @ $1000 = $5000

    risk = RiskManager(client, _state(), max_concentration_pct=0.6)
    # Buy 4 more: total post-trade = 9 × $1000 = $9000. Cap = 0.6 × $10k = $6k. Rejected.
    result = risk.place_order(OrderIntent("SPY", qty=4, estimated_price=1000.0))

    assert result.outcome == "rejected_concentration"


def test_rejected_qty_zero():
    client = MagicMock()
    risk = RiskManager(client, _state())
    result = risk.place_order(OrderIntent("SPY", qty=0, estimated_price=500.0))
    assert result.outcome == "rejected_qty_zero"
    client.submit_moc_order.assert_not_called()


def test_kill_switch_trips_on_threshold_breach():
    client = MagicMock()
    # 6% loss today
    client.get_account.return_value = _account(equity=94_000.0, last_equity=100_000.0)
    risk = RiskManager(client, _state(), daily_loss_kill_pct=-0.05)

    tripped, pnl, _ = risk.check_kill_switch()
    assert tripped is True
    assert pnl < -0.05


def test_kill_switch_no_trip_within_threshold():
    client = MagicMock()
    client.get_account.return_value = _account(equity=97_000.0, last_equity=100_000.0)
    risk = RiskManager(client, _state(), daily_loss_kill_pct=-0.05)

    tripped, pnl, _ = risk.check_kill_switch()
    assert tripped is False
    assert pnl > -0.05


def test_trip_kill_switch_sets_state():
    client = MagicMock()
    s = _state()
    risk = RiskManager(client, s)
    risk.trip_kill_switch(date(2026, 5, 13), "loss exceeded")
    assert s.halted is True
    assert s.halt_date == "2026-05-13"
    assert s.halt_reason == "loss exceeded"
