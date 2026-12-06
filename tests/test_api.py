"""The HTTP surface: every route is guarded, and the guards mean what they say."""

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.router import PERM_MANAGE, PERM_READ, PERM_WRITE, TICKET_ROUTES, TOKEN_ROUTES, build_plugin_router
from app.logic.service import WallDashboardService
from tests.conftest import HAVE_CORE, FakeCtx
from tests.core_stub import FakeIdentity

pytestmark = pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")


@pytest.fixture()
def api(db, example_yaml):
    service = WallDashboardService()
    service.set_context(FakeCtx({"demo_mode": True}))
    app = FastAPI()
    app.include_router(build_plugin_router(service))

    with TestClient(app) as client:
        # Same loop as the requests: the service keeps timers and tasks on it.
        client.portal.call(service.init_db, "test")
        client.portal.call(service.apply_settings)
        yield SimpleApi(app, client, service, example_yaml)
        client.portal.call(service.shutdown)


class SimpleApi:
    def __init__(self, app, client, service, example_yaml):
        self.app, self.client, self.service, self.example_yaml = app, client, service, example_yaml

    def login(self, *permissions, username="tester"):
        self.app.state.identity = FakeIdentity(username, permissions) if permissions else None
        return self.client

    def configure(self):
        client = self.login(PERM_READ, PERM_WRITE, PERM_MANAGE)
        assert client.put("/config", json={"yaml": self.example_yaml}).status_code == 200
        return client


def test_every_route_except_the_ticket_stream_declares_a_permission(api):
    unguarded = []
    for route in api.app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None or route.path in TICKET_ROUTES | TOKEN_ROUTES:
            continue
        guards = [d.call for d in dependant.dependencies if hasattr(d.call, "__lyndrix_permission__")]
        if not guards:
            unguarded.append(route.path)
    assert unguarded == []
    assert {r.path for r in api.app.routes if getattr(r, "dependant", None)} >= TICKET_ROUTES


def test_anonymous_requests_get_401_everywhere(api):
    client = api.login()
    for method, path in (
        ("get", "/status"),
        ("get", "/config"),
        ("get", "/state"),
        ("get", "/timers"),
        ("get", "/tasks"),
        ("get", "/calendar"),
        ("get", "/tablets"),
        ("get", "/config/raw"),
        ("post", "/stream/ticket"),
    ):
        assert getattr(client, method)(path).status_code == 401, path
    assert client.post("/action", json={"entity_id": "light.a", "action": "turn_on"}).status_code == 401
    assert client.put("/config", json={"yaml": "version: 1"}).status_code == 401
    assert client.get("/stream").status_code == 401


def test_a_viewer_cannot_switch_and_a_tablet_cannot_reconfigure(api):
    api.configure()
    viewer = api.login(PERM_READ)
    assert viewer.get("/config").status_code == 200
    assert viewer.post("/action", json={"entity_id": "light.kitchen_all", "action": "turn_on"}).status_code == 403
    assert viewer.post("/timers", json={"label": "Tee", "seconds": 60}).status_code == 403
    tablet = api.login(PERM_READ, PERM_WRITE)
    assert tablet.post("/action", json={"entity_id": "light.kitchen_all", "action": "turn_on"}).status_code == 200
    assert tablet.put("/config", json={"yaml": api.example_yaml}).status_code == 403
    assert tablet.get("/config/raw").status_code == 403
    assert tablet.put("/tablets/tablet-a", json={"room": "kitchen"}).status_code == 403
    assert tablet.delete("/tablets/tablet-a").status_code == 403


def test_before_configuration(api):
    client = api.login(PERM_READ, PERM_WRITE, PERM_MANAGE)
    assert client.get("/status").json()["configured"] is False
    assert client.get("/config").status_code == 409
    assert client.get("/config/raw").status_code == 404
    assert client.post("/action", json={"entity_id": "light.a", "action": "turn_on"}).status_code == 409


def test_config_validate_and_save(api):
    client = api.login(PERM_MANAGE, PERM_READ)
    bad = client.post("/config/validate", json={"yaml": "version: 1\nrooms: [{id: a, name: A, light: cover.x}]"})
    assert bad.json()["valid"] is False and "rooms.0" in bad.json()["errors"][0]
    good = client.post("/config/validate", json={"yaml": api.example_yaml}).json()
    assert good["valid"] is True and good["summary"]["rooms"] == 10
    assert client.get("/status").json()["configured"] is False, "validate stores nothing"
    rejected = client.put("/config", json={"yaml": "version: 3"})
    assert rejected.status_code == 422 and rejected.json()["detail"]["errors"]
    assert client.put("/config", json={"yaml": api.example_yaml}).json()["status"] == "ok"
    assert client.get("/config/raw").json()["yaml"] == api.example_yaml


def test_config_etag_and_per_tablet_order(api):
    client = api.configure()
    first = client.get("/config")
    etag = first.headers["etag"]
    assert first.json()["tablet"] is None
    assert client.get("/config", headers={"If-None-Match": etag}).status_code == 304
    assert (
        client.put(
            "/tablets/tablet-k", json={"name": "Küche", "room": "kitchen", "tile_order": ["kitchen", "all_lights"]}
        ).status_code
        == 200
    )
    own = client.get("/config", params={"client": "tablet-k"})
    assert own.json()["tiles"] == ["kitchen", "all_lights"]
    assert own.headers["etag"] != etag
    assert client.get("/config", params={"client": "tablet-k"}, headers={"If-None-Match": etag}).status_code == 200
    assert client.put("/tablets/tablet-k", json={"tile_order": ["attic"]}).status_code == 422
    assert client.put("/tablets/Not%20Valid", json={}).status_code == 422


def test_config_never_contains_the_token_or_url(api):
    api.service.set_context(FakeCtx({"demo_mode": True, "ha_url": "https://ha.example", "ha_token": "s3cr3t-token"}))
    api.client.portal.call(api.service.apply_settings)
    client = api.configure()
    for path in ("/config", "/status", "/state"):
        body = client.get(path).text
        assert "s3cr3t-token" not in body and "ha.example" not in body, path


def test_action_error_codes(api):
    client = api.configure()

    def post(**body):
        return client.post("/action", json=body)

    assert post(entity_id="light.kitchen_all", action="turn_on", data={"brightness_pct": 55}).json()["ok"] is True
    for body, status, code in (
        ({"entity_id": "light.somewhere_else", "action": "turn_on"}, 403, "unknown_entity"),
        ({"entity_id": "sensor.house_power", "action": "turn_on"}, 403, "unknown_entity"),
        ({"entity_id": "light.kitchen_all", "action": "open_cover"}, 403, "action_not_allowed"),
        ({"entity_id": "light.nursery_all", "action": "turn_off"}, 403, "readonly"),
        ({"entity_id": "light.bedroom_all", "action": "turn_on"}, 409, "confirmation_required"),
        (
            {"entity_id": "light.kitchen_all", "action": "turn_on", "data": {"brightness_pct": 400}},
            422,
            "bad_parameter",
        ),
        (
            {"entity_id": "light.kitchen_all", "action": "turn_on", "data": {"entity_id": "light.x"}},
            422,
            "bad_parameter",
        ),
    ):
        response = post(**body)
        assert (response.status_code, response.json()["detail"]["code"]) == (status, code), body
    assert post(entity_id="light.bedroom_all", action="turn_on", confirmed=True).status_code == 200


def test_state_snapshot(api):
    client = api.configure()
    home = client.get("/state").json()
    assert "light.kitchen_all" in home["entities"] and home["status"]["phase"] == "demo"
    room = client.get("/state", params={"room": "livingroom"}).json()
    assert "light.livingroom_ceiling" in room["entities"] and "light.kitchen_all" not in room["entities"]
    assert client.get("/state", params={"room": "attic"}).status_code == 404


def test_stream_needs_a_valid_ticket(api):
    client = api.configure()
    ticket = client.post("/stream/ticket").json()
    assert ticket["expires_in"] == 60
    assert client.get("/stream", params={"ticket": ticket["ticket"] + "x"}).status_code == 401
    assert client.get("/stream", params={"ticket": "nonsense"}).status_code == 401
    assert client.get("/stream", params={"ticket": ticket["ticket"], "room": "attic"}).status_code == 404
    # A valid ticket works without any session — that is its purpose.
    api.login()
    assert client.get("/stream", params={"ticket": ticket["ticket"], "room": "attic"}).status_code == 404


def test_stream_delivers_snapshot_first(api):
    """Drive the SSE generator directly: TestClient cannot read an endless body."""
    api.configure()
    service = api.service
    route = next(r for r in api.app.routes if r.path == "/stream")

    class Request:
        async def is_disconnected(self):
            return False

    async def read_two():
        response = await route.endpoint(Request(), ticket=service.tickets.issue("tablet"), room=None, client="tablet-x")
        body = response.body_iterator
        frames = [await body.__anext__(), await body.__anext__()]
        await service.perform_action("light.kitchen_all", "toggle", None, confirmed=False, username="t")
        frames.append(await asyncio.wait_for(body.__anext__(), 2))
        await body.aclose()
        return response, frames

    response, frames = api.client.portal.call(read_two)
    assert response.media_type == "text/event-stream"
    assert frames[0] == "retry: 3000\n\n"
    assert frames[1].startswith("event: snapshot\ndata: {") and '"timers":[]' in frames[1]
    assert frames[2].startswith('event: delta\ndata: {"light.kitchen_all"')
    assert len(service.hub) == 0, "closing the stream releases the subscriber"


def test_timers_over_http(api):
    client = api.configure()
    created = client.post("/timers", json={"label": "Nudeln", "seconds": 420, "room": "kitchen"})
    assert created.status_code == 201
    timer = created.json()["timer"]
    assert timer["source"] == "api"
    listed = client.get("/timers").json()
    assert [t["id"] for t in listed["timers"]] == [timer["id"]] and listed["now"] >= timer["started_at"]
    assert client.post("/timers", json={"label": "x", "seconds": 0}).status_code == 422
    assert client.post("/timers", json={"label": "x", "seconds": 60, "room": "attic"}).status_code == 422
    assert client.post("/timers", json={"label": "x", "seconds": 60, "client_id": "tablet-none"}).status_code == 404
    assert client.delete(f"/timers/{timer['id']}").status_code == 200
    assert client.delete(f"/timers/{timer['id']}").status_code == 404


def test_tasks_calendar_tablets(api):
    client = api.configure()
    assert [entry["id"] for entry in client.get("/tasks").json()["lists"]] == ["family", "shopping"]
    assert len(client.get("/calendar").json()["events"]) == 2
    assert client.put("/tablets/tablet-a", json={"name": "A", "room": "kitchen"}).status_code == 200
    assert [t["client_id"] for t in client.get("/tablets").json()["tablets"]] == ["tablet-a"]
    assert client.delete("/tablets/tablet-a").status_code == 200
    assert client.delete("/tablets/tablet-a").status_code == 404
