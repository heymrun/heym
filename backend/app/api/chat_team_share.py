"""What someone makes in a team's conversation (Heym Work's Spaces) starts shared with that team.

The team may edit it, because it builds the workflow together in that conversation. A teammate's
own run uses the credentials that teammate can reach, but schedules and triggers run with the
workflow owner's, so the owner can lower the access or stop sharing in the Share settings.
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Team, TeamMember, User, Workflow, WorkflowTeamShare
from app.services.audit_log import audit
from app.services.workflow_access import PERMISSION_WRITE

SHARED_NOTE = (
    "The team can already open, run and edit it. Tell the user so, and never ask them to share "
    "the workflow. They can change that in its Share settings. A teammate's run uses the "
    "credentials that teammate can reach: when the workflow uses a credential the team may not "
    "have, say that it has to be shared with the team separately."
)


async def conversation_team(db: AsyncSession, user: User, team_id: uuid.UUID | None) -> Team | None:
    """The conversation's team when `user` is on it; None in a personal chat."""
    if team_id is None:
        return None
    return await db.scalar(
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(Team.id == team_id, TeamMember.user_id == user.id)
    )


async def share_new_workflow(
    db: AsyncSession, user: User, workflow: Workflow, team_id: uuid.UUID | None
) -> Team | None:
    """Share a workflow the turn just created with its conversation's team, in the same commit.

    Only for a new workflow: a later save must not undo what its owner changed about sharing,
    and a workflow from elsewhere is its owner's to share.
    """
    team = await conversation_team(db, user, team_id)
    if team is None:
        return None
    await db.flush()
    db.add(WorkflowTeamShare(workflow_id=workflow.id, team_id=team.id, permission=PERMISSION_WRITE))
    return team


def report_workflow_share(user: User, workflow: Workflow, team: Team | None) -> dict[str, Any]:
    """Audit the share and return what the tool result says about it; empty without one."""
    if team is None:
        return {}
    audit(
        action="workflow.team_share_add",
        actor=user,
        target_type="workflow",
        target_id=workflow.id,
        target_name=workflow.name,
        team_id=team.id,
        team_name=team.name,
        permission=PERMISSION_WRITE,
        source="chat",
    )
    return {
        "shared_with_team": {
            "name": team.name,
            "permission": PERMISSION_WRITE,
            "note": SHARED_NOTE,
        }
    }
