"""lyndrix-plugin-wall-dashboard — Plugin entrypoint.

A dashboard for wall-mounted tablets: one screen that shows the house as Home
Assistant sees it (rooms, lights, shutters, timers, tasks) and switches it
through a positive list. Tablets talk only to this plugin; the plugin holds
the single Home Assistant connection and the access token.

Architecture
------------
  examples/dashboard.example.yaml — a complete synthetic configuration
  app/model/catalog.py     — allowed services and forwarded attributes
  app/model/config.py      — dashboard YAML → validated model → client view
  app/model/models.py      — config document, tablets, timers
  app/logic/ha_client.py   — Home Assistant WebSocket (subscribe_entities)
  app/logic/state.py       — entity cache + field-level diff
  app/logic/stream.py      — fan-out with 150 ms batching
  app/logic/actions.py     — the positive list for service calls
  app/logic/service.py     — singleton; opens the link only while tablets are on
  app/api/router.py        — REST + SSE (both UIs would use only this)
  app/ui/react/            — React UI (bundle → app/ui/static/ui_bundle.js)

Events emitted (both ``cluster=True``)
--------------------------------------
  wall_dashboard:config_changed — {etag, tablet?} after the configuration or a
                                  tablet's layout changed
  wall_dashboard:timers_changed — {reason, id?} after a timer was started or
                                  cancelled

Cluster
-------
``placement="any"``: every instance serves the tablets the load balancer sends
it and holds its own Home Assistant connection while it has tablets. All
shared state (configuration, tablets, timers) is in the database; bootstrap
DDL runs under the core bootstrap lock.
"""

import asyncio
import time

from core.api import ModuleManifest, PluginHealthStatus, db_instance

from .app.api import build_plugin_router
from .app.logic import repository
from .app.logic.service import CONFIG_CHANGED_TOPIC, NOTICES_CHANGED_TOPIC, TIMERS_CHANGED_TOPIC
from .app.logic.service import wall_dashboard_service as svc

PLUGIN_ID = "lyndrix.plugin.wall_dashboard"

# ── Manifest ──────────────────────────────────────────────────────────────────

manifest = ModuleManifest(
    # id and version stay string literals: the core's installer reads both
    # statically from this file (identity check, recorded version).
    id="lyndrix.plugin.wall_dashboard",
    name="Wall Dashboard",
    version="0.3.0",
    description=(
        "Home Assistant dashboard for wall-mounted tablets: rooms, lights, shutters, "
        "timers and tasks on one screen, switched through a positive list."
    ),
    author="Lyndrix",
    icon="dashboard",
    type="PLUGIN",
    min_core_version="1.7.0",
    # Needs the Home Assistant URL, a token and a dashboard configuration first.
    auto_enable_on_install=False,
    repo_url="https://github.com/lyndrix-platform/lyndrix-plugin-wall-dashboard",
    placement="any",
    ui_route="/wall",
    react_ui=True,
    i18n_namespace="wall_dashboard",
    react_routes=[
        {"path": "/wall", "label": "Wall Dashboard", "icon": "dashboard", "sidebar_visible": True},
    ],
    settings_schema=[
        {
            "key": "ha_url",
            "label": "Home Assistant URL",
            "kind": "str",
            "category": "Home Assistant",
            "description": "Base URL of Home Assistant as the core reaches it, e.g. https://homeassistant.example:8123",
        },
        {
            "key": "ha_token",
            "label": "Long-lived access token",
            "kind": "secret",
            "category": "Home Assistant",
            "description": "Token of a dedicated Home Assistant user for this plugin. Stored in Vault.",
        },
        {
            "key": "ha_verify_tls",
            "label": "Verify the TLS certificate",
            "kind": "bool",
            "default": "true",
            "category": "Home Assistant",
            "description": "Turn off only for a self-signed certificate on a trusted network.",
        },
        {
            "key": "demo_mode",
            "label": "Demo mode",
            "kind": "bool",
            "default": "false",
            "category": "Home Assistant",
            "description": (
                "Invent states for every configured entity instead of connecting to Home Assistant. "
                "For previews; nothing is switched."
            ),
        },
        {
            "key": "jarvis_url",
            "label": "Jarvis address",
            "kind": "str",
            "category": "Jarvis",
            "description": (
                "WebSocket address of the voice satellite. One template for all tablets, {client} becomes the "
                "tablet id (wss://voice.example/jarvis/{client}), or per tablet: tablet-a=wss://…, tablet-b=wss://…. "
                "Empty: the Jarvis card stays offline."
            ),
        },
        {
            "key": "jarvis_tokens",
            "label": "Jarvis tokens",
            "kind": "secret",
            "category": "Jarvis",
            "description": "One token per tablet: tablet-a=token, tablet-b=token. Stored in Vault.",
        },
        {
            "key": "vikunja_url",
            "label": "Vikunja address",
            "kind": "str",
            "category": "Admin",
            "description": "Base URL of Vikunja for the Jarvis pipeline in the admin area, e.g. https://vikunja.example",
        },
        {
            "key": "vikunja_token",
            "label": "Vikunja token",
            "kind": "secret",
            "category": "Admin",
            "description": "API token with read access to the Jarvis projects. Stored in Vault.",
        },
        {
            "key": "notify_token",
            "label": "Notification token",
            "kind": "secret",
            "category": "Notifications",
            "description": (
                "Token for POST /notify: automations and services send chips to the wall tablets with "
                "'Authorization: Bearer <token>'. Empty: the webhook is off. Stored in Vault."
            ),
        },
    ],
    permissions={
        "subscribe": [
            "db:connected",
            "vault:ready_for_data",
            "plugin:settings_changed",
            CONFIG_CHANGED_TOPIC,
            TIMERS_CHANGED_TOPIC,
            NOTICES_CHANGED_TOPIC,
        ],
        "emit": [CONFIG_CHANGED_TOPIC, TIMERS_CHANGED_TOPIC, NOTICES_CHANGED_TOPIC],
    },
    custom_permissions=[
        {
            "id": "config:manage",
            "label": "Manage the wall dashboard",
            "description": "Change the dashboard configuration and the tablet registry.",
            "icon": "tune",
        },
    ],
    roles=[
        {
            "id": "admin",
            "label": "Wall Dashboard Administrator",
            "permissions": [
                f"plugin:{PLUGIN_ID}:api:read",
                f"plugin:{PLUGIN_ID}:api:write",
                f"plugin:{PLUGIN_ID}:config:manage",
            ],
            "auto_map_groups": ["INT_ADMIN"],
            "description": "Configure the dashboard and the tablets; switch everything.",
        },
        {
            "id": "tablet",
            "label": "Wall Tablet",
            "permissions": [f"plugin:{PLUGIN_ID}:api:read", f"plugin:{PLUGIN_ID}:api:write"],
            "auto_map_groups": [],
            "description": "What a wall tablet's own account needs: see the dashboard, switch, set timers.",
        },
        {
            "id": "viewer",
            "label": "Wall Dashboard Viewer",
            "permissions": [f"plugin:{PLUGIN_ID}:api:read"],
            "auto_map_groups": [],
            "description": "See the dashboard without switching anything.",
        },
    ],
)


# ── Health ────────────────────────────────────────────────────────────────────


async def health(ctx) -> PluginHealthStatus:
    start = time.perf_counter()
    if not db_instance.is_connected:
        return PluginHealthStatus(status="error", details={"reason": "db_unavailable"})
    if not svc.is_ready:
        return PluginHealthStatus(status="error", details={"reason": "tables_not_initialized"})
    try:
        counts = await asyncio.to_thread(repository.counts)
    except Exception as exc:
        return PluginHealthStatus(
            status="error",
            details={"reason": "db_query_failed", "error": str(exc)},
            latency_ms=round((time.perf_counter() - start) * 1000, 1),
        )
    view = svc.status_view()
    details = {
        "configured": view["configured"],
        "ha": view["ha"]["phase"],
        "streams": view["streams"],
        **counts,
    }
    # An instance without tablets holds no connection — "idle" is healthy.
    status = "ok"
    if view["config_errors"]:
        status, details["reason"] = "degraded", "stored_configuration_invalid"
    elif not view["configured"]:
        status, details["reason"] = "degraded", "no_configuration"
    elif not svc.settings.usable:
        status, details["reason"] = "degraded", "home_assistant_not_configured"
    elif view["ha"]["phase"] == "auth_failed":
        status, details["reason"] = "degraded", "home_assistant_token_rejected"
    elif view["streams"] and view["ha"]["phase"] == "reconnecting":
        status, details["reason"] = "degraded", "home_assistant_unreachable"
    return PluginHealthStatus(status=status, details=details, latency_ms=round((time.perf_counter() - start) * 1000, 1))


# ── Setup ─────────────────────────────────────────────────────────────────────


def setup(ctx):
    ctx.log.info("Wall Dashboard: setup started")
    svc.set_context(ctx)
    # public=True: the SSE route authenticates by ticket; every other route
    # carries its own require_permission (see app/api/router.py).
    ctx.register_routes(build_plugin_router(svc), public=True)

    # Both events fire before plugin activation on a running system, so start
    # now when possible and keep listening for reconnects / unseals.
    if db_instance.is_connected:
        ctx.create_task(svc.init_db("DB already connected"), name="wall_dashboard:db_init")
    ctx.create_task(svc.apply_settings(), name="wall_dashboard:settings")

    @ctx.subscribe("db:connected")
    async def _on_db_connected(payload):
        await svc.init_db("db:connected")

    @ctx.subscribe("vault:ready_for_data")
    async def _on_vault_ready(payload):
        await svc.apply_settings()

    @ctx.subscribe("plugin:settings_changed")
    async def _on_settings_changed(payload):
        # Bridged topic: every instance re-reads the values from Vault.
        if isinstance(payload, dict) and payload.get("plugin_id") == PLUGIN_ID:
            await svc.apply_settings()

    @ctx.subscribe(CONFIG_CHANGED_TOPIC)
    async def _on_config_changed(payload):
        # Without _origin it is our own announcement — already applied here.
        if isinstance(payload, dict) and payload.get("_origin") and svc.is_ready:
            try:
                await svc.reload_config()
            except Exception as exc:
                ctx.log.error(f"Wall Dashboard: reloading the configuration from a peer failed — {exc}")
                return
        svc.announce_config()

    @ctx.subscribe(TIMERS_CHANGED_TOPIC)
    async def _on_timers_changed(payload):
        await svc.broadcast_timers()

    @ctx.subscribe(NOTICES_CHANGED_TOPIC)
    async def _on_notices_changed(payload):
        await svc.broadcast_notices()

    ctx.log.info("Wall Dashboard: setup complete")


async def teardown(ctx):
    await svc.shutdown()
