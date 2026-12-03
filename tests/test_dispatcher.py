from datetime import datetime

import pytest

from bridge.dispatcher import Dispatcher, in_quiet_hours
from bridge.models import Notification


def test_quiet_hours_window():
    at = lambda h, m=0: datetime(2026, 1, 1, h, m)
    assert in_quiet_hours(at(23, 30), "23:00", "07:00")
    assert in_quiet_hours(at(3), "23:00", "07:00")
    assert not in_quiet_hours(at(7), "23:00", "07:00")
    assert in_quiet_hours(at(13), "12:00", "14:00")
    assert not in_quiet_hours(at(15), "12:00", "14:00")


@pytest.mark.asyncio
async def test_defaults_label_and_rules(make_config, fake_lametric):
    cfg = make_config(
        sources={"gmail": {"label": "Gmail", "sound": "notifications:letter_email"}, "payments": {"label": "Paid", "sticky": True}},
        rules=[
            {"name": "news", "match": {"message": "unsubscribe"}, "drop": True},
            {"match": {"sender": "talech", "message": r"payment of (\$[\d.]+)"}, "set": {"source": "payments", "title": "Payment", "message": "{match[1]}"}},
        ],
    )
    d = Dispatcher(cfg, fake_lametric)

    n = await d.dispatch(Notification(source="gmail", title="Alice", message="Lunch?"))
    assert n.delivered and n.title == "Gmail: Alice" and n.sound == "notifications:letter_email"

    n = await d.dispatch(Notification(source="gmail", title="Shop", message="Sale! unsubscribe here"))
    assert n.dropped_reason == "rule news" and not n.delivered

    n = await d.dispatch(Notification(source="gmail", title="x", sender="noreply@talech.com", message="A payment of $12.50 was received"))
    assert n.source == "payments" and n.title == "Paid: Payment" and n.message == "$12.50" and n.sticky is True


@pytest.mark.asyncio
async def test_dedup(make_config, fake_lametric):
    d = Dispatcher(make_config(), fake_lametric)
    await d.dispatch(Notification(title="a", message="b"))
    n = await d.dispatch(Notification(title="a", message="b"))
    assert n.dropped_reason == "duplicate"
    assert len(fake_lametric.sent) == 1


@pytest.mark.asyncio
async def test_quiet_hours_silence_and_hold(make_config, fake_lametric, monkeypatch):
    cfg = make_config(quiet_hours={"enabled": True, "start": "00:00", "end": "23:59", "min_priority": "warning"})
    d = Dispatcher(cfg, fake_lametric)
    monkeypatch.setattr(d, "_now", lambda: datetime(2026, 1, 1, 12, 0))

    n = await d.dispatch(Notification(message="low", priority="info"))
    assert n.dropped_reason == "quiet hours"
    n = await d.dispatch(Notification(message="mid", priority="warning", sound="notifications:cash", speak=True))
    assert n.delivered and n.sound == "" and n.speak is False
    n = await d.dispatch(Notification(message="high", priority="critical", sound="alarms:alarm1"))
    assert n.delivered and n.sound == "alarms:alarm1"


@pytest.mark.asyncio
async def test_device_offline_is_recorded(make_config, fake_lametric):
    fake_lametric.fail = True
    n = await Dispatcher(make_config(), fake_lametric).dispatch(Notification(message="x"))
    assert not n.delivered and "offline" in n.meta["error"]
