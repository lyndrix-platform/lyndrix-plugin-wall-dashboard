"""The wall dashboard service — the one object the API and the entrypoint use.

It owns the validated configuration, the entity cache, the stream hub and the
link to Home Assistant, and it decides when that link exists at all: the
WebSocket is opened when the first tablet connects and closed sixty seconds
after the last one left. A core instance with no tablet behind it holds no
connection.

Cluster: every instance runs this service for the tablets the load balancer
sent it. Configuration, tablets and timers live in the shared database; a
change is announced on the bus (``cluster=True``) and each instance reloads or
re-broadcasts for its own tablets. Nothing here is state another instance
needs.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC
from typing import Any

from ..model.config import ActionRule, ConfigError, DashboardConfig, parse_config
from . import repository
from .actions import ActionDenied, authorize
from .demo import DemoBackend
from .ha_client import BackendError, BackendStatus, HAClient
from .jarvis import JarvisConfig
from .state import StateStore
from .stream import StreamHub, Subscriber
from .tickets import TicketSigner

try:  # the platform logger when running in the core, stdlib otherwise (tests)
    from core.api import get_logger

    log = get_logger("Plugin:WallDashboard")
except Exception:  # pragma: no cover - exercised only outside the core
    import logging

    log = logging.getLogger("Plugin:WallDashboard")

CONFIG_CHANGED_TOPIC = "wall_dashboard:config_changed"
TIMERS_CHANGED_TOPIC = "wall_dashboard:timers_changed"

HOME_SCOPE = "home"
IDLE_SECONDS = 60.0
CONNECT_WAIT_SECONDS = 5.0
TASKS_TTL_SECONDS = 60.0
CALENDAR_TTL_SECONDS = 300.0
MAX_ITEMS = 30


class NotConfigured(Exception):
    """No valid dashboard configuration is stored yet."""


@dataclass(frozen=True)
class Settings:
    ha_url: str = ""
    ha_token: str = ""
    verify_tls: bool = True
    demo_mode: bool = False
    jarvis_url: str = ""
    jarvis_tokens: str = field(default="", repr=False)

    @property
    def usable(self) -> bool:
        return self.demo_mode or bool(self.ha_url and self.ha_token)

    def link_key(self) -> tuple[str, str, bool, bool]:
        """The fields the Home Assistant link depends on."""
        return (self.ha_url, self.ha_token, self.verify_tls, self.demo_mode)


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


class WallDashboardService:
    def __init__(self, *, idle_seconds: float = IDLE_SECONDS) -> None:
        self.ctx: Any = None
        self.is_ready = False  # tables exist
        self.settings = Settings()
        self.jarvis = JarvisConfig.from_settings("", "")
        self.config: DashboardConfig | None = None
        self.config_etag: str | None = None
        self.config_errors: list[str] = []
        self.config_meta: dict[str, Any] = {}
        self.rules: dict[str, ActionRule] = {}
        self.store = StateStore()
        self.hub = StreamHub()
        self.tickets = TicketSigner()
        self.backend: Any = None
        self.status = BackendStatus("idle")
        self._idle_seconds = idle_seconds
        self._refs: Counter[str] = Counter()
        self._idle_handle: asyncio.TimerHandle | None = None
        self._initial: dict[str, asyncio.Event] = {}
        self._known: frozenset[str] = frozenset()
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = asyncio.Lock()

    # ── Wiring ───────────────────────────────────────────────────────────────

    def set_context(self, ctx: Any) -> None:
        self.ctx = ctx

    def _emit(self, topic: str, payload: dict[str, Any]) -> None:
        if self.ctx is not None:
            self.ctx.emit(topic, payload, cluster=True)

    async def init_db(self, reason: str = "") -> None:
        """Create the tables and load the stored configuration."""
        from ..model import database

        try:
            await asyncio.to_thread(database.ensure_tables)
            self.is_ready = True
            await self.reload_config()
            log.info(f"Wall Dashboard: database ready ({reason})")
        except Exception as exc:
            self.is_ready = False
            log.error(f"Wall Dashboard: database bootstrap failed — {exc}")

    # ── Settings ─────────────────────────────────────────────────────────────

    def _read_settings(self) -> Settings:
        """Blocking (Vault) — call through ``asyncio.to_thread``."""
        ctx = self.ctx
        if ctx is None:
            return self.settings
        values = ctx.get_all_settings() or {}
        return Settings(
            ha_url=str(values.get("ha_url") or "").strip(),
            ha_token=str(values.get("ha_token") or "").strip(),
            verify_tls=_as_bool(values.get("ha_verify_tls"), True),
            demo_mode=_as_bool(values.get("demo_mode"), False),
            jarvis_url=str(values.get("jarvis_url") or "").strip(),
            jarvis_tokens=str(values.get("jarvis_tokens") or "").strip(),
        )

    async def apply_settings(self) -> None:
        """Re-read the settings and, when they changed, rebuild the link."""
        try:
            new = await asyncio.to_thread(self._read_settings)
        except Exception as exc:
            log.warning(f"Wall Dashboard: settings not readable — {exc}")
            return
        if new == self.settings:
            return
        old, self.settings = self.settings, new
        self.jarvis = JarvisConfig.from_settings(new.jarvis_url, new.jarvis_tokens)
        if self.jarvis.error:
            log.warning(f"Wall Dashboard: Jarvis settings ignored — {self.jarvis.error}")
        if new.link_key() == old.link_key():
            return  # only the Jarvis values changed: the Home Assistant link stays
        log.info("Wall Dashboard: settings changed — rebuilding the Home Assistant link")
        await self._restart_backend()

    # ── Configuration ────────────────────────────────────────────────────────

    def require_config(self) -> DashboardConfig:
        if self.config is None:
            raise NotConfigured("no dashboard configuration stored yet")
        return self.config

    async def reload_config(self) -> None:
        """Load the configuration from the database and apply it."""
        doc = await asyncio.to_thread(repository.load_config_doc)
        if doc is None:
            self.config, self.config_etag, self.config_errors, self.config_meta = None, None, [], {}
            self.rules, self._known = {}, frozenset()
            return
        self.config_meta = {"updated_at": doc["updated_at"], "updated_by": doc["updated_by"]}
        try:
            config = parse_config(doc["yaml"])
        except ConfigError as exc:
            # Stored by an older version or edited behind our back: keep running
            # on the previous good configuration and say so.
            self.config_errors = exc.errors
            log.error(f"Wall Dashboard: stored configuration is invalid — {exc}")
            return
        await self._apply_config(config)

    async def _apply_config(self, config: DashboardConfig) -> None:
        self.config = config
        self.config_etag = config.etag()
        self.config_errors = []
        self.rules = config.action_rules()
        known = set(config.home_entities())
        for room in config.rooms:
            known |= config.room_entities(room.id)
        self._known = frozenset(known)
        self.store.configure(config.extra_attributes())
        self._cache.clear()
        self._refresh_streams()
        if self.backend is not None:
            # Entity sets may have changed: resubscribe what is in use.
            for scope in list(self._refs):
                ids = self._scope_entities(scope)
                if ids:
                    await self.backend.add_scope(scope, ids)
                else:
                    await self.backend.remove_scope(scope)

    def _refresh_streams(self) -> None:
        """Streams that stay open across a configuration change watch what the
        new configuration shows: each gets the new entity set and, once the
        handler reads the marker, a fresh snapshot. Without this a tablet keeps
        filtering on the entities of the configuration it connected under."""
        for subscriber in self.hub.subscribers:
            scope = f"room:{subscriber.room}" if subscriber.room else HOME_SCOPE
            entity_ids = self._scope_entities(scope)
            if entity_ids != subscriber.entity_ids:
                subscriber.entity_ids = entity_ids
                subscriber.reset()
                subscriber.offer(("resync", None))

    async def save_config(self, yaml_text: str, username: str) -> DashboardConfig:
        """Validate, store and apply a new configuration; tell the peers."""
        config = parse_config(yaml_text)  # raises ConfigError
        await asyncio.to_thread(repository.save_config_doc, yaml_text, config.etag(), username)
        self.config_meta = {"updated_by": username}
        await self._apply_config(config)
        log.info(f"Wall Dashboard: configuration saved by {username} (etag {self.config_etag})")
        self._emit(CONFIG_CHANGED_TOPIC, {"etag": self.config_etag})
        if self.ctx is None:
            self.announce_config()
        return config

    def announce_config(self) -> None:
        """Tell this instance's tablets to fetch the configuration again."""
        self.hub.broadcast("config", {"etag": self.config_etag})

    async def client_config(self, client_id: str | None) -> dict[str, Any]:
        config = self.require_config()
        tablet = None
        if client_id:
            try:
                repository.check_client_id(client_id)
                tablet = await asyncio.to_thread(repository.get_tablet, client_id)
            except repository.Invalid:
                tablet = None
        view = config.client_view(tablet["tile_order"] if tablet else None)
        view["etag"] = self.config_etag
        view["tablet"] = (
            {"client_id": tablet["client_id"], "name": tablet["name"], "room": tablet["room"]} if tablet else None
        )
        return view

    # ── Backend lifecycle ────────────────────────────────────────────────────

    def _scope_entities(self, scope: str) -> frozenset[str]:
        config = self.config
        if config is None:
            return frozenset()
        if scope == HOME_SCOPE:
            return config.home_entities()
        if scope.startswith("room:"):
            return config.room_entities(scope[5:])
        return frozenset()

    def _build_backend(self) -> Any:
        settings = self.settings
        if settings.demo_mode:
            return DemoBackend(on_states=self._on_states, on_status=self._on_status)
        if settings.ha_url and settings.ha_token:
            return HAClient(
                settings.ha_url,
                settings.ha_token,
                on_states=self._on_states,
                on_status=self._on_status,
                verify_tls=settings.verify_tls,
            )
        return None

    async def _ensure_backend(self) -> bool:
        """Start the backend if there is none. True when it was created here —
        every scope in use is subscribed then."""
        if self.backend is not None:
            return False
        try:
            backend = self._build_backend()
        except ValueError as exc:  # malformed URL
            self._on_status(BackendStatus("not_configured", str(exc)))
            return False
        if backend is None:
            self._on_status(BackendStatus("not_configured"))
            return False
        self.backend = backend
        await backend.start()
        for scope in list(self._refs):
            await self._add_scope(scope)
        return True

    async def _add_scope(self, scope: str) -> None:
        ids = self._scope_entities(scope)
        if ids and self.backend is not None:
            # The event must exist before the backend can deliver the first state.
            self._initial.setdefault(scope, asyncio.Event())
            await self.backend.add_scope(scope, ids)

    async def _stop_backend(self) -> None:
        backend, self.backend = self.backend, None
        if backend is not None:
            await backend.stop()
        self.store.clear()
        self._initial.clear()
        self._cache.clear()

    async def _restart_backend(self) -> None:
        async with self._lock:
            await self._stop_backend()
            if self._refs:
                await self._ensure_backend()

    async def acquire(self, scope: str) -> None:
        """A tablet (or a one-off request) needs ``scope``."""
        async with self._lock:
            if self._idle_handle is not None:
                self._idle_handle.cancel()
                self._idle_handle = None
            self._refs[scope] += 1
            first = self._refs[scope] == 1
            created = await self._ensure_backend()
            if first and not created:
                await self._add_scope(scope)

    async def release(self, scope: str) -> None:
        async with self._lock:
            self._refs[scope] -= 1
            if self._refs[scope] <= 0:
                del self._refs[scope]
                if scope != HOME_SCOPE and self.backend is not None:
                    self._initial.pop(scope, None)
                    await self.backend.remove_scope(scope)
            if not self._refs and self.backend is not None and self._idle_handle is None:
                loop = asyncio.get_running_loop()
                self._idle_handle = loop.call_later(self._idle_seconds, self._idle_expired)

    def _idle_expired(self) -> None:
        self._idle_handle = None
        if not self._refs:
            asyncio.get_running_loop().create_task(self._idle_stop(), name="wall_dashboard:idle_stop")

    async def _idle_stop(self) -> None:
        async with self._lock:
            if not self._refs:
                log.info("Wall Dashboard: no tablet connected — closing the Home Assistant link")
                await self._stop_backend()

    @asynccontextmanager
    async def link(self) -> AsyncIterator[Any]:
        """Hold the link for one request (an action without an open stream)."""
        await self.acquire(HOME_SCOPE)
        try:
            deadline = time.monotonic() + CONNECT_WAIT_SECONDS
            while self.backend is not None and not self.status.connected and time.monotonic() < deadline:
                if self.status.phase in ("auth_failed", "not_configured"):
                    break
                await asyncio.sleep(0.05)
            if self.backend is None or not self.status.connected:
                raise BackendError(self._offline_reason())
            yield self.backend
        finally:
            await self.release(HOME_SCOPE)

    def _offline_reason(self) -> str:
        phase = self.status.phase
        if phase == "not_configured":
            return "Home Assistant is not configured (URL and token in the plugin settings)"
        if phase == "auth_failed":
            return "Home Assistant rejected the access token"
        return "Home Assistant is not reachable"

    async def shutdown(self) -> None:
        if self._idle_handle is not None:
            self._idle_handle.cancel()
            self._idle_handle = None
        async with self._lock:
            await self._stop_backend()

    # ── Backend callbacks (event loop) ───────────────────────────────────────

    def _on_status(self, status: BackendStatus) -> None:
        self.status = status
        self.hub.broadcast("status", status.to_dict())

    def _on_states(
        self, scope: str, added: Mapping[str, Any], changed: Mapping[str, Any], removed: list[str], initial: bool
    ) -> None:
        known = self._known
        for entity_id, compressed in added.items():
            if entity_id in known and isinstance(compressed, dict):
                delta = self.store.set_full(entity_id, compressed)
                if delta is not None:
                    self.hub.publish(entity_id, delta)
        for entity_id, diff in changed.items():
            if entity_id in known and isinstance(diff, dict):
                delta = self.store.apply_diff(entity_id, diff.get("+"), diff.get("-"))
                if delta is not None:
                    self.hub.publish(entity_id, delta)
        for entity_id in removed:
            if self.store.remove(entity_id):
                self.hub.publish(entity_id, None)
        if initial:
            # Entities Home Assistant did not report no longer exist there.
            for entity_id in self._scope_entities(scope) - set(added):
                if self.store.remove(entity_id):
                    self.hub.publish(entity_id, None)
            event = self._initial.get(scope)
            if event is not None:
                event.set()

    # ── Streams ──────────────────────────────────────────────────────────────

    async def open_stream(self, room: str | None, client_id: str | None) -> Subscriber:
        config = self.require_config()
        if room is not None and config.room(room) is None:
            raise repository.NotFound(f"room '{room}' is not in the dashboard configuration")
        scope = f"room:{room}" if room else HOME_SCOPE
        subscriber = self.hub.subscribe(self._scope_entities(scope), room=room, client_id=client_id)
        try:
            await self.acquire(scope)
        except BaseException:
            self.hub.unsubscribe(subscriber)
            raise
        if client_id and room is None:
            try:
                await asyncio.to_thread(repository.touch_tablet, client_id)
            except Exception as exc:  # last-seen is a nicety
                log.debug(f"Wall Dashboard: last-seen not recorded — {exc}")
        return subscriber

    async def close_stream(self, subscriber: Subscriber) -> None:
        self.hub.unsubscribe(subscriber)
        await self.release(f"room:{subscriber.room}" if subscriber.room else HOME_SCOPE)

    async def wait_initial(self, subscriber: Subscriber, timeout: float = CONNECT_WAIT_SECONDS) -> None:
        """Wait (briefly) until Home Assistant delivered the scope's first state."""
        scope = f"room:{subscriber.room}" if subscriber.room else HOME_SCOPE
        event = self._initial.get(scope)
        if event is None or event.is_set() or not subscriber.entity_ids:
            return
        try:
            await asyncio.wait_for(event.wait(), timeout)
        except TimeoutError:
            pass

    def snapshot(self, entity_ids: frozenset[str]) -> dict[str, Any]:
        return {
            "now": int(time.time()),
            "etag": self.config_etag,
            "status": self.status.to_dict(),
            "entities": self.store.snapshot(entity_ids),
        }

    # ── Actions ──────────────────────────────────────────────────────────────

    async def perform_action(
        self, entity_id: Any, action: Any, data: Mapping[str, Any] | None, *, confirmed: bool, username: str
    ) -> dict[str, Any]:
        self.require_config()
        try:
            call = authorize(self.rules, entity_id, action, data, confirmed=confirmed)
        except ActionDenied as exc:
            log.warning(f"Wall Dashboard: action refused for {username} — {exc.code}: {exc}")
            raise
        async with self.link() as backend:
            await backend.call_service(call.domain, call.service, call.data, entity_id=call.entity_id)
        log.info(f"Wall Dashboard: {call.domain}.{call.service} on {call.entity_id} by {username}")
        return {"ok": True, "entity_id": call.entity_id, "action": call.service}

    # ── Tasks and calendar (read-only service calls, cached) ─────────────────

    async def _cached(self, key: str, ttl: float, producer: Any) -> Any:
        hit = self._cache.get(key)
        if hit is not None and time.monotonic() - hit[0] < ttl:
            return hit[1]
        value = await producer()
        self._cache[key] = (time.monotonic(), value)
        return value

    async def tasks(self) -> dict[str, Any]:
        config = self.require_config()

        async def _load() -> dict[str, Any]:
            lists = []
            async with self.link() as backend:
                for task_list in config.tasks.lists:
                    entry: dict[str, Any] = {"id": task_list.id, "label": task_list.label, "items": [], "count": 0}
                    try:
                        response = await backend.call_service(
                            "todo",
                            "get_items",
                            {"status": ["needs_action"]},
                            entity_id=task_list.entity,
                            return_response=True,
                        )
                        items = ((response or {}).get(task_list.entity) or {}).get("items") or []
                        entry["count"] = len(items)
                        entry["items"] = [
                            {"summary": str(item.get("summary") or "")[:120], "due": item.get("due")}
                            for item in items[:MAX_ITEMS]
                            if isinstance(item, dict)
                        ]
                    except BackendError as exc:
                        entry["error"] = str(exc)[:160]
                    lists.append(entry)
            return {"lists": lists}

        if not config.tasks.lists:
            return {"lists": []}
        return await self._cached("tasks", TASKS_TTL_SECONDS, _load)

    async def calendar(self) -> dict[str, Any]:
        from datetime import datetime, timedelta

        config = self.require_config()
        card = config.strip.calendar

        async def _load() -> dict[str, Any]:
            assert card is not None
            start = datetime.now(UTC).replace(microsecond=0)
            window = {
                "start_date_time": start.isoformat(),
                "end_date_time": (start + timedelta(days=card.days)).isoformat(),
            }
            events: list[dict[str, Any]] = []
            errors: list[str] = []
            async with self.link() as backend:
                for entity in card.entities:
                    try:
                        response = await backend.call_service(
                            "calendar", "get_events", window, entity_id=entity, return_response=True
                        )
                    except BackendError as exc:
                        errors.append(str(exc)[:160])
                        continue
                    for event in ((response or {}).get(entity) or {}).get("events") or []:
                        if isinstance(event, dict) and event.get("start"):
                            start_text = str(event["start"])
                            events.append(
                                {
                                    "summary": str(event.get("summary") or "")[:120],
                                    "start": start_text,
                                    "end": str(event.get("end") or "") or None,
                                    "all_day": "T" not in start_text,
                                }
                            )
            # The same appointment often sits in two calendars (a shared family
            # calendar and a personal one): show it once.
            unique = {(item["start"], item["summary"]): item for item in events}
            ordered = sorted(unique.values(), key=lambda item: item["start"])
            return {"events": ordered[:MAX_ITEMS], "errors": errors}

        if card is None or not card.entities:
            return {"events": [], "errors": []}
        return await self._cached("calendar", CALENDAR_TTL_SECONDS, _load)

    # ── Tablets ──────────────────────────────────────────────────────────────

    async def save_tablet(
        self, client_id: str, *, name: str, room: str | None, tile_order: list[str]
    ) -> dict[str, Any]:
        config = self.require_config()
        if room is not None and config.room(room) is None:
            raise repository.Invalid(f"room '{room}' is not in the dashboard configuration")
        known = set(config.client_view()["tiles"]) | {r.id for r in config.rooms} | {"all_lights", "covers"}
        unknown = [tile for tile in tile_order if tile not in known]
        if unknown:
            raise repository.Invalid(f"unknown tile(s): {', '.join(unknown)}")
        if len(set(tile_order)) != len(tile_order) or len(tile_order) > 12:
            raise repository.Invalid("tile order: at most 12 tiles, each once")
        tablet = await asyncio.to_thread(
            repository.upsert_tablet, client_id, name=name, room=room, tile_order=tile_order
        )
        self._emit(CONFIG_CHANGED_TOPIC, {"etag": self.config_etag, "tablet": client_id})
        if self.ctx is None:
            self.announce_config()
        return tablet

    async def remove_tablet(self, client_id: str) -> None:
        await asyncio.to_thread(repository.delete_tablet, client_id)
        self._emit(CONFIG_CHANGED_TOPIC, {"etag": self.config_etag, "tablet": client_id})
        self._emit(TIMERS_CHANGED_TOPIC, {"reason": "tablet_removed"})

    # ── Timers ───────────────────────────────────────────────────────────────

    async def timers(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(repository.list_timers)

    async def start_timer(
        self,
        *,
        label: str,
        seconds: int,
        client_id: str | None,
        room: str | None,
        username: str,
        source: str = "tablet",
    ) -> dict[str, Any]:
        if room is not None and (self.config is None or self.config.room(room) is None):
            raise repository.Invalid(f"room '{room}' is not in the dashboard configuration")
        timer = await asyncio.to_thread(
            repository.create_timer,
            label=label,
            seconds=seconds,
            client_id=client_id,
            room=room,
            created_by=username,
            source=source,
        )
        await self._timers_changed("created", timer["id"])
        return timer

    async def cancel_timer(self, timer_id: int) -> None:
        await asyncio.to_thread(repository.delete_timer, timer_id)
        await self._timers_changed("deleted", timer_id)

    async def _timers_changed(self, reason: str, timer_id: int) -> None:
        if self.ctx is not None:
            # Our own emit comes back through the bus handler, which broadcasts.
            self._emit(TIMERS_CHANGED_TOPIC, {"reason": reason, "id": timer_id})
        else:
            await self.broadcast_timers()

    async def broadcast_timers(self) -> None:
        """Send the current timer list to this instance's home-screen tablets."""
        if not len(self.hub):
            return
        try:
            timers = await self.timers()
        except Exception as exc:
            log.warning(f"Wall Dashboard: timers not readable — {exc}")
            return
        self.hub.broadcast("timers", {"now": int(time.time()), "timers": timers})

    # ── Status / health ──────────────────────────────────────────────────────

    def status_view(self) -> dict[str, Any]:
        return {
            "ready": self.is_ready,
            "configured": self.config is not None,
            "config_etag": self.config_etag,
            "config_errors": list(self.config_errors),
            "settings": {
                "ha_url_set": bool(self.settings.ha_url),
                "ha_token_set": bool(self.settings.ha_token),
                "demo_mode": self.settings.demo_mode,
            },
            "ha": self.status.to_dict(),
            "jarvis": self.jarvis.status(),
            "streams": len(self.hub),
            "entities_cached": len(self.store),
            "entities_configured": len(self._known),
        }


wall_dashboard_service = WallDashboardService()
