"""Fan-out: one frame per window, merged per entity, filtered per tablet."""

import asyncio

from app.logic.stream import StreamHub, merge_delta


def drain(subscriber):
    events = []
    while not subscriber.queue.empty():
        events.append(subscriber.queue.get_nowait())
    return events


def test_changes_inside_the_window_become_one_frame():
    async def scenario():
        hub = StreamHub(window=0.05)
        tablet = hub.subscribe(frozenset({"light.a", "light.b"}))
        hub.publish("light.a", {"s": "on", "a": {"brightness": 10}})
        hub.publish("light.a", {"a": {"brightness": 120}})
        hub.publish("light.b", {"s": "off"})
        hub.publish("light.a", {"a": {"brightness": 200, "color_temp_kelvin": 3000}})
        assert tablet.queue.empty(), "nothing leaves before the window closes"
        await asyncio.sleep(0.12)
        return drain(tablet)

    events = asyncio.run(scenario())
    assert events == [
        (
            "delta",
            {
                "light.a": {"s": "on", "a": {"brightness": 200, "color_temp_kelvin": 3000}},
                "light.b": {"s": "off"},
            },
        )
    ]


def test_a_later_change_opens_a_new_window():
    async def scenario():
        hub = StreamHub(window=0.03)
        tablet = hub.subscribe(frozenset({"light.a"}))
        hub.publish("light.a", {"s": "on"})
        await asyncio.sleep(0.08)
        hub.publish("light.a", {"s": "off"})
        await asyncio.sleep(0.08)
        return drain(tablet)

    assert asyncio.run(scenario()) == [("delta", {"light.a": {"s": "on"}}), ("delta", {"light.a": {"s": "off"}})]


def test_each_tablet_gets_only_its_entities():
    async def scenario():
        hub = StreamHub(window=0.02)
        home = hub.subscribe(frozenset({"light.group"}))
        popup = hub.subscribe(frozenset({"light.single"}), room="livingroom")
        hub.publish("light.single", {"s": "on"})
        hub.publish("light.elsewhere", {"s": "on"})
        await asyncio.sleep(0.06)
        return drain(home), drain(popup)

    home_events, popup_events = asyncio.run(scenario())
    assert home_events == []
    assert popup_events == [("delta", {"light.single": {"s": "on"}})]


def test_no_window_is_opened_for_changes_nobody_watches():
    async def scenario():
        hub = StreamHub(window=0.02)
        hub.subscribe(frozenset({"light.a"}))
        hub.publish("light.unwatched", {"s": "on"})
        return hub._timer

    assert asyncio.run(scenario()) is None


def test_removed_entity_is_a_null_delta_and_wins_over_earlier_changes():
    async def scenario():
        hub = StreamHub(window=0.02)
        tablet = hub.subscribe(frozenset({"light.a"}))
        hub.publish("light.a", {"a": {"brightness": 5}})
        hub.publish("light.a", None)
        await asyncio.sleep(0.06)
        return drain(tablet)

    assert asyncio.run(scenario()) == [("delta", {"light.a": None})]


def test_broadcast_is_immediate_and_reaches_everyone():
    async def scenario():
        hub = StreamHub()
        first = hub.subscribe(frozenset())
        second = hub.subscribe(frozenset(), room="kitchen")
        hub.broadcast("status", {"phase": "reconnecting"})
        return drain(first), drain(second)

    first_events, second_events = asyncio.run(scenario())
    assert first_events == second_events == [("status", {"phase": "reconnecting"})]


def test_a_stalled_tablet_is_resynced_instead_of_buffered():
    async def scenario():
        hub = StreamHub()
        tablet = hub.subscribe(frozenset())
        for number in range(tablet.queue.maxsize + 10):
            hub.broadcast("status", {"n": number})
        return drain(tablet)

    events = asyncio.run(scenario())
    # The backlog is gone; one marker asks the stream handler for a snapshot,
    # followed by whatever arrived after the overflow.
    assert events[0] == ("resync", None)
    assert len(events) < 20


def test_unsubscribe_stops_delivery_and_the_timer():
    async def scenario():
        hub = StreamHub(window=0.02)
        tablet = hub.subscribe(frozenset({"light.a"}))
        hub.publish("light.a", {"s": "on"})
        hub.unsubscribe(tablet)
        await asyncio.sleep(0.06)
        return drain(tablet), len(hub), hub._timer

    events, count, timer = asyncio.run(scenario())
    assert events == [] and count == 0 and timer is None


def test_merge_delta_does_not_alias_the_source():
    pending = {}
    source = {"s": "on", "a": {"brightness": 1}}
    merge_delta(pending, "light.a", source)
    merge_delta(pending, "light.a", {"a": {"brightness": 2}})
    assert source == {"s": "on", "a": {"brightness": 1}}
    assert pending["light.a"]["a"]["brightness"] == 2


def test_reset_drops_queue_and_pending():
    async def scenario():
        hub = StreamHub(window=0.02)
        tablet = hub.subscribe(frozenset({"light.a"}))
        hub.broadcast("status", {"phase": "demo"})
        hub.publish("light.a", {"s": "on"})
        tablet.reset()
        await asyncio.sleep(0.06)
        return drain(tablet)

    assert asyncio.run(scenario()) == []
