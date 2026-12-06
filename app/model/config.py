"""Dashboard configuration: YAML → validated model → what a tablet may know.

The YAML is the single description of the house as the wall tablets see it:
rooms, the entities behind each control, the tile order and the night mode.
It is validated strictly (unknown keys are errors) because a typo here
otherwise shows up as a dead tile on a wall.

Three things are derived from it and nothing else:

* the entity ids to subscribe to in Home Assistant, split into the home screen
  and one extra scope per room (the room popup subscribes its own),
* the action rules (``ActionRule``) the positive list enforces,
* the client view — the same information without anything a tablet does not
  need.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .catalog import DOMAIN_ACTIONS, FORBIDDEN_ATTRIBUTES, KNOWN_DOMAINS, domain_of

ENTITY_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")
SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
ATTR_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# Fits a MariaDB TEXT column and is far beyond any real house.
MAX_YAML_BYTES = 60_000
MAX_TILES = 12
TILE_ALL_LIGHTS = "all_lights"
TILE_COVERS = "covers"
RESERVED_TILES = frozenset({TILE_ALL_LIGHTS, TILE_COVERS})


class ConfigError(ValueError):
    """The YAML is not a usable dashboard configuration. ``errors`` is a list
    of ``"path: message"`` lines an operator can act on."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _check_entity(value: Any, domains: Iterable[str], what: str) -> str:
    if not isinstance(value, str) or not ENTITY_RE.match(value):
        raise ValueError(f"{what}: '{value}' is not an entity id (expected domain.object_id)")
    domain = domain_of(value)
    allowed = tuple(domains)
    if domain not in allowed:
        raise ValueError(f"{what}: '{value}' must be one of {', '.join(sorted(allowed))}")
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EntityRef(_Strict):
    """One entity with its label. A bare string is accepted as shorthand."""

    entity: str
    name: str | None = Field(default=None, max_length=60)
    icon: str | None = Field(default=None, max_length=48)
    # Narrows the services of the entity's domain; never widens them.
    actions: list[str] | None = None
    # Extra attributes to forward besides the domain defaults.
    attributes: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        return {"entity": data} if isinstance(data, str) else data

    @field_validator("entity")
    @classmethod
    def _entity(cls, value: str) -> str:
        return _check_entity(value, KNOWN_DOMAINS, "entity")

    @field_validator("attributes")
    @classmethod
    def _attributes(cls, value: list[str]) -> list[str]:
        for name in value:
            if not ATTR_RE.match(name) or name in FORBIDDEN_ATTRIBUTES:
                raise ValueError(f"attribute '{name}' cannot be forwarded to tablets")
        return value

    @model_validator(mode="after")
    def _actions_exist(self) -> EntityRef:
        if self.actions is not None:
            known = DOMAIN_ACTIONS.get(domain_of(self.entity), {})
            unknown = [a for a in self.actions if a not in known]
            if unknown:
                raise ValueError(
                    f"{self.entity}: unknown action(s) {', '.join(unknown)} — "
                    f"allowed: {', '.join(sorted(known)) or 'none (display only)'}"
                )
        return self


class SceneRef(EntityRef):
    # Marks the scene that belongs to a house mode, so the popup can highlight it.
    mode: str | None = Field(default=None, max_length=48)


class SensorRef(EntityRef):
    kind: Literal["temperature", "humidity", "window", "door", "motion", "value"] = "value"


class Mode(_Strict):
    id: str
    label: str = Field(max_length=40)
    icon: str = Field(default="light_mode", max_length=48)
    entity: str

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not SLUG_RE.match(value):
            raise ValueError(f"mode id '{value}' must be a lowercase slug")
        return value

    @field_validator("entity")
    @classmethod
    def _entity(cls, value: str) -> str:
        return _check_entity(value, ("input_boolean", "switch"), "mode entity")


class Person(_Strict):
    label: str = Field(min_length=1, max_length=3)
    name: str | None = Field(default=None, max_length=40)
    entity: str

    @field_validator("entity")
    @classmethod
    def _entity(cls, value: str) -> str:
        return _check_entity(value, ("person", "device_tracker"), "person entity")


class Header(_Strict):
    weather: str | None = None
    modes: list[Mode] = Field(default_factory=list, max_length=6)
    persons: list[Person] = Field(default_factory=list, max_length=6)
    alarm: str | None = None

    @field_validator("weather")
    @classmethod
    def _weather(cls, value: str | None) -> str | None:
        return None if value is None else _check_entity(value, ("weather",), "weather")

    @field_validator("alarm")
    @classmethod
    def _alarm(cls, value: str | None) -> str | None:
        return None if value is None else _check_entity(value, ("alarm_control_panel",), "alarm")


class House(_Strict):
    """Whole-house groups behind the "all lights" and "shutters" tiles."""

    lights: str | None = None
    covers: str | None = None
    light_groups: list[EntityRef] = Field(default_factory=list, max_length=4)

    @field_validator("lights")
    @classmethod
    def _lights(cls, value: str | None) -> str | None:
        return None if value is None else _check_entity(value, ("light",), "house.lights")

    @field_validator("covers")
    @classmethod
    def _covers(cls, value: str | None) -> str | None:
        return None if value is None else _check_entity(value, ("cover",), "house.covers")

    @field_validator("light_groups")
    @classmethod
    def _groups(cls, value: list[EntityRef]) -> list[EntityRef]:
        for ref in value:
            _check_entity(ref.entity, ("light",), "house.light_groups")
        return value


class Room(_Strict):
    id: str
    name: str = Field(min_length=1, max_length=40)
    icon: str = Field(default="meeting_room", max_length=48)
    # readonly: shown, never switched from a tablet.
    # confirm:  switched only after the tablet asked "really?".
    readonly: bool = False
    confirm: bool = False
    light: str | None = None
    presence: str | None = None
    temperature: str | None = None
    humidity: str | None = None
    lights: list[EntityRef] = Field(default_factory=list, max_length=12)
    switches: list[EntityRef] = Field(default_factory=list, max_length=8)
    scenes: list[SceneRef] = Field(default_factory=list, max_length=8)
    covers: list[EntityRef] = Field(default_factory=list, max_length=8)
    media: str | None = None
    sensors: list[SensorRef] = Field(default_factory=list, max_length=8)

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not SLUG_RE.match(value):
            raise ValueError(f"room id '{value}' must be a lowercase slug (a-z, 0-9, _)")
        if value in RESERVED_TILES:
            raise ValueError(f"room id '{value}' is reserved for a built-in tile")
        return value

    @model_validator(mode="after")
    def _domains(self) -> Room:
        if self.light is not None:
            _check_entity(self.light, ("light", "switch"), f"rooms.{self.id}.light")
        if self.presence is not None:
            _check_entity(self.presence, ("binary_sensor",), f"rooms.{self.id}.presence")
        for key in ("temperature", "humidity"):
            value = getattr(self, key)
            if value is not None:
                _check_entity(value, ("sensor",), f"rooms.{self.id}.{key}")
        if self.media is not None:
            _check_entity(self.media, ("media_player",), f"rooms.{self.id}.media")
        for ref in self.lights:
            _check_entity(ref.entity, ("light",), f"rooms.{self.id}.lights")
        for ref in self.switches:
            _check_entity(ref.entity, ("switch", "input_boolean", "fan"), f"rooms.{self.id}.switches")
        for scene in self.scenes:
            _check_entity(scene.entity, ("scene", "script"), f"rooms.{self.id}.scenes")
        for ref in self.covers:
            _check_entity(ref.entity, ("cover",), f"rooms.{self.id}.covers")
        for sensor in self.sensors:
            _check_entity(sensor.entity, ("sensor", "binary_sensor"), f"rooms.{self.id}.sensors")
        return self


class CalendarCard(_Strict):
    entities: list[str] = Field(default_factory=list, max_length=6)
    days: int = Field(default=7, ge=1, le=14)
    # A sensor whose state names the next waste collection ("Gelber Sack morgen").
    waste: str | None = None

    @model_validator(mode="after")
    def _domains(self) -> CalendarCard:
        for entity in self.entities:
            _check_entity(entity, ("calendar",), "strip.calendar.entities")
        if self.waste is not None:
            _check_entity(self.waste, ("sensor",), "strip.calendar.waste")
        return self


class EnergyCard(_Strict):
    power: str | None = None
    price: str | None = None
    month_energy: str | None = None
    month_cost: str | None = None

    @model_validator(mode="after")
    def _domains(self) -> EnergyCard:
        for key in ("power", "price", "month_energy", "month_cost"):
            value = getattr(self, key)
            if value is not None:
                _check_entity(value, ("sensor",), f"strip.energy.{key}")
        return self


class Strip(_Strict):
    calendar: CalendarCard | None = None
    energy: EnergyCard | None = None
    devices: list[EntityRef] = Field(default_factory=list, max_length=4)
    vacuums: list[EntityRef] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def _domains(self) -> Strip:
        for ref in self.devices:
            _check_entity(ref.entity, ("switch", "light", "input_boolean"), "strip.devices")
        for ref in self.vacuums:
            _check_entity(ref.entity, ("vacuum",), "strip.vacuums")
        return self


class TaskList(_Strict):
    id: str
    label: str = Field(min_length=1, max_length=24)
    entity: str

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not SLUG_RE.match(value):
            raise ValueError(f"task list id '{value}' must be a lowercase slug")
        return value

    @field_validator("entity")
    @classmethod
    def _entity(cls, value: str) -> str:
        return _check_entity(value, ("todo",), "task list entity")


class Tasks(_Strict):
    lists: list[TaskList] = Field(default_factory=list, max_length=4)


class NightValue(_Strict):
    entity: str
    icon: str = Field(default="info", max_length=48)
    label: str | None = Field(default=None, max_length=24)

    @field_validator("entity")
    @classmethod
    def _entity(cls, value: str) -> str:
        return _check_entity(value, ("sensor", "weather", "alarm_control_panel", "binary_sensor"), "night value")


class Night(_Strict):
    # Night mode is on while this entity is "on" …
    mode_entity: str | None = None
    # … or between these local times (both or neither).
    start: str | None = None
    end: str | None = None
    # Fully Kiosk screen brightness (0–255) while the night screen shows.
    brightness: int = Field(default=2, ge=0, le=255)
    # Seconds the home screen stays up after a tap or motion.
    wake_seconds: int = Field(default=30, ge=5, le=600)
    values: list[NightValue] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def _check(self) -> Night:
        if self.mode_entity is not None:
            _check_entity(self.mode_entity, ("input_boolean", "switch", "binary_sensor"), "night.mode_entity")
        if (self.start is None) != (self.end is None):
            raise ValueError("night: set both 'start' and 'end', or neither")
        for key in ("start", "end"):
            value = getattr(self, key)
            if value is not None and not TIME_RE.match(value):
                raise ValueError(f"night.{key}: '{value}' is not a time (HH:MM)")
        return self


class DashboardConfig(_Strict):
    version: Literal[1]
    title: str = Field(default="Zuhause", max_length=40)
    header: Header = Field(default_factory=Header)
    house: House = Field(default_factory=House)
    rooms: list[Room] = Field(default_factory=list, max_length=24)
    # Default tile order: room ids plus the built-ins "all_lights" and "covers".
    tiles: list[str] = Field(default_factory=list, max_length=MAX_TILES)
    strip: Strip = Field(default_factory=Strip)
    tasks: Tasks = Field(default_factory=Tasks)
    night: Night = Field(default_factory=Night)

    @model_validator(mode="after")
    def _references(self) -> DashboardConfig:
        ids = [room.id for room in self.rooms]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"rooms: duplicate id(s) {', '.join(duplicates)}")
        known = set(ids) | RESERVED_TILES
        unknown = [t for t in self.tiles if t not in known]
        if unknown:
            raise ValueError(f"tiles: unknown tile(s) {', '.join(unknown)} — use a room id, 'all_lights' or 'covers'")
        if len(set(self.tiles)) != len(self.tiles):
            raise ValueError("tiles: a tile is listed twice")
        if TILE_ALL_LIGHTS in self.tiles and self.house.lights is None:
            raise ValueError("tiles: 'all_lights' needs house.lights")
        if TILE_COVERS in self.tiles and self.house.covers is None:
            raise ValueError("tiles: 'covers' needs house.covers")
        mode_ids = [m.id for m in self.header.modes]
        if len(set(mode_ids)) != len(mode_ids):
            raise ValueError("header.modes: duplicate mode id")
        list_ids = [t.id for t in self.tasks.lists]
        if len(set(list_ids)) != len(list_ids):
            raise ValueError("tasks.lists: duplicate list id")
        return self

    # ── Derived views ─────────────────────────────────────────────────────────

    def room(self, room_id: str) -> Room | None:
        return next((r for r in self.rooms if r.id == room_id), None)

    def default_tiles(self) -> list[str]:
        """The configured order, or every room in file order when none is set."""
        if self.tiles:
            return list(self.tiles)
        tiles: list[str] = []
        if self.house.lights:
            tiles.append(TILE_ALL_LIGHTS)
        tiles.extend(room.id for room in self.rooms)
        if self.house.covers:
            tiles.append(TILE_COVERS)
        return tiles[:MAX_TILES]

    def home_entities(self) -> frozenset[str]:
        """Everything the home screen shows — subscribed while any tablet is on."""
        ids: set[str] = set()
        header = self.header
        ids.update(e for e in (header.weather, header.alarm) if e)
        ids.update(m.entity for m in header.modes)
        ids.update(p.entity for p in header.persons)
        ids.update(e for e in (self.house.lights, self.house.covers) if e)
        ids.update(ref.entity for ref in self.house.light_groups)
        for room in self.rooms:
            ids.update(e for e in (room.light, room.presence, room.temperature, room.humidity) if e)
            if room.covers:
                ids.add(room.covers[0].entity)
        strip = self.strip
        if strip.calendar and strip.calendar.waste:
            ids.add(strip.calendar.waste)
        if strip.energy:
            energy = strip.energy
            ids.update(e for e in (energy.power, energy.price, energy.month_energy, energy.month_cost) if e)
        ids.update(ref.entity for ref in strip.devices)
        ids.update(ref.entity for ref in strip.vacuums)
        if self.night.mode_entity:
            ids.add(self.night.mode_entity)
        ids.update(v.entity for v in self.night.values)
        return frozenset(ids)

    def room_entities(self, room_id: str) -> frozenset[str]:
        """What the room popup needs on top of the home screen."""
        room = self.room(room_id)
        if room is None:
            return frozenset()
        ids: set[str] = set()
        for group in (room.lights, room.switches, room.scenes, room.covers, room.sensors):
            ids.update(ref.entity for ref in group)
        if room.media:
            ids.add(room.media)
        return frozenset(ids) - self.home_entities()

    def extra_attributes(self) -> dict[str, tuple[str, ...]]:
        """entity id → attributes the operator opted into."""
        extra: dict[str, set[str]] = {}
        for ref in self._refs():
            if ref.attributes:
                extra.setdefault(ref.entity, set()).update(ref.attributes)
        return {entity: tuple(sorted(names)) for entity, names in extra.items()}

    def _refs(self) -> list[EntityRef]:
        refs: list[EntityRef] = list(self.house.light_groups) + list(self.strip.devices) + list(self.strip.vacuums)
        for room in self.rooms:
            refs += list(room.lights) + list(room.switches) + list(room.scenes) + list(room.covers) + list(room.sensors)
        return refs

    def action_rules(self) -> dict[str, ActionRule]:
        """The positive list: entity id → what a tablet may do with it.

        An entity that appears in several places gets the most restrictive
        combination — the intersection of the actions, readonly if any place
        says readonly.
        """
        rules: dict[str, ActionRule] = {}

        def add(entity: str | None, *, room: Room | None = None, actions: list[str] | None = None) -> None:
            if not entity:
                return
            domain = domain_of(entity)
            available = DOMAIN_ACTIONS.get(domain)
            if not available:
                return  # display only
            allowed = frozenset(available) if actions is None else frozenset(actions) & frozenset(available)
            rule = ActionRule(
                entity_id=entity,
                domain=domain,
                actions=allowed,
                readonly=bool(room and room.readonly),
                confirm=bool(room and room.confirm),
                room=room.id if room else None,
            )
            previous = rules.get(entity)
            rules[entity] = rule if previous is None else previous.merge(rule)

        for mode in self.header.modes:
            add(mode.entity)
        add(self.house.lights)
        add(self.house.covers)
        for ref in self.house.light_groups:
            add(ref.entity, actions=ref.actions)
        for room in self.rooms:
            add(room.light, room=room)
            add(room.media, room=room)
            for group in (room.lights, room.switches, room.scenes, room.covers):
                for ref in group:
                    add(ref.entity, room=room, actions=ref.actions)
        for ref in self.strip.devices:
            add(ref.entity, actions=ref.actions)
        for ref in self.strip.vacuums:
            add(ref.entity, actions=ref.actions)
        return rules

    def etag(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]

    def client_view(self, tile_order: list[str] | None = None) -> dict[str, Any]:
        """The configuration as a tablet gets it. ``tile_order`` is a tablet's
        own order; ids that no longer exist are dropped, missing ones are not
        appended (an operator who lists six tiles wants six)."""
        available = set(self.default_tiles()) | {room.id for room in self.rooms}
        if self.house.lights:
            available.add(TILE_ALL_LIGHTS)
        if self.house.covers:
            available.add(TILE_COVERS)
        order = [t for t in (tile_order or []) if t in available]
        tiles = (order or self.default_tiles())[:MAX_TILES]
        rules = self.action_rules()
        return {
            "version": self.version,
            "title": self.title,
            "header": self.header.model_dump(mode="json"),
            "house": {
                "lights": self.house.lights,
                "covers": self.house.covers,
                "light_groups": [
                    {"entity": ref.entity, "name": ref.name, "icon": ref.icon} for ref in self.house.light_groups
                ],
            },
            "tiles": tiles,
            "rooms": {room.id: room.model_dump(mode="json", exclude_none=True) for room in self.rooms},
            "strip": self.strip.model_dump(mode="json", exclude_none=True),
            "tasks": [{"id": t.id, "label": t.label} for t in self.tasks.lists],
            "night": self.night.model_dump(mode="json", exclude_none=True),
            # What the UI may offer per entity — the server checks again.
            "entities": {
                entity: {"actions": sorted(rule.actions), "readonly": rule.readonly, "confirm": rule.confirm}
                for entity, rule in sorted(rules.items())
            },
        }


@dataclass(frozen=True)
class ActionRule:
    entity_id: str
    domain: str
    actions: frozenset[str]
    readonly: bool = False
    confirm: bool = False
    room: str | None = None

    def merge(self, other: ActionRule) -> ActionRule:
        return ActionRule(
            entity_id=self.entity_id,
            domain=self.domain,
            actions=self.actions & other.actions,
            readonly=self.readonly or other.readonly,
            confirm=self.confirm or other.confirm,
            room=self.room or other.room,
        )


def _format_errors(exc: ValidationError) -> list[str]:
    lines: list[str] = []
    for error in exc.errors():
        path = ".".join(str(part) for part in error.get("loc", ()))
        message = str(error.get("msg", "invalid")).removeprefix("Value error, ")
        lines.append(f"{path}: {message}" if path else message)
    return lines


def parse_config(text: str) -> DashboardConfig:
    """Parse and validate dashboard YAML. Raises ``ConfigError`` with every
    problem found, not just the first."""
    if len(text.encode("utf-8")) > MAX_YAML_BYTES:
        raise ConfigError([f"configuration is larger than {MAX_YAML_BYTES} bytes"])
    try:
        # safe_load: plain data only, no Python object tags.
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark is not None else ""
        raise ConfigError([f"YAML syntax error{where}: {getattr(exc, 'problem', None) or exc}"]) from exc
    if not isinstance(data, dict):
        raise ConfigError(["the configuration must be a YAML mapping with at least 'version: 1'"])
    try:
        return DashboardConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(_format_errors(exc)) from exc
