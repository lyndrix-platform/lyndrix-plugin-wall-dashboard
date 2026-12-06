"""Fan-out of state changes to the connected tablets.

Every open SSE connection is a ``Subscriber`` with the set of entities it
cares about. Changes are not pushed one by one: the first change opens a
150 ms window, everything that arrives inside it is merged per entity, and the
window closes with one ``delta`` event per subscriber. A light fading over two
seconds produces a dozen frames instead of a hundred, and a scene that touches
eight lights is one frame.

A tablet that stops reading (asleep, bad Wi-Fi) must not hold memory: when its
queue is full, the queue is dropped and replaced by one ``resync`` marker —
the stream handler then sends a fresh snapshot instead of stale deltas.
"""

from __future__ import annotations

import asyncio
from typing import Any

BATCH_WINDOW_SECONDS = 0.15
MAX_QUEUE = 64

Event = tuple[str, Any]


def merge_delta(pending: dict[str, dict[str, Any] | None], entity_id: str, delta: dict[str, Any] | None) -> None:
    """Fold ``delta`` into the pending frame. Later values win; attribute maps
    are merged key by key; ``None`` (entity removed) replaces everything."""
    if delta is None:
        pending[entity_id] = None
        return
    current = pending.get(entity_id)
    if current is None:
        merged: dict[str, Any] = {key: value for key, value in delta.items() if key != "a"}
        if "a" in delta:
            merged["a"] = dict(delta["a"])
        pending[entity_id] = merged
        return
    for key, value in delta.items():
        if key == "a":
            current.setdefault("a", {}).update(value)
        else:
            current[key] = value


class Subscriber:
    def __init__(
        self,
        entity_ids: frozenset[str],
        *,
        room: str | None = None,
        client_id: str | None = None,
        max_queue: int = MAX_QUEUE,
    ) -> None:
        self.entity_ids = entity_ids
        self.room = room
        self.client_id = client_id
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=max_queue)
        self.pending: dict[str, dict[str, Any] | None] = {}

    def reset(self) -> None:
        """Forget everything not yet sent — a snapshot taken right now covers it."""
        while not self.queue.empty():
            self.queue.get_nowait()
        self.pending.clear()

    def offer(self, event: Event) -> None:
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            self.reset()
            self.queue.put_nowait(("resync", None))


class StreamHub:
    def __init__(self, window: float = BATCH_WINDOW_SECONDS) -> None:
        self.window = window
        self._subscribers: list[Subscriber] = []
        self._timer: asyncio.TimerHandle | None = None

    def __len__(self) -> int:
        return len(self._subscribers)

    @property
    def subscribers(self) -> list[Subscriber]:
        return list(self._subscribers)

    def subscribe(
        self, entity_ids: frozenset[str], *, room: str | None = None, client_id: str | None = None
    ) -> Subscriber:
        subscriber = Subscriber(entity_ids, room=room, client_id=client_id)
        self._subscribers.append(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: Subscriber) -> None:
        if subscriber in self._subscribers:
            self._subscribers.remove(subscriber)
        if not self._subscribers and self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def publish(self, entity_id: str, delta: dict[str, Any] | None) -> None:
        """Queue one entity change for the next frame."""
        touched = False
        for subscriber in self._subscribers:
            if entity_id in subscriber.entity_ids:
                merge_delta(subscriber.pending, entity_id, delta)
                touched = True
        if touched and self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(self.window, self.flush)

    def flush(self) -> None:
        """Close the window: one ``delta`` event per subscriber with changes."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for subscriber in self._subscribers:
            if subscriber.pending:
                frame, subscriber.pending = subscriber.pending, {}
                subscriber.offer(("delta", frame))

    def broadcast(self, event: str, data: Any) -> None:
        """Send a non-entity event (status, timers, config) to everyone at once."""
        for subscriber in self._subscribers:
            subscriber.offer((event, data))
