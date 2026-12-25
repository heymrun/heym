import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import get_current_user, get_db
from app.db.models import (
    Credential,
    CredentialTeamShare,
    FileTeamShare,
    GeneratedFile,
    GlobalVariable,
    GlobalVariableTeamShare,
    NodeTemplate,
    Team,
    TeamMember,
    User,
    VectorStore,
    VectorStoreTeamShare,
    Workflow,
    WorkflowTeamShare,
    WorkflowTemplate,
)
from app.models.schemas import (
    TeamCreate,
    TeamDetailResponse,
    TeamMemberAddRequest,
    TeamMemberResponse,
    TeamResponse,
    TeamSharedEntitiesResponse,
    TeamSharedEntityItem,
    TeamUpdate,
)
from app.services.audit_log import OUTCOME_DENIED, audit
from app.services.dashboard_access import team_writable_widget_workflow_ids
from app.services.user_lookup import find_user_by_email
from app.services.workflow_access import (
    disable_alerts_without_access,
    revoke_execution_tokens_without_access,
)

router = APIRouter(tags=["teams"])


async def _revoke_access_for_team_workflows(
    db: AsyncSession, workflow_ids: list[uuid.UUID], actor: User
) -> None:
    """Revoke execution tokens and stop alerts of users who lost access through a team change.

    ``workflow_ids`` must be captured before the team, its membership row, or its workflow
    shares are deleted: a team deletion cascades onto ``WorkflowTeamShare``, so querying that
    table by ``team_id`` after the delete has already flushed would find nothing. Call this
    after the delete has been flushed so ``user_has_workflow_access`` sees the post-removal
    state when it decides whether a token's minter or an alert's owner still belongs.

    Alerts are always stopped here, unlike a direct share removal: the team creator making
    this change is not necessarily the workflow owner, so there is nobody to ask.
    """
    if not workflow_ids:
        return
    result = await db.execute(select(Workflow).where(Workflow.id.in_(workflow_ids)))
    for workflow in result.scalars().all():
        await revoke_execution_tokens_without_access(db, workflow)
        for alert in await disable_alerts_without_access(db, workflow):
            audit(
                action="alert.disable_on_access_revoke",
                actor=actor,
                target_type="alert",
                target_id=alert.id,
                target_name=alert.name,
                workflow_id=workflow.id,
                alert_owner_id=alert.owner_id,
            )


async def _ensure_team_member(
    db: AsyncSession,
    team: Team,
    user_id: uuid.UUID,
) -> TeamMember:
    result = await db.execute(
        select(TeamMember).where(
            TeamMember.team_id == team.id,
            TeamMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if member:
        return member

    member = TeamMember(team_id=team.id, user_id=user_id, added_by_id=user_id)
    db.add(member)
    await db.flush()
    await db.refresh(member)
    return member


@router.post("", response_model=TeamDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_team(
    data: TeamCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TeamDetailResponse:
    team = Team(name=data.name, description=data.description, creator_id=current_user.id)
    db.add(team)
    await db.flush()
    await db.refresh(team)

    # Creator is always a member
    await _ensure_team_member(db, team, current_user.id)
    await db.commit()
    await db.refresh(team)

    audit(
        action="team.create",
        actor=current_user,
        target_type="team",
        target_id=team.id,
        target_name=team.name,
    )

    members_result = await db.execute(
        select(TeamMember, User)
        .join(User, User.id == TeamMember.user_id)
        .where(TeamMember.team_id == team.id)
    )
    member_rows = members_result.all()

    members = [
        TeamMemberResponse(
            id=tm.id,
            user_id=u.id,
            email=u.email,
            name=u.name,
            added_by=None,
            joined_at=tm.created_at,
        )
        for tm, u in member_rows
    ]

    return TeamDetailResponse(
        id=team.id,
        name=team.name,
        description=team.description,
        creator_id=team.creator_id,
        creator_email=current_user.email,
        creator_name=current_user.name,
        member_count=len(members),
        created_at=team.created_at,
        members=members,
    )


@router.get("", response_model=list[TeamResponse])
async def list_teams(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[TeamResponse]:
    result = await db.execute(
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(TeamMember.user_id == current_user.id)
        .order_by(Team.created_at.desc())
    )
    teams = result.scalars().all()

    if not teams:
        return []

    # Preload member counts and creator info
    team_ids = [t.id for t in teams]
    counts_result = await db.execute(
        select(TeamMember.team_id, func.count(TeamMember.id))
        .where(TeamMember.team_id.in_(team_ids))
        .group_by(TeamMember.team_id)
    )
    counts_map = {row[0]: row[1] for row in counts_result.all()}

    creators_result = await db.execute(
        select(User.id, User.email, User.name).where(
            User.id.in_({t.creator_id for t in teams}),
        )
    )
    creators_map = {row[0]: (row[1], row[2]) for row in creators_result.all()}

    responses: list[TeamResponse] = []
    for team in teams:
        creator_email, creator_name = creators_map.get(team.creator_id, ("", ""))
        responses.append(
            TeamResponse(
                id=team.id,
                name=team.name,
                description=team.description,
                creator_id=team.creator_id,
                creator_email=creator_email,
                creator_name=creator_name,
                member_count=counts_map.get(team.id, 0),
                created_at=team.created_at,
            )
        )
    return responses


async def _get_team_for_member(
    db: AsyncSession,
    team_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Team | None:
    result = await db.execute(
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(Team.id == team_id, TeamMember.user_id == user_id)
    )
    return result.scalar_one_or_none()


def _require_team_creator(team: Team, user_id: uuid.UUID) -> None:
    """Authorize creator-only team management (rename, roster changes)."""
    if team.creator_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the team creator can manage this team",
        )


@router.get("/{team_id}", response_model=TeamDetailResponse)
async def get_team(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TeamDetailResponse:
    team = await _get_team_for_member(db, team_id, current_user.id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    added_by_user_alias = aliased(User)
    members_result = await db.execute(
        select(TeamMember, User, added_by_user_alias)
        .join(User, User.id == TeamMember.user_id)
        .join(added_by_user_alias, TeamMember.added_by_id == added_by_user_alias.id, isouter=True)
        .where(TeamMember.team_id == team.id)
    )
    member_rows = members_result.all()

    members: list[TeamMemberResponse] = []
    for tm, u, added_by in member_rows:
        added_by_email: str | None = added_by.email if added_by is not None else None
        members.append(
            TeamMemberResponse(
                id=tm.id,
                user_id=u.id,
                email=u.email,
                name=u.name,
                added_by=added_by_email,
                joined_at=tm.created_at,
            )
        )

    creator_email = current_user.email if team.creator_id == current_user.id else ""
    creator_name = current_user.name if team.creator_id == current_user.id else ""

    if not creator_email:
        creator_result = await db.execute(select(User).where(User.id == team.creator_id))
        creator = creator_result.scalar_one_or_none()
        if creator:
            creator_email = creator.email
            creator_name = creator.name

    return TeamDetailResponse(
        id=team.id,
        name=team.name,
        description=team.description,
        creator_id=team.creator_id,
        creator_email=creator_email,
        creator_name=creator_name,
        member_count=len(members),
        created_at=team.created_at,
        members=members,
    )


@router.get("/{team_id}/shared-entities", response_model=TeamSharedEntitiesResponse)
async def get_team_shared_entities(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TeamSharedEntitiesResponse:
    team = await _get_team_for_member(db, team_id, current_user.id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    team_id_val = team.id
    team_id_str = str(team_id_val)

    # Workflows
    wf_result = await db.execute(
        select(Workflow.id, Workflow.name)
        .join(WorkflowTeamShare, WorkflowTeamShare.workflow_id == Workflow.id)
        .where(WorkflowTeamShare.team_id == team_id_val)
    )
    workflows = [TeamSharedEntityItem(id=r[0], name=r[1]) for r in wf_result.all()]

    # Credentials
    cred_result = await db.execute(
        select(Credential.id, Credential.name)
        .join(CredentialTeamShare, CredentialTeamShare.credential_id == Credential.id)
        .where(CredentialTeamShare.team_id == team_id_val)
    )
    credentials = [TeamSharedEntityItem(id=r[0], name=r[1]) for r in cred_result.all()]

    # Global variables
    gv_result = await db.execute(
        select(GlobalVariable.id, GlobalVariable.name)
        .join(
            GlobalVariableTeamShare,
            GlobalVariableTeamShare.global_variable_id == GlobalVariable.id,
        )
        .where(GlobalVariableTeamShare.team_id == team_id_val)
    )
    global_variables = [TeamSharedEntityItem(id=r[0], name=r[1]) for r in gv_result.all()]

    # Vector stores
    vs_result = await db.execute(
        select(VectorStore.id, VectorStore.name)
        .join(VectorStoreTeamShare, VectorStoreTeamShare.vector_store_id == VectorStore.id)
        .where(VectorStoreTeamShare.team_id == team_id_val)
    )
    vector_stores = [TeamSharedEntityItem(id=r[0], name=r[1]) for r in vs_result.all()]

    # Workflow templates (shared_with_teams JSON array contains team_id)
    wft_result = await db.execute(
        select(WorkflowTemplate.id, WorkflowTemplate.name).where(
            cast(WorkflowTemplate.shared_with_teams, JSONB).contains([team_id_str])
        )
    )
    workflow_templates = [TeamSharedEntityItem(id=r[0], name=r[1]) for r in wft_result.all()]

    # Node templates (shared_with_teams JSON array contains team_id)
    ndt_result = await db.execute(
        select(NodeTemplate.id, NodeTemplate.name).where(
            cast(NodeTemplate.shared_with_teams, JSONB).contains([team_id_str])
        )
    )
    node_templates = [TeamSharedEntityItem(id=r[0], name=r[1]) for r in ndt_result.all()]

    # Data tables
    from app.db.models import DataTable, DataTableTeamShare

    dt_result = await db.execute(
        select(DataTable.id, DataTable.name)
        .join(DataTableTeamShare, DataTableTeamShare.table_id == DataTable.id)
        .where(DataTableTeamShare.team_id == team_id_val)
    )
    data_tables = [TeamSharedEntityItem(id=r[0], name=r[1]) for r in dt_result.all()]

    files_result = await db.execute(
        select(GeneratedFile.id, GeneratedFile.filename)
        .join(FileTeamShare, FileTeamShare.file_id == GeneratedFile.id)
        .where(FileTeamShare.team_id == team_id_val)
    )
    files = [TeamSharedEntityItem(id=r[0], name=r[1]) for r in files_result.all()]

    return TeamSharedEntitiesResponse(
        workflows=workflows,
        credentials=credentials,
        global_variables=global_variables,
        vector_stores=vector_stores,
        data_tables=data_tables,
        files=files,
        workflow_templates=workflow_templates,
        node_templates=node_templates,
    )


@router.patch("/{team_id}", response_model=TeamResponse)
async def update_team(
    team_id: uuid.UUID,
    data: TeamUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TeamResponse:
    team = await _get_team_for_member(db, team_id, current_user.id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    _require_team_creator(team, current_user.id)

    if data.name is not None:
        team.name = data.name
    if "description" in data.model_fields_set:
        team.description = data.description

    await db.commit()
    await db.refresh(team)

    audit(
        action="team.update",
        actor=current_user,
        target_type="team",
        target_id=team.id,
        target_name=team.name,
    )

    count_result = await db.execute(
        select(func.count(TeamMember.id)).where(TeamMember.team_id == team.id)
    )
    member_count = count_result.scalar() or 0

    creator_result = await db.execute(select(User).where(User.id == team.creator_id))
    creator = creator_result.scalar_one_or_none()

    return TeamResponse(
        id=team.id,
        name=team.name,
        description=team.description,
        creator_id=team.creator_id,
        creator_email=creator.email if creator else "",
        creator_name=creator.name if creator else "",
        member_count=member_count,
        created_at=team.created_at,
    )


@router.delete("/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_team(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    result = await db.execute(select(Team).where(Team.id == team_id))
    team = result.scalar_one_or_none()
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    if team.creator_id != current_user.id:
        audit(
            action="team.delete",
            outcome=OUTCOME_DENIED,
            actor=current_user,
            target_type="team",
            target_id=team.id,
            target_name=team.name,
            reason="not_creator",
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only creator can delete")

    team_workflow_ids = (
        (
            await db.execute(
                select(WorkflowTeamShare.workflow_id)
                .where(WorkflowTeamShare.team_id == team_id)
                .union(team_writable_widget_workflow_ids(team_id))
            )
        )
        .scalars()
        .all()
    )

    audit(
        action="team.delete",
        actor=current_user,
        target_type="team",
        target_id=team.id,
        target_name=team.name,
    )
    await db.delete(team)
    await db.flush()
    await _revoke_access_for_team_workflows(db, team_workflow_ids, current_user)
    await db.commit()


@router.post("/{team_id}/members", response_model=TeamDetailResponse)
async def add_team_member(
    team_id: uuid.UUID,
    payload: TeamMemberAddRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TeamDetailResponse:
    team = await _get_team_for_member(db, team_id, current_user.id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    _require_team_creator(team, current_user.id)

    user = await find_user_by_email(db, payload.email)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    result = await db.execute(
        select(TeamMember).where(
            TeamMember.team_id == team.id,
            TeamMember.user_id == user.id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        member = TeamMember(
            team_id=team.id,
            user_id=user.id,
            added_by_id=current_user.id,
        )
        db.add(member)
        await db.flush()
        audit(
            action="team.member_add",
            actor=current_user,
            target_type="team",
            target_id=team.id,
            target_name=team.name,
            member_id=user.id,
            member_email=user.email,
        )

    await db.commit()
    return await get_team(team.id, db, current_user)


@router.delete("/{team_id}/members/{user_id}", response_model=TeamDetailResponse)
async def remove_team_member(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TeamDetailResponse:
    team = await _get_team_for_member(db, team_id, current_user.id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    _require_team_creator(team, current_user.id)

    if user_id == team.creator_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Creator cannot be removed from the team",
        )

    result = await db.execute(
        select(TeamMember).where(
            TeamMember.team_id == team.id,
            TeamMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")

    team_workflow_ids = (
        (
            await db.execute(
                select(WorkflowTeamShare.workflow_id)
                .where(WorkflowTeamShare.team_id == team.id)
                .union(team_writable_widget_workflow_ids(team.id))
            )
        )
        .scalars()
        .all()
    )

    audit(
        action="team.member_remove",
        actor=current_user,
        target_type="team",
        target_id=team.id,
        target_name=team.name,
        member_id=user_id,
    )
    await db.delete(member)
    await db.flush()
    await _revoke_access_for_team_workflows(db, team_workflow_ids, current_user)
    await db.commit()
    return await get_team(team.id, db, current_user)
