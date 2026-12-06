"""The service end to end on the demo backend: link lifecycle, stream, actions."""

import asyncio

import pytest

from app.logic import repository
from app.logic.actions import ActionDenied
from app.logic.ha_client import BackendError
from app.logic.service import CONFIG_CHANGED_TOPIC, TIMERS_CHANGED_TOPIC, NotConfigured, WallDashboardService
from app.model.config import ConfigError


async def make_service(example_yaml, ctx=None, *, idle_seconds=60.0, window=0.02):
    service = WallDashboardService(idle_seconds=idle_seconds)
    service.hub.window = window
    if ctx is not None:
        service.set_context(ctx)
    await service.init_db("test")
    await service.apply_settings()
    if example_yaml:
        await service.save_config(example_yaml, "tester")
    return service


async def next_event(subscriber, timeout=1.0):
    return await asyncio.wait_for(subscriber.queue.get(), timeout)


async def events_until(subscriber, name, timeout=1.0):
    while True:
        event, data = await next_event(subscriber, timeout)
        if event == name:
            return data


def test_no_configuration_yet(db, fake_ctx):
    async def scenario():
        service = await make_service(None, fake_ctx)
        assert service.status_view()["configured"] is False
        with pytest.raises(NotConfigured):
            await service.open_stream(None, None)
        with pytest.raises(NotConfigured):
            await service.perform_action("light.a", "turn_on", None, confirmed=False, username="t")

    asyncio.run(scenario())


def test_invalid_configuration_is_not_stored(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        etag = service.config_etag
        with pytest.raises(ConfigError):
            await service.save_config("version: 1\nrooms: [{id: a}]\n", "tester")
        assert service.config_etag == etag
        assert repository.load_config_doc()["etag"] == etag

    asyncio.run(scenario())


def test_link_opens_with_the_first_tablet_and_closes_after_the_last(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx, idle_seconds=0.05)
        assert service.backend is None, "no tablet, no connection"
        first = await service.open_stream(None, None)
        second = await service.open_stream(None, None)
        assert service.backend is not None and service.status.phase == "demo"
        await service.close_stream(first)
        await asyncio.sleep(0.1)
        assert service.backend is not None, "one tablet is still connected"
        await service.close_stream(second)
        assert service.backend is not None, "stays open for the grace period"
        await asyncio.sleep(0.15)
        assert service.backend is None and len(service.store) == 0
        # A tablet that returns inside the grace period keeps the link.
        third = await service.open_stream(None, None)
        await service.close_stream(third)
        fourth = await service.open_stream(None, None)
        await asyncio.sleep(0.1)
        assert service.backend is not None
        await service.close_stream(fourth)
        await service.shutdown()

    asyncio.run(scenario())


def test_snapshot_covers_the_home_screen_only(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        tablet = await service.open_stream(None, "tablet-x")
        await service.wait_initial(tablet)
        snapshot = service.snapshot(tablet.entity_ids)
        await service.close_stream(tablet)
        await service.shutdown()
        return service, snapshot

    service, snapshot = asyncio.run(scenario())
    assert set(snapshot["entities"]) == set(service.config.home_entities())
    assert snapshot["status"]["connected"] is True
    assert "light.livingroom_ceiling" not in snapshot["entities"]
    state = snapshot["entities"]["light.livingroom_all"]
    assert set(state) == {"s", "a", "lc"}


def test_action_reaches_the_tablet_as_one_delta(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        tablet = await service.open_stream(None, None)
        await service.wait_initial(tablet)
        tablet.reset()  # what the stream handler does before its snapshot
        before = service.store.get("light.kitchen_all")["s"]
        target = "turn_off" if before == "on" else "turn_on"
        result = await service.perform_action(
            "light.kitchen_all",
            target,
            {"brightness_pct": 40} if target == "turn_on" else None,
            confirmed=False,
            username="tablet-kitchen",
        )
        delta = await events_until(tablet, "delta")
        await service.close_stream(tablet)
        await service.shutdown()
        return result, delta, target

    result, delta, target = asyncio.run(scenario())
    assert result == {"ok": True, "entity_id": "light.kitchen_all", "action": target}
    assert list(delta) == ["light.kitchen_all"]
    assert delta["light.kitchen_all"]["s"] == ("on" if target == "turn_on" else "off")
    if target == "turn_on":
        assert delta["light.kitchen_all"]["a"]["brightness"] == 102


def test_refused_action_never_reaches_the_backend(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        tablet = await service.open_stream(None, None)
        await service.wait_initial(tablet)
        calls = []
        original = service.backend.call_service

        async def spy(*args, **kwargs):
            calls.append(args)
            return await original(*args, **kwargs)

        service.backend.call_service = spy
        for entity, action in (
            ("light.nursery_all", "turn_on"),
            ("light.bedroom_all", "turn_on"),
            ("sensor.house_power", "turn_on"),
            ("light.not_configured", "turn_on"),
        ):
            with pytest.raises(ActionDenied):
                await service.perform_action(entity, action, None, confirmed=False, username="t")
        await service.perform_action("light.bedroom_all", "turn_on", None, confirmed=True, username="t")
        await service.close_stream(tablet)
        await service.shutdown()
        return calls

    calls = asyncio.run(scenario())
    assert calls == [("light", "turn_on", {})]


def test_room_popup_stream_gets_only_room_entities(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        home = await service.open_stream(None, None)
        popup = await service.open_stream("livingroom", None)
        await service.wait_initial(popup)
        snapshot = service.snapshot(popup.entity_ids)
        for subscriber in (home, popup):
            subscriber.reset()  # what the stream handler does before its snapshot
        await service.perform_action("light.livingroom_floor_lamp", "toggle", None, confirmed=False, username="t")
        popup_delta = await events_until(popup, "delta")
        await asyncio.sleep(0.08)
        home_events = [home.queue.get_nowait() for _ in range(home.queue.qsize())]
        await service.close_stream(popup)
        scopes_after_close = dict(service.backend._scopes)
        await service.close_stream(home)
        await service.shutdown()
        return service, snapshot, popup_delta, home_events, scopes_after_close

    service, snapshot, popup_delta, home_events, scopes = asyncio.run(scenario())
    assert set(snapshot["entities"]) == set(service.config.room_entities("livingroom"))
    assert list(popup_delta) == ["light.livingroom_floor_lamp"]
    assert home_events == [], "the home screen does not hear about a single lamp"
    assert "room:livingroom" not in scopes and "home" in scopes


def test_unknown_room(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        with pytest.raises(repository.NotFound):
            await service.open_stream("attic", None)
        assert len(service.hub) == 0 and service.backend is None

    asyncio.run(scenario())


def test_without_home_assistant_settings_the_tablet_is_told(db, example_yaml):
    from tests.conftest import FakeCtx

    async def scenario():
        service = await make_service(example_yaml, FakeCtx({}))
        tablet = await service.open_stream(None, None)
        snapshot = service.snapshot(tablet.entity_ids)
        with pytest.raises(BackendError, match="not configured"):
            await service.perform_action("light.kitchen_all", "turn_on", None, confirmed=False, username="t")
        await service.close_stream(tablet)
        return snapshot

    snapshot = asyncio.run(scenario())
    assert snapshot["status"] == {"phase": "not_configured", "connected": False, "error": None}
    assert snapshot["entities"] == {}


def test_settings_change_rebuilds_the_link(db, example_yaml):
    from tests.conftest import FakeCtx

    async def scenario():
        ctx = FakeCtx({})
        service = await make_service(example_yaml, ctx)
        tablet = await service.open_stream(None, None)
        assert service.backend is None
        ctx.settings["demo_mode"] = "true"
        await service.apply_settings()
        status = await events_until(tablet, "status")
        while status["phase"] != "demo":
            status = await events_until(tablet, "status")
        delta = await events_until(tablet, "delta")
        await service.close_stream(tablet)
        await service.shutdown()
        return delta

    delta = asyncio.run(scenario())
    assert "light.livingroom_all" in delta, "the new link's first state arrives as a delta"


def test_saving_the_configuration_announces_it(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        fake_ctx.events.clear()
        await service.save_config(example_yaml.replace("Musterhaus", "Neues Haus", 1), "alex")
        return service

    service = asyncio.run(scenario())
    assert fake_ctx.events == [(CONFIG_CHANGED_TOPIC, {"etag": service.config_etag}, True)]
    assert service.config.title == "Neues Haus"


def test_open_stream_follows_a_configuration_change(db, fake_ctx, example_yaml):
    # A tablet connected under one configuration must not keep filtering on its
    # entities after a new one is saved (seen in production: only entities the
    # old and the new configuration shared ever showed a state).
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        tablet = await service.open_stream(None, "tablet-x")
        await service.wait_initial(tablet)
        tablet.reset()
        await service.save_config(example_yaml.replace("light.all_lights", "light.whole_house"), "alex")
        marker = await events_until(tablet, "resync")
        for _ in range(50):  # the demo backend delivers the new scope's first state soon after
            if service.store.get("light.whole_house") is not None:
                break
            await asyncio.sleep(0.01)
        snapshot = service.snapshot(tablet.entity_ids)
        await service.close_stream(tablet)
        await service.shutdown()
        return service, tablet, marker, snapshot

    service, tablet, marker, snapshot = asyncio.run(scenario())
    assert marker is None
    assert tablet.entity_ids == service.config.home_entities()
    assert "light.whole_house" in tablet.entity_ids
    assert "light.all_lights" not in tablet.entity_ids
    assert "light.whole_house" in snapshot["entities"]


def test_calendar_shows_an_appointment_from_two_calendars_once(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        twice = example_yaml.replace("entities: [calendar.family]", "entities: [calendar.family, calendar.second_copy]")
        assert twice != example_yaml
        await service.save_config(twice, "alex")
        calendar = await service.calendar()
        await service.shutdown()
        return service, calendar

    service, calendar = asyncio.run(scenario())
    assert len(service.config.strip.calendar.entities) == 2
    assert [event["summary"] for event in calendar["events"]] == ["Beispieltermin", "Ganztägig"]


def test_stored_invalid_configuration_keeps_the_previous_one(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        etag = service.config_etag
        repository.save_config_doc("version: 2\n", "x", "someone-with-db-access")
        await service.reload_config()
        return service, etag

    service, etag = asyncio.run(scenario())
    assert service.config_etag == etag
    assert service.config_errors and "version" in service.config_errors[0]


def test_timers_are_announced_cluster_wide_and_broadcast_locally(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        tablet = await service.open_stream(None, None)
        fake_ctx.events.clear()
        timer = await service.start_timer(label="Nudeln", seconds=420, client_id=None, room="kitchen", username="t")
        # In the core the bus hands our own emit back to the handler:
        await service.broadcast_timers()
        announced = await events_until(tablet, "timers")
        await service.cancel_timer(timer["id"])
        await service.close_stream(tablet)
        await service.shutdown()
        return timer, announced

    timer, announced = asyncio.run(scenario())
    assert [(t, c) for t, _p, c in fake_ctx.events] == [(TIMERS_CHANGED_TOPIC, True), (TIMERS_CHANGED_TOPIC, True)]
    assert [t["id"] for t in announced["timers"]] == [timer["id"]]
    assert announced["now"] >= timer["started_at"]


def test_timer_room_must_exist(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        with pytest.raises(repository.Invalid):
            await service.start_timer(label="x", seconds=60, client_id=None, room="attic", username="t")

    asyncio.run(scenario())


def test_tablet_layout_is_validated_against_the_configuration(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        with pytest.raises(repository.Invalid, match="unknown tile"):
            await service.save_tablet("tablet-a", name="", room=None, tile_order=["attic"])
        with pytest.raises(repository.Invalid, match="room"):
            await service.save_tablet("tablet-a", name="", room="attic", tile_order=[])
        await service.save_tablet("tablet-a", name="Küche", room="kitchen", tile_order=["kitchen", "covers"])
        return await service.client_config("tablet-a"), await service.client_config("tablet-unknown")

    own, other = asyncio.run(scenario())
    assert own["tiles"] == ["kitchen", "covers"]
    assert own["tablet"] == {"client_id": "tablet-a", "name": "Küche", "room": "kitchen"}
    assert other["tablet"] is None and len(other["tiles"]) == 12


def test_tasks_and_calendar_are_read_through_the_link_and_cached(db, fake_ctx, example_yaml):
    async def scenario():
        service = await make_service(example_yaml, fake_ctx)
        tasks = await service.tasks()
        calendar = await service.calendar()
        cached = await service.tasks()
        await service.shutdown()
        return tasks, calendar, cached is tasks

    tasks, calendar, was_cached = asyncio.run(scenario())
    assert [(entry["id"], entry["count"]) for entry in tasks["lists"]] == [("family", 3), ("shopping", 3)]
    assert set(tasks["lists"][0]["items"][0]) == {"summary", "due"}
    assert [event["all_day"] for event in calendar["events"]] == [False, True]
    assert was_cached


def test_status_view_reveals_no_secret(db, example_yaml):
    from tests.conftest import FakeCtx

    async def scenario():
        ctx = FakeCtx({"ha_url": "https://ha.example:8123", "ha_token": "very-secret-token"})
        service = await make_service(example_yaml, ctx)
        return service.status_view()

    view = asyncio.run(scenario())
    assert view["settings"] == {
        "ha_url_set": True,
        "ha_token_set": True,
        "demo_mode": False,
        "vikunja_set": False,
        "notify_token_set": False,
    }
    assert "very-secret-token" not in str(view) and "ha.example" not in str(view)
