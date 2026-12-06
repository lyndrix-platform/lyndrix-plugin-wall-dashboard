"""A stand-in for Home Assistant, for demos and UI work.

With the setting *demo mode* on, the plugin never opens a connection. This
backend invents a plausible state for every entity in the configuration, lets
tablets switch them, and nudges one sensor every few seconds so the live
stream has something to carry. It speaks the same callback protocol as the
real client, so everything above it — cache, diff, batching, positive list —
runs exactly as in production.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import re
import time
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from ..model.catalog import domain_of
from .ha_client import BackendError, BackendStatus, StatesCallback, StatusCallback

TICK_SECONDS = 5.0


# What a demo house-mode select offers; the example configuration uses these.
DEMO_OPTIONS = ("Tag", "Abend", "Nacht", "Schlafen")


def _seed(entity_id: str) -> int:
    return int.from_bytes(hashlib.sha256(entity_id.encode("utf-8")).digest()[:4], "big")


def _sensor(entity_id: str, seed: int) -> dict[str, Any]:
    name = entity_id.split(".", 1)[1]
    if re.search(r"cpu|core|package|disk|node|server|nas", name) and "temp" in name:
        return {"s": f"{34 + seed % 260 / 10:.1f}", "a": {"unit_of_measurement": "°C", "device_class": "temperature"}}
    if "temperature" in name:
        return {"s": f"{18 + seed % 50 / 10:.1f}", "a": {"unit_of_measurement": "°C", "device_class": "temperature"}}
    if "free" in name or "storage" in name:
        return {"s": f"{120 + seed % 900}", "a": {"unit_of_measurement": "GB", "device_class": "data_size"}}
    if "usage" in name or "load" in name:
        return {"s": str(5 + seed % 80), "a": {"unit_of_measurement": "%"}}
    if "humidity" in name:
        return {"s": str(40 + seed % 25), "a": {"unit_of_measurement": "%", "device_class": "humidity"}}
    if "price" in name:
        return {"s": f"{24 + seed % 120 / 10:.1f}", "a": {"unit_of_measurement": "ct/kWh"}}
    if "power" in name:
        return {"s": str(300 + seed % 900), "a": {"unit_of_measurement": "W", "device_class": "power"}}
    if "cost" in name:
        return {"s": f"{80 + seed % 900 / 10:.2f}", "a": {"unit_of_measurement": "€"}}
    if "energy" in name:
        return {"s": str(200 + seed % 400), "a": {"unit_of_measurement": "kWh", "device_class": "energy"}}
    if "waste" in name:
        return {"s": "Gelber Sack morgen", "a": {}}
    if "alarm" in name:
        return {"s": "06:15", "a": {}}
    return {"s": str(seed % 100), "a": {}}


def initial_state(entity_id: str, now: float) -> dict[str, Any]:
    """A deterministic invented state in Home Assistant's compressed form."""
    domain = domain_of(entity_id)
    seed = _seed(entity_id)
    on = seed % 3 == 0
    state: dict[str, Any]
    if domain == "light":
        # Every other lamp can show colours as well, like a mixed real house.
        modes = ["color_temp", "hs"] if seed % 2 == 0 else ["color_temp"]
        state = {"s": "on" if on else "off", "a": {"supported_color_modes": modes}}
        if on:
            state["a"].update(brightness=60 + seed % 190, color_temp_kelvin=2700, color_mode="color_temp")
    elif domain in ("switch", "input_boolean", "fan"):
        # A light automation is on unless someone switched it off.
        state = {"s": "on" if on or "auto" in entity_id else "off", "a": {}}
    elif domain == "cover":
        position = (seed % 5) * 25
        state = {"s": "closed" if position == 0 else "open", "a": {"current_position": position}}
    elif domain == "sensor":
        state = _sensor(entity_id, seed)
    elif domain == "binary_sensor":
        name = entity_id.split(".", 1)[1]
        quiet = next((c for c in ("smoke", "problem", "fault", "battery", "end_of_life") if c in name), None)
        if "healthy" in name or "online" in name:
            state = {"s": "on", "a": {"device_class": "connectivity"} if "online" in name else {}}
        elif quiet:
            # A demo house is not on fire: alarms and faults start quiet.
            state = {"s": "off", "a": {"device_class": "smoke" if quiet == "smoke" else "problem"}}
        else:
            device_class = next((c for c in ("window", "door", "motion") if c in name), "occupancy")
            state = {"s": "on" if seed % 4 == 0 else "off", "a": {"device_class": device_class}}
    elif domain in ("input_select", "select"):
        state = {"s": DEMO_OPTIONS[0], "a": {"options": list(DEMO_OPTIONS)}}
    elif domain == "climate":
        current = 18 + seed % 50 / 10
        state = {
            "s": "heat",
            "a": {
                "current_temperature": current,
                "temperature": 21.0,
                "hvac_action": "heating" if current < 21 else "idle",
                "min_temp": 7,
                "max_temp": 30,
                "target_temp_step": 0.5,
            },
        }
    elif domain == "weather":
        state = {"s": "cloudy", "a": {"temperature": 3, "temperature_unit": "°C", "humidity": 81}}
    elif domain in ("person", "device_tracker"):
        state = {"s": "home" if seed % 3 else "not_home", "a": {}}
    elif domain == "alarm_control_panel":
        state = {"s": "disarmed", "a": {}}
    elif domain == "media_player":
        state = {"s": "playing", "a": {"media_title": "Jazz am Abend", "media_artist": "Radio", "volume_level": 0.3}}
    elif domain == "vacuum":
        state = {"s": "docked", "a": {"battery_level": 100, "status": "Docked"}}
    else:
        state = {"s": "unknown", "a": {}}
    state["lc"] = now - seed % 3600
    return state


class DemoBackend:
    def __init__(self, *, on_states: StatesCallback, on_status: StatusCallback, tick: float = TICK_SECONDS) -> None:
        self._on_states = on_states
        self._on_status = on_status
        self._tick = tick
        self.status = BackendStatus("idle")
        self._scopes: dict[str, frozenset[str]] = {}
        self._states: dict[str, dict[str, Any]] = {}
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self.status = BackendStatus("demo")
        self._on_status(self.status)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._ticker(), name="wall_dashboard:demo")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self.status = BackendStatus("idle")
        self._on_status(self.status)

    async def add_scope(self, scope: str, entity_ids: frozenset[str]) -> None:
        self._scopes[scope] = entity_ids
        now = time.time()
        added = {}
        for entity_id in sorted(entity_ids):
            added[entity_id] = self._states.setdefault(entity_id, initial_state(entity_id, now))
        self._on_states(scope, added, {}, [], True)

    async def remove_scope(self, scope: str) -> None:
        self._scopes.pop(scope, None)

    def _scope_of(self, entity_id: str) -> str | None:
        return next((scope for scope, ids in self._scopes.items() if entity_id in ids), None)

    def _change(self, entity_id: str, state: str | None = None, **attrs: Any) -> None:
        current = self._states.setdefault(entity_id, initial_state(entity_id, time.time()))
        plus: dict[str, Any] = {"lc": time.time()}
        if state is not None:
            current["s"] = state
            plus["s"] = state
        if attrs:
            current["a"].update(attrs)
            plus["a"] = attrs
        scope = self._scope_of(entity_id)
        if scope is not None:
            self._on_states(scope, {}, {entity_id: {"+": plus}}, [], False)

    async def _ticker(self) -> None:
        step = 0
        while True:
            await asyncio.sleep(self._tick)
            step += 1
            sensors = sorted(e for e in self._states if e.startswith("sensor.") and "power" in e)
            for entity_id in sensors:
                self._change(entity_id, str(600 + (step * 137 + _seed(entity_id)) % 500))

    async def call_service(
        self,
        domain: str,
        service: str,
        data: Mapping[str, Any] | None = None,
        *,
        entity_id: str | None = None,
        return_response: bool = False,
    ) -> Any:
        data = dict(data or {})
        if return_response:
            return self._response(domain, service, entity_id)
        if entity_id is None:
            raise BackendError("demo backend needs a target entity")
        current = self._states.setdefault(entity_id, initial_state(entity_id, time.time()))
        is_on = current["s"] == "on"
        if domain in ("light", "switch", "input_boolean", "fan"):
            turn_on = service == "turn_on" or (service == "toggle" and not is_on)
            if not turn_on:
                self._change(entity_id, "off")
            elif domain == "light":
                attrs: dict[str, Any] = {}
                if "brightness_pct" in data:
                    attrs["brightness"] = round(data["brightness_pct"] * 2.55)
                elif "brightness" not in current["a"]:
                    attrs["brightness"] = 200
                # Home Assistant reports which of the two the lamp now shows.
                if "color_temp_kelvin" in data:
                    attrs.update(color_temp_kelvin=data["color_temp_kelvin"], color_mode="color_temp")
                if "rgb_color" in data:
                    attrs.update(rgb_color=list(data["rgb_color"]), color_mode="hs")
                self._change(entity_id, "on", **attrs)
            else:
                self._change(entity_id, "on")
        elif domain == "cover":
            position = {"open_cover": 100, "close_cover": 0}.get(service, data.get("position"))
            if position is not None:
                self._change(entity_id, "closed" if position == 0 else "open", current_position=position)
        elif domain == "media_player":
            if service in ("media_play", "media_pause", "media_play_pause"):
                playing = service == "media_play" or (service == "media_play_pause" and current["s"] != "playing")
                self._change(entity_id, "playing" if playing else "paused")
            elif service == "volume_set":
                self._change(entity_id, volume_level=data["volume_level"])
            elif service in ("media_stop", "turn_off"):
                self._change(entity_id, "off" if service == "turn_off" else "idle")
            elif service == "turn_on":
                self._change(entity_id, "idle")
        elif domain in ("input_select", "select") and service == "select_option":
            self._change(entity_id, str(data["option"]))
        elif domain == "climate" and service == "set_temperature":
            self._change(entity_id, temperature=float(data["temperature"]))
        elif domain == "vacuum":
            self._change(entity_id, {"start": "cleaning", "pause": "paused", "stop": "idle"}.get(service, "docked"))
        elif domain in ("scene", "script"):
            self._change(entity_id, datetime.now().isoformat(timespec="seconds"))
        return None

    def _response(self, domain: str, service: str, entity_id: str | None) -> Any:
        key = entity_id or ""
        if (domain, service) == ("todo", "get_items"):
            summaries = ["Beispielaufgabe eins", "Beispielaufgabe zwei", "Beispielaufgabe drei"]
            return {
                key: {
                    "items": [
                        {"summary": s, "uid": f"demo-{i}", "status": "needs_action"} for i, s in enumerate(summaries)
                    ]
                }
            }
        if (domain, service) == ("calendar", "get_events"):
            today = datetime.now().replace(minute=0, second=0, microsecond=0)
            return {
                key: {
                    "events": [
                        {
                            "summary": "Beispieltermin",
                            "start": (today + timedelta(hours=2)).isoformat(),
                            "end": (today + timedelta(hours=3)).isoformat(),
                        },
                        {
                            "summary": "Ganztägig",
                            "start": (today + timedelta(days=1)).date().isoformat(),
                            "end": (today + timedelta(days=2)).date().isoformat(),
                        },
                    ]
                }
            }
        raise BackendError(f"demo backend has no answer for {domain}.{service}")
