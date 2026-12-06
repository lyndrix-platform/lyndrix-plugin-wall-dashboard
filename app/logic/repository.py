"""Database access for configuration, tablets and timers.

Plain synchronous functions — the service calls them through
``asyncio.to_thread``. Each one is a single short transaction.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select

from ..model import database
from ..model.models import ConfigDoc, Notice, Tablet, Timer, utcnow

CLIENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

MIN_TIMER_SECONDS = 1
MAX_TIMER_SECONDS = 24 * 3600
MAX_RUNNING_TIMERS = 20
# A finished timer stays visible this long so someone can see "done" on the wall.
FINISHED_VISIBLE = timedelta(minutes=10)
MAX_NOTICES = 20
MAX_NOTICE_MINUTES = 7 * 24 * 60
NOTICE_LEVELS = frozenset({"info", "ok", "warn", "alert"})
NOTICE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}$")
ICON_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
LAST_SEEN_RESOLUTION = timedelta(minutes=1)


class NotFound(Exception):
    pass


class Invalid(ValueError):
    pass


# ── Configuration document ────────────────────────────────────────────────────


def load_config_doc() -> dict[str, Any] | None:
    with database.get_session() as session:
        doc = session.get(ConfigDoc, 1)
        if doc is None:
            return None
        return {"yaml": doc.yaml_text, "etag": doc.etag, "updated_at": doc.updated_at, "updated_by": doc.updated_by}


def save_config_doc(yaml_text: str, etag: str, updated_by: str) -> None:
    def _write() -> None:
        with database.get_session() as session:
            doc = session.get(ConfigDoc, 1)
            if doc is None:
                session.add(
                    ConfigDoc(id=1, yaml_text=yaml_text, etag=etag, updated_at=utcnow(), updated_by=updated_by[:120])
                )
            else:
                doc.yaml_text = yaml_text
                doc.etag = etag
                doc.updated_at = utcnow()
                doc.updated_by = updated_by[:120]
            session.commit()

    database.retry_write(_write)


# ── Tablets ───────────────────────────────────────────────────────────────────


def check_client_id(client_id: Any) -> str:
    if not isinstance(client_id, str) or not CLIENT_ID_RE.match(client_id):
        raise Invalid("client id must be 1–64 characters of a-z, 0-9, '-' or '_'")
    return client_id


def list_tablets() -> list[dict[str, Any]]:
    with database.get_session() as session:
        return [t.to_dict() for t in session.scalars(select(Tablet).order_by(Tablet.client_id))]


def get_tablet(client_id: str) -> dict[str, Any] | None:
    with database.get_session() as session:
        tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
        return tablet.to_dict() if tablet else None


def upsert_tablet(client_id: str, *, name: str, room: str | None, tile_order: list[str]) -> dict[str, Any]:
    check_client_id(client_id)

    def _write() -> dict[str, Any]:
        with database.get_session() as session:
            tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
            if tablet is None:
                tablet = Tablet(client_id=client_id, created_at=utcnow())
                session.add(tablet)
            tablet.name = name[:120]
            tablet.room = room
            tablet.tile_order = json.dumps(tile_order) if tile_order else None
            tablet.updated_at = utcnow()
            session.commit()
            return tablet.to_dict()

    return database.retry_write(_write)


def delete_tablet(client_id: str) -> None:
    def _write() -> None:
        with database.get_session() as session:
            tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
            if tablet is None:
                raise NotFound(f"tablet '{client_id}' does not exist")
            # ON DELETE SET NULL keeps its timers; done by the database.
            session.delete(tablet)
            session.commit()

    database.retry_write(_write)


def touch_tablet(client_id: str) -> None:
    """Record that a tablet connected. At most one write per minute per tablet."""

    def _write() -> None:
        with database.get_session() as session:
            tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
            now = utcnow()
            if tablet is None or (tablet.last_seen_at and now - tablet.last_seen_at < LAST_SEEN_RESOLUTION):
                return
            tablet.last_seen_at = now
            session.commit()

    database.retry_write(_write)


# ── Timers ────────────────────────────────────────────────────────────────────


def _prune(session: Any, now: datetime) -> None:
    session.execute(delete(Timer).where(Timer.ends_at < now - FINISHED_VISIBLE))


def list_timers(now: datetime | None = None) -> list[dict[str, Any]]:
    """Running timers plus those that finished within the last ten minutes."""
    current = now or utcnow()
    with database.get_session() as session:
        rows = session.execute(
            select(Timer, Tablet.client_id)
            .outerjoin(Tablet, Tablet.id == Timer.tablet_id)
            .where(Timer.ends_at >= current - FINISHED_VISIBLE)
            .order_by(Timer.ends_at, Timer.id)
        ).all()
        return [timer.to_dict(current, client_id) for timer, client_id in rows]


def create_timer(
    *,
    label: str,
    seconds: int,
    client_id: str | None = None,
    room: str | None = None,
    created_by: str = "",
    source: str = "tablet",
    now: datetime | None = None,
) -> dict[str, Any]:
    label = (label or "").strip()
    if not label or len(label) > 80:
        raise Invalid("a timer needs a label of 1–80 characters")
    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, int)
        or not MIN_TIMER_SECONDS <= seconds <= MAX_TIMER_SECONDS
    ):
        raise Invalid(f"timer length must be {MIN_TIMER_SECONDS}–{MAX_TIMER_SECONDS} seconds")
    if client_id is not None:
        check_client_id(client_id)
    current = now or utcnow()

    def _write() -> dict[str, Any]:
        with database.get_session() as session:
            _prune(session, current)
            running = session.scalar(select(func.count()).select_from(Timer).where(Timer.ends_at > current))
            if (running or 0) >= MAX_RUNNING_TIMERS:
                raise Invalid(f"there are already {MAX_RUNNING_TIMERS} timers running")
            tablet = None
            if client_id is not None:
                tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
                if tablet is None:
                    raise NotFound(f"tablet '{client_id}' is not registered")
            timer = Timer(
                tablet_id=tablet.id if tablet else None,
                room=room or (tablet.room if tablet else None),
                label=label,
                duration_seconds=seconds,
                started_at=current,
                ends_at=current + timedelta(seconds=seconds),
                created_by=created_by[:120],
                source=source[:32],
            )
            session.add(timer)
            session.commit()
            return timer.to_dict(current, client_id)

    return database.retry_write(_write)


def delete_timer(timer_id: int) -> None:
    def _write() -> None:
        with database.get_session() as session:
            timer = session.get(Timer, timer_id)
            if timer is None:
                raise NotFound(f"timer {timer_id} does not exist")
            session.delete(timer)
            session.commit()

    database.retry_write(_write)


def counts() -> dict[str, int]:
    """One cheap query per table for health()."""
    with database.get_session() as session:
        return {
            "tablets": session.scalar(select(func.count()).select_from(Tablet)) or 0,
            "timers": session.scalar(select(func.count()).select_from(Timer)) or 0,
        }


# ── Notices (chips sent by automations or services) ──────────────────────────


def list_notices(now: datetime | None = None) -> list[dict[str, Any]]:
    current = now or utcnow()
    with database.get_session() as session:
        rows = session.scalars(
            select(Notice)
            .where((Notice.expires_at.is_(None)) | (Notice.expires_at > current))
            .order_by(Notice.created_at.desc(), Notice.id.desc())
        ).all()
        return [row.to_dict() for row in rows]


def put_notice(
    *,
    text: str,
    key: str | None = None,
    icon: str | None = None,
    level: str = "info",
    room: str | None = None,
    minutes: int | None = None,
    source: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    text = " ".join((text or "").split())
    if not text or len(text) > 160:
        raise Invalid("a notice needs a text of 1–160 characters")
    if key is not None and not NOTICE_KEY_RE.match(key):
        raise Invalid("key must be 1–64 characters: a-z, 0-9, _ . : -")
    if icon is not None and not ICON_RE.match(icon):
        raise Invalid("icon must be an icon name like 'local_laundry_service'")
    if level not in NOTICE_LEVELS:
        raise Invalid(f"level must be one of {', '.join(sorted(NOTICE_LEVELS))}")
    if minutes is not None and (isinstance(minutes, bool) or not 1 <= minutes <= MAX_NOTICE_MINUTES):
        raise Invalid(f"minutes must be 1–{MAX_NOTICE_MINUTES}")
    current = now or utcnow()

    def _write() -> dict[str, Any]:
        with database.get_session() as session:
            session.execute(delete(Notice).where(Notice.expires_at.is_not(None), Notice.expires_at <= current))
            notice = session.scalar(select(Notice).where(Notice.key == key)) if key else None
            if notice is None:
                active = session.scalar(select(func.count()).select_from(Notice)) or 0
                if active >= MAX_NOTICES:
                    raise Invalid(f"there are already {MAX_NOTICES} notices")
                notice = Notice(key=key)
                session.add(notice)
            notice.text = text
            notice.icon = icon or "info"
            notice.level = level
            notice.room = room
            notice.created_at = current
            notice.expires_at = current + timedelta(minutes=minutes) if minutes else None
            notice.source = source[:64]
            session.commit()
            return notice.to_dict()

    return database.retry_write(_write)


def delete_notice(*, notice_id: int | None = None, key: str | None = None) -> None:
    def _write() -> None:
        with database.get_session() as session:
            if notice_id is not None:
                notice = session.get(Notice, notice_id)
            else:
                notice = session.scalar(select(Notice).where(Notice.key == key))
            if notice is None:
                raise NotFound("no such notice")
            session.delete(notice)
            session.commit()

    database.retry_write(_write)
