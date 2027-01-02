import asyncio
import json
import logging
import secrets
import uuid
from collections.abc import AsyncGenerator, Sequence
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, TypeVar

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.analytics import upsert_workflow_analytics_snapshot
from app.api.chat_files import reply_picture_blocks
from app.api.chat_memory import (
    USER_MEMORY_TOOL_NAMES,
    build_user_memory_mcp_tools,
    call_user_memory_tool,
)
from app.api.deps import get_current_user
from app.api.workflow_run_audit import RunActor, audit_workflow_run
from app.api.workflows import (
    _persist_global_variables_from_execution,
    collect_referenced_workflows,
    extract_input_fields_from_workflow,
)
from app.config import settings
from app.db.models import (
    LLM_CREDENTIAL_TYPES,
    Credential,
    ExecutionHistory,
    LLMTrace,
    MCPServer,
    OAuthAccessToken,
    User,
    Workflow,
    WorkflowShare,
)
from app.db.session import async_session_maker, get_db
from app.models.schemas import (
    MCPChatToolConfig,
    MCPChatToolUpdate,
    MCPConfigResponse,
    MCPFetchToolItem,
    MCPFetchToolsResponse,
    MCPInitializeResult,
    MCPJSONRPCRequest,
    MCPRegenerateKeyResponse,
    MCPTextContent,
    MCPToggleRequest,
    MCPTool,
    MCPToolInputProperty,
    MCPToolInputSchema,
    MCPToolResult,
    MCPToolsListResponse,
    MCPWorkflowItem,
)
from app.services import (
    file_intake_service,
    mcp_chat_service,
    mcp_execution_status,
    workflow_concurrency,
)
from app.services.background_tasks import spawn_background_task
from app.services.cluster.dispatch import dispatch_workflow
from app.services.credential_access import get_accessible_credential
from app.services.credential_context import CredentialsContext, credential_context_value
from app.services.credential_setup import record_elicitation_reply
from app.services.encryption import decrypt_config
from app.services.execution_cancellation import (
    clear_execution as clear_active_execution,
)
from app.services.execution_cancellation import (
    register_execution,
)
from app.services.global_variables_service import get_global_variables_context
from app.services.heym_agent import settings as agent_settings
from app.services.heym_agent.errors import AgentError
from app.services.heym_agent.progress import AgentProgress
from app.services.hitl_service import (
    build_default_public_base_url,
    build_public_base_url,
)
from app.services.k8s_credentials.store import CredentialUnavailableError
from app.services.mcp_elicitation import (
    MCP_SESSION_HEADER,
    MCPClientChannel,
    client_label,
    decode_client_label,
    decode_client_session,
    elicitation_modes,
    encode_client_session,
    form_elicitations,
    is_client_response,
    negotiate_protocol_version,
    parse_elicitation_reply,
    parse_form_elicitation_reply,
)
from app.services.mcp_progress import (
    AGENT_PROGRESS_MESSAGE,
    DEFAULT_PROGRESS_MESSAGE,
    MCPProgress,
    running_node_message,
)
from app.services.mcp_session import mcp_session_store, mcp_sse_channels
from app.services.oauth_tokens import hash_oauth_token
from app.services.one_time_run_record import TEMPORARY_WORKFLOW_KIND
from app.services.pending_execution import (
    needs_local_pending_persist,
    persist_pending_execution,
)
from app.services.public_url import resolve_public_origin
from app.services.secret_tokens import hash_secret
from app.services.workflow_access import workflow_access_clause

router = APIRouter()
logger = logging.getLogger(__name__)
T = TypeVar("T")
_MCP_PROTOCOL_SEMAPHORE = asyncio.Semaphore(max(1, settings.mcp_protocol_max_concurrency))
_MCP_PROGRESS_INTERVAL_SECONDS = 30.0
_MCP_STREAM_PADDING_BYTES = 2048


def _mcp_stream_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "Pragma": "no-cache",
        "X-Accel-Buffering": "no",
    }


def _mcp_keepalive_comment() -> str:
    return ": keep-alive" + (" " * _MCP_STREAM_PADDING_BYTES) + "\n\n"


async def _run_mcp_protocol_limited(operation: Callable[[], Awaitable[T]]) -> T:
    if settings.mcp_protocol_max_concurrency <= 0:
        return await operation()
    if _MCP_PROTOCOL_SEMAPHORE.locked():
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many concurrent MCP protocol requests. Try again shortly.",
        )
    await _MCP_PROTOCOL_SEMAPHORE.acquire()
    try:
        return await operation()
    finally:
        _MCP_PROTOCOL_SEMAPHORE.release()


async def _run_mcp_protocol_limited_with_session(
    operation: Callable[[AsyncSession], Awaitable[T]],
) -> T:
    async def run_with_session() -> T:
        async with async_session_maker() as db:
            try:
                result = await operation(db)
                await db.commit()
                return result
            except Exception:
                await db.rollback()
                raise

    return await _run_mcp_protocol_limited(run_with_session)


def _sanitize_workflow_tool_name(name: str) -> str:
    tool_name = name.lower().replace(" ", "_").replace("-", "_")
    return "".join(c if c.isalnum() or c == "_" else "" for c in tool_name)


# Tool names Heym's MCP servers answer themselves, before looking for a workflow.
BUILT_IN_TOOL_NAMES = frozenset(
    {mcp_chat_service.MCP_CHAT_TOOL_NAME, mcp_execution_status.MCP_EXECUTION_STATUS_TOOL_NAME}
)


def workflow_tool_names(
    workflows: Sequence[Workflow], owner_id: uuid.UUID | None
) -> dict[uuid.UUID, str]:
    """Each workflow's MCP tool name: its sanitized name, with `_2`, `_3` on a repeat.

    Workflow names are not unique, and a user's list mixes owned and shared workflows, so two
    of them can sanitize to one name. Each keeps a name of its own, as agent node tools do.
    The plain name goes to a workflow ``owner_id`` owns before a shared one, as the first
    match did before, and then to the oldest, so a newer workflow of the same rank does not
    take a tool name a client already uses.
    """

    def rank(workflow: Workflow) -> tuple[bool, float, str]:
        created_at = getattr(workflow, "created_at", None)
        return (
            getattr(workflow, "owner_id", None) != owner_id,
            created_at.timestamp() if created_at else float("inf"),
            str(workflow.id),
        )

    names: dict[uuid.UUID, str] = {}
    # Heym's own tools are dispatched before any workflow, so a workflow named "Heym Chat"
    # takes `heym_chat_2` instead of a name it could never be called by.
    used: set[str] = set(BUILT_IN_TOOL_NAMES)
    for workflow in sorted(workflows, key=rank):
        base = _sanitize_workflow_tool_name(workflow.name)
        name, suffix = base, 2
        while name in used:
            name, suffix = f"{base}_{suffix}", suffix + 1
        used.add(name)
        names[workflow.id] = name
    return names


def find_workflow_tool(
    workflows: Sequence[Workflow], tool_name: str, owner_id: uuid.UUID | None
) -> Workflow | None:
    """The workflow `tools/list` offers as ``tool_name`` to ``owner_id``, or None."""
    names = workflow_tool_names(workflows, owner_id)
    return next((w for w in workflows if names[w.id] == tool_name), None)


def _mcp_tool_result_jsonrpc_response(
    msg_id: int | str,
    output_text: str,
    *,
    is_error: bool = False,
    pictures: Sequence[dict[str, str]] = (),
) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "result": {
            "content": [{"type": "text", "text": output_text}, *pictures],
            "isError": is_error,
        },
    }


def _mcp_jsonrpc_error_response(msg_id: int | str, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32603, "message": message},
    }


def _mcp_progress_token(msg: MCPJSONRPCRequest) -> str | int | None:
    meta = msg.params.get("_meta")
    if not isinstance(meta, dict):
        return None
    progress_token = meta.get("progressToken")
    if isinstance(progress_token, bool):
        return None
    if isinstance(progress_token, (str, int)):
        return progress_token
    return None


def _progress_message(msg: MCPJSONRPCRequest) -> str:
    """The first progress line: the agent's for heym_chat, the workflow's otherwise."""
    if msg.params.get("name") == mcp_chat_service.MCP_CHAT_TOOL_NAME:
        return AGENT_PROGRESS_MESSAGE
    return DEFAULT_PROGRESS_MESSAGE


def _is_mcp_tool_call_with_response(msg: MCPJSONRPCRequest) -> bool:
    return msg.id is not None and msg.method == "tools/call"


def _format_sse_jsonrpc_message(payload: dict[str, Any]) -> str:
    return f"event: message\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _run_mcp_operation_with_progress(
    operation: Callable[[], Awaitable[dict[str, Any]]],
    *,
    progress: MCPProgress,
    send_keepalive: Callable[[], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    operation_task = asyncio.create_task(operation())

    if send_keepalive is not None:
        await send_keepalive()
    await progress.report()

    try:
        while True:
            try:
                return await asyncio.wait_for(
                    asyncio.shield(operation_task),
                    timeout=_MCP_PROGRESS_INTERVAL_SECONDS,
                )
            except TimeoutError:
                if send_keepalive is not None:
                    await send_keepalive()
                await progress.report()
    finally:
        if not operation_task.done():
            operation_task.cancel()


async def _send_legacy_sse_jsonrpc_response(
    *,
    session_token: str,
    msg: MCPJSONRPCRequest,
    operation_factory: Callable[[AsyncSession, MCPClientChannel], Awaitable[dict[str, Any]]],
) -> None:
    async def send_progress(payload: dict[str, Any]) -> None:
        await mcp_sse_channels.send(session_token, json.dumps(payload, ensure_ascii=False))

    progress = MCPProgress(_mcp_progress_token(msg), send_progress, message=_progress_message(msg))
    client = MCPClientChannel(
        mcp_sse_channels.elicitation_modes(session_token),
        send_progress,
        progress=progress,
        client=mcp_sse_channels.client_label(session_token),
    )
    async with async_session_maker() as bg_db:
        try:
            response = await _run_mcp_operation_with_progress(
                lambda: operation_factory(bg_db, client),
                progress=progress,
            )
            await bg_db.commit()
        except Exception as exc:
            await bg_db.rollback()
            if msg.id is None:
                return
            response = _mcp_jsonrpc_error_response(msg.id, f"Execution error: {exc}")

    await mcp_sse_channels.send(session_token, json.dumps(response, ensure_ascii=False))


def _schedule_legacy_sse_jsonrpc_response(
    *,
    session_token: str,
    msg: MCPJSONRPCRequest,
    operation_factory: Callable[[AsyncSession, MCPClientChannel], Awaitable[dict[str, Any]]],
) -> None:
    spawn_background_task(
        _send_legacy_sse_jsonrpc_response(
            session_token=session_token,
            msg=msg,
            operation_factory=operation_factory,
        )
    )


def _stream_mcp_jsonrpc_response(
    *,
    msg: MCPJSONRPCRequest,
    operation: Callable[[MCPClientChannel], Awaitable[dict[str, Any]]],
    client_elicitation_modes: frozenset[str] = frozenset(),
    client_name: str | None = None,
) -> StreamingResponse:
    async def event_generator() -> AsyncGenerator[str, None]:
        queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def send_progress(payload: dict[str, Any]) -> None:
            await queue.put(_format_sse_jsonrpc_message(payload))

        async def send_keepalive() -> None:
            await queue.put(_mcp_keepalive_comment())

        progress = MCPProgress(
            _mcp_progress_token(msg), send_progress, message=_progress_message(msg)
        )
        # Requests to the client, such as an elicitation, travel on this call's stream.
        client = MCPClientChannel(
            client_elicitation_modes, send_progress, progress=progress, client=client_name
        )

        async def worker() -> None:
            try:
                response = await _run_mcp_operation_with_progress(
                    lambda: operation(client),
                    progress=progress,
                    send_keepalive=send_keepalive,
                )
            except Exception as exc:
                if msg.id is None:
                    response = {"jsonrpc": "2.0"}
                else:
                    response = _mcp_jsonrpc_error_response(msg.id, f"Execution error: {exc}")
            await queue.put(_format_sse_jsonrpc_message(response))
            await queue.put(None)

        worker_task = asyncio.create_task(worker())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            if not worker_task.done():
                worker_task.cancel()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers=_mcp_stream_headers(),
    )


async def session_user_active(
    user_id_str: str,
    *,
    issued_at: float | None = None,
    auth_source: str | None = None,
    key_version: str | None = None,
    server_id_str: str | None = None,
) -> bool:
    """Whether the account behind a short-lived MCP session token may still act.

    The session store lives in one process's memory, so deactivation on another instance
    cannot clear it; the account row is the check every instance shares. It runs in its
    own short session so a long tool call never holds a pooled connection for it.
    """
    try:
        user_id = uuid.UUID(user_id_str)
    except (ValueError, TypeError):
        return False

    server_id = None
    if server_id_str:
        try:
            server_id = uuid.UUID(server_id_str)
        except (ValueError, TypeError):
            return False

    async with async_session_maker() as db:
        query = select(User.id).where(User.id == user_id, User.is_active.is_(True))

        if auth_source == "oauth":
            if issued_at is None:
                return False
            token_time = datetime.fromtimestamp(float(issued_at), tz=timezone.utc)
            query = query.where(
                or_(
                    User.sessions_revoked_at.is_(None),
                    User.sessions_revoked_at < token_time,
                )
            )
            if server_id is not None:
                query = query.join(
                    MCPServer,
                    and_(MCPServer.id == server_id, MCPServer.user_id == user_id),
                )
        elif auth_source == "api_key":
            if not key_version:
                return False
            if server_id is not None:
                query = query.join(
                    MCPServer,
                    and_(
                        MCPServer.id == server_id,
                        MCPServer.user_id == user_id,
                        MCPServer.api_key_version == key_version,
                    ),
                )
            else:
                query = query.where(
                    User.mcp_api_key.is_not(None),
                    User.mcp_api_key_version == key_version,
                )
        else:
            return False

        result = await db.execute(query)
        return result.scalar_one_or_none() is not None


def _session_user_from_id(user_id_str: str) -> User:
    return User(
        id=uuid.UUID(user_id_str),
        email="",
        hashed_password="",
        name="",
    )


async def _accept_sse_response_if_active(request: Request, response: dict) -> Response | None:
    session_token = request.query_params.get("session")
    if not session_token or not mcp_sse_channels.exists(session_token):
        return None

    if "id" in response:
        payload = json.dumps(response, ensure_ascii=False)
        if not await mcp_sse_channels.send(session_token, payload):
            return None

    return Response("Accepted", status_code=status.HTTP_202_ACCEPTED)


def _reject_if_sse_channel_missing(request: Request) -> None:
    session_token = request.query_params.get("session")
    if not session_token or mcp_sse_channels.exists(session_token):
        return
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            "SSE session is not active on this backend worker. Enable sticky sessions "
            "for MCP SSE traffic or use Streamable HTTP."
        ),
    )


def _reject_streamable_stream_get(request: Request) -> None:
    """Refuse a Streamable HTTP client's GET on a legacy SSE URL.

    After a notification gets 202, Streamable HTTP clients may GET the same URL with their
    `Mcp-Session-Id` to open the optional server stream. On the legacy `/sse` URLs that GET
    would open a legacy session that stays idle and counts toward MCP_SSE_MAX_SESSIONS. A
    legacy SSE client has no session id at that point, so it still gets its stream.
    """
    if request.headers.get("mcp-session-id"):
        raise HTTPException(
            status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            detail="This server does not offer a stream on GET for a Streamable HTTP session.",
            headers={"Allow": "POST"},
        )


def _initialize_response(request: Request, msg: MCPJSONRPCRequest) -> dict[str, Any]:
    """Answer `initialize`, and keep what a legacy SSE client declared on its channel."""
    session_token = request.query_params.get("session")
    modes = elicitation_modes(msg.params.get("capabilities"))
    if session_token:
        mcp_sse_channels.set_elicitation_modes(session_token, modes)
        mcp_sse_channels.set_client_label(session_token, client_label(msg.params.get("clientInfo")))
    requested = msg.params.get("protocolVersion")
    result = MCPInitializeResult(protocolVersion=negotiate_protocol_version(requested))
    client_info = msg.params.get("clientInfo")
    client = client_info if isinstance(client_info, dict) else {}
    # Says whether a client can open credential forms itself (URL elicitation).
    logger.info(
        "MCP initialize: client=%s/%s protocol=%s->%s elicitation=%s",
        client.get("name"),
        client.get("version"),
        requested,
        result.protocolVersion,
        ",".join(sorted(modes)) or "none",
    )
    return {"jsonrpc": "2.0", "id": msg.id, "result": result.model_dump()}


def _with_client_session(
    response: dict[str, Any],
    msg: MCPJSONRPCRequest,
    *,
    user_id: uuid.UUID,
    server_id: uuid.UUID | None,
) -> dict[str, Any] | Response:
    """Streamable HTTP: answer `initialize` with a session id that carries what it declared."""
    if msg.method != "initialize" or "result" not in response:
        return response
    token = encode_client_session(
        user_id=user_id,
        server_id=server_id,
        modes=elicitation_modes(msg.params.get("capabilities")),
        client=client_label(msg.params.get("clientInfo")),
    )
    return JSONResponse(response, headers={MCP_SESSION_HEADER: token})


def _streamable_elicitation_modes(
    request: Request, *, user_id: uuid.UUID, server_id: uuid.UUID | None
) -> frozenset[str]:
    return decode_client_session(
        request.headers.get(MCP_SESSION_HEADER), user_id=user_id, server_id=server_id
    )


def _streamable_client_name(
    request: Request, *, user_id: uuid.UUID, server_id: uuid.UUID | None
) -> str | None:
    """The client ("claude", "chatgpt") the session id this request carries names."""
    return decode_client_label(
        request.headers.get(MCP_SESSION_HEADER), user_id=user_id, server_id=server_id
    )


async def _accept_client_response(body: object, user_id: uuid.UUID) -> Response | None:
    """Store a client's reply to a request Heym sent it, such as an elicitation answer."""
    if not is_client_response(body):
        return None
    form_reply = parse_form_elicitation_reply(body)
    if form_reply is not None:
        form_elicitations.resolve(user_id, form_reply)
        return Response(status_code=status.HTTP_202_ACCEPTED)
    reply = parse_elicitation_reply(body)
    if reply is not None:
        async with async_session_maker() as db:
            await record_elicitation_reply(db, user_id, reply)
            await db.commit()
    return Response(status_code=status.HTTP_202_ACCEPTED)


def _is_message_route(request: Request) -> bool:
    return request.url.path.rstrip("/").endswith("/message")


async def get_mcp_user(
    request: Request,
    x_mcp_key: str | None = Header(None, alias="X-MCP-Key"),
    db: AsyncSession = Depends(get_db),
) -> User:
    # 0. Check for short-lived SSE session token (?session=)
    # Child session tokens are accepted only on the /message routes.
    session_param = request.query_params.get("session")
    if session_param and _is_message_route(request):
        resolve_result = mcp_session_store.resolve(session_param)
        if resolve_result is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session token",
                headers={"WWW-Authenticate": 'Bearer realm="heym-mcp"'},
            )
        # A named server's session is valid on that server's own route only.
        if resolve_result.server_id is not None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Session token not valid for this server",
            )
        if not await session_user_active(
            resolve_result.user_id,
            issued_at=resolve_result.issued_at,
            auth_source=resolve_result.auth_source,
            key_version=resolve_result.key_version,
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session token",
                headers={"WWW-Authenticate": 'Bearer realm="heym-mcp"'},
            )
        return _session_user_from_id(resolve_result.user_id)

    # 1. Check for Bearer token (OAuth). Header only: a long-lived token in the
    # query string lands in access logs, proxies, browser history and Referer.
    auth_header = request.headers.get("Authorization", "")

    bearer_token = None
    if auth_header.startswith("Bearer "):
        bearer_token = auth_header[7:]

    if bearer_token:
        now = datetime.now(timezone.utc)
        result = await db.execute(
            select(OAuthAccessToken).where(
                OAuthAccessToken.access_token == hash_oauth_token(bearer_token),
                OAuthAccessToken.revoked.is_(False),
                OAuthAccessToken.expires_at > now,
            )
        )
        token_record = result.scalar_one_or_none()

        if token_record is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired Bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )

        user_result = await db.execute(select(User).where(User.id == token_record.user_id))
        user = user_result.scalar_one_or_none()
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
            )
        if hasattr(request, "state"):
            request.state.mcp_auth_source = "oauth"
            request.state.mcp_key_version = None
        return user

    # 2. Fall back to X-MCP-Key. Header only, for the same reason as above.
    api_key = x_mcp_key

    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication. Provide Authorization: Bearer <token> or X-MCP-Key header",
            headers={"WWW-Authenticate": 'Bearer realm="heym-mcp"'},
        )

    result = await db.execute(select(User).where(User.mcp_api_key == hash_secret(api_key)))
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid MCP API key",
        )

    key_version = getattr(user, "mcp_api_key_version", None)
    if not key_version and hasattr(user, "id"):
        new_version = secrets.token_hex(16)
        stmt = (
            update(User)
            .where(User.id == user.id)
            .values(mcp_api_key_version=func.coalesce(User.mcp_api_key_version, new_version))
            .returning(User.mcp_api_key_version)
        )
        res = await db.execute(stmt)
        returned = res.scalar_one_or_none()
        key_version = returned if isinstance(returned, str) else new_version
        user.mcp_api_key_version = key_version
        await db.flush()

    if hasattr(request, "state"):
        request.state.mcp_auth_source = "api_key"
        request.state.mcp_key_version = key_version
    return user


async def get_mcp_user_for_sse(
    request: Request,
    x_mcp_key: str | None = Header(None, alias="X-MCP-Key"),
) -> User:
    """
    Authenticate MCP streaming routes without holding a DB dependency for the stream lifetime.

    FastAPI finalizes yield dependencies after a StreamingResponse completes, so
    using get_db() directly on long-lived SSE routes can pin pooled DB
    connections until the client disconnects.
    """
    async with async_session_maker() as db:
        user = await get_mcp_user(request=request, x_mcp_key=x_mcp_key, db=db)
        await db.commit()
        return user


async def get_user_mcp_workflows(db: AsyncSession, user_id: uuid.UUID) -> list[Workflow]:
    owned_result = await db.execute(
        select(Workflow)
        .where(
            Workflow.mcp_enabled.is_(True),
            Workflow.owner_id == user_id,
            Workflow.kind != "dashboard_widget",
            Workflow.kind != TEMPORARY_WORKFLOW_KIND,
        )
        .order_by(Workflow.name.asc())
    )
    owned_workflows = list(owned_result.scalars().all())

    shared_result = await db.execute(
        select(Workflow)
        .join(WorkflowShare, WorkflowShare.workflow_id == Workflow.id)
        .where(
            WorkflowShare.user_id == user_id,
            WorkflowShare.mcp_enabled.is_(True),
            Workflow.kind != "dashboard_widget",
            Workflow.kind != TEMPORARY_WORKFLOW_KIND,
            # Re-verify current access rather than gate on is_explicit_share: the toggle
            # can be stored on a folder-only row too, and a user who still reaches the
            # workflow through a team share keeps the MCP tool they enabled, exactly as
            # before this advisory's fix. Once that access is gone this excludes them,
            # regardless of what the row's mcp_enabled flag still says.
            workflow_access_clause(user_id),
        )
        .order_by(Workflow.name.asc())
    )
    shared_workflows = list(shared_result.scalars().all())

    all_workflows = owned_workflows + shared_workflows
    all_workflows.sort(key=lambda w: w.name.lower())
    return all_workflows


async def get_all_user_workflows(db: AsyncSession, user_id: uuid.UUID) -> list[Workflow]:
    """Workflows eligible to appear in the MCP settings page.

    A team member's only ``WorkflowShare`` row can be a folder-only placement (not an
    explicit share), so gating on ``explicit_workflow_share_ids`` alone hid workflows they
    can otherwise enable and run through MCP. Require a share row to exist (so there is
    somewhere to persist the toggle) and re-verify current access through
    ``workflow_access_clause`` (owner, explicit share, or team share), the same pattern
    ``get_user_mcp_workflows`` and ``toggle_workflow_mcp`` already use. Unlike
    ``get_user_mcp_workflows``, this does not filter on ``mcp_enabled`` - the settings page
    must list workflows the user could still enable, not just ones already on.
    """
    result = await db.execute(
        select(Workflow)
        .where(
            Workflow.kind != "dashboard_widget",
            Workflow.kind != TEMPORARY_WORKFLOW_KIND,
            or_(
                Workflow.owner_id == user_id,
                and_(
                    Workflow.id.in_(
                        select(WorkflowShare.workflow_id).where(WorkflowShare.user_id == user_id)
                    ),
                    workflow_access_clause(user_id),
                ),
            ),
        )
        .order_by(Workflow.name.asc())
    )
    return list(result.scalars().all())


def workflow_to_mcp_tool(workflow: Workflow, name: str | None = None) -> MCPTool:
    input_fields = extract_input_fields_from_workflow(workflow)
    properties: dict[str, MCPToolInputProperty] = {}
    required: list[str] = []

    for field in input_fields:
        properties[field.key] = MCPToolInputProperty(
            type="string",
            description=f"Input field: {field.key}",
        )
        required.append(field.key)

    return MCPTool(
        name=name or _sanitize_workflow_tool_name(workflow.name),
        description=workflow.description or f"Execute workflow: {workflow.name}",
        inputSchema=MCPToolInputSchema(
            type="object",
            properties=properties,
            required=required,
        ),
    )


async def build_tools_with_chat(
    workflows: list[Workflow],
    chat_settings: agent_settings.AgentSettings,
    *,
    owner_id: uuid.UUID | None,
) -> list[MCPTool]:
    """Workflow tools for an MCP surface, plus `heym_chat` when it is enabled.

    ``owner_id`` is the user whose own workflows keep a repeated name; see
    `workflow_tool_names`.
    """
    names = workflow_tool_names(workflows, owner_id)
    tools = [workflow_to_mcp_tool(w, names[w.id]) for w in workflows]
    if mcp_execution_status.should_list(workflows):
        tools.append(mcp_execution_status.build_execution_status_tool())
    if chat_settings.enabled:
        tools.append(mcp_chat_service.build_chat_mcp_tool())
    return tools


async def global_mcp_tools(
    workflows: list[Workflow],
    chat_settings: agent_settings.AgentSettings,
    *,
    owner_id: uuid.UUID | None,
) -> list[MCPTool]:
    """The global server's tools: the shared list plus the user memory tools.

    The memory tools win a name clash, so a workflow named like one is not listed. Named servers
    use `build_tools_with_chat` directly and do not offer memory.
    """
    tools = await build_tools_with_chat(workflows, chat_settings, owner_id=owner_id)
    kept = [tool for tool in tools if tool.name not in USER_MEMORY_TOOL_NAMES]
    return kept + build_user_memory_mcp_tools()


async def dispatch_chat_tool_call(
    *,
    request: Request,
    db: AsyncSession,
    msg_id: int | str,
    user_id: uuid.UUID,
    chat_settings: agent_settings.AgentSettings,
    arguments: dict[str, Any],
    client: MCPClientChannel | None = None,
) -> dict[str, Any]:
    """Run `heym_chat` and package the reply as a JSON-RPC tool result."""
    logger.info(
        "heym_chat call: elicitation=%s",
        ",".join(sorted(client.elicitation_modes))
        if client and client.elicitation_modes
        else "none",
    )
    progress = client.progress if client is not None else None

    async def on_progress(step: AgentProgress) -> None:
        if progress is not None:
            await progress.report(step.message)

    try:
        result = await mcp_chat_service.run_chat_tool(
            db,
            user_id=user_id,
            settings=chat_settings,
            arguments=arguments,
            public_base_url=build_public_base_url(request),
            client=client,
            on_progress=on_progress,
        )
    except AgentError as exc:
        return _mcp_tool_result_jsonrpc_response(msg_id, str(exc), is_error=True)
    except Exception as exc:  # noqa: BLE001 - surface engine failures to the MCP client
        return _mcp_tool_result_jsonrpc_response(msg_id, f"Heym chat failed: {exc}", is_error=True)
    return _mcp_tool_result_jsonrpc_response(
        msg_id,
        mcp_chat_service.format_chat_tool_text(result, build_public_base_url(request)),
        pictures=await reply_picture_blocks(user_id, result.conversation_id, result.picture_ids),
    )


async def validate_chat_tool_credential(
    db: AsyncSession,
    user_id: uuid.UUID,
    credential_id: uuid.UUID | None,
) -> None:
    """Reject a chat-tool credential the user cannot use for chat."""
    if credential_id is None:
        return
    credential = await get_accessible_credential(db, credential_id, user_id)
    if credential is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )


async def get_credentials_context_for_user(db: AsyncSession, user_id: uuid.UUID) -> dict[str, str]:
    from app.db.models import CredentialShare, CredentialTeamShare, TeamMember

    owned_result = await db.execute(select(Credential).where(Credential.owner_id == user_id))
    owned_credentials = owned_result.scalars().all()

    shared_result = await db.execute(
        select(Credential)
        .join(CredentialShare, CredentialShare.credential_id == Credential.id)
        .where(CredentialShare.user_id == user_id)
    )
    shared_credentials = shared_result.scalars().all()

    team_shared_result = await db.execute(
        select(Credential)
        .join(CredentialTeamShare, CredentialTeamShare.credential_id == Credential.id)
        .join(TeamMember, TeamMember.team_id == CredentialTeamShare.team_id)
        .where(TeamMember.user_id == user_id)
    )
    team_shared_credentials = team_shared_result.scalars().all()

    all_credentials = []
    seen_ids: set[uuid.UUID] = set()
    for cred in [*owned_credentials, *shared_credentials, *team_shared_credentials]:
        if cred.id in seen_ids:
            continue
        seen_ids.add(cred.id)
        all_credentials.append(cred)

    context = CredentialsContext()
    for cred in all_credentials:
        try:
            value = await credential_context_value(cred, decrypt_config(cred.encrypted_config))
        except CredentialUnavailableError as exc:
            context.unavailable[cred.name] = str(exc)
            continue
        except Exception:
            continue
        if value is not None:
            context[cred.name] = value
    return context


async def _mint_file_upload_tool_payload(
    request: Request,
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    workflow: Workflow,
    upload_node: dict[str, Any],
) -> dict[str, Any]:
    slot, token = await file_intake_service.mint_slot(
        db,
        workflow_id=workflow.id,
        node=upload_node,
        created_by_user_id=user_id,
        mint_source="mcp",
    )
    await file_intake_service.write_audit(
        db,
        event="minted",
        slot_id=slot.id,
        workflow_id=workflow.id,
        client_ip=None,
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return file_intake_service.build_mint_payload(
        base_url=build_public_base_url(request),
        token=token,
        expires_at_iso=slot.expires_at.isoformat(),
        max_size_bytes=slot.max_size_bytes,
        allowed_mime=slot.allowed_mime,
        slot_id=str(slot.id),
    )


async def _maybe_mint_file_upload_jsonrpc_response(
    request: Request,
    db: AsyncSession,
    *,
    msg_id: int | str,
    user_id: uuid.UUID,
    workflow: Workflow,
) -> dict[str, Any] | None:
    upload_node = file_intake_service.find_file_upload_trigger(workflow.nodes)
    if upload_node is None:
        return None

    mint_payload = await _mint_file_upload_tool_payload(
        request,
        db,
        user_id=user_id,
        workflow=workflow,
        upload_node=upload_node,
    )
    return _mcp_tool_result_jsonrpc_response(
        msg_id,
        json.dumps(mint_payload, indent=2, ensure_ascii=False),
    )


def _json_compatible(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return _json_compatible(asdict(value))
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_compatible(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_compatible(item) for item in value]
    if isinstance(value, tuple):
        return [_json_compatible(item) for item in value]
    return value


def _add_mcp_workflow_trace(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    workflow: Workflow,
    tool_name: str,
    arguments: dict,
    execution_result: object | None = None,
    error: str | None = None,
) -> None:
    request_payload = {
        "tool_name": tool_name,
        "arguments": _json_compatible(arguments),
        "workflow_id": str(workflow.id),
        "workflow_name": workflow.name,
    }
    response_payload: dict[str, Any] = {}
    elapsed_ms: float | None = None
    if execution_result is not None:
        elapsed_ms = float(getattr(execution_result, "execution_time_ms", 0.0) or 0.0)
        response_payload = {
            "status": getattr(execution_result, "status", "error"),
            "outputs": _json_compatible(getattr(execution_result, "outputs", {})),
            "node_results": _json_compatible(getattr(execution_result, "node_results", [])),
            "sub_workflow_executions": _json_compatible(
                getattr(execution_result, "sub_workflow_executions", [])
            ),
            "execution_time_ms": elapsed_ms,
        }

    db.add(
        LLMTrace(
            user_id=user_id,
            credential_id=None,
            workflow_id=workflow.id,
            source="mcp",
            request_type="mcp.workflow.execute",
            provider="Heym MCP",
            model=None,
            node_id=None,
            node_label=workflow.name,
            request=request_payload,
            response=response_payload,
            error=error,
            elapsed_ms=elapsed_ms,
        )
    )


@router.get("/config", response_model=MCPConfigResponse)
async def get_mcp_config(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MCPConfigResponse:
    workflows = await get_all_user_workflows(db, current_user.id)

    shares_result = await db.execute(
        select(WorkflowShare).where(WorkflowShare.user_id == current_user.id)
    )
    shares_map = {s.workflow_id: s for s in shares_result.scalars().all()}

    workflow_items = []
    for w in workflows:
        input_fields = extract_input_fields_from_workflow(w)
        if w.owner_id == current_user.id:
            mcp_enabled = w.mcp_enabled
        else:
            share = shares_map.get(w.id)
            mcp_enabled = share.mcp_enabled if share else False

        workflow_items.append(
            MCPWorkflowItem(
                id=w.id,
                name=w.name,
                description=w.description,
                mcp_enabled=mcp_enabled,
                input_fields=input_fields,
                updated_at=w.updated_at,
            )
        )

    base_url = resolve_public_origin(request)
    if settings.trust_proxy_headers:
        proto = request.headers.get("x-forwarded-proto")
        host = request.headers.get("x-forwarded-host") or request.headers.get("host")
        if proto in ("https", "http") and host:
            base_url = f"{proto}://{host}"
    mcp_endpoint_url = f"{base_url}/api/mcp"

    return MCPConfigResponse(
        mcp_api_key=None,
        mcp_api_key_set=bool(current_user.mcp_api_key),
        mcp_endpoint_url=mcp_endpoint_url,
        workflows=workflow_items,
        chat_tool=MCPChatToolConfig(
            enabled=current_user.mcp_chat_enabled,
            credential_id=current_user.mcp_chat_credential_id,
            model=current_user.mcp_chat_model,
            a2a_enabled=current_user.mcp_a2a_enabled,
        ),
    )


@router.patch("/chat-tool", response_model=MCPChatToolConfig)
async def update_mcp_chat_tool(
    body: MCPChatToolUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MCPChatToolConfig:
    """Turn the Heym Agent on or off on the global MCP server, its model, and its A2A face."""
    provided = body.model_fields_set
    try:
        enabled, a2a_enabled = agent_settings.apply_switches(
            enabled=bool(current_user.mcp_chat_enabled),
            a2a_enabled=bool(current_user.mcp_a2a_enabled),
            update_enabled=body.enabled,
            update_a2a=body.a2a_enabled,
        )
    except AgentError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if "credential_id" in provided:
        await validate_chat_tool_credential(db, current_user.id, body.credential_id)
        current_user.mcp_chat_credential_id = body.credential_id
    if "model" in provided:
        current_user.mcp_chat_model = body.model
    current_user.mcp_chat_enabled = enabled
    current_user.mcp_a2a_enabled = a2a_enabled

    await db.flush()
    await db.refresh(current_user)
    return MCPChatToolConfig(
        enabled=current_user.mcp_chat_enabled,
        credential_id=current_user.mcp_chat_credential_id,
        model=current_user.mcp_chat_model,
        a2a_enabled=current_user.mcp_a2a_enabled,
    )


@router.post("/regenerate-key", response_model=MCPRegenerateKeyResponse)
async def regenerate_mcp_key(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MCPRegenerateKeyResponse:
    new_key = secrets.token_hex(32)
    current_user.mcp_api_key = hash_secret(new_key)
    current_user.mcp_api_key_version = secrets.token_hex(16)
    await db.flush()
    await db.refresh(current_user)

    # Returned here and never again; the row only holds the digest.
    return MCPRegenerateKeyResponse(mcp_api_key=new_key)


@router.patch("/workflows/{workflow_id}", response_model=MCPWorkflowItem)
async def toggle_workflow_mcp(
    workflow_id: uuid.UUID,
    toggle_data: MCPToggleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MCPWorkflowItem:
    result = await db.execute(
        select(Workflow).where(
            Workflow.id == workflow_id,
            Workflow.kind != TEMPORARY_WORKFLOW_KIND,
            workflow_access_clause(current_user.id),
        )
    )
    workflow = result.scalar_one_or_none()

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    if workflow.owner_id == current_user.id:
        workflow.mcp_enabled = toggle_data.mcp_enabled
        await db.flush()
        await db.refresh(workflow)
        mcp_enabled = workflow.mcp_enabled
    else:
        # The row this stores the toggle on can be a folder-only placement row: the
        # workflow_access_clause check above already re-verified current access (owner,
        # explicit share, or team share), so writing here does not by itself grant
        # anything. get_user_mcp_workflows re-checks that same current access at read
        # time, so a revoked team member's leftover row stops being eligible the moment
        # the team share is gone, regardless of what mcp_enabled still says on the row.
        share_result = await db.execute(
            select(WorkflowShare).where(
                WorkflowShare.workflow_id == workflow_id,
                WorkflowShare.user_id == current_user.id,
            )
        )
        share = share_result.scalar_one_or_none()
        if share:
            share.mcp_enabled = toggle_data.mcp_enabled
            await db.flush()
            await db.refresh(share)
            mcp_enabled = share.mcp_enabled
        else:
            mcp_enabled = False

    input_fields = extract_input_fields_from_workflow(workflow)
    return MCPWorkflowItem(
        id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        mcp_enabled=mcp_enabled,
        input_fields=input_fields,
        updated_at=workflow.updated_at,
    )


@router.get("/tools", response_model=MCPToolsListResponse)
async def list_mcp_tools(
    mcp_user: User = Depends(get_mcp_user),
    db: AsyncSession = Depends(get_db),
) -> MCPToolsListResponse:
    workflows = await get_user_mcp_workflows(db, mcp_user.id)
    chat_settings = await agent_settings.get_global_agent_settings(db, mcp_user.id)
    return MCPToolsListResponse(
        tools=await global_mcp_tools(workflows, chat_settings, owner_id=mcp_user.id)
    )


# Server-side ceiling for the caller-supplied MCP connect timeout. The outer HTTP
# deadline is already capped at 15s; this stops a request from leaving a worker
# thread (and the MCP server process it started) alive long after the response.
_MCP_FETCH_MAX_TIMEOUT_SECONDS = 60.0


@router.post("/fetch-tools", response_model=MCPFetchToolsResponse)
async def fetch_mcp_tools(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> MCPFetchToolsResponse:
    """
    Connect to an MCP server (stdio or SSE) and return its tool names and descriptions.
    Used by the editor to preview available tools before saving.
    """
    from app.services.mcp_tool_executor import list_mcp_tools

    body = await request.json()
    connection = body.get("connection") or {}

    # timeoutSeconds comes straight from the request body. A non-numeric value
    # used to raise an unhandled ValueError (HTTP 500), and a negative or huge
    # value disabled the internal read deadline while the outer asyncio deadline
    # still returned early, leaving the worker thread and its child process
    # running after the response was sent. Validate and clamp instead.
    raw_timeout = connection.get("timeoutSeconds")
    try:
        timeout_seconds = float(raw_timeout) if raw_timeout else 30.0
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="timeoutSeconds must be a number.",
        ) from exc
    timeout_seconds = max(1.0, min(timeout_seconds, _MCP_FETCH_MAX_TIMEOUT_SECONDS))

    conn = dict(connection)
    conn.pop("_oauth_user_id", None)
    conn["timeoutSeconds"] = timeout_seconds
    conn.setdefault("id", conn.get("label", "default"))
    oauth_user_id = current_user.id if conn.get("auth") == "oauth" else None

    # Cap the hard timeout so a silent auth failure (e.g. 401 in a background
    # SSE task) doesn't leave the frontend spinner running for the full
    # connection timeout. The MCP read_timeout is still respected internally;
    # this adds an outer asyncio deadline on top.
    hard_timeout = min(timeout_seconds + 3.0, 15.0)
    try:
        raw_tools = await asyncio.wait_for(
            asyncio.to_thread(list_mcp_tools, conn, timeout_seconds, oauth_user_id),
            timeout=hard_timeout,
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Connection timed out. Check the server URL and authentication headers.",
        ) from exc
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        ) from e

    tools = [
        MCPFetchToolItem(
            name=t.get("name", ""),
            description=t.get("description") or "",
            inputSchema=t.get("parameters") or None,
        )
        for t in raw_tools
    ]
    return MCPFetchToolsResponse(tools=tools)


@router.post("/tools/call", response_model=MCPToolResult)
async def call_mcp_tool(
    request: Request,
    mcp_user: User = Depends(get_mcp_user),
    db: AsyncSession = Depends(get_db),
) -> MCPToolResult:
    body = await request.json()
    tool_name = body.get("name", "")
    arguments = body.get("arguments", {})

    if tool_name in USER_MEMORY_TOOL_NAMES:
        memory_result = await call_user_memory_tool(
            db, mcp_user, tool_name, arguments or {}, source="mcp"
        )
        return MCPToolResult(
            content=[MCPTextContent(text=json.dumps(memory_result, indent=2))],
            isError=bool(memory_result.get("error")),
        )

    if tool_name == mcp_chat_service.MCP_CHAT_TOOL_NAME:
        chat_settings = await agent_settings.get_global_agent_settings(db, mcp_user.id)
        if not chat_settings.enabled:
            return MCPToolResult(
                content=[MCPTextContent(text=f"Tool not found: {tool_name}")],
                isError=True,
            )
        response = await dispatch_chat_tool_call(
            request=request,
            db=db,
            msg_id=0,
            user_id=mcp_user.id,
            chat_settings=chat_settings,
            arguments=arguments,
        )
        result = response["result"]
        return MCPToolResult(
            content=[MCPTextContent(text=item["text"]) for item in result["content"]],
            isError=bool(result["isError"]),
        )

    workflows = await get_user_mcp_workflows(db, mcp_user.id)
    if tool_name == mcp_execution_status.MCP_EXECUTION_STATUS_TOOL_NAME:
        text, is_error = await mcp_execution_status.run_execution_status_tool(workflows, arguments)
        return MCPToolResult(content=[MCPTextContent(text=text)], isError=is_error)
    target_workflow = find_workflow_tool(workflows, tool_name, mcp_user.id)

    if target_workflow is None:
        return MCPToolResult(
            content=[MCPTextContent(text=f"Tool not found: {tool_name}")],
            isError=True,
        )

    if not target_workflow.nodes:
        return MCPToolResult(
            content=[MCPTextContent(text="Workflow has no nodes")],
            isError=True,
        )

    upload_node = file_intake_service.find_file_upload_trigger(target_workflow.nodes)
    if upload_node is not None:
        mint_payload = await _mint_file_upload_tool_payload(
            request,
            db,
            user_id=mcp_user.id,
            workflow=target_workflow,
            upload_node=upload_node,
        )
        return MCPToolResult(content=[MCPTextContent(text=json.dumps(mint_payload, indent=2))])

    enriched_inputs = {
        "headers": {},
        "query": {},
        "body": arguments,
    }

    workflow_cache = await collect_referenced_workflows(
        db, target_workflow.nodes, actor_user_id=mcp_user.id
    )
    credentials_context = await get_credentials_context_for_user(db, mcp_user.id)
    global_variables_context = await get_global_variables_context(db, mcp_user.id)

    execution_id = uuid.uuid4()
    cancel_event = register_execution(
        workflow_id=target_workflow.id,
        execution_id=execution_id,
        inputs=enriched_inputs,
        trigger_source="mcp",
        actor_user_id=mcp_user.id,
    )
    try:
        execution_result = await dispatch_workflow(
            workflow_id=target_workflow.id,
            nodes=target_workflow.nodes,
            edges=target_workflow.edges,
            inputs=enriched_inputs,
            workflow_cache=workflow_cache,
            test_run=False,
            trigger_source="MCP",
            credentials_owner_id=mcp_user.id,
            execution_id=execution_id,
            run_in_thread=True,
            credentials_context=credentials_context,
            global_variables_context=global_variables_context,
            trace_user_id=mcp_user.id,
            actor_user_id=mcp_user.id,
            started_by_user_id=mcp_user.id,
            cancel_event=cancel_event,
            timeout_seconds=getattr(target_workflow, "workflow_timeout_seconds", None),
            concurrency_limit=target_workflow.concurrency_limit,
            on_queued="return",
            mint_status_token=bool(getattr(target_workflow, "encrypt_run_history", False)),
        )
        if isinstance(execution_result, workflow_concurrency.Admission):
            text, is_error = mcp_execution_status.admission_tool_text(execution_result)
            if not is_error:
                audit_workflow_run(
                    workflow_id=target_workflow.id,
                    workflow_name=target_workflow.name,
                    status="queued",
                    execution_time_ms=0,
                    trigger_source="MCP",
                    execution_id=execution_id,
                    actor=RunActor.of(mcp_user),
                )
            return MCPToolResult(content=[MCPTextContent(text=text)], isError=is_error)

        audit_workflow_run(
            workflow_id=target_workflow.id,
            workflow_name=target_workflow.name,
            status=execution_result.status,
            execution_time_ms=execution_result.execution_time_ms,
            trigger_source="MCP",
            execution_id=execution_id,
            actor=RunActor.of(mcp_user),
        )

        if needs_local_pending_persist(execution_result):
            history_entry, _ = await persist_pending_execution(
                db=db,
                workflow=target_workflow,
                enriched_inputs=enriched_inputs,
                execution_result=execution_result,
                trigger_source="MCP",
                credentials_owner_id=mcp_user.id,
                trace_user_id=mcp_user.id,
                public_base_url=build_default_public_base_url(),
                history_entry_id=execution_id,
            )
            history_entry.executed_by_user_id = mcp_user.id
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=target_workflow.id,
                owner_id=target_workflow.owner_id,
                workflow_name_snapshot=target_workflow.name,
                status=execution_result.status,
                execution_time_ms=execution_result.execution_time_ms,
                started_at=getattr(history_entry, "started_at", None),
            )
            _add_mcp_workflow_trace(
                db,
                user_id=mcp_user.id,
                workflow=target_workflow,
                tool_name=tool_name,
                arguments=arguments,
                execution_result=execution_result,
            )
            await db.flush()
        # An offloaded run already wrote its history, traces and analytics on
        # the instance that executed it; writing them again would collide on
        # the execution id.
        elif not getattr(execution_result, "history_written", False):
            # Save execution history with MCP trigger source
            history_entry = ExecutionHistory(
                id=execution_id,
                workflow_id=target_workflow.id,
                inputs=enriched_inputs,
                outputs=execution_result.outputs,
                node_results=execution_result.node_results,
                status=execution_result.status,
                execution_time_ms=execution_result.execution_time_ms,
                trigger_source="MCP",
                executed_by_user_id=mcp_user.id,
            )
            db.add(history_entry)
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=target_workflow.id,
                owner_id=target_workflow.owner_id,
                workflow_name_snapshot=target_workflow.name,
                status=execution_result.status,
                execution_time_ms=execution_result.execution_time_ms,
            )

            for sub_exec in execution_result.sub_workflow_executions:
                sub_history = ExecutionHistory(
                    workflow_id=uuid.UUID(sub_exec.workflow_id),
                    inputs=sub_exec.inputs,
                    outputs=sub_exec.outputs,
                    node_results=sub_exec.node_results,
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                    trigger_source=sub_exec.trigger_source,
                )
                db.add(sub_history)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=uuid.UUID(sub_exec.workflow_id),
                    owner_id=None,
                    workflow_name_snapshot=sub_exec.workflow_name or "Sub-workflow",
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                )

            await _persist_global_variables_from_execution(
                db,
                mcp_user.id,
                target_workflow.nodes,
                workflow_cache,
                execution_result.node_results,
                execution_result.sub_workflow_executions,
            )

            _add_mcp_workflow_trace(
                db,
                user_id=mcp_user.id,
                workflow=target_workflow,
                tool_name=tool_name,
                arguments=arguments,
                execution_result=execution_result,
            )
            await db.flush()

        output_text = json.dumps(execution_result.outputs, indent=2, ensure_ascii=False)

        return MCPToolResult(
            content=[MCPTextContent(text=output_text)],
            isError=execution_result.status == "error",
        )
    except Exception as e:
        _add_mcp_workflow_trace(
            db,
            user_id=mcp_user.id,
            workflow=target_workflow,
            tool_name=tool_name,
            arguments=arguments,
            error=str(e),
        )
        await db.flush()
        return MCPToolResult(
            content=[MCPTextContent(text=f"Execution error: {str(e)}")],
            isError=True,
        )
    finally:
        clear_active_execution(
            execution_id, handle=getattr(cancel_event, "_execution_handle", None)
        )


async def _dispatch_mcp_jsonrpc(
    request: Request,
    mcp_user: User,
    db: AsyncSession,
    client: MCPClientChannel | None = None,
) -> dict:
    body = await request.json()
    msg = MCPJSONRPCRequest(**body)

    if msg.id is None:
        if msg.method == "notifications/initialized":
            return {"jsonrpc": "2.0"}
        return {"jsonrpc": "2.0"}

    if msg.method == "initialize":
        return _initialize_response(request, msg)

    if msg.method == "ping":
        # MCP base protocol: the receiver answers a ping with an empty result.
        return {"jsonrpc": "2.0", "id": msg.id, "result": {}}

    if msg.method == "tools/list":
        workflows = await get_user_mcp_workflows(db, mcp_user.id)
        chat_settings = await agent_settings.get_global_agent_settings(db, mcp_user.id)
        tools = await global_mcp_tools(workflows, chat_settings, owner_id=mcp_user.id)
        return {
            "jsonrpc": "2.0",
            "id": msg.id,
            "result": {"tools": [t.model_dump() for t in tools]},
        }

    if msg.method == "tools/call":
        tool_name = msg.params.get("name", "")
        arguments = msg.params.get("arguments", {})

        if tool_name in USER_MEMORY_TOOL_NAMES:
            memory_result = await call_user_memory_tool(
                db, mcp_user, tool_name, arguments or {}, source="mcp"
            )
            return _mcp_tool_result_jsonrpc_response(
                msg.id,
                json.dumps(memory_result, indent=2),
                is_error=bool(memory_result.get("error")),
            )

        if tool_name == mcp_chat_service.MCP_CHAT_TOOL_NAME:
            chat_settings = await agent_settings.get_global_agent_settings(db, mcp_user.id)
            if not chat_settings.enabled:
                return {
                    "jsonrpc": "2.0",
                    "id": msg.id,
                    "error": {"code": -32601, "message": f"Tool not found: {tool_name}"},
                }
            return await dispatch_chat_tool_call(
                request=request,
                db=db,
                msg_id=msg.id,
                user_id=mcp_user.id,
                chat_settings=chat_settings,
                arguments=arguments,
                client=client,
            )

        workflows = await get_user_mcp_workflows(db, mcp_user.id)
        if tool_name == mcp_execution_status.MCP_EXECUTION_STATUS_TOOL_NAME:
            text, is_error = await mcp_execution_status.run_execution_status_tool(
                workflows, arguments
            )
            return _mcp_tool_result_jsonrpc_response(msg.id, text, is_error=is_error)
        target_workflow = find_workflow_tool(workflows, tool_name, mcp_user.id)

        if target_workflow is None:
            return {
                "jsonrpc": "2.0",
                "id": msg.id,
                "error": {"code": -32601, "message": f"Tool not found: {tool_name}"},
            }

        if not target_workflow.nodes:
            return {
                "jsonrpc": "2.0",
                "id": msg.id,
                "error": {"code": -32602, "message": "Workflow has no nodes"},
            }

        upload_response = await _maybe_mint_file_upload_jsonrpc_response(
            request,
            db,
            msg_id=msg.id,
            user_id=mcp_user.id,
            workflow=target_workflow,
        )
        if upload_response is not None:
            return upload_response

        enriched_inputs = {
            "headers": {},
            "query": {},
            "body": arguments,
        }

        workflow_cache = await collect_referenced_workflows(
            db, target_workflow.nodes, actor_user_id=mcp_user.id
        )
        credentials_context = await get_credentials_context_for_user(db, mcp_user.id)
        # As the REST tools/call and named servers do: $global reads and writes work here too.
        global_variables_context = await get_global_variables_context(db, mcp_user.id)

        execution_id = uuid.uuid4()
        cancel_event = register_execution(
            workflow_id=target_workflow.id,
            execution_id=execution_id,
            inputs=enriched_inputs,
            trigger_source="mcp",
            actor_user_id=mcp_user.id,
        )
        if client is not None and client.progress is not None:
            client.progress.describe = lambda: running_node_message(execution_id, target_workflow)
        try:
            execution_result = await dispatch_workflow(
                workflow_id=target_workflow.id,
                nodes=target_workflow.nodes,
                edges=target_workflow.edges,
                inputs=enriched_inputs,
                workflow_cache=workflow_cache,
                test_run=False,
                trigger_source="MCP",
                credentials_owner_id=mcp_user.id,
                execution_id=execution_id,
                run_in_thread=True,
                credentials_context=credentials_context,
                global_variables_context=global_variables_context,
                trace_user_id=mcp_user.id,
                actor_user_id=mcp_user.id,
                started_by_user_id=mcp_user.id,
                cancel_event=cancel_event,
                timeout_seconds=getattr(target_workflow, "workflow_timeout_seconds", None),
                concurrency_limit=target_workflow.concurrency_limit,
                on_queued="return",
                mint_status_token=bool(getattr(target_workflow, "encrypt_run_history", False)),
            )
            if isinstance(execution_result, workflow_concurrency.Admission):
                text, is_error = mcp_execution_status.admission_tool_text(execution_result)
                if not is_error:
                    audit_workflow_run(
                        workflow_id=target_workflow.id,
                        workflow_name=target_workflow.name,
                        status="queued",
                        execution_time_ms=0,
                        trigger_source="MCP",
                        execution_id=execution_id,
                        actor=RunActor.of(mcp_user),
                    )
                return _mcp_tool_result_jsonrpc_response(msg.id, text, is_error=is_error)

            audit_workflow_run(
                workflow_id=target_workflow.id,
                workflow_name=target_workflow.name,
                status=execution_result.status,
                execution_time_ms=execution_result.execution_time_ms,
                trigger_source="MCP",
                execution_id=execution_id,
                actor=RunActor.of(mcp_user),
            )

            if needs_local_pending_persist(execution_result):
                history_entry, _ = await persist_pending_execution(
                    db=db,
                    workflow=target_workflow,
                    enriched_inputs=enriched_inputs,
                    execution_result=execution_result,
                    trigger_source="MCP",
                    credentials_owner_id=mcp_user.id,
                    trace_user_id=mcp_user.id,
                    public_base_url=build_default_public_base_url(),
                    history_entry_id=execution_id,
                )
                history_entry.executed_by_user_id = mcp_user.id
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=target_workflow.id,
                    owner_id=target_workflow.owner_id,
                    workflow_name_snapshot=target_workflow.name,
                    status=execution_result.status,
                    execution_time_ms=execution_result.execution_time_ms,
                    started_at=getattr(history_entry, "started_at", None),
                )
                _add_mcp_workflow_trace(
                    db,
                    user_id=mcp_user.id,
                    workflow=target_workflow,
                    tool_name=tool_name,
                    arguments=arguments,
                    execution_result=execution_result,
                )
                await db.flush()
            # An offloaded run already wrote its history, traces and analytics on
            # the instance that executed it; writing them again would collide on
            # the execution id.
            elif not getattr(execution_result, "history_written", False):
                # Save execution history with MCP trigger source
                history_entry = ExecutionHistory(
                    id=execution_id,
                    workflow_id=target_workflow.id,
                    inputs=enriched_inputs,
                    outputs=execution_result.outputs,
                    node_results=execution_result.node_results,
                    status=execution_result.status,
                    execution_time_ms=execution_result.execution_time_ms,
                    trigger_source="MCP",
                    executed_by_user_id=mcp_user.id,
                )
                db.add(history_entry)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=target_workflow.id,
                    owner_id=target_workflow.owner_id,
                    workflow_name_snapshot=target_workflow.name,
                    status=execution_result.status,
                    execution_time_ms=execution_result.execution_time_ms,
                )

                for sub_exec in execution_result.sub_workflow_executions:
                    sub_history = ExecutionHistory(
                        workflow_id=uuid.UUID(sub_exec.workflow_id),
                        inputs=sub_exec.inputs,
                        outputs=sub_exec.outputs,
                        node_results=sub_exec.node_results,
                        status=sub_exec.status,
                        execution_time_ms=sub_exec.execution_time_ms,
                        trigger_source=sub_exec.trigger_source,
                    )
                    db.add(sub_history)
                    await upsert_workflow_analytics_snapshot(
                        db,
                        workflow_id=uuid.UUID(sub_exec.workflow_id),
                        owner_id=None,
                        workflow_name_snapshot=sub_exec.workflow_name or "Sub-workflow",
                        status=sub_exec.status,
                        execution_time_ms=sub_exec.execution_time_ms,
                    )

                await _persist_global_variables_from_execution(
                    db,
                    mcp_user.id,
                    target_workflow.nodes,
                    workflow_cache,
                    execution_result.node_results,
                    execution_result.sub_workflow_executions,
                )

                _add_mcp_workflow_trace(
                    db,
                    user_id=mcp_user.id,
                    workflow=target_workflow,
                    tool_name=tool_name,
                    arguments=arguments,
                    execution_result=execution_result,
                )
                await db.flush()

            output_text = json.dumps(execution_result.outputs, indent=2, ensure_ascii=False)

            return _mcp_tool_result_jsonrpc_response(
                msg.id,
                output_text,
                is_error=execution_result.status == "error",
            )
        except Exception as e:
            _add_mcp_workflow_trace(
                db,
                user_id=mcp_user.id,
                workflow=target_workflow,
                tool_name=tool_name,
                arguments=arguments,
                error=str(e),
            )
            await db.flush()
            # A tool that fails while running is a tool result with isError (MCP spec), as on
            # named servers; JSON-RPC errors are for protocol problems such as an unknown tool.
            return _mcp_tool_result_jsonrpc_response(
                msg.id, f"Execution error: {str(e)}", is_error=True
            )
        finally:
            clear_active_execution(
                execution_id, handle=getattr(cancel_event, "_execution_handle", None)
            )

    return {
        "jsonrpc": "2.0",
        "id": msg.id,
        "error": {"code": -32601, "message": f"Method not found: {msg.method}"},
    }


@router.post("/message", response_model=None)
async def handle_mcp_message(
    request: Request,
    mcp_user: User = Depends(get_mcp_user),
    db: AsyncSession = Depends(get_db),
) -> dict | Response:
    _reject_if_sse_channel_missing(request)
    body = await request.json()
    accepted = await _accept_client_response(body, mcp_user.id)
    if accepted is not None:
        return accepted
    msg = MCPJSONRPCRequest(**body)
    session_token = request.query_params.get("session")
    if session_token and _is_mcp_tool_call_with_response(msg):
        _schedule_legacy_sse_jsonrpc_response(
            session_token=session_token,
            msg=msg,
            operation_factory=lambda bg_db, client: _run_mcp_protocol_limited(
                lambda: _dispatch_mcp_jsonrpc(
                    request=request, mcp_user=mcp_user, db=bg_db, client=client
                )
            ),
        )
        return Response("Accepted", status_code=status.HTTP_202_ACCEPTED)

    response = await _run_mcp_protocol_limited(
        lambda: _dispatch_mcp_jsonrpc(request=request, mcp_user=mcp_user, db=db)
    )
    sse_response = await _accept_sse_response_if_active(request, response)
    return sse_response or response


@router.post("", response_model=None)
@router.post("/", response_model=None, include_in_schema=False)
@router.post("/sse", response_model=None)
async def mcp_sse_post_endpoint(
    request: Request,
    mcp_user: User = Depends(get_mcp_user_for_sse),
) -> dict[str, Any] | Response:
    body = await request.json()
    accepted = await _accept_client_response(body, mcp_user.id)
    if accepted is not None:
        return accepted
    msg = MCPJSONRPCRequest(**body)
    if msg.id is None:
        # Streamable HTTP: a notification gets 202 Accepted with no body, like a response.
        return Response(status_code=status.HTTP_202_ACCEPTED)
    if _is_mcp_tool_call_with_response(msg):
        return _stream_mcp_jsonrpc_response(
            msg=msg,
            operation=lambda client: _run_mcp_protocol_limited_with_session(
                lambda bg_db: _dispatch_mcp_jsonrpc(
                    request=request,
                    mcp_user=mcp_user,
                    db=bg_db,
                    client=client,
                )
            ),
            client_elicitation_modes=_streamable_elicitation_modes(
                request, user_id=mcp_user.id, server_id=None
            ),
            client_name=_streamable_client_name(request, user_id=mcp_user.id, server_id=None),
        )

    response = await _run_mcp_protocol_limited_with_session(
        lambda bg_db: _dispatch_mcp_jsonrpc(request=request, mcp_user=mcp_user, db=bg_db)
    )
    return _with_client_session(response, msg, user_id=mcp_user.id, server_id=None)


@router.get("/sse")
async def mcp_sse_endpoint(
    request: Request,
    mcp_user: User = Depends(get_mcp_user_for_sse),
) -> StreamingResponse:
    _reject_streamable_stream_get(request)
    # Issue a short-lived session token so the long-lived credential
    # (MCP API key or OAuth bearer) never appears in the message endpoint URL
    # or server access logs.
    if not mcp_sse_channels.can_register():
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many active MCP SSE sessions. Try again shortly.",
        )
    auth_source = getattr(request.state, "mcp_auth_source", None)
    if not auth_source or auth_source not in ("oauth", "api_key"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication source",
            headers={"WWW-Authenticate": 'Bearer realm="heym-mcp"'},
        )
    key_version = getattr(request.state, "mcp_key_version", None)
    session_token = mcp_session_store.create(
        str(mcp_user.id),
        auth_source=auth_source,
        key_version=key_version,
    )
    message_endpoint = f"/api/mcp/message?session={session_token}"

    async def event_generator():
        response_queue = mcp_sse_channels.register(session_token)
        try:
            yield f"event: endpoint\ndata: {message_endpoint}\n\n"

            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(response_queue.get(), timeout=15)
                except TimeoutError:
                    yield _mcp_keepalive_comment()
                    continue
                yield f"event: message\ndata: {payload}\n\n"
        finally:
            mcp_sse_channels.unregister(session_token)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers=_mcp_stream_headers(),
    )
