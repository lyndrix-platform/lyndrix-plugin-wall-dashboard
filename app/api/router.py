"""REST and SSE API of the wall dashboard.

Mounted by the core at ``/api/plugins/lyndrix.plugin.wall_dashboard/``.

The router is registered ``public=True`` because one route — the SSE stream —
cannot carry an ``Authorization`` header (``EventSource`` has none) and
authenticates with a short-lived ticket instead. **Every other route declares
its own ``require_permission`` dependency**, which authenticates and
authorizes in one step; ``tests/test_api_guard.py`` fails if a route is added
without one.

Permissions
-----------
``api:read``       see the dashboard (config, state, stream, tasks, timers)
``api:write``      switch things and manage timers — what a wall tablet needs
``config:manage``  change the dashboard configuration and the tablet registry
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import AsyncIterator
from typing import Any

from core.api import ApiIdentity, require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..logic import repository
from ..logic.actions import ActionDenied
from ..logic.ha_client import BackendError
from ..logic.service import NotConfigured, WallDashboardService
from ..model.config import MAX_YAML_BYTES, ConfigError, parse_config

PLUGIN_ID = "lyndrix.plugin.wall_dashboard"
PERM_READ = f"plugin:{PLUGIN_ID}:api:read"
PERM_WRITE = f"plugin:{PLUGIN_ID}:api:write"
PERM_MANAGE = f"plugin:{PLUGIN_ID}:config:manage"

# Path (relative to the plugin prefix) of the one route that authenticates by
# ticket instead of a permission dependency.
TICKET_ROUTES = frozenset({"/stream"})
# Webhook routes for automations and services: they authenticate with the
# plugin's own `notify_token` setting, not with a Lyndrix account.
TOKEN_ROUTES = frozenset({"/notify", "/notify/{key}"})

KEEPALIVE_SECONDS = 15.0


class ConfigPayload(BaseModel):
    yaml: str = Field(min_length=1, max_length=MAX_YAML_BYTES)


class ActionPayload(BaseModel):
    entity_id: str = Field(min_length=3, max_length=255)
    action: str = Field(min_length=1, max_length=64)
    data: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class TimerPayload(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    seconds: int = Field(ge=repository.MIN_TIMER_SECONDS, le=repository.MAX_TIMER_SECONDS)
    client_id: str | None = Field(default=None, max_length=64)
    room: str | None = Field(default=None, max_length=48)


class NoticePayload(BaseModel):
    text: str = Field(min_length=1, max_length=160)
    key: str | None = Field(default=None, max_length=64)
    icon: str | None = Field(default=None, max_length=48)
    level: str = Field(default="info", max_length=16)
    room: str | None = Field(default=None, max_length=48)
    minutes: int | None = Field(default=None, ge=1, le=repository.MAX_NOTICE_MINUTES)


class TabletPayload(BaseModel):
    name: str = Field(default="", max_length=120)
    room: str | None = Field(default=None, max_length=48)
    tile_order: list[str] = Field(default_factory=list, max_length=12)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'), ensure_ascii=False)}\n\n"


def build_plugin_router(service: WallDashboardService) -> APIRouter:
    router = APIRouter(tags=["Wall Dashboard"])

    def _ensure_ready() -> None:
        if not service.is_ready:
            raise HTTPException(status_code=503, detail="Wall Dashboard database not ready — retry shortly.")

    def _not_configured(exc: NotConfigured) -> HTTPException:
        return HTTPException(status_code=409, detail=str(exc))

    # ── Status ───────────────────────────────────────────────────────────────

    @router.get("/status")
    async def status(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        return service.status_view()

    # ── Configuration ────────────────────────────────────────────────────────

    @router.get("/config")
    async def get_config(
        request: Request,
        response: Response,
        client: str | None = Query(default=None, max_length=64),
        identity: ApiIdentity = Depends(require_permission(PERM_READ)),
    ) -> Any:
        """The dashboard as a tablet needs it. ``?client=`` applies that
        tablet's tile order. Answers 304 when ``If-None-Match`` still fits."""
        _ensure_ready()
        try:
            view = await service.client_config(client)
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        # Tile order and room are per tablet, so they are part of the validator.
        personal = json.dumps([view["tiles"], view["tablet"]], sort_keys=True).encode("utf-8")
        etag = f'"{view["etag"]}-{hashlib.sha256(personal).hexdigest()[:8]}"'
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = "no-cache"
        return view

    @router.get("/config/raw")
    async def get_config_raw(identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))) -> dict[str, Any]:
        """The stored YAML, for editing."""
        _ensure_ready()
        doc = await asyncio.to_thread(repository.load_config_doc)
        if doc is None:
            raise HTTPException(status_code=404, detail="No dashboard configuration stored yet.")
        return {"yaml": doc["yaml"], "etag": doc["etag"], "updated_by": doc["updated_by"]}

    @router.post("/config/validate")
    async def validate_config(
        payload: ConfigPayload, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> dict[str, Any]:
        """Check a YAML without storing it."""
        try:
            config = await asyncio.to_thread(parse_config, payload.yaml)
        except ConfigError as exc:
            return {"valid": False, "errors": exc.errors}
        home = config.home_entities()
        return {
            "valid": True,
            "errors": [],
            "summary": {
                "rooms": len(config.rooms),
                "tiles": len(config.default_tiles()),
                "home_entities": len(home),
                "switchable_entities": len(config.action_rules()),
            },
        }

    @router.put("/config")
    async def put_config(
        payload: ConfigPayload, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> dict[str, Any]:
        _ensure_ready()
        try:
            config = await service.save_config(payload.yaml, identity.username)
        except ConfigError as exc:
            raise HTTPException(
                status_code=422, detail={"message": "Configuration is invalid.", "errors": exc.errors}
            ) from exc
        return {
            "status": "ok",
            "etag": service.config_etag,
            "rooms": len(config.rooms),
            "message": "Dashboard configuration saved.",
        }

    # ── State ────────────────────────────────────────────────────────────────

    @router.get("/state")
    async def get_state(
        room: str | None = Query(default=None, max_length=48),
        identity: ApiIdentity = Depends(require_permission(PERM_READ)),
    ) -> dict[str, Any]:
        """One snapshot without a stream — for scripts and debugging."""
        _ensure_ready()
        try:
            subscriber = await service.open_stream(room, None)
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        try:
            await service.wait_initial(subscriber)
            return service.snapshot(subscriber.entity_ids)
        finally:
            await service.close_stream(subscriber)

    @router.post("/jarvis/session")
    async def jarvis_session(
        response: Response,
        client: str | None = Query(default=None, max_length=64),
        identity: ApiIdentity = Depends(require_permission(PERM_WRITE)),
    ) -> dict[str, Any]:
        """Where this tablet's Jarvis satellite listens and the token it shows
        there. Write permission: a viewer account gets no voice token. The
        token is in the body only — the tablet puts it into the socket's
        first message, never into a URL."""
        response.headers["Cache-Control"] = "no-store"
        client_id = None
        if client:
            try:
                client_id = repository.check_client_id(client)
            except repository.Invalid:
                client_id = None
        return service.jarvis.session(client_id)

    @router.post("/stream/ticket")
    async def stream_ticket(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        """A one-minute ticket for ``GET /stream?ticket=…``."""
        return {"ticket": service.tickets.issue(identity.username), "expires_in": service.tickets.ttl}

    @router.get("/stream")
    async def stream(
        request: Request,
        ticket: str | None = Query(default=None, max_length=512),
        room: str | None = Query(default=None, max_length=48),
        client: str | None = Query(default=None, max_length=64),
    ) -> StreamingResponse:
        """Live updates as Server-Sent Events.

        Without ``room``: the home screen (events ``snapshot``, ``delta``,
        ``status``, ``timers``, ``config``). With ``room``: only that room's
        extra entities, for as long as its popup is open.
        """
        if service.tickets.verify(ticket) is None:
            raise HTTPException(status_code=401, detail="Stream ticket missing, invalid or expired.")
        _ensure_ready()
        client_id = None
        if client:
            try:
                client_id = repository.check_client_id(client)
            except repository.Invalid:
                client_id = None
        try:
            subscriber = await service.open_stream(room, client_id)
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        async def _snapshot() -> str:
            # Reset and snapshot without yielding to the loop in between: what
            # was queued so far is inside the snapshot, what comes later is not.
            subscriber.reset()
            data = service.snapshot(subscriber.entity_ids)
            if subscriber.room is None:
                try:
                    data["timers"] = await service.timers()
                except Exception:
                    data["timers"] = []
                try:
                    data["notices"] = await service.notices()
                except Exception:
                    data["notices"] = []
            return _sse("snapshot", data)

        async def generator() -> AsyncIterator[str]:
            try:
                await service.wait_initial(subscriber)
                yield "retry: 3000\n\n"
                yield await _snapshot()
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event, data = await asyncio.wait_for(subscriber.queue.get(), KEEPALIVE_SECONDS)
                    except TimeoutError:
                        # A named event, not an SSE comment: EventSource hides
                        # comments, and the tablet needs to see that the link lives.
                        yield _sse("ping", {"now": int(time.time())})
                        continue
                    if event == "resync":
                        yield await _snapshot()
                    elif event in ("timers", "notices") and subscriber.room is not None:
                        continue  # timers and notices belong to the home screen
                    else:
                        yield _sse(event, data)
            finally:
                await service.close_stream(subscriber)

        return StreamingResponse(
            generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    # ── Actions ──────────────────────────────────────────────────────────────

    @router.post("/action")
    async def action(
        payload: ActionPayload, identity: ApiIdentity = Depends(require_permission(PERM_WRITE))
    ) -> dict[str, Any]:
        """Run one allowed service on one configured entity."""
        _ensure_ready()
        try:
            return await service.perform_action(
                payload.entity_id,
                payload.action,
                payload.data,
                confirmed=payload.confirmed,
                username=identity.username,
            )
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        except ActionDenied as exc:
            raise HTTPException(status_code=exc.status, detail={"code": exc.code, "message": str(exc)}) from exc
        except BackendError as exc:
            raise HTTPException(status_code=503, detail={"code": "ha_unavailable", "message": str(exc)}) from exc

    # ── Tasks and calendar ───────────────────────────────────────────────────

    @router.get("/tasks")
    async def tasks(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        _ensure_ready()
        try:
            return await service.tasks()
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        except BackendError as exc:
            raise HTTPException(status_code=503, detail={"code": "ha_unavailable", "message": str(exc)}) from exc

    @router.get("/calendar")
    async def calendar(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        _ensure_ready()
        try:
            return await service.calendar()
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        except BackendError as exc:
            raise HTTPException(status_code=503, detail={"code": "ha_unavailable", "message": str(exc)}) from exc

    # ── Timers ───────────────────────────────────────────────────────────────

    @router.get("/timers")
    async def list_timers(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        _ensure_ready()
        return {"now": int(time.time()), "timers": await service.timers()}

    @router.post("/timers", status_code=201)
    async def create_timer(
        payload: TimerPayload, identity: ApiIdentity = Depends(require_permission(PERM_WRITE))
    ) -> dict[str, Any]:
        _ensure_ready()
        try:
            timer = await service.start_timer(
                label=payload.label,
                seconds=payload.seconds,
                client_id=payload.client_id,
                room=payload.room,
                username=identity.username,
                source="tablet" if payload.client_id else "api",
            )
        except repository.Invalid as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"timer": timer}

    @router.delete("/timers/{timer_id}")
    async def delete_timer(
        timer_id: int, identity: ApiIdentity = Depends(require_permission(PERM_WRITE))
    ) -> dict[str, Any]:
        _ensure_ready()
        try:
            await service.cancel_timer(timer_id)
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": "ok"}

    # ── Away, pictures, admin ────────────────────────────────────────────────

    @router.post("/away")
    async def away(identity: ApiIdentity = Depends(require_permission(PERM_WRITE))) -> dict[str, Any]:
        """Run the configured "everybody out" steps."""
        _ensure_ready()
        try:
            return await service.run_away(username=identity.username)
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except BackendError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/image/{entity_id}")
    async def image(entity_id: str, identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> Response:
        """The picture of a configured image entity (the guests' QR codes),
        fetched by the core — a tablet never talks to Home Assistant."""
        try:
            body, kind = await service.image(entity_id)
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except BackendError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(
            content=body,
            media_type=kind,
            headers={
                "Cache-Control": "private, max-age=60",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
            },
        )

    @router.get("/admin/status")
    async def admin_status(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        """Online checks of the configured servers and applications."""
        try:
            return await service.admin_status()
        except NotConfigured as exc:
            raise _not_configured(exc) from exc

    @router.get("/admin/pipeline")
    async def admin_pipeline(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        """Tasks in the Jarvis buckets of Vikunja."""
        try:
            return await service.pipeline()
        except NotConfigured as exc:
            raise _not_configured(exc) from exc

    # ── Notices ──────────────────────────────────────────────────────────────

    def _check_notify_token(request: Request) -> None:
        expected = service.settings.notify_token
        if not expected:
            raise HTTPException(status_code=503, detail="Set 'notify_token' in the plugin settings first.")
        given = request.headers.get("authorization", "")
        scheme, _, token = given.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), expected.encode()):
            raise HTTPException(status_code=401, detail="Wrong or missing notify token.")

    @router.post("/notify")
    async def notify(payload: NoticePayload, request: Request) -> dict[str, Any]:
        """Show a chip on the wall tablets (webhook for automations and
        services; `Authorization: Bearer <notify_token>`). The same `key`
        replaces an earlier chip."""
        _check_notify_token(request)
        _ensure_ready()
        try:
            notice = await service.put_notice(
                text=payload.text,
                key=payload.key,
                icon=payload.icon,
                level=payload.level,
                room=payload.room,
                minutes=payload.minutes,
                source="webhook",
            )
        except repository.Invalid as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"notice": notice}

    @router.delete("/notify/{key}")
    async def unnotify(key: str, request: Request) -> dict[str, Any]:
        """Remove the chip sent under `key` (e.g. once the washer is emptied)."""
        _check_notify_token(request)
        _ensure_ready()
        try:
            await service.delete_notice(key=key)
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": "ok"}

    @router.get("/notices")
    async def list_notices(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        _ensure_ready()
        return {"notices": await service.notices()}

    @router.delete("/notices/{notice_id}")
    async def dismiss_notice(
        notice_id: int, identity: ApiIdentity = Depends(require_permission(PERM_WRITE))
    ) -> dict[str, Any]:
        """Tapped away on a tablet: gone on every tablet."""
        _ensure_ready()
        try:
            await service.delete_notice(notice_id=notice_id)
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": "ok"}

    # ── Tablets ──────────────────────────────────────────────────────────────

    @router.get("/tablets")
    async def list_tablets(identity: ApiIdentity = Depends(require_permission(PERM_READ))) -> dict[str, Any]:
        _ensure_ready()
        return {"tablets": await asyncio.to_thread(repository.list_tablets)}

    @router.put("/tablets/{client_id}")
    async def put_tablet(
        client_id: str, payload: TabletPayload, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> dict[str, Any]:
        """Register a tablet or change its room and tile order."""
        _ensure_ready()
        try:
            tablet = await service.save_tablet(
                client_id, name=payload.name, room=payload.room, tile_order=payload.tile_order
            )
        except NotConfigured as exc:
            raise _not_configured(exc) from exc
        except repository.Invalid as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"tablet": tablet}

    @router.delete("/tablets/{client_id}")
    async def delete_tablet(
        client_id: str, identity: ApiIdentity = Depends(require_permission(PERM_MANAGE))
    ) -> dict[str, Any]:
        _ensure_ready()
        try:
            await service.remove_tablet(client_id)
        except repository.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": "ok"}

    return router
