"""House mode, manual light, panels, away button, pictures, admin area,
Jarvis pipeline and notices."""

import asyncio

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.router import PERM_READ, PERM_WRITE, build_plugin_router
from app.logic import http, repository
from app.logic.actions import ActionDenied
from app.logic.service import WallDashboardService
from app.model.config import ConfigError, parse_config
from tests.conftest import HAVE_CORE, FakeCtx
from tests.core_stub import FakeIdentity

NOTIFY_TOKEN = "not-real-notify-token-0123456789"


def _edit(example_yaml, change):
    data = yaml.safe_load(example_yaml)
    change(data)
    return yaml.safe_dump(data, allow_unicode=True)


async def _service(example_yaml, settings=None):
    service = WallDashboardService()
    service.hub.window = 0.02
    service.set_context(FakeCtx({"demo_mode": True, **(settings or {})}))
    await service.init_db("test")
    await service.apply_settings()
    await service.save_config(example_yaml, "tester")
    return service


# ── Configuration ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["header"]["system_mode"].update(entity="input_boolean.x"), "system_mode.entity"),
        (lambda d: d["header"]["system_mode"]["options"].append({"value": "Tag"}), "listed twice"),
        (lambda d: d["rooms"][0].update(auto_light="light.x"), "auto_light"),
        (
            lambda d: d["away"]["steps"].append({"entity": "cover.all_shutters", "action": "set_cover_position"}),
            "needs",
        ),
        (lambda d: d["admin"]["apps"].append({"name": "X", "url": "ftp://x"}), "not an http"),
        (lambda d: d["safety"]["smoke"].append({"entity": "binary_sensor.x", "room": "attic"}), "not a room id"),
    ],
)
def test_new_sections_are_checked(example_yaml, change, message):
    with pytest.raises(ConfigError) as exc:
        parse_config(_edit(example_yaml, change))
    assert message in "; ".join(exc.value.errors)


def test_client_view_keeps_check_urls_and_vikunja_ids_in_the_core(config):
    view = config.client_view()
    text = repr(view)
    assert "node1.example" not in text and "files.example" not in text
    assert view["admin"]["nodes"][0] == {"name": "Node 1", "icon": "dns", "temperature": "sensor.node1_cpu_temperature"}
    assert view["admin"]["jarvis"] is True
    assert "'view': 8" not in text
    assert view["header"]["system_mode"]["entity"] == "input_select.house_mode"


def test_panels_have_their_own_entities(config):
    # The first cover of a room is on the home screen already; the panel adds the rest.
    assert "cover.livingroom_terrace_door" in config.panel_entities("covers")
    assert "sensor.nas_pool_free" in config.panel_entities("admin")
    assert config.has_scope("panel:admin") and not config.has_scope("panel:attic")
    # Smoke and open windows are on the home screen: they can raise an alarm any time.
    home = config.home_entities()
    assert {"binary_sensor.workshop_smoke", "binary_sensor.workshop_smoke_fault", "binary_sensor.front_door"} <= home
    assert "input_boolean.livingroom_auto_light" in home


def test_auto_light_may_only_be_switched_on_and_off(config):
    rule = config.action_rules()["input_boolean.livingroom_auto_light"]
    assert rule.actions == {"turn_on", "turn_off"}


# ── Service ──────────────────────────────────────────────────────────────────


def test_house_mode_accepts_only_its_own_options(db, example_yaml):
    async def scenario():
        service = await _service(example_yaml)
        tablet = await service.open_stream(None, None)
        await service.wait_initial(tablet)
        ok = await service.perform_action(
            "input_select.house_mode", "select_option", {"option": "Abend"}, confirmed=False, username="t"
        )
        with pytest.raises(ActionDenied) as exc:
            await service.perform_action(
                "input_select.house_mode", "select_option", {"option": "Party"}, confirmed=False, username="t"
            )
        state = service.store.get("input_select.house_mode")
        await service.close_stream(tablet)
        await service.shutdown()
        return ok, exc.value.code, state

    ok, code, state = asyncio.run(scenario())
    assert ok["ok"] is True
    assert code == "bad_parameter"
    assert state["s"] == "Abend"


def test_admin_panel_stream_and_unknown_panel(db, example_yaml):
    async def scenario():
        service = await _service(example_yaml)
        panel = await service.open_stream("panel:admin", None)
        ids = panel.entity_ids
        await service.close_stream(panel)
        with pytest.raises(repository.NotFound):
            await service.open_stream("panel:attic", None)
        await service.shutdown()
        return ids

    assert "sensor.node1_cpu_temperature" in asyncio.run(scenario())


def test_away_runs_every_step(db, example_yaml):
    async def scenario():
        service = await _service(example_yaml)
        await service.acquire("home")
        result = await service.run_away(username="t")
        light = service.backend._states["light.all_lights"]["s"]
        player = service.backend._states["media_player.livingroom_speaker"]["s"]
        await service.release("home")
        await service.shutdown()
        return result, light, player

    result, light, player = asyncio.run(scenario())
    assert result["ok"] is True and len(result["steps"]) == 2
    assert light == "off" and player == "paused"


def test_only_configured_pictures_are_served(db, example_yaml):
    async def scenario():
        service = await _service(example_yaml)
        body, kind = await service.image("image.guest_wifi_qr")
        with pytest.raises(repository.NotFound):
            await service.image("image.someone_elses_camera")
        await service.shutdown()
        return body, kind

    body, kind = asyncio.run(scenario())
    assert kind == "image/svg+xml" and body.startswith(b"<svg")


def test_pipeline_maps_buckets_and_the_waiting_label(db, example_yaml, monkeypatch):
    buckets = [
        {"id": 4, "tasks": [{"title": "Not a Jarvis bucket"}]},
        {
            "id": 48,
            "tasks": [{"title": "Fresh", "labels": []}, {"title": "Asks back", "labels": [{"title": "jarvis:wartet"}]}],
        },
        {"id": 55, "tasks": [{"title": "Running", "labels": [{"title": "jarvis:aktiv"}]}]},
        {"id": 54, "tasks": [{"title": "Done by Jarvis"}, {"title": "Closed", "done": True}]},
    ]
    seen = {}

    async def fake_get_json(url, *, token, **kwargs):
        seen["url"], seen["token"] = url, token
        return buckets

    monkeypatch.setattr(http, "get_json", fake_get_json)

    async def scenario():
        service = await _service(
            example_yaml,
            {"demo_mode": False, "vikunja_url": "https://vikunja.example/", "vikunja_token": "not-real-vikunja-token"},
        )
        result = await service.pipeline()
        await service.shutdown()
        return result

    result = asyncio.run(scenario())
    assert seen["url"] == "https://vikunja.example/api/v1/projects/2/views/8/tasks"
    assert [(t["title"], t["status"]) for t in result["tasks"]] == [
        ("Asks back", "waiting"),
        ("Running", "work"),
        ("Fresh", "open"),
        ("Done by Jarvis", "review"),
    ]


def test_pipeline_without_vikunja_settings_says_so(db, example_yaml):
    async def scenario():
        service = await _service(example_yaml, {"demo_mode": False})
        result = await service.pipeline()
        await service.shutdown()
        return result

    assert asyncio.run(scenario()) == {"configured": False, "tasks": [], "error": "vikunja_not_set"}


def test_notices_are_replaced_by_key_and_expire(db):
    from datetime import timedelta

    from app.model.models import utcnow

    now = utcnow()
    first = repository.put_notice(text="Waschmaschine fertig", key="washer", icon="local_laundry_service", now=now)
    second = repository.put_notice(text="Waschmaschine fertig (2)", key="washer", now=now)
    repository.put_notice(text="Kurz", minutes=1, now=now)
    assert first["id"] == second["id"]
    # Newest first.
    assert [n["text"] for n in repository.list_notices(now)] == ["Kurz", "Waschmaschine fertig (2)"]
    assert [n["text"] for n in repository.list_notices(now + timedelta(minutes=2))] == ["Waschmaschine fertig (2)"]
    with pytest.raises(repository.Invalid):
        repository.put_notice(text="x", level="panic")
    repository.delete_notice(key="washer")
    assert repository.list_notices(now + timedelta(minutes=2)) == []


# ── Routes ───────────────────────────────────────────────────────────────────


@pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")
def test_notify_webhook_needs_its_own_token(db, example_yaml):
    service = WallDashboardService()
    service.set_context(FakeCtx({"demo_mode": True}))
    app = FastAPI()
    app.include_router(build_plugin_router(service))
    with TestClient(app) as client:
        client.portal.call(service.init_db, "test")
        client.portal.call(service.apply_settings)
        client.portal.call(service.save_config, example_yaml, "t")
        app.state.identity = None
        body = {"text": "Trockner fertig", "key": "dryer", "icon": "local_laundry_service", "level": "ok"}
        assert client.post("/notify", json=body).status_code == 503  # no token set: webhook off

        service.settings = service.settings.__class__(demo_mode=True, notify_token=NOTIFY_TOKEN)
        assert client.post("/notify", json=body).status_code == 401
        assert client.post("/notify", json=body, headers={"Authorization": "Bearer wrong"}).status_code == 401
        sent = client.post("/notify", json=body, headers={"Authorization": f"Bearer {NOTIFY_TOKEN}"})
        assert sent.status_code == 200

        assert client.get("/notices").status_code == 401
        app.state.identity = FakeIdentity("viewer", [PERM_READ])
        notices = client.get("/notices").json()["notices"]
        assert [n["text"] for n in notices] == ["Trockner fertig"]
        assert client.delete(f"/notices/{notices[0]['id']}").status_code == 403
        app.state.identity = FakeIdentity("tablet", [PERM_READ, PERM_WRITE])
        assert client.delete(f"/notices/{notices[0]['id']}").status_code == 200
        assert client.get("/notices").json()["notices"] == []

        client.post("/notify", json=body, headers={"Authorization": f"Bearer {NOTIFY_TOKEN}"})
        assert client.delete("/notify/dryer", headers={"Authorization": f"Bearer {NOTIFY_TOKEN}"}).status_code == 200
        assert client.get("/notices").json()["notices"] == []
        client.portal.call(service.shutdown)


@pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")
def test_admin_and_picture_routes(db, example_yaml):
    service = WallDashboardService()
    service.set_context(FakeCtx({"demo_mode": True}))
    app = FastAPI()
    app.include_router(build_plugin_router(service))
    with TestClient(app) as client:
        client.portal.call(service.init_db, "test")
        client.portal.call(service.apply_settings)
        client.portal.call(service.save_config, example_yaml, "t")
        app.state.identity = FakeIdentity("viewer", [PERM_READ])
        admin = client.get("/admin/status").json()
        assert [n["name"] for n in admin["nodes"]] == ["Node 1", "Node 2"]
        assert "example" not in repr(admin)
        picture = client.get("/image/image.pairdrop_qr")
        assert picture.status_code == 200 and picture.headers["content-type"].startswith("image/svg+xml")
        assert "sandbox" in picture.headers["content-security-policy"]
        assert client.get("/image/image.not_configured").status_code == 404
        assert client.post("/away").status_code == 403
        app.state.identity = FakeIdentity("tablet", [PERM_READ, PERM_WRITE])
        assert client.post("/away").json()["ok"] is True
        client.portal.call(service.shutdown)
