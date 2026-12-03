"""Popup OAuth for a remote MCP server. Tokens stay in the encrypted credential."""

import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.services.audit_log import audit
from app.services.mcp_client_oauth import (
    McpOAuthError,
    complete_login,
    login_status,
    mcp_oauth_redirect_uri,
    start_login,
)
from app.services.public_url import resolve_public_origin

logger = logging.getLogger(__name__)

router = APIRouter()


class StartRequest(BaseModel):
    url: str = Field(max_length=2048)
    is_agent: bool = False
    agent_label: str = Field(default="", max_length=200)
    mcp_name: str = Field(default="", max_length=200)
    credential_id: uuid.UUID | None = None


class StartResponse(BaseModel):
    authorization_url: str
    credential_id: uuid.UUID
    server_url: str


class StatusRequest(BaseModel):
    credential_id: uuid.UUID
    url: str = Field(max_length=2048)


class StatusResponse(BaseModel):
    connected: bool
    credential_id: uuid.UUID


@router.post("/start", response_model=StartResponse)
async def start_mcp_oauth(
    body: StartRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StartResponse:
    """Begin a popup login. The response has the authorization URL and no tokens."""
    try:
        started = await start_login(
            db,
            user_id=current_user.id,
            url=body.url,
            is_agent=body.is_agent,
            agent_label=body.agent_label,
            mcp_name=body.mcp_name,
            credential_id=body.credential_id,
            redirect_uri=mcp_oauth_redirect_uri(resolve_public_origin(request)),
        )
    except McpOAuthError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    return StartResponse(
        authorization_url=started.authorization_url,
        credential_id=started.credential_id,
        server_url=started.server_url,
    )


@router.post("/status", response_model=StatusResponse)
async def mcp_oauth_status(
    body: StatusRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StatusResponse:
    """Whether this user has a token for this server. The body is a URL, never a token."""
    try:
        connected = await login_status(
            db, user_id=current_user.id, credential_id=body.credential_id, url=body.url
        )
    except McpOAuthError:
        connected = False
    return StatusResponse(connected=connected, credential_id=body.credential_id)


@router.get("/callback", response_class=HTMLResponse)
async def mcp_oauth_callback(
    code: str = Query(default=""),
    state: str = Query(default=""),
    error: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    """Finish the popup. The authorization code is exchanged here and never written back."""
    if error or not code or not state:
        return _popup(False, "The MCP server declined the login.")
    try:
        completed = await complete_login(db, code=code, state=state)
    except McpOAuthError as exc:
        return _popup(False, exc.message)
    except Exception:
        logger.exception("MCP OAuth callback failed")
        return _popup(False, "OAuth login failed.")
    audit(
        action="mcp_oauth.login",
        actor_id=completed.user_id,
        target_type="credential",
        target_id=completed.credential_id,
        target_name=completed.credential_name,
    )
    return _popup(True, credential_id=str(completed.credential_id))


def _popup(success: bool, message: str = "", credential_id: str = "") -> HTMLResponse:
    """Tell the opener the outcome and close. The page does not contain the code or a token."""
    if success:
        payload: dict[str, str] = {"type": "mcp-oauth-success", "credentialId": credential_id}
    else:
        payload = {"type": "mcp-oauth-error", "message": _safe_message(message)}
    script = (
        "const message = "
        + _json_for_inline_script(payload)
        + "; const targetOrigin = window.location.origin;"
        " if (window.opener) { window.opener.postMessage(message, targetOrigin); }"
        " window.close();"
    )
    html = f"<html><body><script>{script}</script></body></html>"
    return HTMLResponse(
        html,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def _safe_message(message: str) -> str:
    cleaned = " ".join(ch for ch in message if ch.isprintable())
    cleaned = " ".join(cleaned.split())
    return cleaned[:180] or "OAuth login failed."


def _json_for_inline_script(payload: dict[str, str]) -> str:
    """Escape a payload so it cannot break out of the inline script."""
    return (
        json.dumps(payload)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
