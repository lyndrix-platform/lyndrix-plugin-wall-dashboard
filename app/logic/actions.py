"""The positive list for service calls.

A tablet never talks to Home Assistant. It asks the plugin to run one action
on one entity, and the plugin runs it only when all of this holds:

1. the entity is in the dashboard configuration in a place that can be
   switched (a sensor or the alarm panel never is),
2. the action is a service of the entity's domain that the catalog knows and
   the configuration did not remove for this entity,
3. the room is not read-only, and a room that asks for confirmation got one,
4. every parameter is known for that service and inside its range.

Everything else is refused with a reason. The call that goes to Home Assistant
is rebuilt from validated values — nothing from the request body is passed
through.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..model.catalog import DOMAIN_ACTIONS, Param
from ..model.config import ENTITY_RE, ActionRule


class ActionDenied(Exception):
    """The request is not on the positive list. ``status`` is the HTTP status."""

    def __init__(self, message: str, status: int = 403, code: str = "denied") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class ServiceCall:
    """A validated call, ready for Home Assistant."""

    domain: str
    service: str
    entity_id: str
    data: dict[str, Any] = field(default_factory=dict)


def _coerce(name: str, param: Param, value: Any) -> Any:
    if param.kind == "str":
        if not isinstance(value, str) or not param.min <= len(value) <= param.max:
            raise ActionDenied(
                f"parameter '{name}' must be text of {param.min:g}–{param.max:g} characters", 422, "bad_parameter"
            )
        return value
    if isinstance(value, bool):
        raise ActionDenied(f"parameter '{name}' must be a number", 422, "bad_parameter")
    if param.kind == "rgb":
        if (
            not isinstance(value, (list, tuple))
            or len(value) != 3
            or any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 255 for v in value)
        ):
            raise ActionDenied(f"parameter '{name}' must be three integers 0–255", 422, "bad_parameter")
        return [int(v) for v in value]
    if not isinstance(value, (int, float)):
        raise ActionDenied(f"parameter '{name}' must be a number", 422, "bad_parameter")
    if param.kind == "int":
        if isinstance(value, float) and not value.is_integer():
            raise ActionDenied(f"parameter '{name}' must be a whole number", 422, "bad_parameter")
        number: Any = int(value)
    else:
        number = float(value)
    if not param.min <= number <= param.max:
        raise ActionDenied(f"parameter '{name}' must be between {param.min:g} and {param.max:g}", 422, "bad_parameter")
    return number


def authorize(
    rules: Mapping[str, ActionRule],
    entity_id: Any,
    action: Any,
    data: Mapping[str, Any] | None = None,
    *,
    confirmed: bool = False,
) -> ServiceCall:
    """Check a tablet's request against the positive list and build the call."""
    if not isinstance(entity_id, str) or not ENTITY_RE.match(entity_id):
        raise ActionDenied("entity id is malformed", 422, "bad_entity")
    if not isinstance(action, str):
        raise ActionDenied("action is missing", 422, "bad_action")
    rule = rules.get(entity_id)
    if rule is None:
        raise ActionDenied(f"'{entity_id}' is not a switchable entity of this dashboard", 403, "unknown_entity")
    if action not in rule.actions:
        raise ActionDenied(f"'{action}' is not allowed for '{entity_id}'", 403, "action_not_allowed")
    if rule.readonly:
        raise ActionDenied("this room is display only on wall tablets", 403, "readonly")
    if rule.confirm and not confirmed:
        raise ActionDenied("this room asks for confirmation before switching", 409, "confirmation_required")

    params = DOMAIN_ACTIONS[rule.domain][action]
    supplied = dict(data or {})
    unknown = sorted(set(supplied) - set(params))
    if unknown:
        raise ActionDenied(f"unknown parameter(s) for {action}: {', '.join(unknown)}", 422, "bad_parameter")
    clean: dict[str, Any] = {}
    for name, param in params.items():
        if name in supplied:
            clean[name] = _coerce(name, param, supplied[name])
        elif param.required:
            raise ActionDenied(f"parameter '{name}' is required for {action}", 422, "bad_parameter")
    return ServiceCall(domain=rule.domain, service=action, entity_id=entity_id, data=clean)
