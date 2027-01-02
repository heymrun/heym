import asyncio
import copy
import logging
import secrets
import uuid
from collections.abc import Iterable
from concurrent.futures import CancelledError
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, status
from sqlalchemy import Text, cast, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.sql.elements import ColumnElement

from app.api.analytics import (
    resolve_execution_analytics_bucket,
    upsert_workflow_analytics_snapshot,
)
from app.config import settings
from app.db.models import ExecutionHistory, HITLRequest, Workflow
from app.db.session import async_session_maker
from app.services.approval_step import NODE_TYPE as APPROVAL_STEP
from app.services.approval_step import answered_output, is_approval_step
from app.services.hitl_widget_filter import HitlWidgetFilter, ReviewSource, review_steps
from app.services.one_time_run_record import TEMPORARY_WORKFLOW_KIND
from app.services.review_deciders import (
    decidable_clause,
    ensure_may_decide,
    is_named_clause,
    name_deciders,
    own_queue_clause,
    visible_clause,
)
from app.services.review_notify import after_notify
from app.services.review_question import SEEDED_QUESTION, ReviewQuestion, question_of_pause
from app.services.run_history_encryption import unseal_in_place
from app.services.workflow_access import workflow_access_clause
from app.services.workflow_executor import (
    ExecutionResult,
    WorkflowCancelledError,
    WorkflowTimeoutError,
    _to_json_compatible,
    execute_hitl_notification_branch,
    resume_workflow_execution,
)

logger = logging.getLogger(__name__)

HITL_TTL_HOURS = 168
_CHAT_TRIGGER = "dashboard_chat"


def build_public_base_url(request: Request) -> str:
    """Return the public origin for capability-bearing links (review, download, upload).

    The request never decides it. ``Origin`` and ``X-Forwarded-*`` are client supplied, and
    a spoofed value would mint a live token on a host the attacker controls
    (GHSA-6rv3-wh25-7pg5). Deployments behind a reverse proxy configure ``FRONTEND_URL``,
    which is the same value the request-free triggers (cron, IMAP, queue workers) already use.
    """
    return build_default_public_base_url()


def build_default_public_base_url() -> str:
    """Return the configured public frontend URL for background executions."""
    if settings.frontend_url.strip():
        return settings.frontend_url.rstrip("/")
    for origin in settings.cors_origins_list:
        cleaned_origin = origin.strip()
        if cleaned_origin:
            return cleaned_origin.rstrip("/")
    return "http://localhost:4017"


def build_review_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}/review/{token}"


def ensure_hitl_request_is_viewable(hitl_request: HITLRequest) -> None:
    now = datetime.now(timezone.utc)
    if hitl_request.status == "expired" or hitl_request.expires_at < now:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Review link has expired")
    if hitl_request.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This review link has already been completed.",
        )


def build_hitl_share_text(summary: str, review_url: str) -> str:
    cleaned_summary = summary.strip()
    if cleaned_summary:
        return f"{cleaned_summary}\nReview link: {review_url}"
    return f"Human review required.\nReview link: {review_url}"


def build_hitl_share_markdown(summary: str, review_url: str) -> str:
    cleaned_summary = summary.strip()
    if cleaned_summary:
        return f"{cleaned_summary}\n\n[Open review page]({review_url})"
    return f"Human review required.\n\n[Open review page]({review_url})"


def _build_hitl_history_entry(
    *,
    decision: str,
    summary: str,
    original_draft: str,
    review_text: str,
    request_id: uuid.UUID,
    edited_text: str | None = None,
    refusal_reason: str | None = None,
    change_note: str | None = None,
) -> dict:
    entry = {
        "decision": decision,
        "summary": summary,
        "originalDraft": original_draft,
        "reviewText": review_text,
        "requestId": str(request_id),
    }
    if edited_text is not None:
        entry["editedText"] = edited_text
    if refusal_reason is not None:
        entry["refusalReason"] = refusal_reason
    if change_note is not None:
        entry["changeNote"] = change_note
    return entry


def change_note(hitl_request: HITLRequest) -> str | None:
    """What somebody asked to change, when that is how the request was answered."""
    if hitl_request.decision != "changes":
        return None
    return str((hitl_request.answer or {}).get("note") or "")


def build_hitl_resolved_output(hitl_request: HITLRequest) -> dict:
    output = copy.deepcopy(hitl_request.original_agent_output or {})
    for key in (
        "decision",
        "summary",
        "originalDraft",
        "reviewText",
        "requestId",
        "editedText",
        "refusalReason",
        "approvedMarkdown",
        "changeNote",
    ):
        output.pop(key, None)
    decision_map = {
        "accept": "accepted",
        "edit": "edited",
        "refuse": "refused",
        "changes": "changes_requested",
    }
    resolved_decision = decision_map.get(hitl_request.decision or "", "accepted")
    review_text = hitl_request.original_draft_text
    if hitl_request.decision == "edit":
        output["text"] = hitl_request.edited_text or ""
        review_text = hitl_request.edited_text or ""
    elif hitl_request.decision == "refuse":
        output["text"] = ""
        review_text = hitl_request.refusal_reason or hitl_request.original_draft_text
    else:
        output["text"] = hitl_request.original_draft_text
    note = change_note(hitl_request)
    if note is not None:
        review_text = note

    output["decision"] = resolved_decision
    output["summary"] = hitl_request.summary
    output["originalDraft"] = hitl_request.original_draft_text
    output["reviewText"] = review_text
    output["requestId"] = str(hitl_request.id)
    if hitl_request.decision == "edit":
        output["editedText"] = hitl_request.edited_text
    if hitl_request.decision == "refuse":
        output["refusalReason"] = hitl_request.refusal_reason
    if note is not None:
        output["changeNote"] = note

    raw_history = output.get("hitlHistory")
    hitl_history = (
        [copy.deepcopy(entry) for entry in raw_history if isinstance(entry, dict)]
        if isinstance(raw_history, list)
        else []
    )
    current_entry = _build_hitl_history_entry(
        decision=resolved_decision,
        summary=hitl_request.summary,
        original_draft=hitl_request.original_draft_text,
        review_text=review_text,
        request_id=hitl_request.id,
        edited_text=hitl_request.edited_text if hitl_request.decision == "edit" else None,
        refusal_reason=hitl_request.refusal_reason if hitl_request.decision == "refuse" else None,
        change_note=note,
    )
    if not any(
        str(entry.get("requestId") or "").strip() == str(hitl_request.id) for entry in hitl_history
    ):
        hitl_history.append(current_entry)
    output["hitlHistory"] = hitl_history
    if is_approval_step(output):
        return answered_output(output, hitl_request)
    if isinstance(output.get("_slack"), dict):
        from app.services.slack_service import resolved_slack_output

        output = resolved_slack_output(
            output,
            decision=hitl_request.decision,
            edited_text=hitl_request.edited_text,
            refusal_reason=hitl_request.refusal_reason,
        )
    return output


def _inject_pending_metadata(
    execution_result: ExecutionResult,
    *,
    request_id: uuid.UUID,
    review_url: str,
    expires_at: datetime,
    question: ReviewQuestion,
) -> None:
    pending_payload = {
        "decision": None,
        "summary": execution_result.pending_review.get("summary", ""),
        "draftText": execution_result.pending_review.get("draft_text", ""),
        "reviewUrl": review_url,
        "requestId": str(request_id),
        "expiresAt": expires_at.isoformat(),
        "shareText": build_hitl_share_text(
            execution_result.pending_review.get("summary", ""), review_url
        ),
        "shareMarkdown": build_hitl_share_markdown(
            execution_result.pending_review.get("summary", ""), review_url
        ),
    }
    asked = question.asked()
    if asked is not None:
        pending_payload["ask"] = asked
    if _pause_hours(execution_result.pending_review, "remind_hours"):
        pending_payload["reminder"] = False
    # A step of the notify branch can send the question to the people who decide.
    emails = execution_result.pending_review.get("decider_emails")
    if emails:
        pending_payload["deciders"] = ", ".join(emails)
    hitl_history = execution_result.pending_review.get("history")
    if isinstance(hitl_history, list) and hitl_history:
        pending_payload["hitlHistory"] = copy.deepcopy(hitl_history)
    execution_result.outputs = {
        execution_result.resume_snapshot["paused_node_label"]: copy.deepcopy(pending_payload)
    }
    for node_result in execution_result.node_results:
        if (
            isinstance(node_result, dict)
            and node_result.get("node_id") == execution_result.resume_snapshot["paused_node_id"]
            and node_result.get("status") == "pending"
        ):
            node_result["output"] = copy.deepcopy(pending_payload)


def _pause_hours(pending_review: dict, key: str) -> float | None:
    """A step's own number of hours, or None when it leaves the default."""
    hours = pending_review.get(key)
    return float(hours) if isinstance(hours, int | float) and hours > 0 else None


def _chat_of(snapshot: dict, trigger_source: str | None) -> uuid.UUID | None:
    """The conversation a run was started from; its id is the run's model session."""
    if trigger_source != _CHAT_TRIGGER:
        return None
    try:
        return uuid.UUID(str(snapshot.get("llm_session_id")))
    except ValueError:
        return None


async def persist_pending_hitl_execution(
    *,
    db: AsyncSession,
    workflow: Workflow,
    enriched_inputs: dict,
    execution_result: ExecutionResult,
    trigger_source: str | None,
    credentials_owner_id: uuid.UUID,
    trace_user_id: uuid.UUID | None,
    public_base_url: str,
    history_entry: ExecutionHistory | None = None,
    history_entry_id: uuid.UUID | None = None,
) -> tuple[ExecutionHistory, HITLRequest]:
    if execution_result.status != "pending":
        raise ValueError("persist_pending_hitl_execution requires a pending execution result")
    if not execution_result.pending_review or not execution_result.resume_snapshot:
        raise ValueError("Pending execution result is missing HITL metadata")

    asked_at = datetime.now(timezone.utc)
    expires_at = asked_at + timedelta(
        hours=_pause_hours(execution_result.pending_review, "close_hours") or HITL_TTL_HOURS
    )
    remind_hours = _pause_hours(execution_result.pending_review, "remind_hours")
    question = question_of_pause(execution_result.pending_review)
    snapshot = copy.deepcopy(execution_result.resume_snapshot)
    snapshot["actor_user_id"] = snapshot.get("actor_user_id") or str(credentials_owner_id)
    snapshot["credentials_owner_id"] = str(credentials_owner_id)
    snapshot["trace_user_id"] = str(trace_user_id) if trace_user_id else None
    snapshot["trigger_source"] = trigger_source
    snapshot["public_base_url"] = public_base_url
    snapshot["hitl_resume_mode"] = (
        execution_result.pending_review.get("resume_mode") or "inject_output"
    )
    if execution_result.pending_review.get("agent_state") is not None:
        snapshot["hitl_agent_state"] = copy.deepcopy(
            execution_result.pending_review.get("agent_state")
        )
    if execution_result.pending_review.get("approved_tool_call") is not None:
        snapshot["hitl_approved_tool_call"] = copy.deepcopy(
            execution_result.pending_review.get("approved_tool_call")
        )

    has_known_bucket = bool(
        snapshot.get("analytics_bucket_time") or snapshot.get("analytics_bucket_start")
    )
    if history_entry is None:
        first_pause_at = datetime.now(timezone.utc)
        history_entry = ExecutionHistory(
            **({"id": history_entry_id} if history_entry_id is not None else {}),
            workflow_id=workflow.id,
            inputs=enriched_inputs,
            outputs={},
            node_results=[],
            status="pending",
            execution_time_ms=execution_result.execution_time_ms,
            trigger_source=trigger_source,
            started_at=first_pause_at,
        )
        db.add(history_entry)
        bucket_time_raw = (
            snapshot.get("analytics_bucket_time")
            or snapshot.get("analytics_bucket_start")
            or first_pause_at.isoformat()
        )
        bucket_time_str = (
            bucket_time_raw
            if isinstance(bucket_time_raw, str)
            else (
                bucket_time_raw.isoformat()
                if hasattr(bucket_time_raw, "isoformat")
                else str(bucket_time_raw)
            )
        )
        snapshot["analytics_bucket_time"] = bucket_time_str
        if isinstance(execution_result.resume_snapshot, dict):
            execution_result.resume_snapshot["analytics_bucket_time"] = bucket_time_str
    else:
        if history_entry.started_at is None:
            history_entry.started_at = datetime.now(timezone.utc)
        if has_known_bucket:
            bucket_time_raw = snapshot.get("analytics_bucket_time") or snapshot.get(
                "analytics_bucket_start"
            )
            bucket_time_str = (
                bucket_time_raw
                if isinstance(bucket_time_raw, str)
                else (
                    bucket_time_raw.isoformat()
                    if hasattr(bucket_time_raw, "isoformat")
                    else str(bucket_time_raw)
                )
            )
            snapshot["analytics_bucket_time"] = bucket_time_str
            if isinstance(execution_result.resume_snapshot, dict):
                execution_result.resume_snapshot["analytics_bucket_time"] = bucket_time_str
        else:
            snapshot.pop("analytics_bucket_time", None)
            snapshot.pop("analytics_bucket_start", None)
            if isinstance(execution_result.resume_snapshot, dict):
                execution_result.resume_snapshot.pop("analytics_bucket_time", None)
                execution_result.resume_snapshot.pop("analytics_bucket_start", None)

    history_entry.status = "pending"
    history_entry.inputs = enriched_inputs
    history_entry.execution_time_ms = execution_result.execution_time_ms
    history_entry.trigger_source = trigger_source
    await db.flush()

    hitl_request = HITLRequest(
        workflow_id=workflow.id,
        execution_history_id=history_entry.id,
        public_token=secrets.token_urlsafe(32),
        workflow_name=workflow.name,
        agent_node_id=snapshot["paused_node_id"],
        agent_label=snapshot["paused_node_label"],
        summary=execution_result.pending_review.get("summary", ""),
        original_draft_text=execution_result.pending_review.get("draft_text", ""),
        original_agent_output=execution_result.pending_review.get("original_agent_output") or {},
        resolved_output={},
        execution_snapshot=snapshot,
        status="pending",
        expires_at=expires_at,
        kind=question.kind,
        question=question.stored(),
        deciders_only=bool(execution_result.pending_review.get("deciders_only")),
        conversation_id=_chat_of(snapshot, trigger_source),
        asked_at=asked_at,
        remind_at=asked_at + timedelta(hours=remind_hours) if remind_hours else None,
    )
    db.add(hitl_request)
    await db.flush()
    if hitl_request.deciders_only:
        await name_deciders(
            db, hitl_request.id, execution_result.pending_review.get("deciders") or []
        )

    review_url = build_review_url(public_base_url, hitl_request.public_token)
    _inject_pending_metadata(
        execution_result,
        request_id=hitl_request.id,
        review_url=review_url,
        expires_at=expires_at,
        question=question,
    )
    pending_payload = copy.deepcopy(
        execution_result.outputs.get(execution_result.resume_snapshot["paused_node_label"]) or {}
    )

    from app.api.workflows import get_credentials_context
    from app.services.global_variables_service import get_global_variables_context

    credentials_context = await get_credentials_context(db, credentials_owner_id)
    global_variables_context = await get_global_variables_context(db, credentials_owner_id)
    notification_branch_result = await asyncio.to_thread(
        execute_hitl_notification_branch,
        snapshot=snapshot,
        pending_output=pending_payload,
        credentials_context=credentials_context,
        global_variables_context=global_variables_context,
        trace_user_id=trace_user_id,
    )
    execution_result.node_results.extend(notification_branch_result.get("node_results") or [])
    updated_snapshot = notification_branch_result.get("resume_snapshot")
    if isinstance(updated_snapshot, dict):
        merged_snapshot = after_notify(snapshot, updated_snapshot)
        execution_result.resume_snapshot = merged_snapshot
        hitl_request.execution_snapshot = copy.deepcopy(merged_snapshot)
    execution_result.execution_time_ms += float(
        notification_branch_result.get("execution_time_ms") or 0
    )

    history_entry.outputs = copy.deepcopy(execution_result.outputs)
    history_entry.node_results = copy.deepcopy(execution_result.node_results)
    history_entry.execution_time_ms = execution_result.execution_time_ms
    return history_entry, hitl_request


REVIEW_SOURCE_ERROR = "Pick a workflow you can open that waits for a review"


def own_reviews_clause(user_id: uuid.UUID) -> ColumnElement[bool]:
    """The reviews in a user's own queue: those of the workflows they own, and those that
    name them. A review of their workflow that names somebody else is not in it.

    The unfiltered inbox, an unfiltered HITL widget and the inbox's review link use it.
    """
    return own_queue_clause(user_id)


def review_access_clause(user_id: uuid.UUID) -> ColumnElement[bool]:
    """Workflows whose reviews a user may see when they ask for that workflow.

    Every workflow they can open (owned, shared with them or their team, or any as an instance
    administrator), the same reach that lets them run it, since deciding resumes the run. A
    filtered HITL widget and its review sources use it. Who may decide is
    ``review_deciders.decidable_clause``: the same people, unless the step names somebody.
    """
    return workflow_access_clause(user_id)


def _pending_filters(now: datetime) -> tuple:
    return (HITLRequest.status == "pending", HITLRequest.expires_at > now)


async def list_pending_hitl_for_owner(
    db: AsyncSession,
    owner_id: uuid.UUID,
    *,
    limit: int = 100,
    workflow_id: uuid.UUID | None = None,
    node_id: str | None = None,
) -> tuple[int, list[HITLRequest]]:
    """Return the pending-review count and the oldest reviews of the user's queue.

    The count is the full queue. ``limit`` only caps the rows returned for the carousel.
    Without ``workflow_id`` the queue is the user's own workflows. With it, the queue is that
    workflow's reviews (or one step's, with ``node_id``) when the user can open it.
    """
    now = datetime.now(timezone.utc)
    if workflow_id is None:
        filters: tuple = (own_reviews_clause(owner_id), *_pending_filters(now))
    else:
        filters = (
            visible_clause(owner_id),
            HITLRequest.workflow_id == workflow_id,
            *_pending_filters(now),
        )
        if node_id is not None:
            filters = (*filters, HITLRequest.agent_node_id == node_id)
    count_result = await db.execute(
        select(func.count())
        .select_from(HITLRequest)
        .join(Workflow, Workflow.id == HITLRequest.workflow_id)
        .where(*filters)
    )
    total = int(count_result.scalar_one())
    rows_result = await db.execute(
        select(HITLRequest)
        .join(Workflow, Workflow.id == HITLRequest.workflow_id)
        .where(*filters)
        .order_by(HITLRequest.created_at.asc())
        .limit(limit)
    )
    return total, list(rows_result.scalars().all())


async def _count_by_step(db: AsyncSession, *filters: object) -> dict[tuple[uuid.UUID, str], int]:
    result = await db.execute(
        select(HITLRequest.workflow_id, HITLRequest.agent_node_id, func.count())
        .join(Workflow, Workflow.id == HITLRequest.workflow_id)
        .where(*filters)
        .group_by(HITLRequest.workflow_id, HITLRequest.agent_node_id)
    )
    return {(row[0], row[1]): int(row[2]) for row in result.all()}


async def count_pending_by_step(
    db: AsyncSession, owner_id: uuid.UUID
) -> dict[tuple[uuid.UUID, str], int]:
    """The user's own pending reviews counted by ``(workflow_id, node_id)``."""
    now = datetime.now(timezone.utc)
    return await _count_by_step(db, own_reviews_clause(owner_id), *_pending_filters(now))


async def count_pending_in_workflows(
    db: AsyncSession, user_id: uuid.UUID, workflow_ids: Iterable[uuid.UUID]
) -> dict[tuple[uuid.UUID, str], int]:
    """Pending reviews of these workflows by ``(workflow_id, node_id)``, those the user may decide."""
    wanted = list(set(workflow_ids))
    if not wanted:
        return {}
    now = datetime.now(timezone.utc)
    return await _count_by_step(
        db,
        decidable_clause(user_id),
        HITLRequest.workflow_id.in_(wanted),
        *_pending_filters(now),
    )


def _review_source_candidates(user_id: uuid.UUID) -> tuple:
    # Only the node fields that make a step wait can make a workflow a source, so the text
    # match keeps workflows without them out of Python. review_steps has the final say.
    return (
        review_access_clause(user_id),
        Workflow.kind != "dashboard_widget",
        Workflow.kind != TEMPORARY_WORKFLOW_KIND,
        or_(
            cast(Workflow.nodes, Text).like('%"hitlEnabled"%'),
            cast(Workflow.nodes, Text).like('%"slackOperation"%'),
            cast(Workflow.nodes, Text).like(f'%"{APPROVAL_STEP}"%'),
        ),
    )


async def list_review_sources(db: AsyncSession, user_id: uuid.UUID) -> list[ReviewSource]:
    """The workflows a HITL widget of ``user_id`` can show reviews from, by name."""
    result = await db.execute(
        select(Workflow.id, Workflow.name, Workflow.nodes)
        .where(*_review_source_candidates(user_id))
        .order_by(Workflow.name, Workflow.id)
    )
    sources: list[ReviewSource] = []
    for row in result.all():
        steps = review_steps(row.nodes)
        if steps:
            sources.append(
                ReviewSource(workflow_id=row.id, workflow_name=row.name, steps=tuple(steps))
            )
    return sources


async def reachable_review_workflows(
    db: AsyncSession, user_id: uuid.UUID, workflow_ids: Iterable[uuid.UUID]
) -> set[uuid.UUID]:
    """The ids among ``workflow_ids`` with reviews ``user_id`` may see.

    Those they can open, and those with a request that named them: of these they see only the
    requests that name them. Every read of a filtered HITL widget asks this. The filter is stored
    data anyone with write access to the widget can set, so it never stands in for access.
    """
    wanted = list(set(workflow_ids))
    if not wanted:
        return set()
    naming = select(HITLRequest.workflow_id).where(
        HITLRequest.workflow_id.in_(wanted), is_named_clause(user_id)
    )
    result = await db.execute(
        select(Workflow.id).where(
            Workflow.id.in_(wanted), or_(review_access_clause(user_id), Workflow.id.in_(naming))
        )
    )
    return set(result.scalars().all())


async def filter_reachable(db: AsyncSession, user_id: uuid.UUID, value: HitlWidgetFilter) -> bool:
    """Whether ``user_id`` may see the reviews of the filter's workflow."""
    return value.workflow_id in await reachable_review_workflows(db, user_id, [value.workflow_id])


async def ensure_review_source(
    db: AsyncSession, user_id: uuid.UUID, value: HitlWidgetFilter
) -> None:
    """Refuse a new filter unless it names one of the user's review sources and its step."""
    result = await db.execute(
        select(Workflow.nodes).where(
            Workflow.id == value.workflow_id, *_review_source_candidates(user_id)
        )
    )
    row = result.one_or_none()
    step_ids = {step.node_id for step in review_steps(row.nodes)} if row is not None else set()
    if not step_ids or (value.node_id is not None and value.node_id not in step_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=REVIEW_SOURCE_ERROR
        )


async def _hitl_request_where(
    db: AsyncSession, request_id: uuid.UUID, scope: ColumnElement[bool]
) -> HITLRequest:
    result = await db.execute(
        select(HITLRequest)
        .join(Workflow, Workflow.id == HITLRequest.workflow_id)
        .where(HITLRequest.id == request_id, scope)
    )
    hitl_request = result.scalar_one_or_none()
    if hitl_request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review request not found"
        )
    return hitl_request


async def get_owned_hitl_request(
    db: AsyncSession, request_id: uuid.UUID, owner_id: uuid.UUID
) -> HITLRequest:
    """Load a review only when the caller owns its workflow.

    A missing row and a row owned by someone else both 404, so an inbox id
    cannot be used to probe other people's reviews.
    """
    return await _hitl_request_where(db, request_id, own_reviews_clause(owner_id))


async def get_decidable_hitl_request(
    db: AsyncSession, request_id: uuid.UUID, user_id: uuid.UUID
) -> HITLRequest:
    """Load a review the caller may decide: one of a workflow they can open, or that names them.

    A missing row and one they cannot see both 404. A review that names other people is a 403
    that says who decides.
    """
    hitl_request = await _hitl_request_where(db, request_id, visible_clause(user_id))
    await ensure_may_decide(db, hitl_request, user_id)
    return hitl_request


async def get_hitl_request_by_token(db: AsyncSession, token: str) -> HITLRequest | None:
    result = await db.execute(select(HITLRequest).where(HITLRequest.public_token == token))
    return result.scalar_one_or_none()


def _hitl_agent_node(workflow: Workflow) -> tuple[str, str]:
    """The id and label of the agent step that waits for a person."""
    nodes = workflow.nodes if isinstance(workflow.nodes, list) else []
    for node in nodes:
        if not isinstance(node, dict) or node.get("type") != "agent":
            continue
        data = node.get("data") if isinstance(node.get("data"), dict) else {}
        if not data.get("hitlEnabled"):
            continue
        node_id = str(node.get("id") or "").strip()
        if node_id:
            return node_id, str(data.get("label") or "Review")
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="This workflow has no step waiting for a person",
    )


def _close_seeded_review(
    history_entry: ExecutionHistory, hitl_request: HITLRequest, snapshot: dict
) -> None:
    """Finish a planted review from its decision. There is no agent left to resume."""
    if hitl_request.decision == "refuse":
        history_entry.status = "error"
        history_entry.outputs = {"error": hitl_request.refusal_reason or "Refused"}
    else:
        label = str(snapshot.get("paused_node_label") or hitl_request.agent_label)
        text = (hitl_request.edited_text or hitl_request.original_draft_text or "").strip()
        history_entry.status = "success"
        history_entry.outputs = {label: {"text": text}}
    flag_modified(history_entry, "outputs")


async def seed_pending_workflow_review(
    db: AsyncSession,
    workflow: Workflow,
    *,
    owner_id: uuid.UUID,
    summary: str,
    draft_text: str,
    trigger_source: str | None,
    inputs: dict,
) -> tuple[HITLRequest, bool]:
    """Leave one review waiting on `workflow`, without running it.

    A review already waiting is returned as it is, so a second call does not add another.
    The history row is pending, which is what the inbox, the active-run list and a menu
    badge count. `created` is false when an existing review was returned.
    """
    now = datetime.now(timezone.utc)
    existing = (
        await db.execute(
            select(HITLRequest)
            .where(
                HITLRequest.workflow_id == workflow.id,
                HITLRequest.status == "pending",
                HITLRequest.expires_at > now,
            )
            .order_by(HITLRequest.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False

    node_id, label = _hitl_agent_node(workflow)
    expires_at = now + timedelta(hours=HITL_TTL_HOURS)
    history_entry = ExecutionHistory(
        workflow_id=workflow.id,
        inputs=inputs,
        outputs={},
        node_results=[],
        status="pending",
        execution_time_ms=0,
        trigger_source=trigger_source,
        started_at=now,
    )
    db.add(history_entry)
    await db.flush()

    hitl_request = HITLRequest(
        workflow_id=workflow.id,
        execution_history_id=history_entry.id,
        public_token=secrets.token_urlsafe(32),
        workflow_name=workflow.name,
        agent_node_id=node_id,
        agent_label=label,
        summary=summary,
        original_draft_text=draft_text,
        original_agent_output={"text": draft_text},
        resolved_output={},
        execution_snapshot={
            "seeded_review": True,
            "credentials_owner_id": str(owner_id),
            "actor_user_id": str(owner_id),
            "trace_user_id": str(owner_id),
            "trigger_source": trigger_source,
            "paused_node_id": node_id,
            "paused_node_label": label,
        },
        status="pending",
        asked_at=now,
        expires_at=expires_at,
        question=SEEDED_QUESTION.stored(),
    )
    db.add(hitl_request)
    await db.flush()

    review_url = build_review_url(build_default_public_base_url(), hitl_request.public_token)
    pending_payload = {
        "decision": None,
        "summary": summary,
        "draftText": draft_text,
        "reviewUrl": review_url,
        "requestId": str(hitl_request.id),
        "expiresAt": expires_at.isoformat(),
    }
    history_entry.outputs = {label: pending_payload}
    history_entry.node_results = [
        {
            "node_id": node_id,
            "node_label": label,
            "node_type": "agent",
            "status": "pending",
            "output": pending_payload,
            "execution_time_ms": 0,
        }
    ]
    flag_modified(history_entry, "outputs")
    flag_modified(history_entry, "node_results")
    return hitl_request, True


async def resume_hitl_request_in_background(request_id: uuid.UUID) -> None:
    async with async_session_maker() as db:
        result = await db.execute(select(HITLRequest).where(HITLRequest.id == request_id))
        hitl_request = result.scalar_one_or_none()
        if hitl_request is None:
            return
        if hitl_request.status != "resolved" or not hitl_request.decision:
            return

        workflow = await db.get(Workflow, hitl_request.workflow_id)
        history_entry = await db.get(ExecutionHistory, hitl_request.execution_history_id)
        if workflow is None or history_entry is None:
            return
        await unseal_in_place(db, history_entry)

        snapshot = copy.deepcopy(hitl_request.execution_snapshot or {})
        if snapshot.get("seeded_review"):
            # Planted for a demo: there is no paused agent to resume.
            _close_seeded_review(history_entry, hitl_request, snapshot)
            await db.commit()
            return
        credentials_owner_value = snapshot.get("credentials_owner_id")
        trigger_source = snapshot.get("trigger_source")
        effective_trigger_source = trigger_source or history_entry.trigger_source
        is_already_counted = effective_trigger_source not in ("board", "portal")
        has_known_bucket = bool(
            snapshot
            and isinstance(snapshot, dict)
            and (snapshot.get("analytics_bucket_time") or snapshot.get("analytics_bucket_start"))
        )
        try:
            analytics_bucket_time = await resolve_execution_analytics_bucket(
                db,
                workflow_id=workflow.id,
                owner_id=workflow.owner_id,
                candidate_time=hitl_request.created_at,
                snapshot=snapshot,
                history_started_at=history_entry.started_at,
                is_already_counted=is_already_counted,
            )

            if not credentials_owner_value:
                raise ValueError("Missing credentials_owner_id in HITL snapshot")

            credentials_owner_id = uuid.UUID(str(credentials_owner_value))
            trace_user_value = snapshot.get("trace_user_id")
            trace_user_id = uuid.UUID(str(trace_user_value)) if trace_user_value else None
            # Re-derived, never from the snapshot: pre-fix rows can carry a spoofed host.
            public_base_url = build_default_public_base_url()
            resolved_output = build_hitl_resolved_output(hitl_request)
            hitl_request.resolved_output = copy.deepcopy(resolved_output)
            hitl_request.resume_error = None

            from app.api.workflows import (
                _persist_global_variables_from_execution,
                get_credentials_context,
            )
            from app.services.global_variables_service import get_global_variables_context

            credentials_context = await get_credentials_context(db, credentials_owner_id)
            global_variables_context = await get_global_variables_context(db, credentials_owner_id)

            resumed_result = await asyncio.to_thread(
                resume_workflow_execution,
                snapshot=snapshot,
                resolved_output=resolved_output,
                credentials_context=credentials_context,
                global_variables_context=global_variables_context,
                trace_user_id=trace_user_id,
            )

            if resumed_result.status == "pending":
                if isinstance(resumed_result.resume_snapshot, dict):
                    if (
                        "analytics_bucket_time" in snapshot
                        and "analytics_bucket_time" not in resumed_result.resume_snapshot
                    ):
                        resumed_result.resume_snapshot["analytics_bucket_time"] = snapshot[
                            "analytics_bucket_time"
                        ]
                    elif (
                        "analytics_bucket_start" in snapshot
                        and "analytics_bucket_start" not in resumed_result.resume_snapshot
                        and "analytics_bucket_time" not in resumed_result.resume_snapshot
                    ):
                        resumed_result.resume_snapshot["analytics_bucket_start"] = snapshot[
                            "analytics_bucket_start"
                        ]
                    else:
                        resumed_result.resume_snapshot.pop("analytics_bucket_time", None)
                        resumed_result.resume_snapshot.pop("analytics_bucket_start", None)

                from app.services.codex_followup_service import (
                    is_codex_pending_execution,
                    persist_pending_codex_followup_execution,
                )

                if is_codex_pending_execution(resumed_result):
                    await persist_pending_codex_followup_execution(
                        db=db,
                        workflow=workflow,
                        enriched_inputs=history_entry.inputs,
                        execution_result=resumed_result,
                        trigger_source=trigger_source,
                        credentials_owner_id=credentials_owner_id,
                        trace_user_id=trace_user_id,
                        public_base_url=public_base_url,
                        history_entry=history_entry,
                    )
                else:
                    await persist_pending_hitl_execution(
                        db=db,
                        workflow=workflow,
                        enriched_inputs=history_entry.inputs,
                        execution_result=resumed_result,
                        trigger_source=trigger_source,
                        credentials_owner_id=credentials_owner_id,
                        trace_user_id=trace_user_id,
                        public_base_url=public_base_url,
                        history_entry=history_entry,
                    )
                await db.commit()
                return

            if getattr(resumed_result, "allow_downstream_pending", False):
                try:
                    await asyncio.to_thread(resumed_result.join_allow_downstream)
                    if any(
                        isinstance(node_result, dict)
                        and node_result.get("status") == "error"
                        and node_result.get("metadata", {}).get("retry_stage") != "attempt_failed"
                        for node_result in (getattr(resumed_result, "node_results", None) or [])
                    ):
                        resumed_result.status = "error"
                except WorkflowTimeoutError as exc:
                    logger.warning(
                        "HITL resumed run %s allowDownstream timed out: %s", history_entry.id, exc
                    )
                    resumed_result.status = "error"
                    if hasattr(resumed_result, "outputs") and isinstance(
                        resumed_result.outputs, dict
                    ):
                        resumed_result.outputs.setdefault(
                            "error", str(exc) or "Workflow execution timed out"
                        )
                except (WorkflowCancelledError, CancelledError, asyncio.CancelledError):
                    logger.info("HITL resumed run %s allowDownstream cancelled", history_entry.id)
                    resumed_result.status = "cancelled"
                except Exception as exc:
                    logger.exception(
                        "HITL resumed run %s allowDownstream failed unexpectedly", history_entry.id
                    )
                    resumed_result.status = "error"
                    if hasattr(resumed_result, "outputs") and isinstance(
                        resumed_result.outputs, dict
                    ):
                        resumed_result.outputs.setdefault("error", str(exc))

            history_entry.status = resumed_result.status
            history_entry.outputs = _to_json_compatible(resumed_result.outputs)
            history_entry.node_results = _to_json_compatible(resumed_result.node_results)
            history_entry.execution_time_ms = resumed_result.execution_time_ms
            flag_modified(history_entry, "outputs")
            flag_modified(history_entry, "node_results")

            for sub_exec in resumed_result.sub_workflow_executions:
                sub_history = ExecutionHistory(
                    workflow_id=uuid.UUID(str(sub_exec.workflow_id)),
                    inputs=_to_json_compatible(sub_exec.inputs),
                    outputs=_to_json_compatible(sub_exec.outputs),
                    node_results=_to_json_compatible(sub_exec.node_results),
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                    trigger_source=sub_exec.trigger_source,
                )
                db.add(sub_history)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=uuid.UUID(str(sub_exec.workflow_id)),
                    owner_id=None,
                    workflow_name_snapshot=sub_exec.workflow_name or "Sub-workflow",
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                )

            await _persist_global_variables_from_execution(
                db,
                credentials_owner_id,
                snapshot.get("nodes") or [],
                snapshot.get("workflow_cache") or {},
                resumed_result.node_results,
                resumed_result.sub_workflow_executions,
            )
            if analytics_bucket_time is not None:
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=workflow.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status=resumed_result.status,
                    execution_time_ms=resumed_result.execution_time_ms,
                    started_at=analytics_bucket_time,
                    count_execution=not is_already_counted,
                )
            await db.commit()
            await _resume_board_chain(history_entry.id)
        except Exception as exc:
            bucket_to_use = locals().get("analytics_bucket_time")
            if bucket_to_use is None and has_known_bucket:
                raw = snapshot.get("analytics_bucket_time") or snapshot.get(
                    "analytics_bucket_start"
                )
                if isinstance(raw, datetime):
                    bucket_to_use = raw
                elif isinstance(raw, str):
                    try:
                        bucket_to_use = datetime.fromisoformat(raw)
                    except (ValueError, TypeError):
                        bucket_to_use = None
            if bucket_to_use is None and not is_already_counted:
                bucket_to_use = (
                    history_entry.started_at
                    or hitl_request.created_at
                    or datetime.now(timezone.utc)
                )
            hitl_request.resume_error = str(exc)
            history_entry.status = "error"
            history_entry.outputs = {"error": str(exc)}
            history_entry.execution_time_ms = 0
            flag_modified(history_entry, "outputs")
            if bucket_to_use is not None:
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=workflow.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status="error",
                    execution_time_ms=0.0,
                    started_at=bucket_to_use,
                    count_execution=not is_already_counted,
                )
            await db.commit()
            await _resume_board_chain(history_entry.id)
            return


async def _resume_board_chain(execution_history_id: uuid.UUID) -> None:
    """Let a board chain that paused on this execution carry on. No-op for other triggers."""
    from app.services.board_run_service import resume_card_chain

    await resume_card_chain(execution_history_id)


def ensure_hitl_request_is_actionable(hitl_request: HITLRequest) -> None:
    now = datetime.now(timezone.utc)
    if hitl_request.status == "expired" or hitl_request.expires_at < now:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Review link has expired")
    if hitl_request.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Review request has already been resolved",
        )


async def claim_hitl_request_for_decision(
    db: AsyncSession,
    hitl_request: HITLRequest,
    *,
    decision: str,
    edited_text: str | None,
    refusal_reason: str | None,
    original_agent_output: dict | None = None,
    record: dict | None = None,
) -> bool:
    """Atomically claim a pending request for this decision.

    The status/expiry predicates live in the UPDATE itself, so exactly one
    concurrent caller can win; the loser sees rowcount 0 instead of silently
    overwriting the winner and scheduling a second resume. `original_agent_output`
    replaces the stored output in the same statement (a Slack answer rides on it), and
    `record` is who answered, where and with what.
    """
    now = datetime.now(timezone.utc)
    values: dict = {
        "decision": decision,
        "edited_text": edited_text,
        "refusal_reason": refusal_reason,
        "status": "resolved",
        "resolved_at": now,
        "resume_error": None,
        **(record or {}),
    }
    if original_agent_output is not None:
        values["original_agent_output"] = original_agent_output
    result = await db.execute(
        update(HITLRequest)
        .where(
            HITLRequest.id == hitl_request.id,
            HITLRequest.status == "pending",
            HITLRequest.expires_at > now,
        )
        .values(**values)
    )
    return result.rowcount == 1


async def refresh_hitl_request_after_lost_claim(
    db: AsyncSession, hitl_request: HITLRequest
) -> HTTPException:
    """Map a lost claim to the same error a serialized caller would have seen.

    Re-reads only this row (populate_existing) instead of rolling back: the
    shared request session also holds the chat user, credentials, and any
    uncommitted work from earlier tool calls in the same turn, and rolling
    it back would break the rest of the request.
    """
    result = await db.execute(
        select(HITLRequest)
        .where(HITLRequest.id == hitl_request.id)
        .execution_options(populate_existing=True)
    )
    fresh = result.scalar_one_or_none()
    if fresh is None:
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Review request not found"
        )
    now = datetime.now(timezone.utc)
    if fresh.status == "expired" or fresh.expires_at < now:
        return HTTPException(status_code=status.HTTP_410_GONE, detail="Review link has expired")
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Review request has already been resolved",
    )
