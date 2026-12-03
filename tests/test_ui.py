import pytest
import yaml
from fastapi.testclient import TestClient

from bridge.main import create_app
from bridge.settings import MASK, SecretMissing, mask, read_raw, unmask, write_raw
from tests.conftest import BASE

AUTH = {"Authorization": "Bearer secret"}


def make_client(path, fake):
    app = create_app(path, lametric_factory=lambda cfg: fake, start_sources=False)
    return TestClient(app)


@pytest.fixture
def configured(tmp_path, fake_lametric):
    path = tmp_path / "config.yaml"
    raw = {
        **BASE,
        "imap": [{"name": "gmail", "host": "imap.gmail.com", "username": "me", "password": "app-pass"}],
        "calendars": [{"name": "work", "url": "https://cal/secret.ics"}],
        "discord": {"enabled": False, "token": "${DISCORD_TOKEN:-}", "channels": [123456789012345678901]},
    }
    write_raw(path, raw)
    with make_client(path, fake_lametric) as c:
        c.path = path
        yield c


def test_mask_and_unmask_round_trip():
    raw = {"lametric": {"api_key": "k"}, "imap": [{"name": "a", "password": "p1"}, {"name": "b", "password": "p2"}],
           "discord": {"token": "${ENV}"}}
    masked = mask(raw)
    assert masked["lametric"]["api_key"] == MASK and masked["imap"][1]["password"] == MASK
    assert masked["discord"]["token"] == "${ENV}"  # env references aren't secret

    # the browser reorders accounts and adds one: secrets follow names, not positions
    new = {"lametric": {"api_key": MASK}, "imap": [masked["imap"][1], masked["imap"][0], {"name": "c", "password": "p3"}]}
    out = unmask(new, raw)
    assert [a["password"] for a in out["imap"]] == ["p2", "p1", "p3"]
    with pytest.raises(SecretMissing):
        unmask({"imap": [{"name": "zzz", "password": MASK}]}, {"imap": []})


def test_first_run_setup(tmp_path, fake_lametric):
    path = tmp_path / "sub" / "config.yaml"
    with make_client(path, fake_lametric) as c:
        st = c.get("/api/ui/status").json()
        assert st["needs_setup"] and not st["configured"]
        assert c.post("/api/notify", json={"message": "x"}).status_code == 503
        assert c.get("/api/ui/config").status_code == 409
        assert c.post("/api/ui/setup", json={"token": "short", "lametric_host": "h", "lametric_api_key": "k"}).status_code == 422

        r = c.post("/api/ui/setup", json={"token": "longenough", "lametric_host": "10.0.0.9", "lametric_api_key": "k"})
        assert r.status_code == 200
        assert read_raw(path)["lametric"]["host"] == "10.0.0.9"
        assert oct(path.stat().st_mode & 0o777) == "0o600"
        assert c.post("/api/ui/setup", json={"token": "longenough", "lametric_host": "x", "lametric_api_key": "k"}).status_code == 409
        assert c.get("/api/ui/config").status_code == 401
        assert c.post("/api/notify", json={"message": "hi"}, headers={"Authorization": "Bearer longenough"}).json()["delivered"]


def test_config_get_hides_secrets_and_big_ints(configured):
    cfg = configured.get("/api/ui/config", headers=AUTH).json()["config"]
    assert cfg["lametric"]["api_key"] == MASK and cfg["server"]["token"] == MASK
    assert cfg["imap"][0]["password"] == MASK and cfg["calendars"][0]["url"] == MASK
    assert cfg["discord"]["channels"] == ["123456789012345678901"]
    assert "app-pass" not in configured.get("/api/ui/yaml", headers=AUTH).json()["yaml"]


def test_put_config_applies_and_keeps_secrets(configured, fake_lametric):
    cfg = configured.get("/api/ui/config", headers=AUTH).json()["config"]
    cfg["lametric"]["host"] = "10.1.1.1"
    cfg["sources"] = {"gmail": {"label": "Gmail", "sound": ""}}
    r = configured.put("/api/ui/config", headers=AUTH, json={"config": cfg})
    assert r.status_code == 200, r.text

    raw = read_raw(configured.path)
    assert raw["lametric"] == {"host": "10.1.1.1", "api_key": "k"}
    assert raw["imap"][0]["password"] == "app-pass"
    assert raw["sources"]["gmail"]["sound"] == ""  # "" means silent and must survive
    assert raw["discord"]["channels"] == ["123456789012345678901"]
    assert configured.app.state.bridge.cfg.discord.channels == [123456789012345678901]
    assert configured.app.state.bridge.cfg.lametric.host == "10.1.1.1"


def test_invalid_config_is_rejected_and_not_written(configured):
    before = configured.path.read_text()
    cfg = configured.get("/api/ui/config", headers=AUTH).json()["config"]
    cfg["timezone"] = "Mars/Olympus"
    r = configured.put("/api/ui/config", headers=AUTH, json={"config": cfg})
    assert r.status_code == 422 and "timezone" in r.json()["detail"]
    cfg["timezone"] = "UTC"
    cfg["rules"] = [{"name": "bad", "match": {"title": "("}}]
    r = configured.put("/api/ui/config", headers=AUTH, json={"config": cfg})
    assert r.status_code == 422 and "bad pattern" in r.json()["detail"]
    cfg["rules"] = []
    cfg["quiet_hours"] = {"min_priority": "loud"}
    r = configured.put("/api/ui/config", headers=AUTH, json={"config": cfg})
    assert r.status_code == 422 and "quiet_hours.min_priority" in r.json()["detail"]
    assert configured.path.read_text() == before


def test_changing_token_takes_effect(configured):
    cfg = configured.get("/api/ui/config", headers=AUTH).json()["config"]
    cfg["server"]["token"] = "brand-new-token"
    assert configured.put("/api/ui/config", headers=AUTH, json={"config": cfg}).status_code == 200
    assert configured.get("/api/ui/config", headers=AUTH).status_code == 401
    assert configured.get("/api/ui/config", headers={"Authorization": "Bearer brand-new-token"}).status_code == 200


def test_yaml_editor_round_trip(configured):
    text = configured.get("/api/ui/yaml", headers=AUTH).json()["yaml"]
    data = yaml.safe_load(text)
    data["quiet_hours"] = {"enabled": True, "start": "22:00", "end": "06:00"}
    r = configured.put("/api/ui/yaml", headers=AUTH, json={"yaml": yaml.safe_dump(data)})
    assert r.status_code == 200, r.text
    assert configured.app.state.bridge.cfg.quiet_hours.start == "22:00"
    assert read_raw(configured.path)["lametric"]["api_key"] == "k"
    assert configured.put("/api/ui/yaml", headers=AUTH, json={"yaml": "a: [unclosed"}).status_code == 422


def test_history_survives_reload(configured):
    configured.post("/api/notify", headers=AUTH, json={"message": "before"})
    cfg = configured.get("/api/ui/config", headers=AUTH).json()["config"]
    configured.put("/api/ui/config", headers=AUTH, json={"config": cfg})
    assert configured.get("/api/history", headers=AUTH).json()[0]["message"] == "before"


def test_broken_file_on_disk_can_be_fixed_in_ui(tmp_path, fake_lametric):
    path = tmp_path / "config.yaml"
    write_raw(path, {**BASE, "timezone": "Nowhere/Land"})
    with make_client(path, fake_lametric) as c:
        st = c.get("/api/ui/status").json()
        assert not st["configured"] and not st["needs_setup"] and "timezone" in st["error"]
        assert c.post("/api/notify", headers=AUTH, json={"message": "x"}).status_code == 503
        cfg = c.get("/api/ui/config", headers=AUTH).json()["config"]
        cfg["timezone"] = "America/Vancouver"
        assert c.put("/api/ui/config", headers=AUTH, json={"config": cfg}).status_code == 200
        assert c.get("/api/ui/status").json()["configured"]


def test_ui_pages_served(configured):
    r = configured.get("/")
    assert r.status_code == 200 and "LaMetric Bridge" in r.text
    assert configured.get("/app.js").status_code == 200
    assert configured.get("/api/ui/meta", headers=AUTH).json()["timezones"]


def test_lametric_connection_test_reports_errors(configured):
    cfg = configured.get("/api/ui/config", headers=AUTH).json()["config"]
    cfg["lametric"]["host"] = "127.0.0.1"
    cfg["lametric"]["port"] = 9  # nothing listens here
    r = configured.post("/api/ui/test/lametric", headers=AUTH, json={"config": cfg})
    assert r.status_code == 422 and "can't reach" in r.json()["detail"]


def test_empty_login_fields_are_rejected(configured):
    cfg = configured.get("/api/ui/config", headers=AUTH).json()["config"]
    cfg["imap"].append({"name": "half", "host": "imap.x.com"})
    r = configured.put("/api/ui/config", headers=AUTH, json={"config": cfg})
    assert r.status_code == 422 and "imap.1.username" in r.json()["detail"]
    cfg["imap"][1].update(username="", password="x")
    r = configured.put("/api/ui/config", headers=AUTH, json={"config": cfg})
    assert r.status_code == 422 and "imap[1] half: username is empty" in r.json()["detail"]
