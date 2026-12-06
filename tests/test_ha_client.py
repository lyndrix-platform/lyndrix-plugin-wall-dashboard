"""Home Assistant WebSocket client against a scripted socket — no network."""

import asyncio
import json

import pytest

from app.logic.ha_client import BackendError, HAClient, websocket_url


class FakeSocket:
    """Plays the server side: the test feeds frames and reads what was sent."""

    def __init__(self, auth_reply="auth_ok"):
        self.incoming: asyncio.Queue = asyncio.Queue()
        self.sent: list = []
        self.closed = False
        self._auth_reply = auth_reply
        self.incoming.put_nowait({"type": "auth_required", "ha_version": "2026.1.0"})

    async def recv(self):
        frame = await self.incoming.get()
        if frame is None:
            raise ConnectionError("socket closed")
        return json.dumps(frame)

    def __aiter__(self):
        return self

    async def __anext__(self):
        frame = await self.incoming.get()
        if frame is None:
            raise StopAsyncIteration
        return json.dumps(frame)

    async def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        if message["type"] == "auth":
            self.incoming.put_nowait({"type": self._auth_reply})
        elif message["type"] in ("subscribe_entities", "unsubscribe_events"):
            self.incoming.put_nowait({"id": message["id"], "type": "result", "success": True, "result": None})

    async def close(self):
        self.closed = True

    def feed(self, frame):
        self.incoming.put_nowait(frame)

    def commands(self, kind):
        return [m for m in self.sent if m["type"] == kind]


class Harness:
    def __init__(self, sockets, **kwargs):
        self.sockets = list(sockets)
        self.urls: list = []
        self.states: list = []
        self.phases: list = []
        self.client = HAClient(
            "https://ha.example:8123",
            "token-value",
            on_states=lambda *args: self.states.append(args),
            on_status=lambda status: self.phases.append(status.phase),
            connector=self._connect,
            backoff_start=0.01,
            backoff_max=0.02,
            **kwargs,
        )

    async def _connect(self, url):
        self.urls.append(url)
        if not self.sockets:
            raise ConnectionRefusedError("no route to host")
        return self.sockets.pop(0)


async def settle(times=5):
    for _ in range(times):
        await asyncio.sleep(0.01)


def test_websocket_url_forms():
    assert websocket_url("https://ha.example:8123") == "wss://ha.example:8123/api/websocket"
    assert websocket_url("http://ha.example:8123/") == "ws://ha.example:8123/api/websocket"
    assert websocket_url("wss://ha.example/api/websocket") == "wss://ha.example/api/websocket"
    with pytest.raises(ValueError):
        websocket_url("ha.example:8123")


def test_auth_then_subscribe_with_entity_filter():
    async def scenario():
        socket = FakeSocket()
        harness = Harness([socket])
        await harness.client.add_scope("home", frozenset({"light.b", "light.a"}))
        await harness.client.start()
        await settle()
        await harness.client.stop()
        return harness, socket

    harness, socket = asyncio.run(scenario())
    assert harness.urls == ["wss://ha.example:8123/api/websocket"]
    assert socket.sent[0] == {"type": "auth", "access_token": "token-value"}
    subscribe = socket.commands("subscribe_entities")
    assert len(subscribe) == 1
    # Only the configured entities — never an unfiltered subscription.
    assert subscribe[0]["entity_ids"] == ["light.a", "light.b"]
    assert harness.phases[:2] == ["connecting", "connected"]


def test_events_reach_the_callback_with_their_scope():
    async def scenario():
        socket = FakeSocket()
        harness = Harness([socket])
        await harness.client.add_scope("home", frozenset({"light.a"}))
        await harness.client.start()
        await settle()
        command_id = socket.commands("subscribe_entities")[0]["id"]
        socket.feed({"id": command_id, "type": "event", "event": {"a": {"light.a": {"s": "on", "lc": 1}}}})
        socket.feed(
            {"id": command_id, "type": "event", "event": {"c": {"light.a": {"+": {"s": "off"}}}, "r": ["light.gone"]}}
        )
        socket.feed({"id": 999, "type": "event", "event": {"a": {"light.x": {"s": "on"}}}})
        await settle()
        await harness.client.stop()
        return harness

    harness = asyncio.run(scenario())
    assert harness.states == [
        ("home", {"light.a": {"s": "on", "lc": 1}}, {}, [], True),
        ("home", {}, {"light.a": {"+": {"s": "off"}}}, ["light.gone"], False),
    ]


def test_scope_added_while_connected_subscribes_at_once_and_can_be_removed():
    async def scenario():
        socket = FakeSocket()
        harness = Harness([socket])
        await harness.client.start()
        await settle()
        await harness.client.add_scope("room:kitchen", frozenset({"light.kitchen_worktop"}))
        command_id = socket.commands("subscribe_entities")[0]["id"]
        await harness.client.remove_scope("room:kitchen")
        socket.feed({"id": command_id, "type": "event", "event": {"a": {"light.kitchen_worktop": {"s": "on"}}}})
        await settle()
        await harness.client.stop()
        return harness, socket, command_id

    harness, socket, command_id = asyncio.run(scenario())
    assert socket.commands("unsubscribe_events") == [
        {"id": command_id + 1, "type": "unsubscribe_events", "subscription": command_id}
    ]
    assert harness.states == [], "events of a removed scope are ignored"


def test_rejected_token_is_not_retried():
    async def scenario():
        harness = Harness([FakeSocket(auth_reply="auth_invalid"), FakeSocket()])
        await harness.client.start()
        await settle(10)
        phase = harness.client.status.phase
        attempts = len(harness.urls)
        await harness.client.stop()
        return phase, attempts

    phase, attempts = asyncio.run(scenario())
    assert phase == "auth_failed"
    assert attempts == 1, "a second login attempt could get the core banned by Home Assistant"


def test_reconnect_resubscribes_every_scope():
    async def scenario():
        first, second = FakeSocket(), FakeSocket()
        harness = Harness([first, second])
        await harness.client.add_scope("home", frozenset({"light.a"}))
        await harness.client.add_scope("room:kitchen", frozenset({"light.k"}))
        await harness.client.start()
        await settle()
        first.feed(None)  # the server goes away
        await settle(15)
        await harness.client.stop()
        return harness, first, second

    harness, first, second = asyncio.run(scenario())
    assert first.closed
    assert [c["entity_ids"] for c in second.commands("subscribe_entities")] == [["light.a"], ["light.k"]]
    assert "reconnecting" in harness.phases and harness.phases.count("connected") == 2


def test_unreachable_server_keeps_trying_and_says_why():
    async def scenario():
        harness = Harness([])
        await harness.client.start()
        await settle(10)
        status = harness.client.status
        attempts = len(harness.urls)
        await harness.client.stop()
        return status, attempts

    status, attempts = asyncio.run(scenario())
    assert status.phase == "reconnecting" and not status.connected
    assert "ConnectionRefusedError" in status.error
    assert attempts >= 2


def test_call_service_sends_target_and_returns_the_response():
    async def scenario():
        socket = FakeSocket()
        harness = Harness([socket])
        await harness.client.start()
        await settle()

        async def answer():
            while not socket.commands("call_service"):
                await asyncio.sleep(0.005)
            command = socket.commands("call_service")[-1]
            socket.feed(
                {
                    "id": command["id"],
                    "type": "result",
                    "success": True,
                    "result": {"context": {}, "response": {"todo.family": {"items": []}}},
                }
            )

        answering = asyncio.create_task(answer())
        response = await harness.client.call_service(
            "todo", "get_items", {"status": ["needs_action"]}, entity_id="todo.family", return_response=True
        )
        await answering
        await harness.client.stop()
        return socket, response

    socket, response = asyncio.run(scenario())
    command = socket.commands("call_service")[0]
    assert command["domain"] == "todo" and command["service"] == "get_items"
    assert command["target"] == {"entity_id": "todo.family"}
    assert command["return_response"] is True
    assert response == {"todo.family": {"items": []}}


def test_call_service_error_and_offline():
    async def scenario():
        socket = FakeSocket()
        harness = Harness([socket])
        with pytest.raises(BackendError, match="not connected"):
            await harness.client.call_service("light", "turn_on", entity_id="light.a")
        await harness.client.start()
        await settle()

        async def answer():
            while not socket.commands("call_service"):
                await asyncio.sleep(0.005)
            command = socket.commands("call_service")[-1]
            socket.feed(
                {
                    "id": command["id"],
                    "type": "result",
                    "success": False,
                    "error": {"code": "not_found", "message": "Service light.turn_on not found"},
                }
            )

        answering = asyncio.create_task(answer())
        with pytest.raises(BackendError, match="not found"):
            await harness.client.call_service("light", "turn_on", entity_id="light.a")
        await answering
        await harness.client.stop()

    asyncio.run(scenario())


def test_status_error_never_contains_the_token():
    async def scenario():
        harness = Harness([])
        await harness.client.start()
        await settle()
        error = harness.client.status.error
        await harness.client.stop()
        return error

    assert "token-value" not in (asyncio.run(scenario()) or "")
