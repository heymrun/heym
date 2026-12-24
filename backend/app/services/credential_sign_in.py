"""Whether the provider still accepts a credential's sign-in.

Google, Microsoft and Linear say that a sign-in has ended when Heym refreshes an access
token, Slack when Heym calls it with a bot token. The run fails as before. The credential
keeps the hash of the refused secret, so a list of connections can ask for a new sign-in.
As soon as the credential holds another secret the hash no longer matches, whichever way
the new one got there.
"""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
from sqlalchemy import select, update
from sqlalchemy.sql import Update

from app.db.models import Credential, CredentialType
from app.db.session import SessionLocal
from app.services.secret_tokens import hash_secret
from app.services.slack_service import SlackApiError

logger = logging.getLogger(__name__)

# Only these mean that somebody has to sign in: a wrong client secret or a provider that is
# down looks different and may pass without them.
_NEEDS_A_PERSON = frozenset(
    {"invalid_grant", "interaction_required", "consent_required", "login_required"}
)


def sign_in_ended(
    credential_type: CredentialType, config: dict, refused_secret_hash: str | None
) -> bool:
    """Whether the provider refused the secret that this credential holds now."""
    if not refused_secret_hash:
        return False
    key = "bot_token" if credential_type == CredentialType.slack_bot else "refresh_token"
    secret = str(config.get(key) or "").strip()
    return bool(secret) and hash_secret(secret) == refused_secret_hash


def note_token_answer(credential_id: object, refresh_token: str, response: httpx.Response) -> None:
    """Remember on the credential when a token endpoint refused its refresh token."""
    if _refuses_refresh_token(response):
        note_refused_secret(credential_id, refresh_token)


@contextmanager
def noting_ended_slack_token(credential_id: object, token: str) -> Iterator[None]:
    """Remember on the credential when Slack no longer accepts its bot token."""
    try:
        yield
    except SlackApiError as exc:
        if exc.token_ended:
            note_refused_secret(credential_id, token)
        raise


def note_refused_secret(credential_id: object, secret: str) -> None:
    """Remember that the provider refused this secret of the credential.

    Best effort in a transaction of its own, so it never changes how the run ends. A row
    that the caller itself holds locked is left out instead of waited for.
    """
    refused = hash_secret(secret.strip())
    try:
        with SessionLocal() as db:
            db.execute(_store(uuid.UUID(str(credential_id)), refused))
            db.commit()
    except Exception as exc:  # noqa: BLE001 - the run already fails with its own error
        logger.warning(
            "Could not note the refused sign-in of credential %s: %s",
            credential_id,
            type(exc).__name__,
        )


def note_accepted_secret(credential_id: object) -> None:
    """Forget a refusal: the provider accepts the same secret again."""
    try:
        with SessionLocal() as db:
            db.execute(_store(uuid.UUID(str(credential_id)), None))
            db.commit()
    except Exception as exc:  # noqa: BLE001 - only the mark would stay
        logger.warning(
            "Could not clear the refused sign-in of credential %s: %s",
            credential_id,
            type(exc).__name__,
        )


def _refuses_refresh_token(response: httpx.Response) -> bool:
    if response.status_code not in (400, 401, 403):
        return False
    try:
        body = response.json()
    except ValueError:
        return False
    error = body.get("error") if isinstance(body, dict) else None
    return isinstance(error, str) and error in _NEEDS_A_PERSON


def _store(credential_id: uuid.UUID, refused: str | None) -> Update:
    row = (
        select(Credential.id)
        .where(
            Credential.id == credential_id,
            Credential.refused_secret_hash.is_distinct_from(refused),
        )
        .with_for_update(skip_locked=True)
    )
    return (
        update(Credential)
        .where(Credential.id.in_(row))
        # Nobody edited the credential, so its "last changed" stays.
        .values(refused_secret_hash=refused, updated_at=Credential.updated_at)
        .execution_options(synchronize_session=False)
    )
