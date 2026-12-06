"""Entity cache: only allowed fields are kept, only changed fields are reported."""

from app.logic.state import StateStore, clean_value

FULL = {
    "s": "on",
    "a": {
        "brightness": 158,
        "color_temp_kelvin": 2700,
        "friendly_name": "Deckenlampe",
        "entity_picture": "/api/image/secret?token=abc",
        "supported_features": 44,
    },
    "c": "01CONTEXT",
    "lc": 1765000000.25,
}


def test_first_state_is_reported_whole_and_filtered():
    store = StateStore()
    delta = store.set_full("light.a", FULL)
    assert delta == {"s": "on", "a": {"brightness": 158, "color_temp_kelvin": 2700}, "lc": 1765000000}
    assert "entity_picture" not in str(store.get("light.a"))
    assert "friendly_name" not in store.get("light.a")["a"]


def test_identical_full_state_is_no_event():
    store = StateStore()
    store.set_full("light.a", FULL)
    assert store.set_full("light.a", FULL) is None


def test_full_state_again_reports_only_differences():
    store = StateStore()
    store.set_full("light.a", FULL)
    delta = store.set_full("light.a", {"s": "off", "a": {"color_temp_kelvin": 2700}, "lc": 1765000100})
    assert delta == {"s": "off", "a": {"brightness": None}, "lc": 1765000100}


def test_diff_with_one_attribute():
    store = StateStore()
    store.set_full("light.a", FULL)
    delta = store.apply_diff("light.a", {"a": {"brightness": 200}, "lu": 1765000050.0}, None)
    assert delta == {"a": {"brightness": 200}}
    assert store.get("light.a")["a"]["brightness"] == 200


def test_diff_touching_only_unforwarded_attributes_is_no_event():
    store = StateStore()
    store.set_full("light.a", FULL)
    assert store.apply_diff("light.a", {"a": {"friendly_name": "Neu", "effect": "rainbow"}}, None) is None
    assert store.apply_diff("light.a", {"lu": 1765000060.0, "c": "01OTHER"}, None) is None


def test_diff_with_state_change_carries_last_changed():
    store = StateStore()
    store.set_full("light.a", FULL)
    delta = store.apply_diff("light.a", {"s": "off", "lc": 1765000200.9}, {"a": ["brightness", "color_mode"]})
    assert delta == {"s": "off", "a": {"brightness": None}, "lc": 1765000200}


def test_diff_repeating_the_known_state_is_no_event():
    store = StateStore()
    store.set_full("light.a", FULL)
    assert store.apply_diff("light.a", {"s": "on", "a": {"brightness": 158}}, None) is None


def test_diff_for_an_unseen_entity_becomes_its_first_state():
    store = StateStore()
    assert store.apply_diff("switch.a", {"s": "on", "lc": 5}, None) == {"s": "on", "a": {}, "lc": 5}


def test_operator_can_opt_into_an_attribute():
    store = StateStore({"sensor.price": ["today"]})
    delta = store.set_full("sensor.price", {"s": "31.5", "a": {"today": [30, 31.5], "tomorrow": [28]}, "lc": 1})
    assert delta["a"] == {"today": [30, 31.5]}


def test_opt_in_never_reaches_a_forbidden_attribute():
    store = StateStore({"media_player.a": ["entity_picture"]})
    delta = store.set_full("media_player.a", {"s": "playing", "a": {"entity_picture": "/x?token=1"}, "lc": 1})
    assert delta["a"] == {}


def test_snapshot_is_a_copy_and_skips_unknown_ids():
    store = StateStore()
    store.set_full("light.a", FULL)
    snapshot = store.snapshot(["light.a", "light.missing"])
    assert list(snapshot) == ["light.a"]
    snapshot["light.a"]["a"]["brightness"] = 1
    assert store.get("light.a")["a"]["brightness"] == 158


def test_remove():
    store = StateStore()
    store.set_full("light.a", FULL)
    assert store.remove("light.a") is True
    assert store.remove("light.a") is False
    assert len(store) == 0


def test_clean_value_keeps_small_plain_data_only():
    assert clean_value("x" * 500) == "x" * 200
    assert clean_value([1, 2, 3]) == [1, 2, 3]
    assert clean_value((255, 128, 0)) == [255, 128, 0]
    assert clean_value({"nested": 1}) is None
    assert clean_value([[1], [2]]) is None
    assert clean_value(list(range(100))) is None
    assert clean_value(True) is True and clean_value(None) is None
