"""Who may open a chat conversation, its owner or a member of the team it is shared with, and
who may delete it.

Heym Work's Spaces share a conversation with one Heym team. Membership is read on every
request, so a person removed from the team loses the conversation at once.
"""

import uuid

from sqlalchemy import ColumnElement, and_, or_, select

from app.db.models import DashboardConversation, TeamMember

SPACE_CONVERSATION_SOURCE = "space"


def conversation_access_clause(user_id: uuid.UUID) -> ColumnElement[bool]:
    """A WHERE clause for the conversations `user_id` may open."""
    member_teams = select(TeamMember.team_id).where(TeamMember.user_id == user_id)
    return or_(
        DashboardConversation.user_id == user_id,
        and_(
            DashboardConversation.team_id.is_not(None),
            DashboardConversation.team_id.in_(member_teams),
        ),
    )


def conversation_delete_clause(user_id: uuid.UUID) -> ColumnElement[bool]:
    """A WHERE clause for the conversations `user_id` may delete.

    Its owner, and whoever forked it while they may still open it: a fork keeps its source's
    owner, so without this a team member could not delete the fork they started.
    """
    return or_(
        DashboardConversation.user_id == user_id,
        and_(
            DashboardConversation.started_by_user_id == user_id,
            conversation_access_clause(user_id),
        ),
    )
