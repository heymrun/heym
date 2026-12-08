"""Short-lived MCP SSE session tokens.

When a client connects to the SSE endpoint it is issued a short-lived signed
session token that is embedded in the message endpoint URL instead of the
actual MCP API key or OAuth bearer token. This avoids leaking long-lived
credentials in server access logs while still working across multiple backend
workers.
"""

import asyncio
import secrets
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import jwt
from jwt import InvalidTokenError

from app.config import settings

_SESSION_TTL_SECONDS = 3600  # 1 hour
_CLEANUP_INTERVAL_SECONDS = 600
_TOKEN_TYPE = "mcp_sse_session"


@dataclass(frozen=True)
class MCPSessionClaims:
    """Validated claims carried by an MCP child session token."""

    user_id: str
    server_id: str | None
    auth_source: str
    issued_at: float
    key_version: str | None = None

    def __iter__(self) -> Iterator[str | None]:
        return iter((self.user_id, self.server_id))


@dataclass
class _MCPSession:
    user_id: str
    created_at: float
    server_id: str | None = field(default=None)


class MCPSessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, _MCPSession] = {}
        self._revoked_jtis: dict[str, float] = {}
        self._lock = threading.Lock()
        self._last_cleanup = time.time()

    def _cleanup(self, now: float) -> None:
        if now - self._last_cleanup < _CLEANUP_INTERVAL_SECONDS:
            return
        expired = [
            k for k, s in self._sessions.items() if now - s.created_at > _SESSION_TTL_SECONDS
        ]
        for k in expired:
            del self._sessions[k]
        expired_jtis = [k for k, expires_at in self._revoked_jtis.items() if expires_at <= now]
        for k in expired_jtis:
            del self._revoked_jtis[k]
        self._last_cleanup = now

    def create(
        self,
        user_id: str,
        server_id: str | None = None,
        *,
        auth_source: str = "oauth",
        key_version: str | None = None,
        issued_at: float | None = None,
    ) -> str:
        """Create a signed session token mapped to user_id (and optionally server_id)."""
        now = time.time()
        iat_val = issued_at if issued_at is not None else now
        expires_at = now + _SESSION_TTL_SECONDS
        payload: dict[str, Any] = {
            "sub": user_id,
            "type": _TOKEN_TYPE,
            "jti": secrets.token_urlsafe(16),
            "exp": int(expires_at),
            "iat": iat_val,
            "source": auth_source,
        }
        if key_version is not None:
            payload["key_version"] = key_version
        if server_id is not None:
            payload["sid"] = server_id
        token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
        with self._lock:
            self._cleanup(now)
        return token

    def resolve(self, token: str) -> MCPSessionClaims | None:
        """Return MCPSessionClaims for a valid non-expired token with required claims, or None."""
        now = time.time()
        with self._lock:
            self._cleanup(now)
            try:
                payload = jwt.decode(
                    token, settings.secret_key, algorithms=[settings.jwt_algorithm]
                )
            except InvalidTokenError:
                return None

            if not isinstance(payload, dict):
                return None

            if payload.get("type") != _TOKEN_TYPE:
                return None

            jti = payload.get("jti")
            if not isinstance(jti, str) or jti in self._revoked_jtis:
                return None

            user_id = payload.get("sub")
            if not isinstance(user_id, str):
                return None

            server_id = payload.get("sid")
            if server_id is not None and not isinstance(server_id, str):
                return None

            iat = payload.get("iat")
            if iat is None or not isinstance(iat, (int, float)):
                return None

            source = payload.get("source")
            if source not in ("oauth", "api_key"):
                return None

            key_version = payload.get("key_version")

            if source == "api_key":
                if not key_version or not isinstance(key_version, str):
                    return None
            elif key_version is not None and not isinstance(key_version, str):
                return None

            return MCPSessionClaims(
                user_id=user_id,
                server_id=server_id,
                auth_source=str(source),
                issued_at=float(iat),
                key_version=str(key_version) if key_version is not None else None,
            )

    def revoke(self, token: str) -> None:
        with self._lock:
            try:
                payload = jwt.decode(
                    token, settings.secret_key, algorithms=[settings.jwt_algorithm]
                )
            except InvalidTokenError:
                payload = None
            if payload is not None:
                jti = payload.get("jti")
                exp = payload.get("exp")
                if isinstance(jti, str) and isinstance(exp, (int, float)):
                    self._revoked_jtis[jti] = float(exp)
                return
            self._sessions.pop(token, None)


mcp_session_store = MCPSessionStore()


class MCPSSEChannelStore:
    """In-memory response channels for legacy MCP SSE sessions."""

    def __init__(self) -> None:
        self._channels: dict[str, asyncio.Queue[str]] = {}
        # Elicitation modes each session's client declared in `initialize`.
        self._elicitation_modes: dict[str, frozenset[str]] = {}
        # The client each session's `initialize` named ("claude", "chatgpt").
        self._client_labels: dict[str, str] = {}
        self._lock = threading.Lock()

    def can_register(self) -> bool:
        """Return whether the process can accept another legacy SSE session."""
        max_sessions = settings.mcp_sse_max_sessions
        if max_sessions <= 0:
            return True
        with self._lock:
            return len(self._channels) < max_sessions

    def register(self, token: str) -> asyncio.Queue[str]:
        """Register an SSE response queue for a session token."""
        queue: asyncio.Queue[str] = asyncio.Queue()
        with self._lock:
            max_sessions = settings.mcp_sse_max_sessions
            if max_sessions > 0 and len(self._channels) >= max_sessions:
                raise RuntimeError("Too many active MCP SSE sessions")
            self._channels[token] = queue
        return queue

    def exists(self, token: str) -> bool:
        """Return whether an SSE response queue is active for a token."""
        with self._lock:
            return token in self._channels

    async def send(self, token: str, payload: str) -> bool:
        """Send a payload to the active SSE response queue for a token."""
        with self._lock:
            queue = self._channels.get(token)
        if queue is None:
            return False
        await queue.put(payload)
        return True

    def set_elicitation_modes(self, token: str, modes: frozenset[str]) -> None:
        """Remember the elicitation modes the client on an active session declared."""
        with self._lock:
            if token in self._channels:
                self._elicitation_modes[token] = modes

    def elicitation_modes(self, token: str) -> frozenset[str]:
        """The elicitation modes the client on a session declared, or none."""
        with self._lock:
            return self._elicitation_modes.get(token, frozenset())

    def set_client_label(self, token: str, label: str | None) -> None:
        """Remember which client an active session's `initialize` named."""
        with self._lock:
            if token in self._channels and label:
                self._client_labels[token] = label

    def client_label(self, token: str) -> str | None:
        """The client an active session's `initialize` named, or None."""
        with self._lock:
            return self._client_labels.get(token)

    def unregister(self, token: str) -> None:
        """Remove the SSE response queue for a session token."""
        with self._lock:
            self._channels.pop(token, None)
            self._elicitation_modes.pop(token, None)
            self._client_labels.pop(token, None)


mcp_sse_channels = MCPSSEChannelStore()
