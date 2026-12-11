"""Owner-scoped Google OAuth for Calendar invitations and availability."""

import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_token_client
from app.api.google_drive_oauth import _popup_html
from app.config import settings
from app.db.models import Credential, CredentialType, User
from app.db.session import get_db
from app.services.encryption import decrypt_config, encrypt_config
from app.services.google_meet_service import GOOGLE_MEET_SCOPE
from app.services.public_url import resolve_public_origin
from app.services.work_integration import WORK_CLIENT, get_work_integration

router = APIRouter()
_STATE_TYPE = "google_meet_oauth_state"
_CALLBACK_PATH = "/api/credentials/google-meet/oauth/callback"


class AuthorizeRequest(BaseModel):
    credential_id: uuid.UUID


class AuthorizeResponse(BaseModel):
    auth_url: str


class CompleteRequest(BaseModel):
    code: str
    state: str


class CompleteResponse(BaseModel):
    credential_id: uuid.UUID


def create_oauth_state(
    user_id: str, credential_id: str, client_id: str, redirect_uri: str, *, for_work: bool = False
) -> str:
    """Sign short-lived state without putting client secrets in the browser URL."""
    return jwt.encode(
        {
            "user_id": user_id,
            "credential_id": credential_id,
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "for_work": for_work,
            "type": _STATE_TYPE,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )


def handle_callback_state(state: str) -> dict | None:
    """Reject expired, foreign-provider or malformed authorization state."""
    try:
        payload = jwt.decode(state, settings.secret_key, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != _STATE_TYPE:
            return None
        uuid.UUID(payload["user_id"])
        uuid.UUID(payload["credential_id"])
        if not payload.get("client_id") or not payload.get("redirect_uri"):
            return None
        return payload
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
        return None


def build_auth_url(client_id: str, redirect_uri: str, state: str, *, for_work: bool = False) -> str:
    """Request Calendar event and free/busy permissions with offline token refresh."""
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": GOOGLE_MEET_SCOPE,
            "access_type": "offline",
            "prompt": "select_account consent" if for_work else "consent",
            "state": state,
        }
    )


@router.post("/authorize", response_model=AuthorizeResponse)
async def authorize(
    body: AuthorizeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    token_client: str | None = Depends(get_token_client),
) -> AuthorizeResponse:
    """Authorize an existing Google Meet credential owned by the current user."""
    result = await db.execute(
        select(Credential).where(
            Credential.id == body.credential_id,
            Credential.owner_id == current_user.id,
            Credential.type == CredentialType.google_meet,
        )
    )
    credential = result.scalar_one_or_none()
    if credential is None:
        raise HTTPException(404, "Google Meet credential not found")
    config = decrypt_config(credential.encrypted_config)
    client_id = str(config.get("client_id", "")).strip()
    if not client_id or not str(config.get("client_secret", "")).strip():
        raise HTTPException(400, "Google Meet credential requires client_id and client_secret")
    for_work = token_client == WORK_CLIENT
    if for_work:
        integration = await get_work_integration(db)
        if not (integration.enabled and integration.work_url):
            raise HTTPException(
                409, "Configure the Heym Work address before connecting Google Meet"
            )
        origin = integration.work_url
    else:
        origin = resolve_public_origin(request)
    redirect_uri = origin.rstrip("/") + _CALLBACK_PATH
    state = create_oauth_state(
        str(current_user.id), str(credential.id), client_id, redirect_uri, for_work=for_work
    )
    return AuthorizeResponse(
        auth_url=build_auth_url(client_id, redirect_uri, state, for_work=for_work)
    )


@router.get("/callback", response_class=HTMLResponse)
async def callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    """Exchange a code and update only the state owner's original credential."""
    if error or not code or not state:
        return HTMLResponse(_popup_html(False, message="Google authorization was cancelled"))
    payload = handle_callback_state(state)
    if not payload or payload.get("for_work"):
        return HTMLResponse(_popup_html(False, message="Invalid or expired state"))
    try:
        credential_id = await _exchange_code(code, payload, db)
    except HTTPException as exc:
        return HTMLResponse(_popup_html(False, message=exc.detail))
    return HTMLResponse(_popup_html(True, credential_id=str(credential_id)))


@router.post("/work/complete", response_model=CompleteResponse)
async def complete_work_oauth(
    body: CompleteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    token_client: str | None = Depends(get_token_client),
) -> CompleteResponse:
    """Complete the callback for the same signed-in Work user who started it."""
    if token_client != WORK_CLIENT:
        raise HTTPException(403, "A Heym Work session is required")
    payload = handle_callback_state(body.state)
    if not payload or not payload.get("for_work") or payload["user_id"] != str(current_user.id):
        raise HTTPException(400, "Invalid or expired state")
    return CompleteResponse(credential_id=await _exchange_code(body.code, payload, db))


async def _exchange_code(code: str, payload: dict, db: AsyncSession) -> uuid.UUID:
    result = await db.execute(
        select(Credential).where(
            Credential.id == uuid.UUID(payload["credential_id"]),
            Credential.owner_id == uuid.UUID(payload["user_id"]),
            Credential.type == CredentialType.google_meet,
        )
    )
    credential = result.scalar_one_or_none()
    if credential is None:
        raise HTTPException(404, "Google Meet credential not found")
    config = decrypt_config(credential.encrypted_config)
    if config.get("client_id") != payload["client_id"] or not config.get("client_secret"):
        raise HTTPException(409, "Credential changed; reconnect it")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": config["client_id"],
                    "client_secret": config["client_secret"],
                    "redirect_uri": payload["redirect_uri"],
                },
            )
        response.raise_for_status()
        tokens = response.json()
        if not tokens.get("access_token") or not (
            tokens.get("refresh_token") or config.get("refresh_token")
        ):
            raise HTTPException(400, "Google did not grant offline access; reconnect")
        scope = tokens.get("scope", GOOGLE_MEET_SCOPE)
        if not set(GOOGLE_MEET_SCOPE.split()).issubset(scope.split()):
            raise HTTPException(400, "Allow both Calendar events and availability permissions")
        config.update(
            {
                "access_token": tokens["access_token"],
                "refresh_token": tokens.get("refresh_token") or config.get("refresh_token"),
                "token_expiry": (
                    datetime.now(timezone.utc)
                    + timedelta(seconds=int(tokens.get("expires_in", 3600)))
                ).isoformat(),
                "scope": scope,
            }
        )
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise HTTPException(400, "Google token exchange failed; reconnect") from exc
    credential.encrypted_config = encrypt_config(config)
    await db.commit()
    return credential.id
