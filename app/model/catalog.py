"""Static vocabulary: which Home Assistant services a tablet may trigger and
which entity attributes ever leave the core.

Both tables are positive lists. A domain, service, parameter or attribute that
is not named here does not exist for the dashboard — the configuration can
narrow them per entity, never widen them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Param:
    """One accepted service parameter. Numbers are range-checked, never clamped
    silently: a tablet that sends 400 % brightness has a bug worth seeing."""

    kind: str  # "int" | "float" | "rgb" | "str" (max = longest length)
    min: float = 0.0
    max: float = 0.0
    required: bool = False


_ON_OFF: dict[str, dict[str, Param]] = {"turn_on": {}, "turn_off": {}, "toggle": {}}

# domain → service → parameters
DOMAIN_ACTIONS: Mapping[str, Mapping[str, Mapping[str, Param]]] = {
    "light": {
        "turn_on": {
            "brightness_pct": Param("int", 1, 100),
            "color_temp_kelvin": Param("int", 1500, 9000),
            "rgb_color": Param("rgb"),
            "transition": Param("float", 0, 10),
        },
        "turn_off": {"transition": Param("float", 0, 10)},
        "toggle": {},
    },
    "switch": _ON_OFF,
    "input_boolean": _ON_OFF,
    "fan": _ON_OFF,
    "cover": {
        "open_cover": {},
        "close_cover": {},
        "stop_cover": {},
        "set_cover_position": {"position": Param("int", 0, 100, required=True)},
    },
    # The option must also be one the entity offers (checked against its state).
    "input_select": {"select_option": {"option": Param("str", 1, 64, required=True)}},
    "select": {"select_option": {"option": Param("str", 1, 64, required=True)}},
    "climate": {"set_temperature": {"temperature": Param("float", 5, 30, required=True)}},
    "scene": {"turn_on": {}},
    "script": {"turn_on": {}},
    "media_player": {
        "media_play": {},
        "media_pause": {},
        "media_play_pause": {},
        "media_next_track": {},
        "media_previous_track": {},
        "media_stop": {},
        "turn_on": {},
        "turn_off": {},
        "volume_set": {"volume_level": Param("float", 0, 1, required=True)},
    },
    "vacuum": {"start": {}, "pause": {}, "stop": {}, "return_to_base": {}},
}

# Shown, never switched — whatever the configuration says.
DISPLAY_DOMAINS: frozenset[str] = frozenset(
    {
        "sensor",
        "binary_sensor",
        "weather",
        "person",
        "device_tracker",
        "alarm_control_panel",
        "calendar",
        "todo",
        "sun",
        "lock",
        # Only ever fetched as a picture through the plugin (QR codes).
        "image",
    }
)

KNOWN_DOMAINS: frozenset[str] = frozenset(DOMAIN_ACTIONS) | DISPLAY_DOMAINS

# domain → attributes forwarded to tablets. Everything else stays in the core;
# in particular nothing that can carry a URL or a credential (entity_picture,
# access_token, stream sources).
DOMAIN_ATTRIBUTES: Mapping[str, tuple[str, ...]] = {
    "light": ("brightness", "color_temp_kelvin", "rgb_color", "color_mode", "supported_color_modes"),
    "cover": ("current_position",),
    "media_player": ("media_title", "media_artist", "volume_level", "is_volume_muted", "app_name"),
    "input_select": ("options",),
    "select": ("options",),
    "weather": ("temperature", "temperature_unit", "humidity"),
    "sensor": ("unit_of_measurement", "device_class"),
    "binary_sensor": ("device_class",),
    "vacuum": ("battery_level", "status"),
    "calendar": ("message", "start_time", "end_time", "all_day"),
    "climate": ("current_temperature", "temperature", "hvac_action", "min_temp", "max_temp", "target_temp_step"),
}

# Attribute names an operator may not opt into via `attributes:`.
FORBIDDEN_ATTRIBUTES: frozenset[str] = frozenset(
    {"entity_picture", "entity_picture_local", "access_token", "token", "stream_source", "frontend_stream_type"}
)


def domain_of(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def allowed_attributes(entity_id: str, extra: tuple[str, ...] = ()) -> frozenset[str]:
    base = DOMAIN_ATTRIBUTES.get(domain_of(entity_id), ())
    return frozenset(base) | (frozenset(extra) - FORBIDDEN_ATTRIBUTES)
