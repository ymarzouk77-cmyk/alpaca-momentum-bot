from unittest.mock import patch

from mybot import alerts


def setup_function():
    alerts.reset_dedup_state()


def test_first_alert_posts():
    with patch("mybot.alerts.discord_webhook.post", return_value=204) as post_mock:
        posted, status = alerts.post_alert("https://discord/a", "boom", "first")
    assert posted is True
    assert status == 204
    assert post_mock.called


def test_duplicate_within_window_does_not_post():
    clock = [1000.0]

    def now():
        return clock[0]

    with patch("mybot.alerts.discord_webhook.post", return_value=204) as post_mock:
        alerts.post_alert("https://x", "boom", "same", dedup_window=300, now_monotonic=now)
        clock[0] += 100  # 100 seconds later, still within 300s window
        posted, _ = alerts.post_alert("https://x", "boom", "same",
                                       dedup_window=300, now_monotonic=now)

    assert posted is False
    assert post_mock.call_count == 1  # only the first


def test_after_window_reposts():
    clock = [1000.0]

    def now():
        return clock[0]

    with patch("mybot.alerts.discord_webhook.post", return_value=204) as post_mock:
        alerts.post_alert("https://x", "boom", "same", dedup_window=300, now_monotonic=now)
        clock[0] += 301  # past the window
        posted, _ = alerts.post_alert("https://x", "boom", "same",
                                       dedup_window=300, now_monotonic=now)

    assert posted is True
    assert post_mock.call_count == 2


def test_different_alerts_dont_collide():
    with patch("mybot.alerts.discord_webhook.post", return_value=204) as post_mock:
        alerts.post_alert("https://x", "boom", "alpha")
        alerts.post_alert("https://x", "boom", "beta")
        alerts.post_alert("https://x", "kaboom", "alpha")

    assert post_mock.call_count == 3


def test_webhook_exception_does_not_record_send():
    with patch("mybot.alerts.discord_webhook.post", side_effect=RuntimeError("net")):
        posted, status = alerts.post_alert("https://x", "boom", "same")
    assert posted is False
    assert status == -1

    # Subsequent post should attempt again, not be deduplicated
    with patch("mybot.alerts.discord_webhook.post", return_value=204) as post_mock:
        posted, _ = alerts.post_alert("https://x", "boom", "same")
    assert posted is True
    assert post_mock.call_count == 1
