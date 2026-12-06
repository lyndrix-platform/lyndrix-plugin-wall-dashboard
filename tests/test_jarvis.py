"""Where a tablet finds its Jarvis satellite: settings parsing, the session
route, and that the token goes nowhere but the session response."""

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.router import PERM_READ, PERM_WRITE, build_plugin_router
from app.logic.jarvis import JarvisConfig, JarvisSettingsError, parse_tokens, parse_urls
from app.logic.service import WallDashboardService
from tests.conftest import HAVE_CORE, FakeCtx
from tests.core_stub import FakeIdentity

TOKEN_A = "not-real-token-alpha-0123"
TOKEN_B = "not-real-token-beta-9876"


# ── Parsing ──────────────────────────────────────────────────────────────────


def test_tokens_per_tablet_with_any_separator():
    assert parse_tokens(f"tablet-a={TOKEN_A}, tablet-b = {TOKEN_B}") == {"tablet-a": TOKEN_A, "tablet-b": TOKEN_B}
    assert parse_tokens(f"tablet-a={TOKEN_A};tablet-b={TOKEN_B}") == {"tablet-a": TOKEN_A, "tablet-b": TOKEN_B}
    assert parse_tokens("") == {}


def test_a_malformed_token_entry_is_named_by_position_only():
    with pytest.raises(JarvisSettingsError) as exc:
        parse_tokens(f"tablet-a={TOKEN_A}, {TOKEN_B}")
    assert "entry 2" in str(exc.value)
    assert TOKEN_B not in str(exc.value)


def test_url_template_and_per_tablet_entries():
    urls = parse_urls("wss://voice.example/jarvis/{client}, tablet-b=wss://other.example:8443/jarvis/tablet-b")
    assert urls.for_client("tablet-a") == "wss://voice.example/jarvis/tablet-a"
    assert urls.for_client("tablet-b") == "wss://other.example:8443/jarvis/tablet-b"
    only = parse_urls("tablet-a=wss://voice.example/jarvis/tablet-a")
    assert only.for_client("tablet-a") == "wss://voice.example/jarvis/tablet-a"
    assert only.for_client("tablet-b") is None


@pytest.mark.parametrize(
    "text",
    [
        "https://voice.example/jarvis/{client}",  # not a socket
        "ws://voice.example/jarvis/{client}",  # plain ws to a remote host: mixed content on an HTTPS page
        "wss://voice.example/jarvis/{client}?token=x",  # nothing may ride in the query
        "wss://user:pw@voice.example/jarvis/{client}",
        "wss://a.example/{client}, wss://b.example/{client}",  # two templates
    ],
)
def test_bad_urls_are_refused(text):
    with pytest.raises(JarvisSettingsError):
        parse_urls(text)


def test_plain_ws_is_allowed_for_a_local_development_host():
    assert parse_urls("ws://127.0.0.1:8765/jarvis/{client}").for_client("t") == "ws://127.0.0.1:8765/jarvis/t"


# ── Session ──────────────────────────────────────────────────────────────────


def _config():
    return JarvisConfig.from_settings("wss://voice.example/jarvis/{client}", f"tablet-a={TOKEN_A}")


def test_session_for_a_configured_tablet():
    session = _config().session("tablet-a")
    assert session == {
        "configured": True,
        "url": "wss://voice.example/jarvis/tablet-a",
        "token": TOKEN_A,
        "client": "tablet-a",
        "proto": 0,
        "sample_rate": 16000,
    }
    assert TOKEN_A not in session["url"]


@pytest.mark.parametrize(
    ("config", "client", "reason"),
    [
        (JarvisConfig.from_settings("", ""), "tablet-a", "not_configured"),
        (_config(), None, "no_client"),
        (_config(), "tablet-b", "no_token"),
        (JarvisConfig.from_settings("tablet-b=wss://v.example/j", f"tablet-a={TOKEN_A}"), "tablet-a", "no_url"),
        (JarvisConfig.from_settings("https://nope", f"tablet-a={TOKEN_A}"), "tablet-a", "invalid_settings"),
    ],
)
def test_session_says_why_a_tablet_cannot_connect(config, client, reason):
    session = config.session(client)
    assert session == {"configured": False, "reason": reason}


def test_status_never_contains_a_token():
    status = JarvisConfig.from_settings("wss://v.example/{client}", f"tablet-a={TOKEN_A}, tablet-b={TOKEN_B}").status()
    assert status["enabled"] is True
    assert status["tablets_with_token"] == 2
    assert TOKEN_A not in repr(status) and TOKEN_B not in repr(status)


# ── Service and route ────────────────────────────────────────────────────────


def test_jarvis_settings_change_keeps_the_home_assistant_link(db, example_yaml):
    async def scenario():
        ctx = FakeCtx({"demo_mode": True})
        service = WallDashboardService()
        service.set_context(ctx)
        await service.init_db("test")
        await service.apply_settings()
        await service.save_config(example_yaml, "tester")
        await service.acquire("home")
        backend = service.backend
        ctx.settings.update(jarvis_url="wss://voice.example/jarvis/{client}", jarvis_tokens=f"tablet-a={TOKEN_A}")
        await service.apply_settings()
        same = service.backend is backend
        session = service.jarvis.session("tablet-a")
        await service.release("home")
        await service.shutdown()
        return same, session, repr(service.settings)

    same, session, settings_repr = asyncio.run(scenario())
    assert same, "a Jarvis-only change must not rebuild the Home Assistant link"
    assert session["configured"] is True
    assert TOKEN_A not in settings_repr


@pytest.mark.skipif(HAVE_CORE, reason="uses the stand-in for core.api auth")
def test_session_route_needs_write_permission_and_is_not_cached(db, example_yaml):
    service = WallDashboardService()
    service.set_context(
        FakeCtx(
            {
                "demo_mode": True,
                "jarvis_url": "wss://voice.example/jarvis/{client}",
                "jarvis_tokens": f"tablet-a={TOKEN_A}",
            }
        )
    )
    app = FastAPI()
    app.include_router(build_plugin_router(service))
    with TestClient(app) as client:
        client.portal.call(service.init_db, "test")
        client.portal.call(service.apply_settings)
        app.state.identity = None
        assert client.post("/jarvis/session?client=tablet-a").status_code == 401
        app.state.identity = FakeIdentity("viewer", [PERM_READ])
        assert client.post("/jarvis/session?client=tablet-a").status_code == 403
        app.state.identity = FakeIdentity("tablet", [PERM_READ, PERM_WRITE])
        ok = client.post("/jarvis/session?client=tablet-a")
        assert ok.status_code == 200
        assert ok.json()["token"] == TOKEN_A
        assert ok.headers["cache-control"] == "no-store"
        assert client.post("/jarvis/session?client=Bad Id!").json() == {"configured": False, "reason": "no_client"}
        status = client.get("/status").json()
        assert status["jarvis"]["enabled"] is True
        assert TOKEN_A not in str(status)
        client.portal.call(service.shutdown)
