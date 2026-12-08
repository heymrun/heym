import asyncio
import json
import secrets
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.analytics import upsert_workflow_analytics_snapshot
from app.api.deps import get_current_user
from app.api.mcp import (
    _accept_client_response,
    _accept_sse_response_if_active,
    _add_mcp_workflow_trace,
    _initialize_response,
    _is_mcp_tool_call_with_response,
    _maybe_mint_file_upload_jsonrpc_response,
    _mcp_keepalive_comment,
    _mcp_stream_headers,
    _mcp_tool_result_jsonrpc_response,
    _reject_if_sse_channel_missing,
    _reject_streamable_stream_get,
    _run_mcp_protocol_limited,
    _run_mcp_protocol_limited_with_session,
    _schedule_legacy_sse_jsonrpc_response,
    _session_user_from_id,
    _stream_mcp_jsonrpc_response,
    _streamable_client_name,
    _streamable_elicitation_modes,
    _with_client_session,
    build_tools_with_chat,
    dispatch_chat_tool_call,
    find_workflow_tool,
    get_credentials_context_for_user,
    session_user_active,
    validate_chat_tool_credential,
)
from app.api.workflow_run_audit import RunActor, audit_workflow_run
from app.api.workflows import _persist_global_variables_from_execution, collect_referenced_workflows
from app.db.models import (
    ExecutionHistory,
    MCPServer,
    MCPServerWorkflow,
    OAuthAccessToken,
    User,
    Workflow,
)
from app.db.session import async_session_maker, get_db
from app.models.schemas import (
    MCPChatToolConfig,
    MCPChatToolUpdate,
    MCPJSONRPCRequest,
    MCPServerCreate,
    MCPServerListResponse,
    MCPServerResponse,
    MCPServerWorkflowToggleRequest,
    MCPToolsListResponse,
)
from app.services import mcp_chat_service, mcp_execution_status, workflow_concurrency
from app.services.cluster.dispatch import dispatch_workflow
from app.services.execution_cancellation import clear_execution as clear_active_execution
from app.services.execution_cancellation import register_execution
from app.services.global_variables_service import get_global_variables_context
from app.services.heym_agent import settings as agent_settings
from app.services.heym_agent.errors import AgentError
from app.services.hitl_service import build_default_public_base_url
from app.services.mcp_elicitation import MCPClientChannel
from app.services.mcp_progress import running_node_message
from app.services.mcp_session import mcp_session_store, mcp_sse_channels
from app.services.oauth_tokens import hash_oauth_token
from app.services.pending_execution import (
    needs_local_pending_persist,
    persist_pending_execution,
)
from app.services.secret_tokens import hash_secret

router = APIRouter()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _fetch_server_for_user(
    db: AsyncSession, server_id: uuid.UUID, user_id: uuid.UUID
) -> MCPServer:
    result = await db.execute(
        select(MCPServer).where(MCPServer.id == server_id, MCPServer.user_id == user_id)
    )
    server = result.scalar_one_or_none()
    if server is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    return server


async def _get_server_workflow_ids(db: AsyncSession, server_id: uuid.UUID) -> list[uuid.UUID]:
    result = await db.execute(
        select(MCPServerWorkflow.workflow_id).where(MCPServerWorkflow.mcp_server_id == server_id)
    )
    return [row[0] for row in result.all()]


async def _get_server_workflows(db: AsyncSession, server_id: uuid.UUID) -> list[Workflow]:
    result = await db.execute(
        select(Workflow)
        .join(MCPServerWorkflow, MCPServerWorkflow.workflow_id == Workflow.id)
        .where(MCPServerWorkflow.mcp_server_id == server_id)
    )
    return list(result.scalars().all())


def _server_response(
    server: MCPServer,
    workflow_ids: list[uuid.UUID],
    *,
    plaintext_api_key: str | None = None,
) -> MCPServerResponse:
    """Build a server response; the raw key is present only when just generated."""
    return MCPServerResponse(
        id=server.id,
        name=server.name,
        api_key=plaintext_api_key,
        api_key_set=bool(server.api_key),
        created_at=server.created_at,
        workflow_ids=workflow_ids,
        endpoint_path=getattr(server, "endpoint_path", "mcp") or "mcp",
        chat_tool=MCPChatToolConfig(
            # `chat_enabled` is a column default, so it is still None before the
            # INSERT that a freshly created server has not yet had.
            enabled=bool(server.chat_enabled),
            credential_id=server.chat_credential_id,
            model=server.chat_model,
            a2a_enabled=bool(server.a2a_enabled),
        ),
    )


def _session_server_from_id(server_id: uuid.UUID, user_id: uuid.UUID) -> MCPServer:
    return MCPServer(
        id=server_id,
        user_id=user_id,
        name="",
        api_key="",
        endpoint_path="mcp",
    )


# ---------------------------------------------------------------------------
# Auth dependency for MCP protocol endpoints (SSE / message / tools)
# ---------------------------------------------------------------------------


def _is_message_route(request: Request) -> bool:
    return request.url.path.rstrip("/").endswith("/message")


async def _get_named_server_context(
    server_id: uuid.UUID,
    request: Request,
    x_mcp_key: str | None = Header(None, alias="X-MCP-Key"),
    db: AsyncSession = Depends(get_db),
) -> tuple[User, MCPServer]:
    # 0. Short-lived session token
    # Child session tokens are accepted only on the /message routes.
    session_param = request.query_params.get("session")
    if session_param:
        resolve_result = mcp_session_store.resolve(session_param)
        if resolve_result is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session token",
            )
        if resolve_result.server_id != str(server_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Session token not valid for this server",
            )
        if _is_message_route(request):
            if not await session_user_active(
                resolve_result.user_id,
                issued_at=resolve_result.issued_at,
                auth_source=resolve_result.auth_source,
                key_version=resolve_result.key_version,
                server_id_str=resolve_result.server_id,
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired session token",
                )
            user = _session_user_from_id(resolve_result.user_id)
            return user, _session_server_from_id(server_id, user.id)

    # 1. OAuth Bearer token. Header only: a long-lived token in the query string
    # lands in access logs, proxies, browser history and Referer headers.
    auth_header = request.headers.get("Authorization", "")
    bearer_token: str | None = None
    if auth_header.startswith("Bearer "):
        bearer_token = auth_header[7:]

    if bearer_token:
        now = datetime.now(timezone.utc)
        token_res = await db.execute(
            select(OAuthAccessToken).where(
                OAuthAccessToken.access_token == hash_oauth_token(bearer_token),
                OAuthAccessToken.revoked.is_(False),
                OAuthAccessToken.expires_at > now,
            )
        )
        token_record = token_res.scalar_one_or_none()
        if token_record is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired Bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        user_res = await db.execute(select(User).where(User.id == token_record.user_id))
        user = user_res.scalar_one_or_none()
        if user is None or not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
        server_res = await db.execute(
            select(MCPServer).where(MCPServer.id == server_id, MCPServer.user_id == user.id)
        )
        server = server_res.scalar_one_or_none()
        if server is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
        if hasattr(request, "state"):
            request.state.mcp_auth_source = "oauth"
            request.state.mcp_key_version = None
        return user, server

    # 2. Per-server API key. Header only, see get_mcp_user for the reasoning.
    api_key = x_mcp_key
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication. Provide Authorization: Bearer <token> or X-MCP-Key header",
            headers={"WWW-Authenticate": 'Bearer realm="heym-mcp"'},
        )
    server_res = await db.execute(
        select(MCPServer).where(
            MCPServer.api_key == hash_secret(api_key), MCPServer.id == server_id
        )
    )
    server = server_res.scalar_one_or_none()
    if server is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
    user_res = await db.execute(select(User).where(User.id == server.user_id))
    user = user_res.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    key_version = getattr(server, "api_key_version", None)
    if not key_version and hasattr(server, "id"):
        new_version = secrets.token_hex(16)
        stmt = (
            update(MCPServer)
            .where(MCPServer.id == server.id)
            .values(api_key_version=func.coalesce(MCPServer.api_key_version, new_version))
            .returning(MCPServer.api_key_version)
        )
        res = await db.execute(stmt)
        returned = res.scalar_one_or_none()
        key_version = returned if isinstance(returned, str) else new_version
        server.api_key_version = key_version
        await db.flush()

    if hasattr(request, "state"):
        request.state.mcp_auth_source = "api_key"
        request.state.mcp_key_version = key_version
    return user, server


async def _get_named_server_context_for_sse(
    server_id: uuid.UUID,
    request: Request,
    x_mcp_key: str | None = Header(None, alias="X-MCP-Key"),
) -> tuple[User, MCPServer]:
    """
    Authenticate named MCP streaming routes without holding a DB dependency for the stream lifetime.
    """
    async with async_session_maker() as db:
        user, server = await _get_named_server_context(
            server_id=server_id,
            request=request,
            x_mcp_key=x_mcp_key,
            db=db,
        )
        await db.commit()
        return user, server


# ---------------------------------------------------------------------------
# CRUD endpoints (JWT auth via get_current_user)
# ---------------------------------------------------------------------------


@router.get("", response_model=MCPServerListResponse)
async def list_mcp_servers(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MCPServerListResponse:
    result = await db.execute(
        select(MCPServer).where(MCPServer.user_id == current_user.id).order_by(MCPServer.created_at)
    )
    servers = list(result.scalars().all())
    items = []
    for s in servers:
        workflow_ids = await _get_server_workflow_ids(db, s.id)
        items.append(_server_response(s, workflow_ids))
    return MCPServerListResponse(servers=items)


@router.post("", response_model=MCPServerResponse, status_code=201)
async def create_mcp_server(
    body: MCPServerCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MCPServerResponse:
    api_key = secrets.token_urlsafe(48)
    server = MCPServer(
        user_id=current_user.id,
        name=body.name,
        api_key=hash_secret(api_key),
        api_key_version=secrets.token_hex(16),
        endpoint_path="mcp",
    )
    db.add(server)
    await db.commit()
    await db.refresh(server)
    return _server_response(server, [], plaintext_api_key=api_key)


@router.delete("/{server_id}", status_code=204)
async def delete_mcp_server(
    server_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    server = await _fetch_server_for_user(db, server_id, current_user.id)
    await db.delete(server)
    await db.commit()


@router.post("/{server_id}/regenerate-key", response_model=MCPServerResponse)
async def regenerate_server_key(
    server_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MCPServerResponse:
    server = await _fetch_server_for_user(db, server_id, current_user.id)
    api_key = secrets.token_urlsafe(48)
    server.api_key = hash_secret(api_key)
    server.api_key_version = secrets.token_hex(16)
    await db.commit()
    await db.refresh(server)
    workflow_ids = await _get_server_workflow_ids(db, server.id)
    return _server_response(server, workflow_ids, plaintext_api_key=api_key)


@router.patch("/{server_id}/workflows/{workflow_id}")
async def toggle_server_workflow(
    server_id: uuid.UUID,
    workflow_id: uuid.UUID,
    body: MCPServerWorkflowToggleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await _fetch_server_for_user(db, server_id, current_user.id)

    wf_res = await db.execute(
        select(Workflow).where(Workflow.id == workflow_id, Workflow.owner_id == current_user.id)
    )
    if wf_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Workflow not found")

    if body.enabled:
        existing = await db.execute(
            select(MCPServerWorkflow).where(
                MCPServerWorkflow.mcp_server_id == server_id,
                MCPServerWorkflow.workflow_id == workflow_id,
            )
        )
        if existing.scalar_one_or_none() is None:
            db.add(MCPServerWorkflow(mcp_server_id=server_id, workflow_id=workflow_id))
            await db.commit()
    else:
        await db.execute(
            delete(MCPServerWorkflow).where(
                MCPServerWorkflow.mcp_server_id == server_id,
                MCPServerWorkflow.workflow_id == workflow_id,
            )
        )
        await db.commit()

    return {"enabled": body.enabled}


@router.patch("/{server_id}/chat-tool", response_model=MCPChatToolConfig)
async def update_server_chat_tool(
    server_id: uuid.UUID,
    body: MCPChatToolUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MCPChatToolConfig:
    """Turn the Heym Agent on or off on this named server, its model, and its A2A face."""
    server = await _fetch_server_for_user(db, server_id, current_user.id)

    provided = body.model_fields_set
    try:
        enabled, a2a_enabled = agent_settings.apply_switches(
            enabled=bool(server.chat_enabled),
            a2a_enabled=bool(server.a2a_enabled),
            update_enabled=body.enabled,
            update_a2a=body.a2a_enabled,
        )
    except AgentError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if "credential_id" in provided:
        await validate_chat_tool_credential(db, current_user.id, body.credential_id)
        server.chat_credential_id = body.credential_id
    if "model" in provided:
        server.chat_model = body.model
    server.chat_enabled = enabled
    server.a2a_enabled = a2a_enabled

    await db.commit()
    await db.refresh(server)
    return MCPChatToolConfig(
        enabled=server.chat_enabled,
        credential_id=server.chat_credential_id,
        model=server.chat_model,
        a2a_enabled=server.a2a_enabled,
    )


# ---------------------------------------------------------------------------
# MCP Protocol endpoints (SSE, message, tools) — named server
# ---------------------------------------------------------------------------


@router.get("/{server_id}/tools", response_model=MCPToolsListResponse)
async def list_named_server_tools(
    server: tuple[User, MCPServer] = Depends(_get_named_server_context),
    db: AsyncSession = Depends(get_db),
) -> MCPToolsListResponse:
    user, mcp_server = server
    workflows = await _get_server_workflows(db, mcp_server.id)
    chat_settings = await agent_settings.get_server_agent_settings(db, mcp_server.id, user.id)
    return MCPToolsListResponse(
        tools=await build_tools_with_chat(workflows, chat_settings, owner_id=user.id)
    )


@router.get("/{server_id}/sse")
async def named_server_sse(
    server_id: uuid.UUID,
    request: Request,
    server: tuple[User, MCPServer] = Depends(_get_named_server_context_for_sse),
) -> StreamingResponse:
    _reject_streamable_stream_get(request)
    user, mcp_server = server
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
        str(user.id),
        server_id=str(mcp_server.id),
        auth_source=auth_source,
        key_version=key_version,
    )
    message_endpoint = f"/api/mcp/servers/{server_id}/message?session={session_token}"

    async def event_generator() -> AsyncGenerator[str, None]:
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


@router.post("/{server_id}/mcp", response_model=None)
@router.post("/{server_id}/mcp/", response_model=None, include_in_schema=False)
@router.post("/{server_id}/sse", response_model=None)
async def named_server_sse_post(
    server_id: uuid.UUID,
    request: Request,
    server: tuple[User, MCPServer] = Depends(_get_named_server_context_for_sse),
) -> dict[str, object] | Response:
    """Streamable HTTP transport (MCP 2025-03-26): POST directly to SSE endpoint."""
    user, mcp_server = server
    body = await request.json()
    accepted = await _accept_client_response(body, user.id)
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
                lambda bg_db: _dispatch_named_server_jsonrpc(
                    server_id=server_id,
                    request=request,
                    server=server,
                    db=bg_db,
                    client=client,
                )
            ),
            client_elicitation_modes=_streamable_elicitation_modes(
                request, user_id=user.id, server_id=mcp_server.id
            ),
            client_name=_streamable_client_name(request, user_id=user.id, server_id=mcp_server.id),
        )

    response = await _run_mcp_protocol_limited_with_session(
        lambda bg_db: _dispatch_named_server_jsonrpc(
            server_id=server_id,
            request=request,
            server=server,
            db=bg_db,
        )
    )
    return _with_client_session(response, msg, user_id=user.id, server_id=mcp_server.id)


async def _dispatch_named_server_jsonrpc(
    server_id: uuid.UUID,
    request: Request,
    server: tuple[User, MCPServer],
    db: AsyncSession,
    client: MCPClientChannel | None = None,
) -> dict:
    body = await request.json()
    msg = MCPJSONRPCRequest(**body)
    user, mcp_server = server

    if msg.id is None:
        return {"jsonrpc": "2.0"}

    if msg.method == "initialize":
        return _initialize_response(request, msg)

    if msg.method == "ping":
        # MCP base protocol: the receiver answers a ping with an empty result.
        return {"jsonrpc": "2.0", "id": msg.id, "result": {}}

    if msg.method == "tools/list":
        workflows = await _get_server_workflows(db, mcp_server.id)
        chat_settings = await agent_settings.get_server_agent_settings(db, mcp_server.id, user.id)
        tools = await build_tools_with_chat(workflows, chat_settings, owner_id=user.id)
        return {
            "jsonrpc": "2.0",
            "id": msg.id,
            "result": {"tools": [t.model_dump() for t in tools]},
        }

    if msg.method == "tools/call":
        tool_name = msg.params.get("name", "")
        arguments = msg.params.get("arguments", {})

        if tool_name == mcp_chat_service.MCP_CHAT_TOOL_NAME:
            chat_settings = await agent_settings.get_server_agent_settings(
                db, mcp_server.id, user.id
            )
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
                user_id=user.id,
                chat_settings=chat_settings,
                arguments=arguments,
                client=client,
            )

        workflows = await _get_server_workflows(db, mcp_server.id)
        if tool_name == mcp_execution_status.MCP_EXECUTION_STATUS_TOOL_NAME:
            text, is_error = await mcp_execution_status.run_execution_status_tool(
                workflows, arguments
            )
            return _mcp_tool_result_jsonrpc_response(msg.id, text, is_error=is_error)
        target_workflow = find_workflow_tool(workflows, tool_name, user.id)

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
            user_id=user.id,
            workflow=target_workflow,
        )
        if upload_response is not None:
            return upload_response

        enriched_inputs = {"headers": {}, "query": {}, "body": arguments}
        workflow_cache = await collect_referenced_workflows(
            db, target_workflow.nodes, actor_user_id=user.id
        )
        credentials_context = await get_credentials_context_for_user(db, user.id)
        global_variables_context = await get_global_variables_context(db, user.id)

        execution_id = uuid.uuid4()
        cancel_event = register_execution(
            workflow_id=target_workflow.id,
            execution_id=execution_id,
            inputs=enriched_inputs,
            trigger_source="mcp",
            actor_user_id=user.id,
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
                credentials_owner_id=user.id,
                execution_id=execution_id,
                run_in_thread=True,
                credentials_context=credentials_context,
                global_variables_context=global_variables_context,
                trace_user_id=user.id,
                actor_user_id=user.id,
                started_by_user_id=user.id,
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
                        actor=RunActor.of(user),
                    )
                return _mcp_tool_result_jsonrpc_response(msg.id, text, is_error=is_error)

            audit_workflow_run(
                workflow_id=target_workflow.id,
                workflow_name=target_workflow.name,
                status=execution_result.status,
                execution_time_ms=execution_result.execution_time_ms,
                trigger_source="MCP",
                execution_id=execution_id,
                actor=RunActor.of(user),
            )

            if needs_local_pending_persist(execution_result):
                history_entry, _ = await persist_pending_execution(
                    db=db,
                    workflow=target_workflow,
                    enriched_inputs=enriched_inputs,
                    execution_result=execution_result,
                    trigger_source="MCP",
                    credentials_owner_id=user.id,
                    trace_user_id=user.id,
                    public_base_url=build_default_public_base_url(),
                    history_entry_id=execution_id,
                )
                history_entry.executed_by_user_id = user.id
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=target_workflow.id,
                    owner_id=target_workflow.owner_id,
                    workflow_name_snapshot=target_workflow.name,
                    status=execution_result.status,
                    execution_time_ms=execution_result.execution_time_ms,
                    started_at=getattr(history_entry, "started_at", None),
                )
                await db.flush()
            # An offloaded run already wrote its history and analytics on the
            # instance that executed it; writing them again would collide on the
            # execution id.
            elif not getattr(execution_result, "history_written", False):
                history_entry = ExecutionHistory(
                    id=execution_id,
                    workflow_id=target_workflow.id,
                    inputs=enriched_inputs,
                    outputs=execution_result.outputs,
                    node_results=execution_result.node_results,
                    status=execution_result.status,
                    execution_time_ms=execution_result.execution_time_ms,
                    trigger_source="MCP",
                    executed_by_user_id=user.id,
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

                await _persist_global_variables_from_execution(
                    db,
                    user.id,
                    target_workflow.nodes,
                    workflow_cache,
                    execution_result.node_results,
                    execution_result.sub_workflow_executions,
                )

                _add_mcp_workflow_trace(
                    db,
                    user_id=user.id,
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
                user_id=user.id,
                workflow=target_workflow,
                tool_name=tool_name,
                arguments=arguments,
                execution_result=None,
                error=str(e),
            )
            await db.flush()
            return {
                "jsonrpc": "2.0",
                "id": msg.id,
                "result": {
                    "content": [{"type": "text", "text": f"Execution error: {e}"}],
                    "isError": True,
                },
            }
        finally:
            clear_active_execution(
                execution_id, handle=getattr(cancel_event, "_execution_handle", None)
            )

    return {
        "jsonrpc": "2.0",
        "id": msg.id,
        "error": {"code": -32601, "message": f"Method not found: {msg.method}"},
    }


@router.post("/{server_id}/message", response_model=None)
async def handle_named_server_message(
    server_id: uuid.UUID,
    request: Request,
    server: tuple[User, MCPServer] = Depends(_get_named_server_context),
    db: AsyncSession = Depends(get_db),
) -> dict | Response:
    _reject_if_sse_channel_missing(request)
    body = await request.json()
    accepted = await _accept_client_response(body, server[0].id)
    if accepted is not None:
        return accepted
    msg = MCPJSONRPCRequest(**body)
    session_token = request.query_params.get("session")
    if session_token and _is_mcp_tool_call_with_response(msg):
        _schedule_legacy_sse_jsonrpc_response(
            session_token=session_token,
            msg=msg,
            operation_factory=lambda bg_db, client: _run_mcp_protocol_limited(
                lambda: _dispatch_named_server_jsonrpc(
                    server_id=server_id, request=request, server=server, db=bg_db, client=client
                )
            ),
        )
        return Response("Accepted", status_code=status.HTTP_202_ACCEPTED)

    response = await _run_mcp_protocol_limited(
        lambda: _dispatch_named_server_jsonrpc(
            server_id=server_id, request=request, server=server, db=db
        )
    )
    sse_response = await _accept_sse_response_if_active(request, response)
    return sse_response or response
