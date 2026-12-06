"""A minimal stand-in for ``core.api``.

Used by the test suite on a bare checkout and by the local preview
(``dev/serve.py``). It covers exactly the names this plugin imports from the
core, so a new import from the core fails loudly instead of being papered over.
"""

import logging
import sys
import types
from types import SimpleNamespace


class FakeIdentity:
    """Stand-in for ``core.api.ApiIdentity``."""

    def __init__(self, username="tester", permissions=(), method="session"):
        self.username = username
        self.method = method
        self._permissions = frozenset(permissions)

    def allows(self, permission: str) -> bool:
        return permission in self._permissions


def install_core_stub() -> None:
    from fastapi import APIRouter, HTTPException, Request
    from pydantic import BaseModel, ConfigDict

    def require_permission(permission: str):
        def dependency(request: Request):
            identity = getattr(request.app.state, "identity", None)
            if identity is None:
                raise HTTPException(status_code=401, detail="Not authenticated")
            if not identity.allows(permission):
                raise HTTPException(status_code=403, detail=f"Missing required permission: {permission}")
            return identity

        dependency.__lyndrix_permission__ = permission
        return dependency

    class _Loose(BaseModel):
        model_config = ConfigDict(extra="allow")

    class ModuleManifest(_Loose):
        id: str
        name: str
        version: str

    class PluginHealthStatus(_Loose):
        status: str = "unknown"

    api = types.ModuleType("core.api")
    api.APIRouter = APIRouter
    api.ApiIdentity = FakeIdentity
    api.require_permission = require_permission
    api.ModuleManifest = ModuleManifest
    api.PluginHealthStatus = PluginHealthStatus
    api.get_logger = logging.getLogger
    api.db_instance = SimpleNamespace(engine=None, SessionLocal=None, is_connected=False)
    core = types.ModuleType("core")
    core.__path__ = []  # type: ignore[attr-defined]
    core.api = api  # type: ignore[attr-defined]
    sys.modules["core"] = core
    sys.modules["core.api"] = api
