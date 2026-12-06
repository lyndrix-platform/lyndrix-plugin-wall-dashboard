"""Where a wall tablet finds its Jarvis voice satellite.

The tablet is a thin audio client: it streams its microphone to a Jarvis
client process that runs per tablet elsewhere, and plays what comes back. The
plugin's only part on the server side is telling a tablet *where* that process
listens and *which token* it presents — both from the plugin settings, so no
address or token ever sits in the repository or the dashboard YAML.

Settings (single line each, the core has no multi-line setting):

``jarvis_url``
    Either one template for every tablet, ``{client}`` being replaced by the
    tablet's id — ``wss://voice.example/jarvis/{client}`` — or entries per
    tablet, ``tablet-a=wss://…, tablet-b=wss://…``. Both may be mixed; an
    entry for the tablet wins over the template.
``jarvis_tokens`` (secret, Vault)
    ``tablet-a=token-a, tablet-b=token-b``. One token per tablet, bound to its
    id on the Jarvis side.

The token goes to the tablet in the response body and from there only into the
WebSocket's first message — never into a URL, where proxy logs would keep it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

PROTOCOL_VERSION = 0
SAMPLE_RATE = 16000

_CLIENT = r"[a-z0-9][a-z0-9_-]{0,63}"
_ENTRY_RE = re.compile(rf"^({_CLIENT})\s*=\s*(\S+)$")
_SPLIT_RE = re.compile(r"[,;\s]+")
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class JarvisSettingsError(ValueError):
    """A Jarvis setting is malformed. The message never contains a token."""


def _entries(text: str) -> list[str]:
    # "a = b" is one entry: glue the spaces around "=" before splitting.
    return [part for part in _SPLIT_RE.split(re.sub(r"\s*=\s*", "=", text.strip())) if part]


def parse_tokens(text: str) -> dict[str, str]:
    """``tablet-a=tok, tablet-b=tok`` → ``{"tablet-a": "tok", …}``."""
    tokens: dict[str, str] = {}
    for position, part in enumerate(_entries(text), start=1):
        match = _ENTRY_RE.match(part)
        if not match:
            # Only the position: the entry itself may be (part of) a token.
            raise JarvisSettingsError(f"jarvis_tokens: entry {position} is not 'tablet-id=token'")
        tokens[match.group(1)] = match.group(2)
    return tokens


def _check_url(url: str, where: str) -> str:
    parts = urlsplit(url.replace("{client}", "client"))
    if parts.scheme not in ("wss", "ws") or not parts.hostname:
        raise JarvisSettingsError(f"jarvis_url: {where} must be a wss:// address")
    # The dashboard is served over HTTPS; a plain ws:// socket would be blocked
    # as mixed content. Only a local development host may use it.
    if parts.scheme == "ws" and parts.hostname not in _LOCAL_HOSTS:
        raise JarvisSettingsError(f"jarvis_url: {where} must use wss:// (TLS)")
    if parts.query or parts.fragment or parts.username or parts.password:
        raise JarvisSettingsError(f"jarvis_url: {where} must not carry a query, fragment or credentials")
    return url


@dataclass(frozen=True)
class JarvisUrls:
    template: str | None
    per_client: dict[str, str]

    def for_client(self, client_id: str) -> str | None:
        if client_id in self.per_client:
            return self.per_client[client_id]
        if self.template:
            return self.template.replace("{client}", client_id)
        return None


def parse_urls(text: str) -> JarvisUrls:
    template: str | None = None
    per_client: dict[str, str] = {}
    for part in _entries(text):
        match = _ENTRY_RE.match(part)
        if match and "://" not in match.group(1):
            per_client[match.group(1)] = _check_url(match.group(2), f"the entry for '{match.group(1)}'")
        elif template is None:
            template = _check_url(part, "the template")
        else:
            raise JarvisSettingsError("jarvis_url: more than one template; use 'tablet-id=wss://…' per tablet")
    return JarvisUrls(template, per_client)


@dataclass(frozen=True)
class JarvisConfig:
    urls: JarvisUrls
    tokens: dict[str, str]
    error: str | None = None

    @classmethod
    def from_settings(cls, url_text: str, token_text: str) -> JarvisConfig:
        try:
            return cls(parse_urls(url_text or ""), parse_tokens(token_text or ""))
        except JarvisSettingsError as exc:
            return cls(JarvisUrls(None, {}), {}, str(exc))

    @property
    def enabled(self) -> bool:
        return self.error is None and (bool(self.urls.template) or bool(self.urls.per_client))

    def session(self, client_id: str | None) -> dict[str, Any]:
        """What one tablet needs to connect, or why it cannot."""
        if self.error:
            return {"configured": False, "reason": "invalid_settings"}
        if not self.enabled:
            return {"configured": False, "reason": "not_configured"}
        if not client_id:
            return {"configured": False, "reason": "no_client"}
        url = self.urls.for_client(client_id)
        token = self.tokens.get(client_id)
        if not url:
            return {"configured": False, "reason": "no_url"}
        if not token:
            return {"configured": False, "reason": "no_token"}
        return {
            "configured": True,
            "url": url,
            "token": token,
            "client": client_id,
            "proto": PROTOCOL_VERSION,
            "sample_rate": SAMPLE_RATE,
        }

    def status(self) -> dict[str, Any]:
        """For the status endpoint: counts and the error text, never a token."""
        return {
            "enabled": self.enabled,
            "error": self.error,
            "tablets_with_url": len(self.urls.per_client) if not self.urls.template else None,
            "tablets_with_token": len(self.tokens),
        }
