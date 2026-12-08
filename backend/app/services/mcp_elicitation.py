"""What an MCP client declared, and elicitation (MCP 2025-11-25).

Heym's MCP endpoints keep no session, so what a client declared in `initialize` comes back
on every later request: in the signed `Mcp-Session-Id` header Heym hands out on Streamable
HTTP, or on the SSE channel of the legacy transport. A tool call that needs a secret sends
the client a URL-mode `elicitation/create`: the user opens a Heym page in the browser and
types the secret there, so it never passes through the client or the model. Form mode is
never used for secrets; the spec forbids it. It asks for other input instead, such as the
text to insert into an agent's memory, and its reply comes back to the waiting tool call
through `form_elicitations`.
"""

import asyncio
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from threading import Event
from typing import TYPE_CHECKING, Any

import jwt
from jwt import InvalidTokenError

from app.config import settings

if TYPE_CHECKING:
    from app.services.mcp_progress import MCPProgress

LATEST_PROTOCOL_VERSION = "2025-11-25"
FALLBACK_PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18", LATEST_PROTOCOL_VERSION}
)

FORM_MODE = "form"
URL_MODE = "url"
MCP_SESSION_HEADER = "Mcp-Session-Id"

_SESSION_TOKEN_TYPE = "mcp_client_session"
# The MCP clients Heym names in chat history, from what they send in `initialize`.
CLAUDE_CLIENT = "claude"
CHATGPT_CLIENT = "chatgpt"
_KNOWN_CLIENTS = frozenset({CLAUDE_CLIENT, CHATGPT_CLIENT})
# Heym's own JSON-RPC ids for elicitation requests, so a client's reply finds its request.
_ELICITATION_ID_PREFIX = "heym-elicit-"
_FORM_ID_PREFIX = "heym-form-"
_REPLY_ACTIONS = frozenset({"accept", "decline", "cancel"})
FORM_WAIT_SECONDS = 300.0
_FORM_POLL_SECONDS = 1.0


def negotiate_protocol_version(requested: object) -> str:
    """Answer with the client's version when Heym speaks it.

    A newer version than Heym knows gets Heym's latest. Anything else keeps the version
    every client got before negotiation existed.
    """
    if isinstance(requested, str):
        if requested in SUPPORTED_PROTOCOL_VERSIONS:
            return requested
        if requested > LATEST_PROTOCOL_VERSION:
            return LATEST_PROTOCOL_VERSION
    return FALLBACK_PROTOCOL_VERSION


def elicitation_modes(capabilities: object) -> frozenset[str]:
    """The elicitation modes a client declared in `initialize`.

    An empty `elicitation` object means form mode only, for backwards compatibility.
    """
    if not isinstance(capabilities, dict):
        return frozenset()
    elicitation = capabilities.get("elicitation")
    if not isinstance(elicitation, dict):
        return frozenset()
    modes = frozenset(mode for mode in (FORM_MODE, URL_MODE) if mode in elicitation)
    return modes or frozenset({FORM_MODE})


def client_label(client_info: object) -> str | None:
    """ "claude" or "chatgpt" from `initialize`'s `clientInfo`; None for any other client.

    Claude's apps send names such as `claude-ai` and `claude-code`; ChatGPT's connector sends
    `openai-mcp`. Nothing else is guessed.
    """
    if not isinstance(client_info, dict):
        return None
    names = " ".join(str(client_info.get(key) or "") for key in ("name", "title")).lower()
    if "claude" in names:
        return CLAUDE_CLIENT
    if "chatgpt" in names or str(client_info.get("name") or "").lower() == "openai-mcp":
        return CHATGPT_CLIENT
    return None


def encode_client_session(
    *,
    user_id: uuid.UUID,
    server_id: uuid.UUID | None,
    modes: frozenset[str],
    client: str | None = None,
) -> str:
    """Sign what a client declared into the `Mcp-Session-Id` it sends back on each request.

    It grants nothing: every request still authenticates with its own credential.
    """
    payload: dict[str, Any] = {
        "type": _SESSION_TOKEN_TYPE,
        "sub": str(user_id),
        "jti": secrets.token_urlsafe(12),
        "elicitation": sorted(modes),
    }
    if server_id is not None:
        payload["sid"] = str(server_id)
    if client in _KNOWN_CLIENTS:
        payload["client"] = client
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def _session_payload(
    token: str | None, *, user_id: uuid.UUID, server_id: uuid.UUID | None
) -> dict[str, Any] | None:
    """The claims of a session id Heym issued to this user on this server, else None."""
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except InvalidTokenError:
        return None
    if payload.get("type") != _SESSION_TOKEN_TYPE or payload.get("sub") != str(user_id):
        return None
    if payload.get("sid") != (str(server_id) if server_id is not None else None):
        return None
    return payload


def decode_client_label(
    token: str | None, *, user_id: uuid.UUID, server_id: uuid.UUID | None
) -> str | None:
    """The client ("claude", "chatgpt") a session id names, or None."""
    payload = _session_payload(token, user_id=user_id, server_id=server_id)
    client = payload.get("client") if payload is not None else None
    return client if client in _KNOWN_CLIENTS else None


def decode_client_session(
    token: str | None, *, user_id: uuid.UUID, server_id: uuid.UUID | None
) -> frozenset[str]:
    """Elicitation modes from a session id Heym issued to this user on this server."""
    payload = _session_payload(token, user_id=user_id, server_id=server_id)
    if payload is None:
        return frozenset()
    modes = payload.get("elicitation")
    if not isinstance(modes, list):
        return frozenset()
    return frozenset(mode for mode in modes if mode in (FORM_MODE, URL_MODE))


@dataclass(frozen=True)
class MCPClientChannel:
    """The client behind one tool call: what it supports and how to reach it mid-call."""

    elicitation_modes: frozenset[str]
    send: Callable[[dict[str, Any]], Awaitable[None]]
    # Progress notifications for this call; set by the transports that can deliver them.
    progress: "MCPProgress | None" = field(default=None, compare=False)
    # The client's name in chat history ("claude", "chatgpt"), when `initialize` said so.
    client: str | None = None

    @property
    def supports_url_elicitation(self) -> bool:
        return URL_MODE in self.elicitation_modes

    @property
    def supports_form_elicitation(self) -> bool:
        return FORM_MODE in self.elicitation_modes


def url_elicitation_request(elicitation_id: uuid.UUID, url: str, message: str) -> dict[str, Any]:
    """The `elicitation/create` request that asks the client to open `url`."""
    return {
        "jsonrpc": "2.0",
        "id": f"{_ELICITATION_ID_PREFIX}{elicitation_id}",
        "method": "elicitation/create",
        "params": {
            "mode": URL_MODE,
            "elicitationId": str(elicitation_id),
            "url": url,
            "message": message,
        },
    }


def elicitation_complete_notification(elicitation_id: uuid.UUID) -> dict[str, Any]:
    """Tells the client the interaction behind `elicitation_id` is done."""
    return {
        "jsonrpc": "2.0",
        "method": "notifications/elicitation/complete",
        "params": {"elicitationId": str(elicitation_id)},
    }


def is_client_response(body: object) -> bool:
    """Whether a POSTed message is the client's reply to a request Heym sent it."""
    return (
        isinstance(body, dict)
        and "method" not in body
        and "id" in body
        and ("result" in body or "error" in body)
    )


@dataclass(frozen=True)
class ElicitationReply:
    """The client's answer to one URL elicitation.

    `accept` only means the user agreed to open the page; `error` means the client could
    not show the request.
    """

    elicitation_id: uuid.UUID
    action: str


def parse_elicitation_reply(body: dict[str, Any]) -> ElicitationReply | None:
    """Read a client reply to one of Heym's elicitation requests, or None for any other."""
    raw_id = body.get("id")
    if not isinstance(raw_id, str) or not raw_id.startswith(_ELICITATION_ID_PREFIX):
        return None
    try:
        elicitation_id = uuid.UUID(raw_id[len(_ELICITATION_ID_PREFIX) :])
    except ValueError:
        return None
    if "error" in body:
        return ElicitationReply(elicitation_id, "error")
    result = body.get("result")
    action = result.get("action") if isinstance(result, dict) else None
    if action not in _REPLY_ACTIONS:
        return None
    return ElicitationReply(elicitation_id, str(action))


def form_elicitation_request(
    elicitation_id: uuid.UUID, message: str, requested_schema: dict[str, Any]
) -> dict[str, Any]:
    """The form-mode `elicitation/create` request.

    `mode` is left out: form is the default, and clients older than 2025-11-25 do not know it.
    """
    return {
        "jsonrpc": "2.0",
        "id": f"{_FORM_ID_PREFIX}{elicitation_id}",
        "method": "elicitation/create",
        "params": {"message": message, "requestedSchema": requested_schema},
    }


@dataclass(frozen=True)
class FormElicitationReply:
    """The client's answer to one form elicitation; `content` is set on accept only."""

    elicitation_id: uuid.UUID
    action: str
    content: dict[str, Any] = field(default_factory=dict)


def parse_form_elicitation_reply(body: dict[str, Any]) -> FormElicitationReply | None:
    """Read a client reply to one of Heym's form elicitations, or None for any other."""
    raw_id = body.get("id")
    if not isinstance(raw_id, str) or not raw_id.startswith(_FORM_ID_PREFIX):
        return None
    try:
        elicitation_id = uuid.UUID(raw_id[len(_FORM_ID_PREFIX) :])
    except ValueError:
        return None
    if "error" in body:
        return FormElicitationReply(elicitation_id, "error")
    result = body.get("result")
    if not isinstance(result, dict) or result.get("action") not in _REPLY_ACTIONS:
        return None
    content = result.get("content")
    return FormElicitationReply(
        elicitation_id,
        str(result["action"]),
        dict(content) if result["action"] == "accept" and isinstance(content, dict) else {},
    )


class FormElicitationWaiters:
    """The form elicitations tool calls in this process are waiting for.

    The reply arrives as a separate POST. One that lands on another process finds no waiter
    and is dropped; the tool call then times out and asks in the chat instead.
    """

    def __init__(self) -> None:
        self._waiting: dict[uuid.UUID, tuple[uuid.UUID, asyncio.Future[FormElicitationReply]]] = {}

    def open(
        self, elicitation_id: uuid.UUID, user_id: uuid.UUID
    ) -> "asyncio.Future[FormElicitationReply]":
        future: asyncio.Future[FormElicitationReply] = asyncio.get_running_loop().create_future()
        self._waiting[elicitation_id] = (user_id, future)
        return future

    def close(self, elicitation_id: uuid.UUID) -> None:
        self._waiting.pop(elicitation_id, None)

    def resolve(self, user_id: uuid.UUID, reply: FormElicitationReply) -> bool:
        """Hand a reply to its waiting call; a reply from another user is ignored."""
        waiting = self._waiting.get(reply.elicitation_id)
        if waiting is None or waiting[0] != user_id:
            return False
        future = waiting[1]

        def _set() -> None:
            if not future.done():
                future.set_result(reply)

        future.get_loop().call_soon_threadsafe(_set)
        return True


form_elicitations = FormElicitationWaiters()


async def ask_form(
    client: MCPClientChannel,
    *,
    user_id: uuid.UUID,
    message: str,
    requested_schema: dict[str, Any],
    cancel_event: Event | None = None,
    timeout: float = FORM_WAIT_SECONDS,
    waiters: FormElicitationWaiters = form_elicitations,
) -> FormElicitationReply | None:
    """Ask the client a form question and wait for the answer.

    None when the client could not be reached, the turn was stopped or no answer came in time.
    """
    elicitation_id = uuid.uuid4()
    future = waiters.open(elicitation_id, user_id)
    try:
        try:
            await client.send(form_elicitation_request(elicitation_id, message, requested_schema))
        except Exception:  # noqa: BLE001 - a client that went away gets asked in the chat
            return None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                return None
            wait = min(_FORM_POLL_SECONDS, max(0.0, deadline - loop.time()))
            try:
                return await asyncio.wait_for(asyncio.shield(future), timeout=wait)
            except TimeoutError:
                continue
        return None
    finally:
        waiters.close(elicitation_id)
