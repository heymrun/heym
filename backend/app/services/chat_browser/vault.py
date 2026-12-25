"""The vault of a browser agent: values it fills in on a page, such as a password or a tax number.

The models get the keys and descriptions. A value goes from its row, where it is encrypted, straight
into the page, and only on the website it was saved for. That is decided here and not in the prompt:
a page can talk to the model, and a password it asks for nicely would be gone.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from cryptography.fernet import InvalidToken
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BrowserVaultEntry, Credential
from app.services.chat_browser.scope import is_address
from app.services.encryption import decrypt_text

MAX_ENTRIES = 100
MAX_KEY_CHARS = 100
MAX_DESCRIPTION_CHARS = 500
# What a field of the form that asks the user takes, too.
MAX_VALUE_CHARS = 1_000
EVERY_SITE = "*"

_NAME = re.compile(r"[^\W_](?:[\w-]{0,61}[^\W_])?")


class VaultError(ValueError):
    """An entry that cannot be saved or used; the message names no value."""


@dataclass(frozen=True)
class VaultEntry:
    """One value the user may use in a run, still encrypted."""

    key: str
    description: str
    site: str
    token: str = field(repr=False)

    def value(self) -> str:
        """The value itself, for the browser alone."""
        try:
            return decrypt_text(self.token)
        except InvalidToken as exc:
            raise VaultError(
                f"The saved value of `{self.key}` cannot be read. Its owner has to enter it again."
            ) from exc

    def fits(self, page: str, *, agent_address: str = "") -> bool:
        """Whether the value may be entered on ``page``.

        A page without https gets it only where the agent's own website has none either: anybody on
        the way could read it, or have put the page there.
        """
        host = _host(page)
        if not host or not _covers(self.site, host):
            return False
        if page.lower().startswith("https://"):
            return True
        return agent_address.lower().startswith("http://") and _host(agent_address) == host


def vault_site(raw: str, agent_address: str) -> str:
    """The base address an entry is for: ``linkedin.com`` for ``https://www.linkedin.com/login``.

    Blank is the agent's own website, and ``*`` is every one.
    """
    text = raw.strip()
    if text == EVERY_SITE:
        return EVERY_SITE
    host = _host(text or agent_address)
    if not host or not _is_host(host):
        raise VaultError("Enter a website such as example.com, or * for every website.")
    return host


async def usable_entries(
    db: AsyncSession, user_id: uuid.UUID, credential_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, tuple[VaultEntry, ...]]:
    """What the user's runs of these agents may fill in: everything of their own, else what is shared.

    Whether the user may run the agents at all is asked where they are looked up.
    """
    rows = await db.execute(
        select(BrowserVaultEntry)
        .join(Credential, Credential.id == BrowserVaultEntry.credential_id)
        .where(
            BrowserVaultEntry.credential_id.in_(list(credential_ids)),
            or_(Credential.owner_id == user_id, BrowserVaultEntry.shared.is_(True)),
        )
        .order_by(BrowserVaultEntry.key)
    )
    found: dict[uuid.UUID, list[VaultEntry]] = {}
    for row in rows.scalars():
        found.setdefault(row.credential_id, []).append(
            VaultEntry(row.key, row.description, row.site, row.encrypted_value)
        )
    return {credential_id: tuple(entries) for credential_id, entries in found.items()}


def _host(address: str) -> str:
    """The host of an address, without the ``www.`` in front of it."""
    text = address.strip()
    try:
        host = urlsplit(text if "://" in text else f"https://{text}").hostname or ""
    except ValueError:
        return ""
    host = host.rstrip(".").lower()
    return host.removeprefix("www.") if host.count(".") > 1 else host


def _is_host(host: str) -> bool:
    return is_address(host) or (
        len(host) <= 253 and all(_NAME.fullmatch(name) for name in host.split("."))
    )


def _ascii(host: str) -> str:
    """A host as an address writes it: ``xn--mller-kva.example`` for ``müller.example``."""
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def _covers(site: str, host: str) -> bool:
    """Whether a base address holds for a host: itself and its subdomains."""
    site, host = _ascii(site), _ascii(host)
    if site in (EVERY_SITE, host):
        return True
    # A name without a dot is a machine in a network, or "com", which would cover half the web.
    return "." in site and not is_address(host) and host.endswith(f".{site}")
