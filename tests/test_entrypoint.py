"""entrypoint.py: the manifest and the wiring done in setup()."""

import asyncio
import importlib
import importlib.util
import logging
import re
import sys
import types

import pytest

from tests.conftest import REPO_ROOT

_PKG = "_wall_dashboard_under_test"


def _get(obj, key):
    """Manifest parts are dicts under the core stand-in and models in the core."""
    return obj[key] if isinstance(obj, dict) else getattr(obj, key)


def _declared(manifest, kind):
    permissions = manifest.permissions
    return permissions[kind] if isinstance(permissions, dict) else getattr(permissions, kind)


class SetupCtx:
    """Enough of ``ModuleContext`` for ``setup()``; enforces the manifest's
    subscribe/emit declarations like the core does."""

    def __init__(self, manifest):
        self.manifest = manifest
        self.handlers = {}
        self.routers = []
        self.tasks = []
        self.events = []
        self.log = logging.getLogger("test.wall_dashboard.setup")

    def subscribe(self, topic):
        assert topic in _declared(self.manifest, "subscribe"), f"undeclared subscribe: {topic}"

        def decorator(fn):
            self.handlers[topic] = fn
            return fn

        return decorator

    def emit(self, topic, payload, cluster=False):
        assert topic in _declared(self.manifest, "emit"), f"undeclared emit: {topic}"
        self.events.append((topic, payload, cluster))

    def register_routes(self, router, public=False):
        self.routers.append((router, public))

    def create_task(self, coro, *, name=None):
        self.tasks.append(name)
        coro.close()

    def get_all_settings(self):
        return {"demo_mode": True}


@pytest.fixture()
def entrypoint(db, monkeypatch):
    """``entrypoint.py`` imported the way the core does — as a member of a
    package, so its relative imports resolve — sharing the test's ``app``."""
    if f"{_PKG}.entrypoint" not in sys.modules:
        importlib.import_module("app.api")
        importlib.import_module("app.logic.service")
        package = types.ModuleType(_PKG)
        package.__path__ = [str(REPO_ROOT)]
        sys.modules[_PKG] = package
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                sys.modules[f"{_PKG}.{name}"] = sys.modules[name]
        spec = importlib.util.spec_from_file_location(f"{_PKG}.entrypoint", REPO_ROOT / "entrypoint.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    module = sys.modules[f"{_PKG}.entrypoint"]
    from app.logic.service import WallDashboardService

    monkeypatch.setattr(module, "svc", WallDashboardService())
    return module


def test_installer_can_read_id_and_version_without_importing():
    """The core's plugin installer parses entrypoint.py and takes ``id`` and
    ``version`` only when they are string literals in the ModuleManifest call."""
    import ast

    tree = ast.parse((REPO_ROOT / "entrypoint.py").read_text(encoding="utf-8"))
    call = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ModuleManifest"
    )
    literals = {
        kw.arg: kw.value.value
        for kw in call.keywords
        if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str)
    }
    assert literals.get("id") == "lyndrix.plugin.wall_dashboard"
    # The literal the installer records is the manifest's version, in x.y.z form.
    assert re.fullmatch(r"\d+\.\d+\.\d+", literals.get("version", ""))


def test_manifest_basics(entrypoint):
    assert entrypoint.manifest.id == entrypoint.PLUGIN_ID
    manifest = entrypoint.manifest
    assert manifest.id == "lyndrix.plugin.wall_dashboard"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest.version)
    assert manifest.placement == "any"
    assert manifest.react_ui is True
    assert manifest.auto_enable_on_install is False


def test_token_is_a_secret_setting(entrypoint):
    fields = {_get(field, "key"): field for field in entrypoint.manifest.settings_schema}
    assert _get(fields["ha_token"], "kind") == "secret"
    assert _get(fields["ha_url"], "kind") == "str"
    for key in ("ha_url", "ha_token"):
        default = fields[key].get("default") if isinstance(fields[key], dict) else fields[key].default
        assert default is None, "no baked-in address or token"


def test_tablet_role_cannot_manage(entrypoint):
    roles = {_get(role, "id"): _get(role, "permissions") for role in entrypoint.manifest.roles}
    assert not any(p.endswith(":config:manage") for p in roles["tablet"])
    assert any(p.endswith(":api:write") for p in roles["tablet"])
    assert roles["viewer"] == ["plugin:lyndrix.plugin.wall_dashboard:api:read"]
    assert any(p.endswith(":config:manage") for p in roles["admin"])


def test_setup_registers_one_public_router_and_only_declared_topics(entrypoint):
    ctx = SetupCtx(entrypoint.manifest)
    entrypoint.setup(ctx)
    assert len(ctx.routers) == 1 and ctx.routers[0][1] is True
    assert set(ctx.handlers) == {
        "db:connected",
        "vault:ready_for_data",
        "plugin:settings_changed",
        "wall_dashboard:config_changed",
        "wall_dashboard:timers_changed",
        "wall_dashboard:notices_changed",
    }
    assert "wall_dashboard:settings" in ctx.tasks


def test_peer_config_change_reloads_and_own_change_does_not(entrypoint, example_yaml):
    async def scenario():
        ctx = SetupCtx(entrypoint.manifest)
        entrypoint.setup(ctx)
        service = entrypoint.svc
        await ctx.handlers["db:connected"]({})
        await ctx.handlers["vault:ready_for_data"]({})
        assert service.is_ready and service.settings.demo_mode
        # A peer stored a configuration: this instance must pick it up.
        from app.logic import repository
        from app.model.config import parse_config

        repository.save_config_doc(example_yaml, parse_config(example_yaml).etag(), "peer")
        await ctx.handlers["wall_dashboard:config_changed"]({"etag": "x"})
        own = service.config
        await ctx.handlers["wall_dashboard:config_changed"]({"etag": "x", "_origin": "core-b"})
        return own, service.config

    own, after_peer = asyncio.run(scenario())
    assert own is None, "an announcement without _origin is our own — nothing to reload"
    assert after_peer is not None and after_peer.title == "Musterhaus"


def test_settings_change_of_another_plugin_is_ignored(entrypoint):
    async def scenario():
        ctx = SetupCtx(entrypoint.manifest)
        entrypoint.setup(ctx)
        service = entrypoint.svc
        await ctx.handlers["plugin:settings_changed"]({"plugin_id": "lyndrix.plugin.other", "keys": ["x"]})
        untouched = service.settings.demo_mode
        await ctx.handlers["plugin:settings_changed"]({"plugin_id": entrypoint.PLUGIN_ID, "keys": ["demo_mode"]})
        return untouched, service.settings.demo_mode

    assert asyncio.run(scenario()) == (False, True)


def test_health_states(entrypoint, example_yaml, monkeypatch):
    from types import SimpleNamespace

    async def scenario():
        ctx = SetupCtx(entrypoint.manifest)
        entrypoint.setup(ctx)
        service = entrypoint.svc
        monkeypatch.setattr(entrypoint, "db_instance", SimpleNamespace(is_connected=True))
        before_db = await entrypoint.health(ctx)
        await ctx.handlers["db:connected"]({})
        unconfigured = await entrypoint.health(ctx)
        await service.save_config(example_yaml, "t")
        no_ha = await entrypoint.health(ctx)
        await ctx.handlers["vault:ready_for_data"]({})
        ready = await entrypoint.health(ctx)
        return before_db, unconfigured, no_ha, ready

    before_db, unconfigured, no_ha, ready = asyncio.run(scenario())
    assert (before_db.status, before_db.details["reason"]) == ("error", "tables_not_initialized")
    assert (unconfigured.status, unconfigured.details["reason"]) == ("degraded", "no_configuration")
    assert (no_ha.status, no_ha.details["reason"]) == ("degraded", "home_assistant_not_configured")
    # No tablet connected → no link → still healthy.
    assert ready.status == "ok" and ready.details["ha"] == "idle"
