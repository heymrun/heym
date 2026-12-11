"""Shared checks for credential OAuth callbacks on the registered Work origin."""

import uuid
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.public_url import resolve_public_origin
from app.services.work_integration import WORK_CLIENT, get_work_integration


class CompleteRequest(BaseModel):
    code: str
    state: str


class CompleteResponse(BaseModel):
    credential_id: uuid.UUID


async def credential_oauth_redirect_uri(
    request: Request, db: AsyncSession, callback_path: str, *, for_work: bool
) -> str:
    """Use the OAuth application's configured origin, never a request-supplied URL."""
    if for_work:
        integration = await get_work_integration(db)
        if not (integration.enabled and integration.work_url):
            raise HTTPException(409, "Configure the Heym Work address before connecting")
        origin = integration.work_url
    else:
        origin = resolve_public_origin(request)
    return origin.rstrip("/") + callback_path


async def complete_work_credential_oauth(
    body: CompleteRequest,
    user_id: uuid.UUID,
    db: AsyncSession,
    token_client: str | None,
    read_state: Callable[[str], dict | None],
    exchange_code: Callable[[str, dict, AsyncSession], Awaitable[uuid.UUID]],
) -> CompleteResponse:
    """Exchange only state this signed-in Work user started for the provider."""
    if token_client != WORK_CLIENT:
        raise HTTPException(403, "A Heym Work session is required")
    payload = read_state(body.state)
    if not payload or not payload.get("for_work") or payload["user_id"] != str(user_id):
        raise HTTPException(400, "Invalid or expired state")
    return CompleteResponse(credential_id=await exchange_code(body.code, payload, db))
