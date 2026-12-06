"""Dashboard YAML → model: what is accepted, what is refused, what is derived."""

import pytest

from app.model.config import ConfigError, parse_config

MINIMAL = "version: 1\n"


def errors_of(text: str) -> str:
    with pytest.raises(ConfigError) as info:
        parse_config(text)
    return "\n".join(info.value.errors)


def test_example_is_valid_and_fits_one_screen(config):
    assert len(config.rooms) == 10
    assert len(config.default_tiles()) == 12
    assert config.default_tiles()[0] == "all_lights"
    assert config.default_tiles()[-2:] == ["covers", "quick"]


def test_night_follows_house_mode_options_only(example_yaml):
    import yaml

    data = yaml.safe_load(example_yaml)
    data["night"]["system_modes"] = ["Party"]
    assert "not a header.system_mode option" in errors_of(yaml.safe_dump(data, allow_unicode=True))
    data["night"]["system_modes"] = ["Schlafen"]
    del data["header"]["system_mode"]
    data["rooms"] = [
        {**r, "scenes": [{k: v for k, v in sc.items()} for sc in r.get("scenes", [])]} for r in data["rooms"]
    ]
    assert "needs header.system_mode" in errors_of(yaml.safe_dump(data, allow_unicode=True))


def test_quick_tile_needs_something_to_show():
    assert "'quick' needs" in errors_of(MINIMAL + "tiles: [quick]\n")


def test_minimal_config_has_no_entities():
    config = parse_config(MINIMAL)
    assert config.home_entities() == frozenset()
    assert config.action_rules() == {}
    assert config.default_tiles() == []


def test_not_a_mapping():
    assert "mapping" in errors_of("- 1\n- 2\n")


def test_yaml_syntax_error_names_the_line():
    # A tab as indentation — the parser stops where it stands.
    assert "line 2" in errors_of("version: 1\n\ttitle: Haus\n")


def test_python_object_tags_are_not_loaded():
    # safe_load refuses the tag; nothing is constructed.
    assert "YAML syntax error" in errors_of("version: 1\ntitle: !!python/object/apply:os.getcwd []\n")


def test_oversized_document_is_refused():
    assert "larger than" in errors_of("version: 1\n# " + "x" * 70_000)


def test_unknown_key_is_reported_with_its_path():
    text = "version: 1\nrooms:\n  - id: a\n    name: A\n    ligth: light.a\n"
    assert "rooms.0.ligth" in errors_of(text)


def test_wrong_domain_is_refused():
    text = "version: 1\nrooms:\n  - id: a\n    name: A\n    light: sensor.a_temperature\n"
    assert "must be one of light, switch" in errors_of(text)


def test_malformed_entity_id_is_refused():
    text = "version: 1\nrooms:\n  - id: a\n    name: A\n    lights: ['Light.Kitchen Main']\n"
    assert "not an entity id" in errors_of(text)


def test_all_problems_are_reported_at_once():
    text = (
        "version: 1\n" "rooms:\n" "  - {id: a, name: A, light: cover.a}\n" "  - {id: b, name: B, presence: light.b}\n"
    )
    report = errors_of(text)
    assert "rooms.0" in report and "rooms.1" in report


def test_duplicate_room_and_unknown_tile():
    assert "duplicate id" in errors_of("version: 1\nrooms:\n  - {id: a, name: A}\n  - {id: a, name: B}\n")
    assert "unknown tile" in errors_of("version: 1\ntiles: [attic]\n")
    assert "needs house.lights" in errors_of("version: 1\ntiles: [all_lights]\n")


def test_reserved_room_id():
    assert "reserved" in errors_of("version: 1\nrooms:\n  - {id: covers, name: X}\n")


def test_action_narrowing_must_name_real_actions():
    text = "version: 1\nrooms:\n  - id: a\n    name: A\n    lights:\n      - {entity: light.a, actions: [explode]}\n"
    assert "unknown action" in errors_of(text)


def test_forbidden_attribute_cannot_be_opted_in():
    text = (
        "version: 1\nrooms:\n  - id: a\n    name: A\n    lights:\n"
        "      - {entity: light.a, attributes: [entity_picture]}\n"
    )
    assert "cannot be forwarded" in errors_of(text)


def test_night_needs_both_times():
    assert "both 'start' and 'end'" in errors_of("version: 1\nnight: {start: '22:00'}\n")
    assert "not a time" in errors_of("version: 1\nnight: {start: '22:00', end: '6am'}\n")


# ── Derived views ─────────────────────────────────────────────────────────────


def test_room_scope_never_repeats_home_entities(config):
    home = config.home_entities()
    for room in config.rooms:
        assert not (config.room_entities(room.id) & home), room.id
    # The tile's group light is on the home screen, the single lamps are not.
    assert "light.livingroom_all" in home
    assert "light.livingroom_ceiling" in config.room_entities("livingroom")
    assert "light.livingroom_ceiling" not in home


def test_unknown_room_has_no_entities(config):
    assert config.room_entities("attic") == frozenset()


def test_display_entities_get_no_action_rule(config):
    rules = config.action_rules()
    for entity in (
        "sensor.livingroom_temperature",
        "binary_sensor.livingroom_presence",
        "alarm_control_panel.musterhaus",
        "weather.musterhaus",
        "person.alex",
        "todo.family",
    ):
        assert entity not in rules, entity


def test_readonly_and_confirm_come_from_the_room(config):
    rules = config.action_rules()
    assert rules["light.nursery_all"].readonly is True
    assert rules["light.nursery_night_light"].readonly is True
    assert rules["light.bedroom_ceiling"].confirm is True
    assert rules["light.livingroom_ceiling"].readonly is False
    assert rules["light.livingroom_ceiling"].confirm is False


def test_narrowed_actions(config):
    assert config.action_rules()["light.bedroom_bedside"].actions == frozenset({"turn_on", "turn_off"})


def test_entity_in_two_places_gets_the_stricter_rule():
    text = (
        "version: 1\n"
        "rooms:\n"
        "  - {id: open, name: Open, lights: [light.shared]}\n"
        "  - {id: closed, name: Closed, readonly: true, lights: [{entity: light.shared, actions: [turn_off]}]}\n"
    )
    rule = parse_config(text).action_rules()["light.shared"]
    assert rule.readonly is True
    assert rule.actions == frozenset({"turn_off"})


def test_client_view_lists_only_switchable_entities(config):
    view = config.client_view()
    assert view["entities"]["light.nursery_all"]["readonly"] is True
    assert "sensor.livingroom_temperature" not in view["entities"]
    assert view["tasks"] == [{"id": "family", "label": "Familie"}, {"id": "shopping", "label": "Einkauf"}]
    # The todo entity ids are a server-side detail.
    assert "todo.family" not in str(view["tasks"])


def test_tablet_tile_order_drops_unknown_ids_and_caps_at_twelve(config):
    view = config.client_view(["kitchen", "attic", "covers"])
    assert view["tiles"] == ["kitchen", "covers"]
    assert config.client_view([])["tiles"] == config.default_tiles()


def test_etag_is_stable_and_follows_content(example_yaml):
    first = parse_config(example_yaml).etag()
    assert parse_config(example_yaml).etag() == first
    assert parse_config(example_yaml.replace("Musterhaus", "Anderes Haus", 1)).etag() != first
    # Comments and formatting are not content.
    assert parse_config(example_yaml + "\n# a comment\n").etag() == first
