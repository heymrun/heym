"""Who may see and answer a request.

Without names on the step a request belongs to everyone who can open its workflow. A step that
names people closes the request to everybody else: the workflow's owner, an instance
administrator and somebody who holds the review link can no longer answer it. A named person sees
and answers it without access to the workflow, because the step's author chose them.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import Select, and_, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.models import HITLRequest, HITLRequestDecider, User, Workflow
from app.services.workflow_access import workflow_access_clause

MAX_DECIDERS = 20
SIGN_IN_TO_ANSWER = "Sign in to answer this request."


class DeciderError(ValueError):
    """The people a step names cannot be asked; the text is the step's error."""


@dataclass(frozen=True)
class Person:
    """Somebody a request names."""

    id: uuid.UUID
    name: str
    email: str = ""


def _named_request_ids(user_id: uuid.UUID) -> Select:
    return select(HITLRequestDecider.request_id).where(HITLRequestDecider.user_id == user_id)


def is_named_clause(user_id: uuid.UUID) -> ColumnElement[bool]:
    """The requests that name this user."""
    return HITLRequest.id.in_(_named_request_ids(user_id))


def own_queue_clause(user_id: uuid.UUID) -> ColumnElement[bool]:
    """What waits for this user: their workflows' requests and those that name them.

    A request of their own workflow that names others is not theirs to answer.
    """
    return or_(
        and_(Workflow.owner_id == user_id, HITLRequest.deciders_only.is_(False)),
        is_named_clause(user_id),
    )


def visible_clause(user_id: uuid.UUID, *, is_admin: bool | None = None) -> ColumnElement[bool]:
    """The requests a user may read: of workflows they can open, and those that name them."""
    return or_(workflow_access_clause(user_id, is_admin=is_admin), is_named_clause(user_id))


def decidable_clause(user_id: uuid.UUID, *, is_admin: bool | None = None) -> ColumnElement[bool]:
    """The requests a user may answer."""
    return or_(
        and_(
            HITLRequest.deciders_only.is_(False), workflow_access_clause(user_id, is_admin=is_admin)
        ),
        is_named_clause(user_id),
    )


async def is_decider(db: AsyncSession, request_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Whether the request names this user."""
    found = await db.execute(
        select(HITLRequestDecider.user_id).where(
            HITLRequestDecider.request_id == request_id, HITLRequestDecider.user_id == user_id
        )
    )
    return found.scalar_one_or_none() is not None


async def deciders_of(
    db: AsyncSession, request_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[Person]]:
    """The people each request names, by name."""
    wanted = list(set(request_ids))
    if not wanted:
        return {}
    rows = await db.execute(
        select(HITLRequestDecider.request_id, User.id, User.name)
        .join(User, User.id == HITLRequestDecider.user_id)
        .where(HITLRequestDecider.request_id.in_(wanted))
        .order_by(User.name, User.id)
    )
    people: dict[uuid.UUID, list[Person]] = {}
    for request_id, user_id, name in rows.all():
        people.setdefault(request_id, []).append(Person(user_id, name))
    return people


async def ensure_may_decide(
    db: AsyncSession, hitl_request: HITLRequest, user_id: uuid.UUID | None
) -> None:
    """Refuse an answer from somebody the request does not name.

    Requests without names pass: whoever could load them may answer them.
    """
    if not hitl_request.deciders_only:
        return
    if user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=SIGN_IN_TO_ANSWER)
    if not await is_decider(db, hitl_request.id, user_id):
        named = (await deciders_of(db, [hitl_request.id])).get(hitl_request.id, [])
        who = " or ".join(person.name for person in named) or "the people it names"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=f"Only {who} can answer this request."
        )


async def name_deciders(
    db: AsyncSession, request_id: uuid.UUID, user_ids: Iterable[object]
) -> None:
    """Write down who a new request names. An account deleted since the lookup is left out."""
    wanted = [uuid.UUID(str(user_id)) for user_id in user_ids]
    known = await db.execute(select(User.id).where(User.id.in_(wanted)))
    db.add_all(
        HITLRequestDecider(request_id=request_id, user_id=user_id)
        for user_id in known.scalars().all()
    )


def email_list(raw: object) -> list[str]:
    """The addresses of a step's "Who decides": a list, or text with commas or line breaks."""
    parts: Sequence[object] = (
        raw if isinstance(raw, list | tuple) else str(raw or "").replace("\n", ",").split(",")
    )
    emails: list[str] = []
    for part in parts:
        email = str(part or "").strip()
        if email and email.lower() not in (known.lower() for known in emails):
            emails.append(email)
    return emails


def people_query(emails: Sequence[str]) -> Select:
    """Active accounts with these addresses, the oldest first."""
    return (
        select(User.id, User.email, User.name)
        .where(
            func.lower(User.email).in_([email.lower() for email in emails]) if emails else false(),
            User.is_active.is_(True),
        )
        .order_by(User.created_at, User.id)
    )


def resolve_people(emails: Sequence[str], rows: Iterable[tuple]) -> list[Person]:
    """The people behind ``emails``; an address without an active account is an error.

    Leaving one out silently would let a request wait for nobody. Older instances may hold
    accounts that differ only in upper and lower case: as at sign-in, the exact spelling wins,
    then the oldest account.
    """
    if len(emails) > MAX_DECIDERS:
        raise DeciderError(f"Who decides can name at most {MAX_DECIDERS} people.")
    exact: dict[str, Person] = {}
    oldest: dict[str, Person] = {}
    for user_id, email, name in rows:
        person = Person(user_id, name, email)
        exact[email] = person
        oldest.setdefault(email.lower(), person)
    missing = [email for email in emails if email.lower() not in oldest]
    if missing:
        raise DeciderError(f"Who decides: no active Heym account for {', '.join(missing)}.")
    return [exact.get(email) or oldest[email.lower()] for email in emails]
