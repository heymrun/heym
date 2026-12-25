"""Browser agents: a website and the user's session there, kept as a ``browser_session`` credential.

The model knows an agent by its name. Its address and cookies go from the credential straight into
the sandbox, and the cookies the browser ends with go back the same way. They are read only once the
agent is locked: sites replace a session's token while it is used, so of two runs at a time one would
be signed out.
"""

from __future__ import annotations

import contextlib
import os
import re
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from typing import Any

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Credential, CredentialType
from app.db.session import async_session_maker
from app.services.chat_browser.cookies import (
    BrowserSessionError,
    cookies_to_keep,
    session_config,
)
from app.services.chat_browser.frames import browser_root, fcntl
from app.services.chat_browser.vault import VaultEntry, usable_entries
from app.services.credential_access import accessible_credential_clause
from app.services.encryption import decrypt_config, encrypt_config
from app.services.k8s_credentials.store import CredentialUnavailableError

_MAX_LISTED = 40


class BrowserAgentError(ValueError):
    """The agent cannot be used; the message is for the model and names no value."""


@dataclass(frozen=True)
class AgentName:
    """A browser agent the user may use, as the model may know it."""

    id: uuid.UUID
    name: str
    shared: bool = False


@dataclass(frozen=True)
class BrowserAgent:
    """An agent at work, with what only the sandbox may see."""

    id: uuid.UUID
    name: str
    address: str = field(repr=False)
    cookies: list[dict[str, Any]] = field(repr=False)
    # What this user may fill in from the agent's vault, still encrypted.
    vault: tuple[VaultEntry, ...] = field(default=(), repr=False)


async def list_browser_agents(db: AsyncSession, user_id: uuid.UUID) -> list[AgentName]:
    """The agents the user owns or was shared, their own first."""
    result = await db.execute(
        select(Credential.id, Credential.name, Credential.owner_id)
        .where(
            Credential.type == CredentialType.browser_session,
            accessible_credential_clause(user_id),
        )
        .order_by(Credential.name)
    )
    agents = [AgentName(row.id, row.name, row.owner_id != user_id) for row in result.all()]
    return sorted(agents, key=lambda agent: agent.shared)


def mentioned_agents(message: str, agents: list[AgentName]) -> list[AgentName]:
    """The agents a message calls as ``@Name``."""
    found = []
    # The longest name first, so "@Shop admin" does not call the agent "Shop" too.
    for agent in sorted(agents, key=lambda agent: -len(agent.name)):
        pattern = rf"(?<![\w@])@{re.escape(agent.name)}(?!\w)"
        message, count = re.subn(pattern, " ", message, flags=re.IGNORECASE)
        if count:
            found.append(agent)
    return found


def pick_agent(reference: str, agents: list[AgentName], *, name_others: bool = True) -> AgentName:
    """The agent a tool call names, by id or by name."""
    wanted = reference.strip().removeprefix("@").strip()
    for matches in (
        [agent for agent in agents if str(agent.id) == wanted.lower()],
        [agent for agent in agents if agent.name == wanted],
        [agent for agent in agents if agent.name.casefold() == wanted.casefold()],
    ):
        own = [agent for agent in matches if not agent.shared]
        if len(own or matches) == 1:
            return (own or matches)[0]
        if matches:
            raise BrowserAgentError(f'Several browser agents are called "{wanted}"; pass the id.')
    missing = f'The user has no browser agent called "{wanted[:100]}".'
    if not name_others:
        raise BrowserAgentError(f"{missing} Its owner can share it with them; use no other one.")
    names = ", ".join(f'"{agent.name}"' for agent in agents[:_MAX_LISTED]) or "none"
    raise BrowserAgentError(f"{missing} Their browser agents: {names}.")


async def find_browser_agent(
    user_id: uuid.UUID, reference: str, *, name_others: bool = True
) -> AgentName:
    """The agent a tool call names, without reading its address or cookies."""
    async with async_session_maker() as db:
        agents = await list_browser_agents(db, user_id)
    return pick_agent(reference, agents, name_others=name_others)


@asynccontextmanager
async def browser_agent(
    user_id: uuid.UUID, reference: str, *, name_others: bool = True
) -> AsyncIterator[BrowserAgent]:
    """The agent for one run; nobody else runs it meanwhile.

    Without ``name_others`` a refusal does not tell which other agents the user has.
    """
    chosen = await find_browser_agent(user_id, reference, name_others=name_others)
    with _agent_lock(chosen.id) as free:
        if not free:
            raise BrowserAgentError(
                f'The browser agent "{chosen.name}" is at work in another chat. It can do one task '
                "at a time; try again when that one is done."
            )
        yield await _read(user_id, chosen)


async def save_session(agent: BrowserAgent, jar: object) -> bool:
    """Put the cookies a run ended with into the agent's credential; whether they are there now.

    Nothing is written when the browser came back without any, or when the credential was changed
    or deleted while it ran. It is the run's session that is stored, so this needs no edit right.
    """
    cookies = cookies_to_keep(jar, agent.address, agent.cookies)
    if not cookies:
        return False
    async with async_session_maker() as db:
        result = await db.execute(
            select(Credential)
            .where(
                Credential.id == agent.id,
                Credential.type == CredentialType.browser_session,
                Credential.source.is_(None),
            )
            .with_for_update()
        )
        credential = result.scalar_one_or_none()
        if credential is None:
            return False
        try:
            stored = session_config(decrypt_config(credential.encrypted_config))
        except (InvalidToken, BrowserSessionError):
            return False
        if (stored["base_url"], stored["cookies"]) != (agent.address, agent.cookies):
            return False
        if cookies != agent.cookies:
            credential.encrypted_config = encrypt_config({**stored, "cookies": cookies})
            await db.commit()
        return True


async def _read(user_id: uuid.UUID, chosen: AgentName) -> BrowserAgent:
    async with async_session_maker() as db:
        # Asked again: the first lookup was before the wait for the lock.
        result = await db.execute(
            select(Credential.encrypted_config).where(
                Credential.id == chosen.id,
                Credential.type == CredentialType.browser_session,
                accessible_credential_clause(user_id),
            )
        )
        stored = result.scalar_one_or_none()
        vault = (await usable_entries(db, user_id, [chosen.id])).get(chosen.id, ())
    if stored is None:
        raise BrowserAgentError(f'The browser agent "{chosen.name}" is gone.')
    try:
        config = session_config(decrypt_config(stored))
    except (InvalidToken, CredentialUnavailableError, BrowserSessionError) as exc:
        raise BrowserAgentError(
            f'The saved session of "{chosen.name}" cannot be read. Its owner has to enter the '
            "address and the cookies again."
        ) from exc
    return BrowserAgent(chosen.id, chosen.name, config["base_url"], config["cookies"], vault)


@contextmanager
def _agent_lock(agent_id: uuid.UUID) -> Iterator[bool]:
    """Hold an agent for one run, across the worker processes; False when it is taken."""
    if fcntl is None:
        yield True
        return
    folder = browser_root() / "agents"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(folder / agent_id.hex, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        with contextlib.suppress(OSError):
            os.close(handle)
