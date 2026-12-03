import pytest
from fastapi.testclient import TestClient

from bridge.main import create_app
from bridge.settings import write_raw
from tests.conftest import BASE

AUTH = {"Authorization": "Bearer secret"}


@pytest.fixture
def client(tmp_path, fake_lametric):
    raw = {
        **BASE,
        "android": {"apps": {"com.instagram.android": "instagram"}},
        "webhooks": {
            "bookeo": {
                "source": "bookeo",
                "title": "New booking",
                "message": "{{ body.customer.name }} · {{ body.product }}",
                "when": "{{ body.type == 'created' }}",
            }
        },
    }
    path = tmp_path / "config.yaml"
    write_raw(path, raw)
    app = create_app(path, lametric_factory=lambda cfg: fake_lametric, start_sources=False)
    with TestClient(app) as c:
        c.fake = fake_lametric
        yield c


def test_token_required(client):
    assert client.post("/api/notify", json={"message": "x"}).status_code == 401
    assert client.post("/api/notify", json={"message": "x"}, headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.post("/api/notify?token=secret", json={"message": "x"}).status_code == 200
    assert client.post("/api/notify", json={"message": "y"}, headers={"X-Bridge-Token": "secret"}).status_code == 200
    assert client.get("/health").status_code == 200


def test_notify_with_home_assistant_data_shape(client):
    r = client.post("/api/notify", headers=AUTH, json={"title": "Door", "message": "Front door open", "data": {"priority": "critical", "sticky": True, "source": "homeassistant"}})
    body = r.json()
    assert r.status_code == 200 and body["delivered"]
    assert body["priority"] == "critical" and body["sticky"] is True and body["source"] == "homeassistant"


def test_notify_requires_text(client):
    assert client.post("/api/notify", headers=AUTH, json={}).status_code == 422


def test_android_companion_and_macrodroid(client):
    r = client.post("/api/android", headers=AUTH, json={"package": "com.instagram.android", "android.title": "jane", "android.text": "sent you a reel"})
    assert r.json()["source"] == "instagram" and r.json()["message"] == "sent you a reel"

    r = client.post("/api/android", headers=AUTH, json={"app": "com.unlisted.app", "title": "x", "text": "y"})
    assert r.json()["ignored"]

    seen = client.get("/api/webhooks/android/last", headers=AUTH).json()
    assert seen[0]["app"] == "com.unlisted.app"


def test_webhook_template_when_and_capture(client):
    r = client.post("/api/webhooks/bookeo", headers=AUTH, json={"type": "created", "customer": {"name": "Sam"}, "product": "Escape Room A"})
    assert r.json()["title"] == "New booking" and r.json()["message"] == "Sam · Escape Room A"

    r = client.post("/api/webhooks/bookeo", headers=AUTH, json={"type": "deleted"})
    assert r.json()["ignored"]

    r = client.post("/api/webhooks/newthing?token=secret", json={"a": 1})
    assert r.json() == {"captured": True, "configured": False, "see": "/api/webhooks/newthing/last"}
    last = client.get("/api/webhooks/newthing/last", headers=AUTH).json()
    assert last[0]["body"] == {"a": 1} and "token" not in last[0]["query"]


def test_dismiss_and_history(client):
    client.post("/api/notify", headers=AUTH, json={"message": "one"})
    client.post("/api/notify", headers=AUTH, json={"message": "two"})
    assert len(client.get("/api/notifications", headers=AUTH).json()) == 2
    assert client.delete("/api/notifications/1", headers=AUTH).json() == {"dismissed": True}
    assert client.post("/api/dismiss", headers=AUTH).json() == {"dismissed": 1}
    assert [h["message"] for h in client.get("/api/history", headers=AUTH).json()] == ["two", "one"]


def test_webhook_accepts_json_labelled_as_form_and_real_forms(client):
    r = client.post("/api/webhooks/form1?token=secret", content=b'{"x": 1}', headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.json()["captured"]
    client.post("/api/webhooks/form2?token=secret", data={"name": "Sam", "n": "4"})
    assert client.get("/api/webhooks/form1/last", headers=AUTH).json()[0]["body"] == {"x": 1}
    assert client.get("/api/webhooks/form2/last", headers=AUTH).json()[0]["body"] == {"name": "Sam", "n": "4"}
