"""The sources of a HITL widget where they are read and where they are saved.

The sources are stored data that anyone with write access to the widget can set, so they never
stand in for access. Every read re-checks which of them the viewer may see reviews of: a viewer
who may see none does not see the widget, and the dashboard's owner sees why. Saves from
Settings, AI create and fine-tune, and the canvas refuse a new source the saver cannot open.
Other writers (imports, clones, chat build) are covered by the read check.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DashboardWidget, Workflow
from app.models.dashboard_schemas import HitlWidgetFilterModel, WidgetDataResponse
from app.services.hitl_service import ensure_review_source, reachable_review_workflows
from app.services.hitl_widget_filter import (
    HITL_FILTER_ACCESS_ERROR,
    HitlWidgetFilter,
    ReviewSource,
    added_filters,
    filters_from_payload,
    filters_in_payload,
    has_hitl_chart,
    hitl_widget_filters,
    hitl_widget_layout,
    with_hitl_widget_filters,
    with_hitl_widget_layout,
)
from app.services.workflow_save import WorkflowSnapshot, add_workflow_version

HITL_WIDGET_TYPE = "hitl"
AI_FILTER_ERROR = "The model chose a workflow or step with no reviews to show. Try again."
# The widget a viewer may not see answers as a widget that does not exist.
HIDDEN_WIDGET_DETAIL = "Widget not found"
# The AI is told about at most this many workflows with review steps.
MAX_SOURCES_IN_PROMPT = 40


@dataclass(frozen=True)
class ReviewWidget:
    """What a HITL widget shows, and how."""

    sources: tuple[HitlWidgetFilter, ...]
    layout: str

    @property
    def workflow_ids(self) -> set[uuid.UUID]:
        """The workflows the widget was pointed at; none when it shows every review."""
        return {source.workflow_id for source in self.sources}


def review_widget(widget: DashboardWidget, nodes: object) -> ReviewWidget | None:
    """The settings a widget response carries; None for every other kind of widget."""
    if widget.chart_type != HITL_WIDGET_TYPE:
        return None
    return ReviewWidget(hitl_widget_filters(nodes), hitl_widget_layout(nodes))


async def review_widgets(
    db: AsyncSession, widgets: Sequence[DashboardWidget]
) -> dict[uuid.UUID, ReviewWidget]:
    """The settings of each HITL widget among ``widgets``, by widget id, in one query."""
    widgets_by_workflow: dict[uuid.UUID, list[DashboardWidget]] = {}
    for widget in widgets:
        if widget.chart_type == HITL_WIDGET_TYPE:
            widgets_by_workflow.setdefault(widget.workflow_id, []).append(widget)
    if not widgets_by_workflow:
        return {}
    result = await db.execute(
        select(Workflow.id, Workflow.nodes).where(Workflow.id.in_(list(widgets_by_workflow)))
    )
    found: dict[uuid.UUID, ReviewWidget] = {}
    for row in result.all():
        for widget in widgets_by_workflow.get(row.id, []):
            settings = review_widget(widget, row.nodes)
            if settings is not None:
                found[widget.id] = settings
    return found


async def hidden_hitl_widgets(
    db: AsyncSession,
    widgets: dict[uuid.UUID, ReviewWidget],
    viewer_id: uuid.UUID,
    dashboard_owner_id: uuid.UUID,
) -> set[uuid.UUID]:
    """The HITL widgets the viewer may not see, by widget id.

    A widget whose sources the viewer may not see reviews of is left off their dashboard. The
    dashboard's owner keeps it, with an access error, so they can point it elsewhere.
    """
    chosen = {widget_id: value for widget_id, value in widgets.items() if value.sources}
    if viewer_id == dashboard_owner_id or not chosen:
        return set()
    reachable = await reachable_review_workflows(
        db, viewer_id, set().union(*(value.workflow_ids for value in chosen.values()))
    )
    return {widget_id for widget_id, value in chosen.items() if not value.workflow_ids & reachable}


async def check_hitl_filter_access(
    db: AsyncSession,
    response: WidgetDataResponse,
    viewer_id: uuid.UUID,
    *,
    dashboard_owner: bool,
) -> WidgetDataResponse:
    """A HITL chart with the sources its viewer may see reviews of; without any left, none.

    The dashboard's owner gets an access error in place of the reviews; anyone else gets the
    404 of a widget that does not exist. Neither names the workflow, so a deleted workflow and
    someone else's look the same.
    """
    filters = filters_from_payload(response.payload)
    if not filters:
        return response
    reachable = await reachable_review_workflows(
        db, viewer_id, {value.workflow_id for value in filters}
    )
    kept = [value for value in filters if value.workflow_id in reachable]
    if len(kept) == len(filters):
        return response
    if kept:
        payload = filters_in_payload(response.payload or {}, kept)
        return response.model_copy(update={"payload": payload})
    if not dashboard_owner:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=HIDDEN_WIDGET_DETAIL)
    return response.model_copy(update={"payload": None, "error": HITL_FILTER_ACCESS_ERROR})


async def ensure_saved_filter_allowed(
    db: AsyncSession,
    actor_id: uuid.UUID,
    old_nodes: object,
    new_nodes: object,
    *,
    detail: str | None = None,
) -> None:
    """Refuse a save that points a HITL widget at reviews outside the saver's scope.

    A source that was there before is not checked again, so an editor who cannot see the chosen
    workflow can still save the rest of the widget.
    """
    for value in added_filters(old_nodes, new_nodes):
        try:
            await ensure_review_source(db, actor_id, value)
        except HTTPException as exc:
            if detail is None:
                raise
            raise HTTPException(status_code=exc.status_code, detail=detail) from exc


async def with_review_settings(
    db: AsyncSession,
    nodes: list,
    actor_id: uuid.UUID,
    *,
    sources: Sequence[HitlWidgetFilterModel] | None = None,
    layout: str | None = None,
) -> list:
    """``nodes`` with other sources or another layout; None leaves one as it is.

    A source the actor cannot open is refused.
    """
    changed = nodes
    if sources is not None:
        chosen = tuple(
            dict.fromkeys(
                HitlWidgetFilter(source.workflow_id, (source.node_id or "").strip() or None)
                for source in sources
            )
        )
        if chosen != hitl_widget_filters(nodes):
            changed = with_hitl_widget_filters(changed, chosen)
    if layout is not None and layout != hitl_widget_layout(nodes):
        changed = with_hitl_widget_layout(changed, layout)
    await ensure_saved_filter_allowed(db, actor_id, nodes, changed)
    return changed


async def apply_hitl_settings(
    db: AsyncSession,
    widget: DashboardWidget,
    actor_id: uuid.UUID,
    *,
    sources: Sequence[HitlWidgetFilterModel] | None = None,
    layout: str | None = None,
) -> None:
    """Point a HITL widget at other reviews, or draw it another way; None leaves one as it is.

    The change is a workflow edit like any other: the graph it replaces goes to Edit History.
    """
    if widget.chart_type != HITL_WIDGET_TYPE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only a HITL widget shows reviews from a workflow",
        )
    workflow = (
        await db.execute(select(Workflow).where(Workflow.id == widget.workflow_id))
    ).scalar_one_or_none()
    if workflow is None or not has_hitl_chart(workflow.nodes):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Widget workflow not found"
        )
    nodes = await with_review_settings(db, workflow.nodes, actor_id, sources=sources, layout=layout)
    if nodes is workflow.nodes:
        return
    await add_workflow_version(db, workflow, WorkflowSnapshot.capture(workflow), actor_id)
    workflow.nodes = nodes
    # Only the workflow changed; the widget's updated_at is what makes its card reload.
    widget.updated_at = datetime.now(timezone.utc)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def hitl_sources_context(sources: Sequence[ReviewSource]) -> str:
    """What the AI is told about the workflows a HITL widget can show reviews from."""
    if not sources:
        return (
            "A HITL widget can only show every review: the user has no workflow with a "
            "step that waits for a person. Leave hitlWorkflowId and hitlNodeId out."
        )
    lines = [
        "Review sources a HITL widget can show. When the request names one of these workflows "
        "(or one of its steps), set hitlWorkflowId on the hitl chartOutput to its id, and "
        "hitlNodeId to the step's id for one step. When it names several, set hitlSources "
        "instead of these two. Otherwise leave all three out to show every review. Use only "
        "these ids:"
    ]
    for source in sources[:MAX_SOURCES_IN_PROMPT]:
        steps = "; ".join(
            f"{_one_line(step.label)} (hitlNodeId {step.node_id}, "
            f"{'Slack' if step.kind == 'slack' else step.kind})"
            for step in source.steps
        )
        lines.append(
            f"- {_one_line(source.workflow_name)} (hitlWorkflowId {source.workflow_id}): {steps}"
        )
    return "\n".join(lines)
