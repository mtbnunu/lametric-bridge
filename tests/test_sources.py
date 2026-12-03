from datetime import datetime
from zoneinfo import ZoneInfo

from bridge.config import CalendarFeed, ImapAccount, parse_config
from bridge.sources.calendar import due_alerts
from bridge.sources.imap import parse_message

TZ = ZoneInfo("America/Vancouver")

ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:test
BEGIN:VEVENT
UID:standup
DTSTART;TZID=America/Vancouver:20261203T100000
DTEND;TZID=America/Vancouver:20261203T101500
RRULE:FREQ=DAILY
SUMMARY:Standup
LOCATION:Shop floor
END:VEVENT
BEGIN:VEVENT
UID:holiday
DTSTART;VALUE=DATE:20261203
SUMMARY:All day thing
END:VEVENT
END:VCALENDAR
"""


def test_calendar_alerts_fire_once_in_window():
    feed = CalendarFeed(name="c", url="x", lead_minutes=[10, 0])
    since = datetime(2026, 12, 4, 9, 49, tzinfo=TZ)
    until = datetime(2026, 12, 4, 9, 51, tzinfo=TZ)
    alerts = list(due_alerts(ICS, feed, TZ, since, until))
    assert len(alerts) == 1
    key, n = alerts[0]
    assert n.title == "Standup" and n.message == "in 10 min · Shop floor"
    assert key.endswith("|10")

    at_start = list(due_alerts(ICS, feed, TZ, until.replace(minute=59), until.replace(hour=10, minute=0)))
    assert [n.message for _, n in at_start] == ["now · Shop floor"]


def test_calendar_skips_all_day_by_default():
    feed = CalendarFeed(name="c", url="x", lead_minutes=[0])
    window = (datetime(2026, 12, 2, 23, 59, tzinfo=TZ), datetime(2026, 12, 3, 0, 1, tzinfo=TZ))
    assert list(due_alerts(ICS, feed, TZ, *window)) == []
    feed.include_all_day = True
    assert [n.title for _, n in due_alerts(ICS, feed, TZ, *window)] == ["All day thing"]


RAW = (
    "From: =?utf-8?q?Jos=C3=A9?= <jose@example.com>\r\n"
    "Subject: Shift swap?\r\n"
    "Content-Type: text/plain; charset=utf-8\r\n\r\n"
    "Can you cover Friday?\r\nThanks\r\n> old quoted text\r\n"
).encode()


def test_imap_parse_preview_modes():
    acct = ImapAccount(name="g", host="h", username="u", password="p", source="gmail")
    n = parse_message(RAW, acct)
    assert n.title == "José" and n.sender == "jose@example.com"
    assert n.message == "Shift swap? — Can you cover Friday? Thanks"
    assert parse_message(RAW, acct.model_copy(update={"preview": "subject"})).message == "Shift swap?"


def test_imap_html_only_body():
    raw = b"From: a@b.c\r\nSubject: Hi\r\nContent-Type: text/html\r\n\r\n<p>Hello <b>there</b></p><style>x{}</style>"
    acct = ImapAccount(name="g", host="h", username="u", password="p", preview="body")
    assert parse_message(raw, acct).message == "Hello there"


def test_env_substitution(monkeypatch):
    monkeypatch.setenv("KEY", "abc")
    cfg = parse_config({"lametric": {"host": "h", "api_key": "${KEY}"}, "tts": {"ha_token": "${MISSING:-}"}})
    assert cfg.lametric.api_key == "abc" and cfg.tts.ha_token == ""


def test_example_config_parses(monkeypatch):
    from pathlib import Path
    from bridge.config import load_config
    from bridge.webhooks import check_template

    for name in ("LAMETRIC_API_KEY", "BRIDGE_TOKEN", "GMAIL_APP_PASSWORD", "GOOGLE_CALENDAR_ICS_URL"):
        monkeypatch.setenv(name, "x")
    cfg = load_config(Path(__file__).parent.parent / "config" / "config.example.yaml")
    assert cfg.imap[0].host == "imap.gmail.com" and "bookeo" in cfg.webhooks
    for hook in cfg.webhooks.values():
        check_template(hook.message)
