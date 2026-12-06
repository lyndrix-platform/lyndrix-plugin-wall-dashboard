"""Local preview: the real plugin API with the demo backend and the built UI.

No Lyndrix core, no Home Assistant, no network: the API runs on an in-memory
SQLite database, ``core.api`` is replaced by the stand-in the tests use, and
every state comes from ``app/logic/demo.py``. Good for working on the UI and
for screenshots — not a way to run the plugin for real.

    pip install -r requirements-dev.txt uvicorn
    npm install && npm run build && npm run preview:build
    python dev/serve.py            # http://127.0.0.1:8765/?lang=de
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tests.core_stub import FakeIdentity, install_core_stub  # noqa: E402

install_core_stub()

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api.router import PERM_MANAGE, PERM_READ, PERM_WRITE, build_plugin_router  # noqa: E402
from app.logic.demo import DemoBackend  # noqa: E402
from app.logic.service import (  # noqa: E402
    CONFIG_CHANGED_TOPIC,
    NOTICES_CHANGED_TOPIC,
    TIMERS_CHANGED_TOPIC,
    WallDashboardService,
)
from app.model import database  # noqa: E402
from dev.fake_jarvis import PREVIEW_TOKENS, FakeJarvis  # noqa: E402

PLUGIN_ID = "lyndrix.plugin.wall_dashboard"
BUNDLE = REPO_ROOT / "app" / "ui" / "static" / "ui_bundle.js"
HARNESS = REPO_ROOT / "dev" / ".out" / "harness.js"
LOCALES = REPO_ROOT / "locales"
EXAMPLE = REPO_ROOT / "examples" / "dashboard.example.yaml"

PAGE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wall Dashboard — preview</title>
<style>html,body{margin:0;height:100%;background:#0a0e1a}</style>
</head><body><div id="root"></div><script src="/harness.js"></script></body></html>
"""


class PreviewCtx:
    """The part of ``ModuleContext`` the service uses."""

    log = logging.getLogger("wall_dashboard.preview")

    def __init__(self, service: WallDashboardService, settings: dict | None = None) -> None:
        self._service = service
        self._settings = {"demo_mode": True, **(settings or {})}
        self._tasks: set[asyncio.Task[None]] = set()

    def emit(self, topic: str, payload: dict, cluster: bool = False) -> None:
        # The core's bus hands a plugin its own events back; the preview does
        # what entrypoint.py does with them.
        if topic in (TIMERS_CHANGED_TOPIC, NOTICES_CHANGED_TOPIC):
            job = (
                self._service.broadcast_timers() if topic == TIMERS_CHANGED_TOPIC else self._service.broadcast_notices()
            )
            task = asyncio.get_running_loop().create_task(job)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        elif topic == CONFIG_CHANGED_TOPIC:
            self._service.announce_config()

    def get_all_settings(self) -> dict:
        return dict(self._settings)


PREVIEW_NOTIFY_TOKEN = "preview-notify-token-not-real"  # noqa: S105 — local preview only, not a secret


def build_app(*, configured: bool, role: str, jarvis: FakeJarvis | None = None, port: int = 8765) -> FastAPI:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda conn, _rec: conn.execute("PRAGMA foreign_keys=ON"))
    database.db_instance = SimpleNamespace(engine=engine, SessionLocal=sessionmaker(bind=engine), is_connected=True)

    service = WallDashboardService()
    # The webhook works in the preview too: curl -H "Authorization: Bearer <this>" …/notify
    settings: dict[str, str] = {"notify_token": PREVIEW_NOTIFY_TOKEN}
    if jarvis is not None:
        # Plain ws:// is accepted for a loopback host only (app/logic/jarvis.py).
        settings |= {
            "jarvis_url": f"ws://127.0.0.1:{port}/jarvis/{{client}}",
            "jarvis_tokens": ", ".join(f"{c}={t}" for c, t in PREVIEW_TOKENS.items()),
        }
    service.set_context(PreviewCtx(service, settings))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await service.init_db("preview")
        await service.apply_settings()
        if configured:
            await service.save_config(EXAMPLE.read_text(encoding="utf-8"), "preview")
        yield
        await service.shutdown()

    app = FastAPI(lifespan=lifespan)
    permissions = {
        "admin": (PERM_READ, PERM_WRITE, PERM_MANAGE),
        "tablet": (PERM_READ, PERM_WRITE),
        "viewer": (PERM_READ,),
    }[role]
    app.state.identity = FakeIdentity("preview", permissions)
    app.include_router(build_plugin_router(service), prefix=f"/api/plugins/{PLUGIN_ID}")
    if jarvis is not None:
        app.include_router(jarvis.router())

    @app.post("/dev/state/{entity_id}")
    async def set_state(entity_id: str, state: str) -> dict:
        """Change a demo entity by hand (a smoke detector going off, a window opening)."""
        backend = service.backend
        if not isinstance(backend, DemoBackend):
            raise HTTPException(status_code=409, detail="no demo backend running — open the dashboard first")
        backend._change(entity_id, state)
        return {"entity_id": entity_id, "state": state}

    @app.get("/", response_class=HTMLResponse)
    async def page() -> str:
        return PAGE

    @app.get("/harness.js")
    async def harness() -> FileResponse:
        if not HARNESS.exists():
            raise HTTPException(status_code=404, detail="Run `npm run preview:build` first.")
        return FileResponse(HARNESS, media_type="text/javascript")

    @app.get("/ui_bundle.js")
    async def bundle() -> FileResponse:
        if not BUNDLE.exists():
            raise HTTPException(status_code=404, detail="Run `npm run build` first.")
        return FileResponse(BUNDLE, media_type="text/javascript", headers={"Cache-Control": "no-store"})

    @app.get("/locales/{locale}.json")
    async def locale(locale: str) -> FileResponse:
        if locale not in ("de", "en"):
            raise HTTPException(status_code=404)
        return FileResponse(LOCALES / f"wall_dashboard.{locale}.json", media_type="application/json")

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--empty", action="store_true", help="start without a stored configuration (setup screen)")
    parser.add_argument("--role", choices=("admin", "tablet", "viewer"), default="admin")
    parser.add_argument("--jarvis", action="store_true", help="simulate a Jarvis satellite (dev/fake_jarvis.py)")
    parser.add_argument("--jarvis-ping", type=float, default=15.0, help="seconds between the simulator's pings")
    args = parser.parse_args()
    jarvis = FakeJarvis(args.jarvis_ping) if args.jarvis else None
    # Loopback only: the preview has no login.
    app = build_app(configured=not args.empty, role=args.role, jarvis=jarvis, port=args.port)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
