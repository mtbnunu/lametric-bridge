import json

import httpx
import pytest

from bridge.config import LaMetricConfig
from bridge.lametric import LaMetricClient, build_payload, truncate
from bridge.models import Notification

CFG = LaMetricConfig(host="10.0.0.2", api_key="abc", max_text=20)


def test_truncate_collapses_whitespace_and_cuts():
    assert truncate("a\n  b", 10) == "a b"
    assert truncate("x" * 30, 10) == "x" * 9 + "…"


def test_payload_two_frames_sticky_with_sound():
    n = Notification(title="Alice", message="Hello", icon="i1", sound="notifications:cash", sticky=True, priority="warning")
    p = build_payload(n, CFG)
    assert p["priority"] == "warning"
    assert p["icon_type"] == "alert"
    assert p["model"]["cycles"] == 0
    assert p["model"]["frames"] == [{"icon": "i1", "text": "Alice"}, {"icon": "i1", "text": "Hello"}]
    assert p["model"]["sound"] == {"category": "notifications", "id": "cash", "repeat": 1}


def test_payload_single_frame_silent_no_icon():
    p = build_payload(Notification(message="just text", sound=""), CFG)
    assert p["model"]["frames"] == [{"text": "just text"}]
    assert "sound" not in p["model"]
    assert p["model"]["cycles"] == 1
    assert p["priority"] == "info"


def test_payload_combined_title_when_title_frame_off():
    cfg = CFG.model_copy(update={"title_frame": False, "max_text": 100})
    p = build_payload(Notification(title="Bob", message="hey"), cfg)
    assert p["model"]["frames"] == [{"text": "Bob: hey"}]


@pytest.mark.asyncio
async def test_client_calls_device_api():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(201, json={"success": {"id": "42"}})
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": "42"}, {"id": "43"}])
        return httpx.Response(200, json={})

    client = LaMetricClient(CFG, transport=httpx.MockTransport(handler))
    assert await client.send(Notification(message="hi")) == "42"
    assert await client.dismiss_all() == 2
    await client.close()

    post = seen[0]
    assert str(post.url) == "http://10.0.0.2:8080/api/v2/device/notifications"
    assert post.headers["authorization"].startswith("Basic ")
    assert json.loads(post.content)["model"]["frames"][0]["text"] == "hi"
    assert [r.method for r in seen[1:]] == ["GET", "DELETE", "DELETE"]
