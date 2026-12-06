"""Home Assistant WebSocket client.

One connection per core instance, opened only while a tablet is connected.
It authenticates with a long-lived access token, subscribes with
``subscribe_entities`` to exactly the entity ids of the dashboard (never the
whole instance), and sends service calls over the same socket.

Entity subscriptions are grouped into named *scopes* — ``home`` for the start
screen and ``room:<id>`` while a room popup is open — so a popup adds its
entities without resubscribing the rest.

Reconnect: exponential backoff with jitter. Home Assistant sends the full
state again after a new subscription, so the cache heals itself. A rejected
token is the one error that is *not* retried: repeated bad logins get the
core's address banned by Home Assistant (``ip_ban_enabled``), so the client
waits for a settings change instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import ssl
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

log = logging.getLogger("Plugin:WallDashboard:HA")

# (scope, added, changed, removed, initial) — in Home Assistant's compressed form.
StatesCallback = Callable[[str, Mapping[str, Any], Mapping[str, Any], list[str], bool], None]
StatusCallback = Callable[["BackendStatus"], None]
Connector = Callable[[str], Awaitable[Any]]

COMMAND_TIMEOUT = 10.0
MAX_MESSAGE_BYTES = 4 * 1024 * 1024
BACKOFF_START = 1.0
BACKOFF_MAX = 60.0


class BackendError(Exception):
    """The backend could not run a command (offline, timeout, HA said no)."""


class AuthFailed(Exception):
    """Home Assistant rejected the access token."""


class BackendStatus:
    """What the tablets are told about the link to Home Assistant."""

    __slots__ = ("error", "phase")

    # idle | connecting | connected | reconnecting | auth_failed | not_configured | demo
    def __init__(self, phase: str = "idle", error: str | None = None) -> None:
        self.phase = phase
        self.error = error

    @property
    def connected(self) -> bool:
        return self.phase in ("connected", "demo")

    def to_dict(self) -> dict[str, Any]:
        return {"phase": self.phase, "connected": self.connected, "error": self.error}


def websocket_url(base_url: str) -> str:
    """``https://ha.example:8123`` → ``wss://ha.example:8123/api/websocket``."""
    url = base_url.strip().rstrip("/")
    if url.startswith("https://"):
        url = "wss://" + url[len("https://") :]
    elif url.startswith("http://"):
        url = "ws://" + url[len("http://") :]
    elif not url.startswith(("ws://", "wss://")):
        raise ValueError("Home Assistant URL must start with http://, https://, ws:// or wss://")
    return url if url.endswith("/api/websocket") else url + "/api/websocket"


def _safe_error(exc: BaseException) -> str:
    """An error text for status displays: the class and a short message, never
    a URL with credentials or a token."""
    text = str(exc).strip().splitlines()[0][:160] if str(exc).strip() else ""
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


class HAClient:
    def __init__(
        self,
        url: str,
        token: str,
        *,
        on_states: StatesCallback,
        on_status: StatusCallback,
        verify_tls: bool = True,
        connector: Connector | None = None,
        backoff_start: float = BACKOFF_START,
        backoff_max: float = BACKOFF_MAX,
    ) -> None:
        self._url = websocket_url(url)
        self._token = token
        self._on_states = on_states
        self._on_status = on_status
        self._verify_tls = verify_tls
        self._connector = connector or self._default_connector
        self._backoff_start = backoff_start
        self._backoff_max = backoff_max

        self.status = BackendStatus("idle")
        self._scopes: dict[str, frozenset[str]] = {}
        self._subscriptions: dict[int, str] = {}  # command id → scope
        self._scope_ids: dict[str, int] = {}  # scope → command id
        self._awaiting_initial: set[int] = set()
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._next_id = 0
        self._ws: Any = None
        self._task: asyncio.Task[None] | None = None
        self._stopping = False

    # ── Lifecycle ────────────────────────────────────────────────────────────

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._stopping = False
            self._task = asyncio.create_task(self._run(), name="wall_dashboard:ha_client")

    async def stop(self) -> None:
        self._stopping = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._set_status("idle")

    def _set_status(self, phase: str, error: str | None = None) -> None:
        if self.status.phase == phase and self.status.error == error:
            return
        self.status = BackendStatus(phase, error)
        try:
            self._on_status(self.status)
        except Exception:  # a status listener must never take the link down
            log.exception("HA: status callback failed")

    async def _default_connector(self, url: str) -> Any:
        import websockets  # vendored dependency; imported late so tests need not have it

        context: ssl.SSLContext | None = None
        if url.startswith("wss://") and not self._verify_tls:
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        kwargs: dict[str, Any] = {
            "max_size": MAX_MESSAGE_BYTES,
            "ping_interval": 20,
            "ping_timeout": 20,
            "open_timeout": 10,
            "close_timeout": 5,
        }
        if context is not None:
            kwargs["ssl"] = context
        return await websockets.connect(url, **kwargs)

    async def _run(self) -> None:
        delay = self._backoff_start
        first = True
        while not self._stopping:
            self._set_status("connecting" if first else "reconnecting", None if first else self.status.error)
            first = False
            try:
                ws = await self._connector(self._url)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._set_status("reconnecting", _safe_error(exc))
            else:
                try:
                    await self._session(ws)
                    delay = self._backoff_start  # a session that got through resets the backoff
                    self._set_status("reconnecting", "connection closed")
                except asyncio.CancelledError:
                    raise
                except AuthFailed as exc:
                    log.error("HA: access token rejected — not retrying until the settings change")
                    self._set_status("auth_failed", str(exc))
                    return
                except Exception as exc:
                    self._set_status("reconnecting", _safe_error(exc))
                finally:
                    self._drop_session()
                    with contextlib.suppress(Exception):
                        await ws.close()
            if self._stopping:
                return
            await asyncio.sleep(delay * (0.5 + random.random() / 2))
            delay = min(delay * 2, self._backoff_max)

    def _drop_session(self) -> None:
        self._ws = None
        self._subscriptions.clear()
        self._scope_ids.clear()
        self._awaiting_initial.clear()
        pending, self._pending = self._pending, {}
        for future in pending.values():
            if not future.done():
                future.set_exception(BackendError("connection to Home Assistant lost"))

    # ── Session ──────────────────────────────────────────────────────────────

    async def _session(self, ws: Any) -> None:
        hello = json.loads(await asyncio.wait_for(ws.recv(), COMMAND_TIMEOUT))
        if hello.get("type") != "auth_required":
            raise BackendError(f"unexpected greeting '{hello.get('type')}'")
        await ws.send(json.dumps({"type": "auth", "access_token": self._token}))
        answer = json.loads(await asyncio.wait_for(ws.recv(), COMMAND_TIMEOUT))
        if answer.get("type") == "auth_invalid":
            raise AuthFailed("Home Assistant rejected the access token")
        if answer.get("type") != "auth_ok":
            raise BackendError(f"unexpected auth reply '{answer.get('type')}'")

        self._ws = ws
        self._next_id = 0
        self._set_status("connected")
        # Subscriptions wait for results the read loop below delivers, so they
        # run beside it instead of in front of it.
        subscribe = asyncio.create_task(self._subscribe_all(), name="wall_dashboard:ha_subscribe")
        try:
            async for raw in ws:
                self._handle(json.loads(raw))
        finally:
            subscribe.cancel()

    async def _subscribe_all(self) -> None:
        for scope in list(self._scopes):
            try:
                await self._subscribe(scope)
            except BackendError as exc:
                log.warning(f"HA: subscribing scope '{scope}' failed — {exc}")

    def _handle(self, message: Any) -> None:
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        command_id = message.get("id")
        if kind == "event" and command_id in self._subscriptions:
            event = message.get("event") or {}
            initial = command_id in self._awaiting_initial
            self._awaiting_initial.discard(command_id)
            try:
                self._on_states(
                    self._subscriptions[command_id],
                    event.get("a") or {},
                    event.get("c") or {},
                    list(event.get("r") or ()),
                    initial,
                )
            except Exception:
                log.exception("HA: state callback failed")
        elif kind in ("result", "pong") and isinstance(command_id, int):
            future = self._pending.pop(command_id, None)
            if future is None or future.done():
                return
            if kind == "pong" or message.get("success"):
                future.set_result(message.get("result"))
            else:
                error = message.get("error") or {}
                future.set_exception(BackendError(str(error.get("message") or error.get("code") or "command failed")))

    async def _command(self, payload: dict[str, Any], command_id: int | None = None) -> Any:
        ws = self._ws
        if ws is None:
            raise BackendError("Home Assistant is not connected")
        if command_id is None:
            self._next_id += 1
            command_id = self._next_id
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[command_id] = future
        try:
            await ws.send(json.dumps({"id": command_id, **payload}))
            return await asyncio.wait_for(future, COMMAND_TIMEOUT)
        except TimeoutError as exc:
            raise BackendError("Home Assistant did not answer in time") from exc
        finally:
            self._pending.pop(command_id, None)

    # ── Scopes ───────────────────────────────────────────────────────────────

    async def _subscribe(self, scope: str) -> None:
        entity_ids = self._scopes.get(scope)
        if not entity_ids or self._ws is None or scope in self._scope_ids:
            return
        self._next_id += 1
        command_id = self._next_id
        # Registered before sending: the first event may follow the result
        # without the loop yielding to us in between.
        self._subscriptions[command_id] = scope
        self._scope_ids[scope] = command_id
        self._awaiting_initial.add(command_id)
        try:
            await self._command({"type": "subscribe_entities", "entity_ids": sorted(entity_ids)}, command_id)
        except BackendError:
            self._subscriptions.pop(command_id, None)
            self._awaiting_initial.discard(command_id)
            if self._scope_ids.get(scope) == command_id:
                del self._scope_ids[scope]
            raise

    async def add_scope(self, scope: str, entity_ids: frozenset[str]) -> None:
        """Subscribe a named set of entities (replaces a scope of that name)."""
        if self._scopes.get(scope) == entity_ids:
            return
        if scope in self._scopes:
            await self.remove_scope(scope)
        self._scopes[scope] = entity_ids
        if self._ws is not None:
            try:
                await self._subscribe(scope)
            except BackendError as exc:
                log.warning(f"HA: subscribing scope '{scope}' failed — {exc}")

    async def remove_scope(self, scope: str) -> None:
        self._scopes.pop(scope, None)
        command_id = self._scope_ids.pop(scope, None)
        if command_id is None:
            return
        self._subscriptions.pop(command_id, None)
        self._awaiting_initial.discard(command_id)
        if self._ws is not None:
            try:
                await self._command({"type": "unsubscribe_events", "subscription": command_id})
            except BackendError:
                pass  # the socket is going away; the subscription dies with it

    # ── Commands ─────────────────────────────────────────────────────────────

    async def call_service(
        self,
        domain: str,
        service: str,
        data: Mapping[str, Any] | None = None,
        *,
        entity_id: str | None = None,
        return_response: bool = False,
    ) -> Any:
        payload: dict[str, Any] = {
            "type": "call_service",
            "domain": domain,
            "service": service,
            "service_data": dict(data or {}),
        }
        if entity_id:
            payload["target"] = {"entity_id": entity_id}
        if return_response:
            payload["return_response"] = True
        result = await self._command(payload)
        if return_response and isinstance(result, dict):
            return result.get("response")
        return result
