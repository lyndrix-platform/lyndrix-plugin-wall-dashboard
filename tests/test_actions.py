"""The positive list: what a tablet may ask Home Assistant to do."""

import pytest

from app.logic.actions import ActionDenied, ServiceCall, authorize


def denied(rules, *args, **kwargs) -> ActionDenied:
    with pytest.raises(ActionDenied) as info:
        authorize(rules, *args, **kwargs)
    return info.value


@pytest.fixture()
def rules(config):
    return config.action_rules()


def test_allowed_action_builds_the_call(rules):
    call = authorize(rules, "light.livingroom_ceiling", "turn_on", {"brightness_pct": 40})
    assert call == ServiceCall("light", "turn_on", "light.livingroom_ceiling", {"brightness_pct": 40})


def test_call_carries_only_validated_values(rules):
    call = authorize(rules, "cover.livingroom_window", "set_cover_position", {"position": 65.0})
    assert call.data == {"position": 65} and isinstance(call.data["position"], int)


def test_entity_outside_the_configuration(rules):
    error = denied(rules, "light.neighbours_porch", "turn_on")
    assert (error.status, error.code) == (403, "unknown_entity")


def test_display_only_entities_are_never_switchable(rules):
    for entity in ("sensor.livingroom_temperature", "alarm_control_panel.musterhaus", "person.alex"):
        assert denied(rules, entity, "turn_on").code == "unknown_entity"


def test_service_of_another_domain(rules):
    # A light is in the list, but "open_cover" is not a light service.
    assert denied(rules, "light.livingroom_ceiling", "open_cover").code == "action_not_allowed"


def test_services_the_catalog_does_not_know(rules):
    for action in ("reload", "remove", "set_value", "turn_on; drop"):
        assert denied(rules, "light.livingroom_ceiling", action).code == "action_not_allowed"


def test_action_removed_by_the_configuration(rules):
    assert denied(rules, "light.bedroom_bedside", "toggle", confirmed=True).code == "action_not_allowed"
    assert authorize(rules, "light.bedroom_bedside", "turn_off", confirmed=True).service == "turn_off"


def test_readonly_room_refuses_even_when_confirmed(rules):
    error = denied(rules, "light.nursery_night_light", "turn_off", confirmed=True)
    assert (error.status, error.code) == (403, "readonly")


def test_confirm_room_needs_the_confirmation(rules):
    error = denied(rules, "light.bedroom_ceiling", "turn_on")
    assert (error.status, error.code) == (409, "confirmation_required")
    assert authorize(rules, "light.bedroom_ceiling", "turn_on", confirmed=True).service == "turn_on"


def test_unknown_parameter(rules):
    error = denied(rules, "light.livingroom_ceiling", "turn_on", {"entity_id": "light.other", "flash": "long"})
    assert (error.status, error.code) == (422, "bad_parameter")
    assert "entity_id" in str(error)


@pytest.mark.parametrize(
    "data",
    [
        {"brightness_pct": 0},
        {"brightness_pct": 101},
        {"brightness_pct": 40.5},
        {"brightness_pct": "40"},
        {"brightness_pct": True},
        {"color_temp_kelvin": 100},
        {"rgb_color": [255, 0]},
        {"rgb_color": [255, 0, 300]},
        {"rgb_color": "red"},
    ],
)
def test_parameter_out_of_range_or_wrong_type(rules, data):
    assert denied(rules, "light.livingroom_ceiling", "turn_on", data).code == "bad_parameter"


def test_required_parameter(rules):
    assert "required" in str(denied(rules, "cover.livingroom_window", "set_cover_position"))


@pytest.mark.parametrize("entity", [None, 5, "", "light", "light.a b", "LIGHT.X", "light.x\nlight.y", ["light.x"]])
def test_malformed_entity_id(rules, entity):
    assert denied(rules, entity, "turn_on").code == "bad_entity"


def test_mode_helpers_and_house_groups_are_switchable(rules):
    assert authorize(rules, "input_boolean.child_sleeping", "turn_on").domain == "input_boolean"
    call = authorize(rules, "input_select.house_mode", "select_option", {"option": "Abend"})
    assert call.data == {"option": "Abend"}
    # The house mode is selected, never switched like a helper.
    with pytest.raises(ActionDenied):
        authorize(rules, "input_select.house_mode", "turn_on")
    with pytest.raises(ActionDenied):
        authorize(rules, "input_select.house_mode", "select_option", {"option": 3})
    assert authorize(rules, "light.all_lights", "turn_off").service == "turn_off"
    assert authorize(rules, "cover.all_shutters", "stop_cover").service == "stop_cover"
    assert authorize(rules, "vacuum.ground_floor", "return_to_base").domain == "vacuum"
