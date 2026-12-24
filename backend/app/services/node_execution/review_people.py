"""The people a step's "Who decides" names, looked up when the step runs."""

from __future__ import annotations

from app.db.session import SessionLocal
from app.services.node_execution.base import NodeExecutionContext
from app.services.review_deciders import (
    DeciderError,
    Person,
    email_list,
    people_query,
    resolve_people,
)
from app.services.slack_files import resolved_value

NOBODY = (
    "Who decides came out empty. Name somebody by email address, or clear the field to let "
    "everyone who can open the workflow answer."
)


def names_people(ctx: NodeExecutionContext, key: str) -> bool:
    """Whether the field is filled in at all."""
    raw = ctx.node_data.get(key)
    return bool(raw.strip()) if isinstance(raw, str) else bool(raw)


def named_people(ctx: NodeExecutionContext, key: str) -> list[Person]:
    """The accounts the field names; none only when the field itself is empty.

    A filled field that comes out empty is an error, or a wrong expression would open the
    request to everyone who can open the workflow.
    """
    if not names_people(ctx, key):
        return []
    emails = email_list(resolved_value(ctx, key))
    if not emails:
        raise DeciderError(NOBODY)
    with SessionLocal() as db:
        rows = db.execute(people_query(emails)).all()
    return resolve_people(emails, rows)


def decider_metadata(people: list[Person]) -> dict:
    """What a pause carries so that only these people can answer it."""
    if not people:
        return {}
    return {
        "deciders_only": True,
        "deciders": [str(person.id) for person in people],
        "decider_emails": [person.email for person in people],
    }
