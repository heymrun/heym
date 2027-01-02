import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_current_user_optional
from app.db.models import DashboardWidget, HITLRequest, User, Workflow
from app.db.session import get_db
from app.models.review_schemas import (
    ApprovalCountResponse,
    ApprovalItem,
    ApprovalListResponse,
    BrowserFormField,
    ReviewQuestionItem,
    WaitingBrowserForm,
    WaitingBrowserInput,
    WaitingBrowserItem,
)
from app.models.schemas import (
    HITLDashboardCountsResponse,
    HITLDecisionRequest,
    HITLDecisionResponse,
    HITLInboxItem,
    HITLInboxLinkResponse,
    HITLInboxResponse,
    HITLPublicResponse,
    HITLReviewSource,
    HITLReviewSourcesResponse,
    HITLReviewSourceStep,
)
from app.services.chat_browser.approval import InputRequest
from app.services.dashboard_access import reachable_dashboard_ids
from app.services.hitl_service import (
    build_default_public_base_url,
    build_review_url,
    count_pending_by_step,
    count_pending_in_workflows,
    ensure_hitl_request_is_actionable,
    ensure_hitl_request_is_viewable,
    filter_reachable,
    get_decidable_hitl_request,
    get_hitl_request_by_token,
    get_owned_hitl_request,
    list_pending_hitl_for_owner,
    list_review_sources,
    refresh_hitl_request_after_lost_claim,
    resume_hitl_request_in_background,
)
from app.services.hitl_widget_filter import (
    HITL_FILTER_ACCESS_ERROR,
    MAX_WIDGET_SOURCES,
    HitlWidgetFilter,
    hitl_widget_filters,
    pending_for_widgets,
)
from app.services.review_deadlines import announce_again, ask_again
from app.services.review_deciders import deciders_of, ensure_may_decide
from app.services.review_decisions import (
    BY_LINK,
    DecidedBy,
    DecidedIn,
    decision_from_heym,
    question_of,
    store_decision,
)
from app.services.review_list import (
    WaitingBrowser,
    count_waiting,
    decided_reviews,
    one_review,
    waiting_browsers,
    waiting_reviews,
)
from app.services.slack_interactions import close_slack_message

router = APIRouter()


async def _complete_hitl_decision(
    hitl_request: HITLRequest,
    payload: HITLDecisionRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession,
    *,
    by: DecidedBy,
    place: DecidedIn,
) -> HITLDecisionResponse:
    """Claim one pending review and schedule its resume. Shared by the public link and the inbox."""
    ensure_hitl_request_is_actionable(hitl_request)
    decision = decision_from_heym(
        hitl_request,
        payload.action,
        edited_text=payload.edited_text,
        refusal_reason=payload.refusal_reason,
        note=payload.note,
        choice=payload.choice,
        values=payload.values,
        by_name=by.name,
    )
    if not await store_decision(db, hitl_request, decision, by=by, place=place):
        raise await refresh_hitl_request_after_lost_claim(db, hitl_request)

    background_tasks.add_task(resume_hitl_request_in_background, hitl_request.id)
    if isinstance((hitl_request.original_agent_output or {}).get("_slack"), dict):
        background_tasks.add_task(close_slack_message, hitl_request.id)
    return HITLDecisionResponse(request_id=hitl_request.id, status=hitl_request.status)


async def _inbox_items(
    db: AsyncSession, rows: list[HITLRequest], user_id: uuid.UUID
) -> list[HITLInboxItem]:
    named = await deciders_of(db, [row.id for row in rows if row.deciders_only])
    items: list[HITLInboxItem] = []
    for row in rows:
        people = named.get(row.id, [])
        items.append(
            HITLInboxItem(
                id=row.id,
                workflow_id=row.workflow_id,
                execution_history_id=row.execution_history_id,
                workflow_name=row.workflow_name,
                agent_label=row.agent_label,
                summary=row.summary,
                text=row.original_draft_text,
                created_at=row.created_at,
                expires_at=row.expires_at,
                question=ReviewQuestionItem.model_validate(question_of(row)),
                can_decide=not row.deciders_only or any(p.id == user_id for p in people),
                deciders=[person.name for person in people],
            )
        )
    return items


MAX_COUNTED_DASHBOARDS = 100


@router.get("/inbox", response_model=HITLInboxResponse)
async def list_hitl_inbox(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    workflow_id: Annotated[
        uuid.UUID | None, Query(description="Only reviews from this workflow.")
    ] = None,
    node_id: Annotated[
        str | None, Query(max_length=64, description="Only reviews from this step of it.")
    ] = None,
) -> HITLInboxResponse:
    """Pending human reviews: the caller's own queue, or one workflow's.

    Without ``workflow_id`` the queue is the workflows the caller owns. With it, it is that
    workflow's reviews, for anyone who can open the workflow. A workflow they cannot open is a
    403, not an empty list, so a HITL widget pointed at it says so. The review token stays out
    of this payload; the owner opens a review through the link route.
    """
    node_id = (node_id or "").strip() or None
    if node_id is not None and workflow_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="node_id needs workflow_id",
        )
    if workflow_id is not None and not await filter_reachable(
        db, current_user.id, HitlWidgetFilter(workflow_id=workflow_id, node_id=node_id)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=HITL_FILTER_ACCESS_ERROR)
    total, rows = await list_pending_hitl_for_owner(
        db, current_user.id, workflow_id=workflow_id, node_id=node_id
    )
    return HITLInboxResponse(
        pending_total=total, items=await _inbox_items(db, rows, current_user.id)
    )


@router.get("/sources", response_model=HITLReviewSourcesResponse)
async def list_hitl_review_sources(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> HITLReviewSourcesResponse:
    """Workflows the caller can open with a step that waits for a person, for a HITL widget.

    Agents with human review and Slack approvals, buttons and forms, in workflows the caller
    owns or that are shared with them or their team.
    """
    sources = await list_review_sources(db, current_user.id)
    return HITLReviewSourcesResponse(
        sources=[
            HITLReviewSource(
                workflow_id=source.workflow_id,
                workflow_name=source.workflow_name,
                steps=[
                    HITLReviewSourceStep(node_id=step.node_id, label=step.label, kind=step.kind)
                    for step in source.steps
                ],
            )
            for source in sources
        ]
    )


@router.get("/inbox/dashboard-counts", response_model=HITLDashboardCountsResponse)
async def count_hitl_dashboard_reviews(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    dashboard_id: Annotated[list[uuid.UUID] | None, Query()] = None,
) -> HITLDashboardCountsResponse:
    """The caller's pending reviews each dashboard's HITL widgets show, for page badges.

    Dashboards the caller cannot open, or without a HITL widget, are left out. An unfiltered
    widget counts the caller's own queue; a filtered one counts its workflow's reviews when
    the caller can open that workflow, and nothing otherwise.
    """
    wanted = set(dashboard_id or [])
    if len(wanted) > MAX_COUNTED_DASHBOARDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"At most {MAX_COUNTED_DASHBOARDS} dashboards per request",
        )
    reachable = await reachable_dashboard_ids(db, wanted, current_user.id)
    if not reachable:
        return HITLDashboardCountsResponse(counts={})
    rows = await db.execute(
        select(DashboardWidget.dashboard_id, Workflow.nodes)
        .join(Workflow, Workflow.id == DashboardWidget.workflow_id)
        .where(DashboardWidget.dashboard_id.in_(reachable), DashboardWidget.chart_type == "hitl")
    )
    widgets_by_dashboard: dict[uuid.UUID, list[tuple[HitlWidgetFilter, ...]]] = {}
    for row in rows.all():
        filters = hitl_widget_filters(row.nodes)
        widgets_by_dashboard.setdefault(row.dashboard_id, []).append(filters)
    if not widgets_by_dashboard:
        return HITLDashboardCountsResponse(counts={})
    chosen_ids = {
        value.workflow_id
        for widgets in widgets_by_dashboard.values()
        for filters in widgets
        for value in filters
    }
    own = await count_pending_by_step(db, current_user.id)
    chosen = await count_pending_in_workflows(db, current_user.id, chosen_ids)
    return HITLDashboardCountsResponse(
        counts={
            str(dashboard): pending_for_widgets(own, chosen, widgets)
            for dashboard, widgets in widgets_by_dashboard.items()
        }
    )


@router.get("/inbox/{request_id}/link", response_model=HITLInboxLinkResponse)
async def get_hitl_inbox_link(
    request_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> HITLInboxLinkResponse:
    """Return the public review URL for a review the caller owns."""
    hitl_request = await get_owned_hitl_request(db, request_id, current_user.id)
    ensure_hitl_request_is_viewable(hitl_request)
    url = build_review_url(build_default_public_base_url(), hitl_request.public_token)
    return HITLInboxLinkResponse(url=url)


@router.post(
    "/inbox/{request_id}/decision",
    response_model=HITLDecisionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_owned_hitl_decision(
    request_id: uuid.UUID,
    payload: HITLDecisionRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> HITLDecisionResponse:
    """Answer a pending review of a workflow the caller can open, or one that names them.

    Deciding resumes the run, which anyone who can open the workflow may run. A review that
    names other people is a 403.
    """
    hitl_request = await get_decidable_hitl_request(db, request_id, current_user.id)
    place = payload.place
    return await _complete_hitl_decision(
        hitl_request,
        payload,
        background_tasks,
        db,
        by=DecidedBy(current_user.id, current_user.name),
        place=DecidedIn(place.kind, place.id or "") if place is not None else DecidedIn("heym"),
    )


def _sources(raw: list[str]) -> list[HitlWidgetFilter]:
    """The workflows and steps of ``source`` parameters: ``<workflow id>`` or ``<id>:<step id>``."""
    sources: list[HitlWidgetFilter] = []
    for value in raw:
        workflow_id, _, step_id = value.partition(":")
        try:
            sources.append(HitlWidgetFilter(uuid.UUID(workflow_id), step_id.strip() or None))
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="source is a workflow id, or a workflow id and a step id with a colon",
            ) from None
    return sources


def _about(browser: WaitingBrowser) -> dict[str, Any]:
    question = browser.question
    return {
        "question_id": question.question_id,
        "conversation_id": question.conversation_id,
        "conversation_title": browser.conversation.name,
        "run_id": question.run_id,
        "url": question.request.url,
        "created_at": question.asked_at,
        "expires_at": question.expires_at,
    }


def _by_question(
    browsers: list[WaitingBrowser],
) -> tuple[list[WaitingBrowserForm], list[WaitingBrowserInput]]:
    """The forms the reader approves, and what only they can enter."""
    forms: list[WaitingBrowserForm] = []
    inputs: list[WaitingBrowserInput] = []
    for browser in browsers:
        request = browser.question.request
        if isinstance(request, InputRequest):
            inputs.append(WaitingBrowserInput(**_about(browser), message=request.message))
        else:
            fields = [BrowserFormField.model_validate(field) for field in request.fields]
            forms.append(
                WaitingBrowserForm(
                    **_about(browser), button=request.button, fields=fields, tool=request.tool
                )
            )
    return forms, inputs


@router.get("/approvals", response_model=ApprovalListResponse)
async def list_approvals(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    state: Annotated[
        Literal["waiting", "decided"],
        Query(alias="status", description="What still waits, or what is closed."),
    ] = "waiting",
    source: Annotated[
        list[str] | None,
        Query(
            max_length=MAX_WIDGET_SOURCES,
            description="Only requests of this workflow, or of one step: `<workflow id>:<step id>`.",
        ),
    ] = None,
    include_others: Annotated[
        bool,
        Query(
            description="With `waiting`: also the requests that name somebody else, "
            "with `can_decide` false."
        ),
    ] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApprovalListResponse:
    """What waits for the caller, or what was decided, from every workflow they can answer for.

    Waiting requests come with the next deadline first, closed ones latest first. An
    administrator gets their own list, not the whole instance. What the caller's browsers wait
    for is in `browser_forms` and `browser_inputs`, unless `source` asks for workflows.
    """
    sources = _sources(source or [])
    if state == "decided":
        total, reviews = await decided_reviews(
            db, current_user.id, sources=sources, limit=limit, offset=offset
        )
        browsers: list[WaitingBrowser] = []
    else:
        total, reviews = await waiting_reviews(
            db,
            current_user.id,
            sources=sources,
            include_others=include_others,
            limit=limit,
            offset=offset,
        )
        whole = not sources and offset == 0
        browsers = await waiting_browsers(db, current_user.id) if whole else []
    forms, inputs = _by_question(browsers)
    return ApprovalListResponse(
        total=total,
        items=[ApprovalItem.model_validate(review) for review in reviews],
        browser_forms=forms,
        browser_inputs=inputs,
    )


@router.get("/approvals/count", response_model=ApprovalCountResponse)
async def count_approvals(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApprovalCountResponse:
    """How much waits for the caller: the number of the list above, browsers included."""
    return ApprovalCountResponse.model_validate(await count_waiting(db, current_user.id))


@router.get("/approvals/browsers", response_model=list[WaitingBrowserItem])
async def list_waiting_browsers(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[WaitingBrowserItem]:
    """The caller's browsers that wait for them, for the live activity in the header."""
    return [
        WaitingBrowserItem(
            **_about(browser),
            kind="input" if isinstance(browser.question.request, InputRequest) else "approval",
        )
        for browser in await waiting_browsers(db, current_user.id)
    ]


@router.get("/approvals/{request_id}", response_model=ApprovalItem)
async def get_approval(
    request_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApprovalItem:
    """One request the caller may read, also after it closed: who decided, where, and what."""
    review = await one_review(db, current_user.id, request_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review request not found"
        )
    return ApprovalItem.model_validate(review)


@router.post(
    "/approvals/{request_id}/ask-again",
    response_model=ApprovalItem,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ask_approval_again(
    request_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApprovalItem:
    """Ask once more what nobody answered in time; the run waits as long as the first time.

    For people who can open the workflow. The run of a board card is started from its card.
    """
    review = await one_review(db, current_user.id, request_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review request not found"
        )
    if not review.can_ask_again or not await ask_again(db, request_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This request cannot be asked again"
        )
    background_tasks.add_task(announce_again, request_id)
    return ApprovalItem.model_validate(await one_review(db, current_user.id, request_id))


@router.get("/{token}", response_model=HITLPublicResponse)
async def get_hitl_request(
    token: str,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
) -> HITLPublicResponse:
    """What a review link asks. A request that names people needs one of them signed in."""
    hitl_request = await get_hitl_request_by_token(db, token)
    if hitl_request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review request not found"
        )
    await ensure_may_decide(db, hitl_request, current_user.id if current_user else None)
    ensure_hitl_request_is_viewable(hitl_request)

    return HITLPublicResponse(
        request_id=hitl_request.id,
        workflow_name=hitl_request.workflow_name,
        agent_label=hitl_request.agent_label,
        summary=hitl_request.summary,
        original_draft_text=hitl_request.original_draft_text,
        status=hitl_request.status,
        decision=hitl_request.decision,
        edited_text=hitl_request.edited_text,
        refusal_reason=hitl_request.refusal_reason,
        resolved_output=hitl_request.resolved_output or {},
        expires_at=hitl_request.expires_at,
        resolved_at=hitl_request.resolved_at,
        question=ReviewQuestionItem.model_validate(question_of(hitl_request)),
    )


@router.post(
    "/{token}/decision",
    response_model=HITLDecisionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_hitl_decision(
    token: str,
    payload: HITLDecisionRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
) -> HITLDecisionResponse:
    """Answer through a review link. The link alone is not enough when the request names people."""
    hitl_request = await get_hitl_request_by_token(db, token)
    if hitl_request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review request not found"
        )

    await ensure_may_decide(db, hitl_request, current_user.id if current_user else None)
    return await _complete_hitl_decision(
        hitl_request,
        payload,
        background_tasks,
        db,
        by=DecidedBy(current_user.id, current_user.name) if current_user else DecidedBy(),
        place=DecidedIn(BY_LINK),
    )
