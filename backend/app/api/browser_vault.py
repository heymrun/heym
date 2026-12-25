"""The vault of a browser agent: its owner lists, adds, changes and deletes entries.

A value comes in and never goes out again, not even in the answer to the request that saved it.
"""

from __future__ import annotations

import uuid

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.credentials import refuse_secret_backed
from app.api.deps import get_current_user
from app.db.models import BrowserVaultEntry, Credential, CredentialType, User
from app.db.session import get_db
from app.models.browser_vault_schemas import (
    VaultEntryCreate,
    VaultEntryResponse,
    VaultEntryUpdate,
)
from app.services.audit_log import OUTCOME_DENIED, audit
from app.services.chat_browser.vault import MAX_ENTRIES, MAX_VALUE_CHARS, VaultError, vault_site
from app.services.encryption import decrypt_config, decrypt_text, encrypt_text

router = APIRouter()


@router.get("/{credential_id}/vault", response_model=list[VaultEntryResponse])
async def list_vault_entries(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[VaultEntryResponse]:
    """The keys, descriptions and websites in the vault, without the values."""
    await _own_agent(db, credential_id, current_user)
    rows = await db.execute(
        select(BrowserVaultEntry)
        .where(BrowserVaultEntry.credential_id == credential_id)
        .order_by(func.lower(BrowserVaultEntry.key), BrowserVaultEntry.key)
    )
    return [_response(entry) for entry in rows.scalars()]


@router.post(
    "/{credential_id}/vault",
    response_model=VaultEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_vault_entry(
    credential_id: uuid.UUID,
    body: VaultEntryCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VaultEntryResponse:
    """Save a value the browser agent may fill in."""
    agent = await _own_agent(db, credential_id, current_user)
    value = _given(body.value)
    if value is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Enter a value.")
    saved = await db.scalar(
        select(func.count()).where(BrowserVaultEntry.credential_id == credential_id)
    )
    if (saved or 0) >= MAX_ENTRIES:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"A vault holds at most {MAX_ENTRIES} entries."
        )
    entry = BrowserVaultEntry(
        credential_id=credential_id,
        key=body.key,
        description=body.description,
        encrypted_value=encrypt_text(value),
        site=_site(body.site, agent),
        shared=body.shared,
    )
    db.add(entry)
    await _save(db, entry)
    _audit("create", current_user, agent, entry)
    return _response(entry)


@router.put("/{credential_id}/vault/{entry_id}", response_model=VaultEntryResponse)
async def update_vault_entry(
    credential_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: VaultEntryUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> VaultEntryResponse:
    """Change an entry. Without a new value, also when it is null or blank, the saved one stays."""
    agent = await _own_agent(db, credential_id, current_user)
    entry = await _entry(db, credential_id, entry_id)
    value = _given(body.value)
    entry.key = body.key
    entry.description = body.description
    entry.site = _site(body.site, agent)
    entry.shared = body.shared
    if value is not None:
        entry.encrypted_value = encrypt_text(value)
    await _save(db, entry)
    _audit("update", current_user, agent, entry, value_changed=value is not None)
    return _response(entry)


@router.delete("/{credential_id}/vault/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_vault_entry(
    credential_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete an entry with its value."""
    agent = await _own_agent(db, credential_id, current_user)
    entry = await _entry(db, credential_id, entry_id)
    await db.delete(entry)
    await db.commit()
    _audit("delete", current_user, agent, entry)


async def _own_agent(db: AsyncSession, credential_id: uuid.UUID, user: User) -> Credential:
    """The browser agent, for its owner; people it is shared with get the same 404 as strangers."""
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id,
            Credential.owner_id == user.id,
            Credential.type == CredentialType.browser_session,
        )
    )
    agent = result.scalar_one_or_none()
    if agent is None:
        audit(
            action="credential.vault_view",
            outcome=OUTCOME_DENIED,
            actor=user,
            target_type="credential",
            target_id=credential_id,
        )
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Browser agent not found")
    refuse_secret_backed(agent)
    return agent


async def _entry(
    db: AsyncSession, credential_id: uuid.UUID, entry_id: uuid.UUID
) -> BrowserVaultEntry:
    result = await db.execute(
        select(BrowserVaultEntry)
        .where(BrowserVaultEntry.id == entry_id, BrowserVaultEntry.credential_id == credential_id)
        .with_for_update()
    )
    entry = result.scalar_one_or_none()
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="This entry is not in the vault")
    return entry


def _given(value: str | None) -> str | None:
    """The value as it was entered, or None for one that is left out or blank."""
    if value is None or not value.strip():
        return None
    if len(value) > MAX_VALUE_CHARS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"A value can have at most {MAX_VALUE_CHARS:,} characters.",
        )
    return value


def _site(raw: str, agent: Credential) -> str:
    address = ""
    if not raw.strip():
        try:
            address = str(decrypt_config(agent.encrypted_config).get("base_url") or "")
        except InvalidToken:
            address = ""
    try:
        return vault_site(raw, address)
    except VaultError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None


async def _save(db: AsyncSession, entry: BrowserVaultEntry) -> None:
    """Commit here, so a list that is read right after shows it."""
    key = entry.key
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f'"{key}" is in this vault already.'
        ) from None
    await db.refresh(entry)


def _response(entry: BrowserVaultEntry) -> VaultEntryResponse:
    try:
        decrypt_text(entry.encrypted_value)
        unreadable = False
    except InvalidToken:
        unreadable = True
    return VaultEntryResponse(
        id=entry.id,
        key=entry.key,
        description=entry.description,
        site=entry.site,
        shared=entry.shared,
        unreadable=unreadable,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


def _audit(
    what: str, user: User, agent: Credential, entry: BrowserVaultEntry, **detail: object
) -> None:
    audit(
        action=f"credential.vault_entry_{what}",
        actor=user,
        target_type="credential",
        target_id=agent.id,
        target_name=agent.name,
        key=entry.key,
        site=entry.site,
        shared=entry.shared,
        **detail,
    )
