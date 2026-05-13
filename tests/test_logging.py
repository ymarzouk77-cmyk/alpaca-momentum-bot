import json

import structlog

from mybot.logging_config import configure_logging


def _read_json_lines(path):
    return [json.loads(line) for line in path.read_text().strip().splitlines() if line.strip()]


def test_routes_logs_to_correct_files(tmp_path):
    configure_logging(tmp_path)

    structlog.get_logger("mybot.orders").info("order_placed", symbol="SPY", qty=10)
    structlog.get_logger("mybot.signals").info("signal_emitted", strategy="dual_momentum")
    structlog.get_logger("mybot.runtime").info("startup", pid=1234)
    structlog.get_logger("mybot.runtime").error("boom", code=500)

    orders = _read_json_lines(tmp_path / "orders.log")
    signals = _read_json_lines(tmp_path / "signals.log")
    runtime = _read_json_lines(tmp_path / "runtime.log")
    errors = _read_json_lines(tmp_path / "errors.log")

    assert [r["event"] for r in orders] == ["order_placed"]
    assert orders[0]["symbol"] == "SPY"
    assert orders[0]["qty"] == 10
    assert "timestamp" in orders[0]
    assert orders[0]["level"] == "info"

    assert [r["event"] for r in signals] == ["signal_emitted"]

    runtime_events = [r["event"] for r in runtime]
    assert "startup" in runtime_events
    assert "boom" in runtime_events

    assert [r["event"] for r in errors] == ["boom"]
    assert errors[0]["code"] == 500


def test_info_logs_do_not_leak_to_errors(tmp_path):
    configure_logging(tmp_path)
    structlog.get_logger("mybot.orders").info("hi")
    structlog.get_logger("mybot.signals").info("there")
    structlog.get_logger("mybot.runtime").info("friend")

    errors_path = tmp_path / "errors.log"
    assert errors_path.read_text() == ""
