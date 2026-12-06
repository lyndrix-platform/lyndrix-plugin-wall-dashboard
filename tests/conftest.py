"""Test bootstrap and shared fixtures.

The suite runs in two places:

* inside the dev core container (``PYTHONPATH=/app``) against the real
  ``core.api`` — ``core.services`` must be imported first there (circular
  import in lyndrix-core; the runtime loads services first via main.py);
* on a bare checkout with only ``requirements-dev.txt`` installed. Then a
  minimal stand-in for ``core.api`` is installed below. It covers exactly the
  names this plugin imports, so a new import from the core fails here loudly.
"""

import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:  # pragma: no cover - only inside the core container
    import core.services  # noqa: F401

    HAVE_CORE = True
except Exception:
    HAVE_CORE = False


from tests.core_stub import install_core_stub  # noqa: E402

if not HAVE_CORE:
    install_core_stub()

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

EXAMPLE = REPO_ROOT / "examples" / "dashboard.example.yaml"


@pytest.fixture(scope="session")
def example_yaml() -> str:
    return EXAMPLE.read_text(encoding="utf-8")


@pytest.fixture()
def config(example_yaml):
    from app.model.config import parse_config

    return parse_config(example_yaml)


@pytest.fixture()
def db(monkeypatch):
    """In-memory SQLite with foreign keys enforced, like MariaDB does — so a
    wrong flush order or a dangling reference fails here too."""
    from app.model import database

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda conn, _rec: conn.execute("PRAGMA foreign_keys=ON"))
    monkeypatch.setattr(
        database,
        "db_instance",
        SimpleNamespace(engine=engine, SessionLocal=sessionmaker(bind=engine), is_connected=True),
    )
    database.ensure_tables()
    return engine


class FakeCtx:
    """Records emits; settings come from a dict."""

    def __init__(self, settings=None):
        self.settings = dict(settings or {})
        self.events = []
        self.log = logging.getLogger("test.wall_dashboard")

    def emit(self, topic, payload, cluster=False):
        self.events.append((topic, payload, cluster))

    def get_all_settings(self):
        return dict(self.settings)

    def topics(self):
        return [topic for topic, _payload, _cluster in self.events]


@pytest.fixture()
def fake_ctx():
    return FakeCtx({"demo_mode": True})
