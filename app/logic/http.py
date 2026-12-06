"""Small blocking HTTP helpers, run in a worker thread.

The plugin talks to Home Assistant over its WebSocket API; a few things only
exist over plain HTTP (an image entity's picture, Vikunja, "is this server
up?"). The standard library is enough for that and adds no dependency.
"""

from __future__ import annotations

import asyncio
import json
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

MAX_BODY_BYTES = 2_000_000
USER_AGENT = "lyndrix-wall-dashboard"


class HttpError(Exception):
    """A request failed. The message never contains a header or token."""


@dataclass(frozen=True)
class Reply:
    status: int
    body: bytes
    content_type: str


def _context(verify: bool) -> ssl.SSLContext:
    context = ssl.create_default_context()
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def _get(url: str, headers: dict[str, str], timeout: float, verify: bool) -> Reply:
    if not url.startswith(("http://", "https://")):
        raise HttpError("only http(s) addresses")
    request = urllib.request.Request(  # noqa: S310 — scheme checked above
        url, headers={"User-Agent": USER_AGENT, **headers}, method="GET"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=_context(verify)) as response:  # noqa: S310
            body = response.read(MAX_BODY_BYTES + 1)
            if len(body) > MAX_BODY_BYTES:
                raise HttpError("answer too large")
            return Reply(response.status, body, response.headers.get("Content-Type", ""))
    except urllib.error.HTTPError as exc:
        return Reply(exc.code, b"", exc.headers.get("Content-Type", "") if exc.headers else "")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise HttpError(type(reason).__name__ if not isinstance(reason, str) else reason) from None


async def get(url: str, *, headers: dict[str, str] | None = None, timeout: float = 8.0, verify: bool = True) -> Reply:
    return await asyncio.to_thread(_get, url, headers or {}, timeout, verify)


async def get_json(url: str, *, token: str, timeout: float = 8.0, verify: bool = True) -> Any:
    reply = await get(
        url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}, timeout=timeout, verify=verify
    )
    if reply.status != 200:
        raise HttpError(f"HTTP {reply.status}")
    try:
        return json.loads(reply.body)
    except ValueError:
        raise HttpError("answer is not JSON") from None


async def probe(url: str, timeout: float = 4.0) -> dict[str, Any]:
    """Online check: any HTTP answer below 500 counts as up. TLS is not
    verified — internal servers often carry self-signed certificates, and
    nothing is sent but a plain GET."""
    started = time.monotonic()
    try:
        reply = await get(url, timeout=timeout, verify=False)
    except HttpError as exc:
        return {"ok": False, "detail": str(exc)[:60]}
    millis = int((time.monotonic() - started) * 1000)
    return {"ok": reply.status < 500, "ms": millis, "detail": None if reply.status < 500 else f"HTTP {reply.status}"}
