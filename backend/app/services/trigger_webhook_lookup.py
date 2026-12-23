"""Which workflow a trigger's webhook URL (`/webhook/{node_id}`) belongs to.

Node ids are unique only inside one workflow: the AI builder names a trigger "n1", and
"Use template" copies the template's node ids. The URL carries only the node id, so the
lookup matches a node of the trigger's own type, and when several workflows have one, it
takes the workflow whose credential verifies the request, the most recently saved first.

A workflow whose owner may not use the credential its trigger names is left out. For
Telegram and Slack that is the whole check: a request is verified with a secret, so a
workflow that verifies it belongs to someone who was given the secret or the credential.

A Discord credential holds the app's public key, which Discord publishes, so anyone can
store it in a credential of their own, and that credential verifies the same requests.
Discord workflows are therefore ranked by owner: for each owner, the oldest `created_at` among
the credentials that verify the request, oldest first, and the most recently saved first
within one owner and between owners whose oldest credential is the same. An owner's copy on a
second credential and a copy on the shared credential keep receiving, and a new credential
that holds the copied key comes after the owner's. A credential that does not verify the
request, or cannot be checked, does not count.

Known limit: a user who already has a Discord credential older than the owner's and changes
its public key to the owner's is tried first. Closing that needs the time the key was set, or
an unguessable id in the URL.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Workflow
from app.services.credential_access import get_accessible_credential

logger = logging.getLogger("trigger_webhook_lookup")

# Does this credential verify the incoming request (secret token, signature)?
RequestVerifier = Callable[[AsyncSession, str], Awaitable[bool]]


def _trigger_data(workflow: Workflow, node_id: str, node_type: str) -> dict | None:
    """The `data` of the workflow's trigger node, or None when the node cannot be used.

    A save only checks that every node is an object, so `data` can be any JSON value.
    Such a node is left out, or reading it would fail the lookup for every workflow
    behind the same webhook URL.
    """
    for node in workflow.nodes:
        if not isinstance(node, dict):
            return None
        if node.get("id") == node_id and node.get("type") == node_type:
            data = node.get("data", {})
            return data if isinstance(data, dict) else None
    return None


@dataclass(frozen=True)
class _Candidate:
    """A workflow whose owner may use the credential its trigger names, if it names one."""

    workflow: Workflow
    credential_id: str | None
    credential_created_at: datetime | None


async def _owner_may_use_credential(
    db: AsyncSession, workflow: Workflow, node_id: str, node_type: str
) -> _Candidate | None:
    """None when the trigger names a credential the workflow's owner cannot use."""
    data = _trigger_data(workflow, node_id, node_type)
    if data is None:
        return None
    credential_id = data.get("credentialId")
    if not credential_id:
        return _Candidate(workflow, None, None)
    try:
        credential_uuid = uuid.UUID(str(credential_id))
    except ValueError:
        return None
    credential = await get_accessible_credential(db, credential_uuid, workflow.owner_id)
    if credential is None:
        return None
    return _Candidate(workflow, str(credential_id), credential.created_at)


async def find_trigger_workflow(
    db: AsyncSession,
    node_id: str,
    node_type: str,
    verifies: RequestVerifier,
    *,
    key_is_public: bool = False,
) -> Workflow | None:
    """The workflow whose `node_type` node has this id.

    With one such workflow, that one. With several, the first whose trigger credential
    verifies the request, the most recently saved first. `key_is_public` is for a
    credential that holds no secret (Discord): the owner with the oldest credential that
    verifies comes first. When none verifies, the most recently saved, which the route then
    rejects as it would have.
    """
    result = await db.execute(
        select(Workflow)
        .where(
            text("nodes::jsonb @> (:node_filter)::jsonb").bindparams(
                node_filter=json.dumps([{"id": node_id, "type": node_type}])
            )
        )
        .order_by(Workflow.updated_at.desc())
    )
    candidates: list[_Candidate] = []
    for workflow in result.scalars():
        candidate = await _owner_may_use_credential(db, workflow, node_id, node_type)
        if candidate is not None:
            candidates.append(candidate)
        else:
            logger.warning(
                "Skipping workflow %s for %s node %s: its credential is missing or not "
                "available to the workflow's owner",
                workflow.id,
                node_type,
                node_id,
            )
    if len(candidates) <= 1:
        return candidates[0].workflow if candidates else None
    verifying: list[_Candidate] = []
    for candidate in candidates:
        if not candidate.credential_id:
            continue
        try:
            verified = await verifies(db, candidate.credential_id)
        except (TypeError, AttributeError, UnicodeEncodeError):
            # A stored secret the check cannot handle (not text, not ASCII, not encodable)
            # belongs to one owner and must not fail the request for the other workflows.
            logger.exception(
                "Could not check the request for %s node %s against credential %s of workflow %s",
                node_type,
                node_id,
                candidate.credential_id,
                candidate.workflow.id,
            )
            continue
        if not verified:
            continue
        if not key_is_public:
            return candidate.workflow
        verifying.append(candidate)
    if not verifying:
        return candidates[0].workflow
    oldest: dict[uuid.UUID, datetime] = {}
    for c in verifying:
        owner_id = c.workflow.owner_id
        oldest[owner_id] = min(
            oldest.get(owner_id, c.credential_created_at), c.credential_created_at
        )
    # min() keeps the first of equals, so the most recently saved order decides a tie.
    return min(verifying, key=lambda c: oldest[c.workflow.owner_id]).workflow
