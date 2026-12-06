"""SQLAlchemy models for the wall dashboard.

Four small tables in the shared database, so every core instance sees the
same configuration, tablets and timers:

* ``wall_dashboard_config``  — the dashboard YAML (one row),
* ``wall_dashboard_tablets`` — one row per wall tablet: its room and tile order,
* ``wall_dashboard_timers``  — kitchen-style timers, optionally tied to a tablet,
* ``wall_dashboard_notices`` — chips an automation or a service sent ("washer done").

Timestamps are naive UTC; the API speaks epoch seconds.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class _Base(DeclarativeBase):
    """Own metadata: ``create_all`` touches only this plugin's tables."""


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def epoch(value: datetime | None) -> int | None:
    if value is None:
        return None
    return int(value.replace(tzinfo=UTC).timestamp())


class ConfigDoc(_Base):
    __tablename__ = "wall_dashboard_config"

    # Always 1 — a single document, replaced as a whole.
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    yaml_text: Mapped[str] = mapped_column(Text, nullable=False)
    etag: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")


class Tablet(_Base):
    __tablename__ = "wall_dashboard_tablets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # What the tablet sends as ?client=…, e.g. "tablet-livingroom".
    client_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    # Room id from the dashboard configuration the tablet hangs in.
    room: Mapped[str | None] = mapped_column(String(48), nullable=True)
    # JSON list of tile ids; NULL = the configuration's default order.
    tile_order: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def tiles(self) -> list[str]:
        if not self.tile_order:
            return []
        try:
            data = json.loads(self.tile_order)
        except ValueError:
            return []
        return [str(item) for item in data] if isinstance(data, list) else []

    def to_dict(self) -> dict[str, Any]:
        return {
            "client_id": self.client_id,
            "name": self.name,
            "room": self.room,
            "tile_order": self.tiles(),
            "created_at": epoch(self.created_at),
            "updated_at": epoch(self.updated_at),
            "last_seen_at": epoch(self.last_seen_at),
        }


class Timer(_Base):
    __tablename__ = "wall_dashboard_timers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # The tablet the timer was started on. Removing a tablet keeps its timers
    # running (SET NULL) — the pasta does not care which screen was replaced.
    tablet_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("wall_dashboard_tablets.id", ondelete="SET NULL"), nullable=True, index=True
    )
    room: Mapped[str | None] = mapped_column(String(48), nullable=True)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    ends_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    # Who asked for it: "tablet", "api" or a voice assistant later.
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="tablet")

    def to_dict(self, now: datetime | None = None, client_id: str | None = None) -> dict[str, Any]:
        current = now or utcnow()
        return {
            "id": self.id,
            "label": self.label,
            "room": self.room,
            "client_id": client_id,
            "duration_seconds": self.duration_seconds,
            "started_at": epoch(self.started_at),
            "ends_at": epoch(self.ends_at),
            "finished": self.ends_at <= current,
            "source": self.source,
        }


class Notice(_Base):
    __tablename__ = "wall_dashboard_notices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # The sender's own name for it; sending the same key again replaces the chip.
    key: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    text: Mapped[str] = mapped_column(String(160), nullable=False)
    icon: Mapped[str] = mapped_column(String(48), nullable=False, default="info")
    # "info" | "ok" | "warn" | "alert"
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    room: Mapped[str | None] = mapped_column(String(48), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "key": self.key,
            "text": self.text,
            "icon": self.icon,
            "level": self.level,
            "room": self.room,
            "created_at": epoch(self.created_at),
            "expires_at": epoch(self.expires_at),
        }
