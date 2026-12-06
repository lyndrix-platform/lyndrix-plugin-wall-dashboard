"""Entity state cache and the diff that goes to tablets.

Home Assistant sends whole state objects with dozens of attributes; a wall
tablet needs a handful. The store keeps, per entity, the state string, the
attributes on the positive list and the time of the last state change — and
reports for every update exactly the fields that changed. An update that only
touches attributes nobody forwards produces no event at all.

Wire format (also the tablet's cache shape)::

    {"s": "on", "a": {"brightness": 158}, "lc": 1765000000}

A delta carries only changed keys; an attribute that disappeared is ``None``.
A removed entity is the delta ``None``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from ..model.catalog import allowed_attributes

MAX_STRING = 200
MAX_LIST = 32

AttributeFilter = Callable[[str], frozenset[str]]


def clean_value(value: Any) -> Any:
    """Reduce an attribute value to something small and inert: scalars, short
    strings, short flat lists. Anything else (nested objects, long blobs) is
    dropped by returning ``None``."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return value[:MAX_STRING]
    if isinstance(value, (list, tuple)):
        if len(value) > MAX_LIST or any(isinstance(item, (list, tuple, dict)) for item in value):
            return None
        return [clean_value(item) for item in value]
    return None


def _timestamp(value: Any) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    return None


class StateStore:
    """Not thread-safe by design: only the event loop touches it."""

    def __init__(self, extra_attributes: Mapping[str, Iterable[str]] | None = None) -> None:
        self._states: dict[str, dict[str, Any]] = {}
        self._extra: dict[str, tuple] = {}
        self._allowed: dict[str, frozenset[str]] = {}
        self.configure(extra_attributes or {})

    def configure(self, extra_attributes: Mapping[str, Iterable[str]]) -> None:
        """Set the operator's per-entity attribute opt-ins. Cached attributes
        that are no longer allowed are dropped on the next full state."""
        self._extra = {entity: tuple(names) for entity, names in extra_attributes.items()}
        self._allowed.clear()

    def _attrs_for(self, entity_id: str) -> frozenset[str]:
        allowed = self._allowed.get(entity_id)
        if allowed is None:
            allowed = allowed_attributes(entity_id, self._extra.get(entity_id, ()))
            self._allowed[entity_id] = allowed
        return allowed

    # ── Reads ────────────────────────────────────────────────────────────────

    def get(self, entity_id: str) -> dict[str, Any] | None:
        return self._states.get(entity_id)

    def snapshot(self, entity_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """Copies of the cached states for the given ids; unknown ids are simply
        absent (the tablet shows them as unreachable)."""
        result: dict[str, dict[str, Any]] = {}
        for entity_id in entity_ids:
            state = self._states.get(entity_id)
            if state is not None:
                result[entity_id] = {"s": state["s"], "a": dict(state["a"]), "lc": state["lc"]}
        return result

    def __len__(self) -> int:
        return len(self._states)

    def __contains__(self, entity_id: object) -> bool:
        return entity_id in self._states

    # ── Writes (each returns the delta to forward, or None) ──────────────────

    def set_full(self, entity_id: str, compressed: Mapping[str, Any]) -> dict[str, Any] | None:
        """Apply a complete state in Home Assistant's compressed form
        (``{"s": …, "a": {…}, "lc": …}``)."""
        allowed = self._attrs_for(entity_id)
        raw_attrs = compressed.get("a") or {}
        attrs = {key: clean_value(raw_attrs[key]) for key in allowed if key in raw_attrs}
        new = {"s": str(compressed.get("s", "unknown")), "a": attrs, "lc": _timestamp(compressed.get("lc"))}
        old = self._states.get(entity_id)
        self._states[entity_id] = new
        if old is None:
            return {"s": new["s"], "a": dict(attrs), "lc": new["lc"]}
        delta: dict[str, Any] = {}
        if old["s"] != new["s"]:
            delta["s"] = new["s"]
        changed = {key: value for key, value in attrs.items() if old["a"].get(key, _MISSING) != value}
        changed.update({key: None for key in old["a"] if key not in attrs})
        if changed:
            delta["a"] = changed
        if delta and old["lc"] != new["lc"]:
            delta["lc"] = new["lc"]
        return delta or None

    def apply_diff(
        self, entity_id: str, plus: Mapping[str, Any] | None, minus: Mapping[str, Any] | None
    ) -> dict[str, Any] | None:
        """Apply a Home Assistant state diff (``{"+": …, "-": …}``)."""
        plus = plus or {}
        old = self._states.get(entity_id)
        if old is None:
            # A diff for something we never saw whole: take what it carries.
            return self.set_full(entity_id, plus)
        allowed = self._attrs_for(entity_id)
        delta: dict[str, Any] = {}
        if "s" in plus and str(plus["s"]) != old["s"]:
            old["s"] = str(plus["s"])
            delta["s"] = old["s"]
        changed: dict[str, Any] = {}
        for key, value in (plus.get("a") or {}).items():
            if key not in allowed:
                continue
            value = clean_value(value)
            if old["a"].get(key, _MISSING) != value:
                old["a"][key] = value
                changed[key] = value
        for key in (minus or {}).get("a") or ():
            if key in old["a"]:
                del old["a"][key]
                changed[key] = None
        if changed:
            delta["a"] = changed
        stamp = _timestamp(plus.get("lc"))
        if stamp is not None and stamp != old["lc"]:
            old["lc"] = stamp
            if delta:
                delta["lc"] = stamp
        return delta or None

    def remove(self, entity_id: str) -> bool:
        """Forget an entity. True when there was something to forget."""
        return self._states.pop(entity_id, None) is not None

    def clear(self) -> None:
        self._states.clear()


_MISSING = object()
