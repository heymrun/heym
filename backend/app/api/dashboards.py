"""Dashboards: several per user, shared with users and teams like boards.

Every widget renders from a hidden ``dashboard_widget`` workflow owned by the
dashboard owner, and always runs as that owner, whoever is looking.
"""

import copy
import json
import uuid
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.api.ai_assistant import (
    WORKFLOW_BUILDER_TEMPERATURE,
    _extract_generated_workflow_config,
    _record_chat_workflow_edit_version,
    get_credential_for_user,
)
from app.api.deps import get_client_ip, get_current_user
from app.api.workflows import get_workflow_for_user
from app.db.models import (
    LLM_CREDENTIAL_TYPES,
    Dashboard,
    DashboardShare,
    DashboardTeamShare,
    DashboardWidget,
    Team,
    TeamMember,
    User,
    Workflow,
    WorkflowVersion,
)
from app.db.session import get_db
from app.models.dashboard_schemas import (
    AiPlanRequest,
    AiPlanResponse,
    AiRefineRequest,
    AiWidgetRequest,
    DashboardCreateRequest,
    DashboardResponse,
    DashboardShareRequest,
    DashboardShareResponse,
    DashboardSummaryResponse,
    DashboardTeamShareRequest,
    DashboardTeamShareResponse,
    DashboardUpdateRequest,
    DashboardWidgetResponse,
    DetailPageProposalResponse,
    FileRunSlotRequest,
    FileRunSlotResponse,
    HitlWidgetFilterModel,
    MarkdownTaskToggleRequest,
    MarkdownTaskUpdateRequest,
    WidgetActionRequest,
    WidgetCreateRequest,
    WidgetDataResponse,
    WidgetExampleResponse,
    WidgetProposalResponse,
    WidgetRevertRequest,
    WidgetRunRequest,
    WidgetRunResponse,
    WidgetUpdateRequest,
)
from app.services import file_intake_service
from app.services.acting_user import actor_inputs
from app.services.audit_log import audit
from app.services.count_card_widget import count_card_nodes, countable_value
from app.services.dashboard_access import (
    PERMISSION_OWNER,
    PERMISSION_READ,
    PERMISSION_WRITE,
    dashboard_permission,
    reachable_dashboard_ids,
    shared_dashboard_permissions,
)
from app.services.dashboard_data import (
    compute_widget_data,
    run_html_widget_action,
    run_widget_workflow,
)
from app.services.dashboard_data_context import (
    TableContext,
    TableUnavailableError,
    describe_tables,
    load_table_contexts,
)
from app.services.dashboard_widget_plan import WidgetProposal, plan_dashboard_widgets
from app.services.dashboard_widget_policy import dashboard_widget_blocked_nodes_error
from app.services.data_table_access import get_data_table_with_permission
from app.services.encryption import decrypt_config
from app.services.file_run_widget import FILE_RUN_WIDGET_TYPE, run_widget_payload
from app.services.google_endpoint import llm_base_url
from app.services.hitl_service import build_public_base_url, list_review_sources
from app.services.hitl_widget_service import (
    AI_FILTER_ERROR,
    HITL_WIDGET_TYPE,
    ReviewWidget,
    apply_hitl_settings,
    check_hitl_filter_access,
    ensure_saved_filter_allowed,
    hidden_hitl_widgets,
    hitl_sources_context,
    review_widget,
    review_widgets,
    with_review_settings,
)
from app.services.llm_provider import is_reasoning_model
from app.services.llm_service import execute_llm
from app.services.llm_trace import LLMTraceContext
from app.services.markdown_task_list import (
    has_task_items,
    toggle_task_item,
    update_or_remove_task_item,
)
from app.services.model_router import build_router_for_credential
from app.services.page_params import (
    DEFAULT_RECORD_FORMAT,
    MAX_RECORD_LENGTH,
    is_valid_record,
)
from app.services.result_stream import stream_result
from app.services.streamed_operations import run_ai_operation
from app.services.user_lookup import find_user_by_email
from app.services.widget_actions import WidgetAction, WidgetActionGraph
from app.services.widget_page_record import (
    detail_page_context,
    example_record,
    listing_page_context,
    open_detail_page_context,
    repair_page_record_paths,
)
from app.services.widget_record_data import (
    keep_stored_record_data,
    stored_record_text,
    with_record_text,
    without_record_data,
)
from app.services.widget_title import widget_title
from app.services.workflow_access import revoke_execution_tokens_without_access
from app.services.workflow_dsl_prompt import build_assistant_prompt
from app.services.workflow_inputs import start_input_fields
from app.services.workflow_save import WorkflowSnapshot, add_workflow_version

router = APIRouter()

DEFAULT_DASHBOARD_NAME = "Dashboard"
TABLE_WIDGET_ROW_LIMIT = 500

_AI_WIDGET_SUFFIX = (
    " The initial render MUST end with a chartOutput node that produces the chart. "
    "Choose an appropriate chartType (pie, bar, line, area, table, numeric, gauge, scatter, "
    "proportion, barGauge, gantt, erDiagram, text, html, or hitl) and set "
    "labelField/valueField (or series for multi-series line/area, or xField/yField for scatter, "
    "or min/max for gauge, or text for a markdown message) on the "
    "chartOutput node so it renders the requested metric. When the user only describes example or "
    "sample data, produce the upstream rows with a set node using "
    "$array(dict(key=value, ...), ...) — never use ${...} or bare {...} object literals. "
    "For gantt, upstream rows are tasks with id, label, start and end (ISO dates), optional "
    "progress (0-100) and dependencies (task ids). For erDiagram, dataPath selects an object "
    "with entities [{id,label,fields:[{name,type,key}]}] and relations "
    "[{source,target,sourceField,targetField,cardinality,label}]. key is PK, FK or PK/FK; "
    "cardinality is one-to-one, one-to-many, many-to-one or many-to-many. Build the graph "
    "object with $dict(entities=array(dict(...)), relations=array(dict(...))), not task rows. "
    "For chartType html, put one self-contained HTML document in chartOutput html, with inline "
    "<style> and <script>; its $nodeLabel.field expressions are filled in as in an "
    "htmlOutputMapper node. To show HTML built upstream, leave html empty and set valueField "
    "to the row key that holds it. The widget runs the HTML in a sandboxed frame without "
    "network access. For an interactive card, put heym.action(message, data) in the button's "
    "click handler, connect one edge with sourceHandle action, and handle message/data under "
    "the card node's label. Use a switch on message to route different events and an HTTP node "
    "for requests. Every chartOutput reached from Action must be HTML and terminal. Its HTML "
    "can include controls that send more events to the initial chart's Action branch. "
    "When it matters who acted (who moved a card, who approved), read $actor.userName and "
    "$actor.userEmail in the Action branch, never a name sent in data; in the widget's script "
    "heym.actor.userName and heym.actor.userEmail name the person looking at it. $actor is "
    "null in the initial HTML. "
    "For markdown checklists / task lists, use chartType text and put GFM task list lines "
    "(- [ ] / - [x]) directly in chartOutput text (not only in upstream rows). "
    "For numbered markdown lines (especially descending lists), prefix each line with the "
    "explicit number to display (e.g. 9. Title\\n8. Title); use a loop with total - index "
    "to count down and join lines before chartOutput valueField. "
    "When the user wants pending human reviews on the dashboard, use chartType hitl and no "
    "upstream data nodes. Do not include trigger, "
    "input, error-handler, or RabbitMQ nodes in dashboard widget workflows. "
    "On a detail dashboard, $page.record is the record the page is about: one plain text "
    "value such as V-1002, never an object, so compare a column with $page.record itself "
    "(never $page.record.id). "
    "A dataTable node returns {rows, count}; each row is {id, data, created_at} with the "
    "columns under data, so in a set node group and sum row.data values, not the row itself. "
    "A chartOutput reading those rows directly sees each row's columns at the top level next "
    "to its id: for a table of the rows, connect the dataTable node to a table chartOutput "
    "with dataPath rows and columns set to the table's column names. "
    "Set the workflow's name to the widget's title: one or two words in the language of the "
    "request that say what it shows (for example Open cases), never a sentence, a table or "
    "column name with underscores, or an id. "
    "Answer with the workflow JSON object only, from its opening { to its closing }: no "
    "explanation, no plan, no questions and no markdown fences before or after it."
)
_JSON_ONLY_RETRY = (
    "\n\nYour previous answer had no workflow JSON object in it. Answer again with the "
    "workflow JSON object only: nothing before or after it."
)


async def generate_widget_dsl(
    prompt: str,
    *,
    credential: Any,
    model: str,
    user: User,
    current_workflow: dict[str, Any] | None = None,
    workflow_id: uuid.UUID | None = None,
    node_label: str | None = None,
    session_id: uuid.UUID | str | None = None,
) -> dict[str, Any]:
    """Generate a widget workflow DSL (nodes + edges) ending in a chartOutput node.

    When ``current_workflow`` is provided the model edits that existing widget
    workflow (used by the per-widget AI refine action) instead of building a new one.
    """
    config = decrypt_config(credential.encrypted_config)
    router = build_router_for_credential(
        credential_id=str(credential.id),
        credential_name=credential.name,
        credential_type=credential.type.value,
        config=config,
    )
    api_key = str(config.get("api_key") or "")
    base_url = llm_base_url(credential.type, config)
    system_prompt = build_assistant_prompt(current_workflow, [], getattr(user, "user_rules", None))
    trace_context = LLMTraceContext(
        user_id=user.id,
        credential_id=credential.id,
        workflow_id=workflow_id,
        source="dashboard_widget_ai",
        node_label=node_label
        or ("AI Widget Fine-tune" if current_workflow else "AI Widget Create"),
        session_id=str(session_id) if session_id else None,
    )
    user_message = prompt + _AI_WIDGET_SUFFIX
    # Some models explain around the JSON or answer with prose only; one retry asks for JSON alone.
    for attempt in range(2):
        result = await execute_llm(
            credential_type=credential.type.value,
            api_key=api_key,
            base_url=base_url,
            model=model,
            system_instruction=system_prompt,
            user_message=user_message + (_JSON_ONLY_RETRY if attempt else ""),
            temperature=None if is_reasoning_model(model) else WORKFLOW_BUILDER_TEMPERATURE,
            trace_context=trace_context,
            router=router,
        )
        try:
            dsl = _extract_generated_workflow_config(str(result.get("text") or ""), prompt)
        except ValueError:
            continue
        if isinstance(dsl.get("nodes"), list):
            dsl["nodes"] = repair_page_record_paths(dsl["nodes"])
        return dsl
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail="The model did not answer with a widget workflow. Try again or pick another model.",
    )


async def _detail_page_context(db: AsyncSession, dashboard: Dashboard, user: User) -> str:
    """How table rows open ``dashboard`` as a detail page, told to the model; empty if none do."""
    rows = (
        await db.execute(
            select(
                DashboardWidget.dashboard_id,
                DashboardWidget.link_record_field,
                DashboardWidget.cached_payload,
            ).where(
                DashboardWidget.link_dashboard_id == dashboard.id,
                DashboardWidget.link_record_field.is_not(None),
            )
        )
    ).all()
    readable = await reachable_dashboard_ids(db, {row.dashboard_id for row in rows}, user.id)
    links = [row for row in rows if row.dashboard_id in readable]
    examples = (example_record(row.cached_payload, row.link_record_field) for row in links)
    example = next(
        (value for value in examples if value and is_valid_record(value, dashboard.record_format)),
        None,
    )
    return detail_page_context(list(dict.fromkeys(row.link_record_field for row in links)), example)


async def _refine_page_context(
    db: AsyncSession,
    dashboard: Dashboard,
    user: User,
    page_kind: str | None,
    prompt: str,
) -> str:
    """What a fine-tune is told about the page: a detail page has a record, a listing has none.

    A page some table's rows open is a detail page. Without a table link and without the
    caller saying so, the page is a listing page, unless the request itself names
    ``$page.record``.
    """
    if page_kind == "listing":
        return listing_page_context()
    detail = await _detail_page_context(db, dashboard, user)
    if detail:
        return detail
    if page_kind == "detail":
        return open_detail_page_context()
    return "" if "$page.record" in prompt else listing_page_context()


async def _ensure_own_dashboard(db: AsyncSession, user: User) -> None:
    """Give a user who owns no dashboard the default one, as the tab always did."""
    owned = await db.execute(select(Dashboard.id).where(Dashboard.owner_id == user.id).limit(1))
    if owned.scalar_one_or_none() is None:
        db.add(Dashboard(owner_id=user.id, name=DEFAULT_DASHBOARD_NAME))
        await db.commit()


async def _get_dashboard_for_user(
    db: AsyncSession, dashboard_id: uuid.UUID, user: User, *, write: bool
) -> tuple[Dashboard, str]:
    """A dashboard the caller owns or has been given access to (directly or through a team)."""
    dashboard = (
        await db.execute(select(Dashboard).where(Dashboard.id == dashboard_id))
    ).scalar_one_or_none()
    permission = await dashboard_permission(db, dashboard, user.id) if dashboard else None
    if dashboard is None or permission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    if write and permission == PERMISSION_READ:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Read-only access to this dashboard"
        )
    return dashboard, permission


async def _get_owned_dashboard(db: AsyncSession, dashboard_id: uuid.UUID, user: User) -> Dashboard:
    """Owner-only access: renaming, deleting and sharing."""
    result = await db.execute(
        select(Dashboard).where(Dashboard.id == dashboard_id, Dashboard.owner_id == user.id)
    )
    dashboard = result.scalar_one_or_none()
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    return dashboard


def _dashboard_summary(
    dashboard: Dashboard, owner: User | None, permission: str
) -> DashboardSummaryResponse:
    shared = permission != PERMISSION_OWNER and owner is not None
    return DashboardSummaryResponse(
        id=dashboard.id,
        name=dashboard.name,
        permission=permission,
        owner_name=owner.name if shared else None,
        shared_by=owner.email if shared else None,
        # A dashboard created in this request has no server default loaded yet.
        record_format=dashboard.record_format or DEFAULT_RECORD_FORMAT,
        updated_at=dashboard.updated_at,
    )


async def _revoke_widget_tokens_without_access(db: AsyncSession, dashboard_id: uuid.UUID) -> None:
    """Revoke widget-workflow execution tokens whose minter lost write access.

    Call after the share change has been flushed. Token checks already re-verify
    access on every use; this keeps the stored state honest, as workflow shares do.
    """
    result = await db.execute(
        select(Workflow)
        .join(DashboardWidget, DashboardWidget.workflow_id == Workflow.id)
        .where(DashboardWidget.dashboard_id == dashboard_id)
    )
    for workflow in result.scalars().all():
        await revoke_execution_tokens_without_access(db, workflow)


def _seed_widget_nodes(chart_type: str) -> tuple[list, list]:
    # A HITL widget is an inbox. It does not read upstream rows.
    if chart_type == "hitl":
        chart_id = str(uuid.uuid4())
        return (
            [
                {
                    "id": chart_id,
                    "type": "chartOutput",
                    "position": {"x": 0, "y": 0},
                    "data": {"label": "reviews", "chartType": "hitl"},
                }
            ],
            [],
        )

    # Dashboard widgets have no trigger/input — they start with a data-producing
    # node (a `set` node) that feeds the chartOutput. Replace it with a real data
    # source (http, bigquery, rag, ...) when building the widget.
    src_id = str(uuid.uuid4())
    chart_id = str(uuid.uuid4())
    data_key = (
        "tasks" if chart_type == "gantt" else "graph" if chart_type == "erDiagram" else "rows"
    )
    seed_value = (
        "$dict(entities=array(), relations=array())"
        if chart_type == "erDiagram"
        else "$array()"
        if chart_type == "gantt"
        else ""
    )
    chart_data: dict = {"label": "chart", "chartType": chart_type, "dataPath": data_key}
    if chart_type in ("text", "html"):
        chart_data["valueField"] = chart_type
    elif chart_type == "scatter":
        chart_data["xField"] = "x"
        chart_data["yField"] = "y"
    elif chart_type == "gauge":
        chart_data["valueField"] = "value"
        chart_data["min"] = 0
        chart_data["max"] = 100
    elif chart_type not in ("table", "gantt", "erDiagram"):
        chart_data["labelField"] = "label"
        chart_data["valueField"] = "value"
    nodes = [
        {
            "id": src_id,
            "type": "set",
            "position": {"x": 0, "y": 0},
            "data": {"label": "data", "mappings": [{"key": data_key, "value": seed_value}]},
        },
        {
            "id": chart_id,
            "type": "chartOutput",
            "position": {"x": 320, "y": 0},
            "data": chart_data,
        },
    ]
    edges = [{"id": str(uuid.uuid4()), "source": src_id, "target": chart_id}]
    return nodes, edges


def _data_table_widget_nodes(
    table_id: uuid.UUID, columns: list[str], page_record_column: str | None = None
) -> tuple[list, list]:
    """A table widget's graph: a data table's rows, oldest first, shown in ``columns``.

    With ``page_record_column`` it keeps only the rows whose column equals the detail page's
    ``$page.record``.
    """
    src_id = str(uuid.uuid4())
    chart_id = str(uuid.uuid4())
    source: dict[str, Any] = {
        "label": "tableRows",
        "dataTableId": str(table_id),
        "dataTableOperation": "getAll",
        "dataTableSort": "created_at",
        "dataTableLimit": TABLE_WIDGET_ROW_LIMIT,
    }
    if page_record_column:
        source["dataTableOperation"] = "find"
        source["dataTableFilter"] = json.dumps({page_record_column: "$page.record"})
    nodes = [
        {
            "id": src_id,
            "type": "dataTable",
            "position": {"x": 0, "y": 0},
            "data": source,
        },
        {
            "id": chart_id,
            "type": "chartOutput",
            "position": {"x": 320, "y": 0},
            "data": {
                "label": "chart",
                "chartType": "table",
                "dataPath": "rows",
                "columns": columns,
            },
        },
    ]
    edges = [{"id": str(uuid.uuid4()), "source": src_id, "target": chart_id}]
    return nodes, edges


def _count_card_graph(
    table_id: uuid.UUID, body: WidgetCreateRequest, known: set[str]
) -> tuple[list, list]:
    """A count card's graph, once its column and value check out."""
    column, value = body.count_column or "", body.count_value or ""
    if not column or not value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A count card needs a column and a value",
        )
    if column not in known:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"The data table has no column named {column}",
        )
    if not countable_value(value):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A value with $ before a name cannot be counted",
        )
    return count_card_nodes(table_id, column, value)


async def _table_widget_graph(
    db: AsyncSession,
    table_id: uuid.UUID,
    body: WidgetCreateRequest,
    dashboard: Dashboard,
    user: User,
) -> tuple[list, list]:
    """The graph of a table on a data table's rows, or of a count card, once the table and its
    columns check out."""
    counting = body.count_column is not None or body.count_value is not None
    if body.chart_type != ("text" if counting else "table"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A count card is a text widget"
            if counting
            else "Only a table widget can show a data table's rows directly",
        )
    found = await get_data_table_with_permission(db, table_id, user.id)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found")
    # The widget's workflow runs as the dashboard's owner, so they must be able to read it too.
    if dashboard.owner_id != user.id and (
        await get_data_table_with_permission(db, table_id, dashboard.owner_id) is None
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The dashboard's owner cannot read this data table. Share it with them first.",
        )
    table, _ = found
    known = {"id"} | {
        str(column.get("name")) for column in table.columns or [] if isinstance(column, dict)
    }
    if counting:
        return _count_card_graph(table.id, body, known)
    columns = list(dict.fromkeys(name for name in body.columns if name))
    if not columns:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Choose at least one column for the table",
        )
    record_column = body.page_record_column or None
    unknown = [name for name in [*columns, record_column] if name and name not in known]
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"The data table has no column named {', '.join(unknown)}",
        )
    return _data_table_widget_nodes(table.id, columns, record_column)


def _clone_workflow_graph(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deep-copy a workflow graph while assigning fresh node and edge IDs."""
    node_id_map: dict[str, str] = {}
    cloned_nodes = copy.deepcopy(nodes)
    for node in cloned_nodes:
        old_id = str(node.get("id") or "")
        if not old_id or old_id in node_id_map:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Widget workflow contains invalid node IDs",
            )
        new_id = str(uuid.uuid4())
        node_id_map[old_id] = new_id
        node["id"] = new_id

    cloned_edges = copy.deepcopy(edges)
    for edge in cloned_edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if source not in node_id_map or target not in node_id_map:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Widget workflow contains an edge with an invalid node reference",
            )
        edge["id"] = str(uuid.uuid4())
        edge["source"] = node_id_map[source]
        edge["target"] = node_id_map[target]
    return cloned_nodes, cloned_edges


def _widget_to_response(
    widget: DashboardWidget,
    reachable_links: set[uuid.UUID] | None = None,
    reviews: ReviewWidget | None = None,
) -> DashboardWidgetResponse:
    sources = [
        HitlWidgetFilterModel.model_validate(source)
        for source in (reviews.sources if reviews else ())
    ]
    return DashboardWidgetResponse(
        id=widget.id,
        workflow_id=widget.workflow_id,
        title=widget.title,
        description=widget.description,
        chart_type=widget.chart_type,
        layout=widget.layout,
        cache_ttl_seconds=widget.cache_ttl_seconds,
        position=widget.position,
        link_dashboard_id=widget.link_dashboard_id,
        link_record_field=widget.link_record_field,
        link_label_field=widget.link_label_field,
        link_accessible=widget.link_dashboard_id is not None
        and widget.link_dashboard_id in (reachable_links or set()),
        hitl_filter=sources[0] if sources else None,
        hitl_sources=sources,
        hitl_layout=reviews.layout if reviews else None,
        updated_at=widget.updated_at,
    )


async def _reachable_links(
    db: AsyncSession, widgets: list[DashboardWidget], user: User
) -> set[uuid.UUID]:
    """The row-link targets among ``widgets`` the caller can open."""
    targets = {w.link_dashboard_id for w in widgets if w.link_dashboard_id is not None}
    return await reachable_dashboard_ids(db, targets, user.id)


async def _apply_review_settings(
    db: AsyncSession, widget: DashboardWidget, body: WidgetUpdateRequest, user: User
) -> None:
    """Change which reviews a HITL widget shows and how; what the request leaves out stays."""
    sources = body.hitl_sources
    if sources is None and "hitl_filter" in body.model_fields_set:
        sources = [body.hitl_filter] if body.hitl_filter is not None else []
    if sources is not None or body.hitl_layout is not None:
        await apply_hitl_settings(db, widget, user.id, sources=sources, layout=body.hitl_layout)


async def _apply_row_link(
    db: AsyncSession, widget: DashboardWidget, body: WidgetUpdateRequest, user: User
) -> None:
    """Set or clear a widget's row link; the editor must be able to open the target."""
    if "link_dashboard_id" not in body.model_fields_set:
        return
    if body.link_dashboard_id is None:
        widget.link_dashboard_id = None
        widget.link_record_field = None
        widget.link_label_field = None
        return
    record_field = (body.link_record_field or "").strip()
    if not record_field:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A row link needs the column that holds the record",
        )
    target = (
        await db.execute(select(Dashboard).where(Dashboard.id == body.link_dashboard_id))
    ).scalar_one_or_none()
    if target is None or await dashboard_permission(db, target, user.id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Linked dashboard not found"
        )
    widget.link_dashboard_id = target.id
    widget.link_record_field = record_field
    widget.link_label_field = (body.link_label_field or "").strip() or None


async def _load_widget_for_user(
    db: AsyncSession, widget_id: uuid.UUID, user: User, *, write: bool
) -> tuple[DashboardWidget, Dashboard, str]:
    """A widget on a dashboard the caller can reach, with that dashboard and the caller's access."""
    row = (
        await db.execute(
            select(DashboardWidget, Dashboard)
            .join(Dashboard, DashboardWidget.dashboard_id == Dashboard.id)
            .where(DashboardWidget.id == widget_id)
        )
    ).one_or_none()
    permission = await dashboard_permission(db, row[1], user.id) if row is not None else None
    if row is None or permission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Widget not found")
    if write and permission == PERMISSION_READ:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Read-only access to this dashboard"
        )
    widget, dashboard = row
    return widget, dashboard, permission


async def _delete_widget(db: AsyncSession, widget: DashboardWidget) -> bool:
    """Delete a widget and the hidden workflow that draws it, without committing.

    A run widget's workflow is an ordinary one and stays. Returns whether a workflow was deleted.
    """
    workflow_id = widget.workflow_id
    await db.delete(widget)
    wf_result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    workflow = wf_result.scalar_one_or_none()
    if workflow is None or workflow.kind != "dashboard_widget":
        return False
    await db.delete(workflow)
    return True


def _find_chart_output_node(workflow: Workflow) -> dict[str, Any] | None:
    for node in workflow.nodes or []:
        if isinstance(node, dict) and node.get("type") == "chartOutput":
            return node
    return None


async def _load_widget_workflow(db: AsyncSession, widget: DashboardWidget) -> Workflow:
    wf_result = await db.execute(select(Workflow).where(Workflow.id == widget.workflow_id))
    workflow = wf_result.scalar_one_or_none()
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    return workflow


def _validate_text_task_widget(workflow: Workflow, payload: dict[str, Any]) -> str:
    chart_node = _find_chart_output_node(workflow)
    if chart_node is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Widget workflow has no chartOutput node",
        )

    chart_data = chart_node.get("data") or {}
    if chart_data.get("chartType") != "text":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Checkbox toggling is only supported for text chart widgets",
        )

    displayed_text = payload.get("text")
    if not displayed_text or not str(displayed_text).strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Widget has no markdown text to toggle",
        )
    if not payload.get("text_interactive"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Checkbox toggling is only supported for markdown task lists",
        )
    if not has_task_items(str(displayed_text)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Checkbox toggling is only supported for markdown task lists",
        )
    return str(displayed_text)


def _check_page_record(record: str | None, dashboard: Dashboard) -> None:
    """Refuse a detail page record the dashboard does not accept, as the data endpoint does."""
    if record is not None and not is_valid_record(record, dashboard.record_format):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="This page does not accept that record",
        )


async def _lock_widget_workflow(db: AsyncSession, widget: DashboardWidget) -> Workflow:
    """The widget's workflow, read again and locked until the checkbox edit commits.

    Two quick ticks can reach different instances; the lock makes the second one start
    from what the first one saved instead of overwriting it.
    """
    wf_result = await db.execute(
        select(Workflow)
        .where(Workflow.id == widget.workflow_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    workflow = wf_result.scalar_one_or_none()
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    return workflow


def _displayed_task_text(workflow: Workflow, payload: dict[str, Any], record: str | None) -> str:
    """The checklist the edit starts from, checked like ``_validate_text_task_widget``.

    On a detail page that is the record's saved checklist when it has one, else what the
    page shows, so ticks already saved in ``text`` carry over to the record's first tick.
    """
    if record is not None:
        ticked = stored_record_text(workflow.nodes, record)
        if ticked is not None:
            payload = {**payload, "text": ticked, "text_interactive": True}
    return _validate_text_task_widget(workflow, payload)


async def _apply_markdown_text_to_widget(
    db: AsyncSession,
    widget: DashboardWidget,
    workflow: Workflow,
    run_as_user_id: uuid.UUID,
    updated_text: str,
    record: str | None = None,
) -> WidgetDataResponse:
    if record is not None:
        # A detail page's checklist is that record's: `text` and `valueField` stay as they are.
        workflow.nodes = with_record_text(workflow.nodes, record, updated_text)
        flag_modified(workflow, "nodes")
        await db.commit()
        await db.refresh(widget)
        return await compute_widget_data(db, widget, run_as_user_id, force=True, record=record)
    nodes = list(workflow.nodes or [])
    for index, node in enumerate(nodes):
        if isinstance(node, dict) and node.get("type") == "chartOutput":
            node_data = dict(node.get("data") or {})
            node_data["text"] = updated_text
            node_data.pop("valueField", None)
            nodes[index] = {**node, "data": node_data}
            break
    workflow.nodes = nodes
    flag_modified(workflow, "nodes")
    widget.cached_payload = None
    widget.cached_at = None
    widget.cached_workflow_version = None
    await db.commit()
    await db.refresh(widget)
    return await compute_widget_data(db, widget, run_as_user_id, force=True)


async def _file_run_workflow(
    db: AsyncSession, workflow_id: uuid.UUID | None, dashboard: Dashboard, user: User
) -> Workflow:
    """The workflow a new run widget runs: one the creator and the owner can both run."""
    if workflow_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A run widget needs a workflow",
        )
    workflow = await get_workflow_for_user(db, workflow_id, user.id)
    if workflow is None or workflow.kind != "workflow":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    # Runs and drops happen with the dashboard owner's access, so the owner must reach it too.
    if dashboard.owner_id != user.id and (
        await get_workflow_for_user(db, workflow_id, dashboard.owner_id) is None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The dashboard owner cannot run this workflow",
        )
    return workflow


async def _file_run_widget_data(
    db: AsyncSession, widget: DashboardWidget, dashboard: Dashboard
) -> WidgetDataResponse:
    """A run widget never runs on load: it describes what the workflow takes."""
    workflow = await get_workflow_for_user(db, widget.workflow_id, dashboard.owner_id)
    payload = run_widget_payload(workflow.nodes, workflow.edges) if workflow is not None else None
    return WidgetDataResponse(
        widget_id=widget.id,
        payload=payload,
        cached=False,
        computed_at=None,
        error=None if payload is not None else "This workflow is no longer available",
    )


def _widget_data_for(response: WidgetDataResponse, permission: str) -> WidgetDataResponse:
    # Highlights carry every node's raw output; a viewer was shared the chart, not those.
    if permission == PERMISSION_READ and response.highlight is not None:
        return response.model_copy(update={"highlight": None})
    return response


@router.get("", response_model=list[DashboardSummaryResponse])
async def list_dashboards(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DashboardSummaryResponse]:
    """The caller's own dashboards (in creation order), then the ones shared with them."""
    await _ensure_own_dashboard(db, current_user)
    shared = await shared_dashboard_permissions(db, current_user.id)
    reachable = Dashboard.owner_id == current_user.id
    if shared:
        reachable = or_(reachable, Dashboard.id.in_(list(shared)))
    rows = (
        await db.execute(
            select(Dashboard, User)
            .join(User, Dashboard.owner_id == User.id)
            .where(reachable)
            .order_by(Dashboard.created_at, Dashboard.id)
        )
    ).all()
    summaries = [
        _dashboard_summary(
            dashboard,
            owner,
            PERMISSION_OWNER
            if dashboard.owner_id == current_user.id
            else shared.get(dashboard.id, PERMISSION_READ),
        )
        for dashboard, owner in rows
    ]
    return sorted(summaries, key=lambda summary: summary.permission != PERMISSION_OWNER)


@router.post("", response_model=DashboardSummaryResponse, status_code=status.HTTP_201_CREATED)
async def create_dashboard(
    body: DashboardCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardSummaryResponse:
    dashboard = Dashboard(owner_id=current_user.id, name=body.name)
    db.add(dashboard)
    await db.commit()
    await db.refresh(dashboard)
    audit(
        action="dashboard.create",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
    )
    return _dashboard_summary(dashboard, current_user, PERMISSION_OWNER)


@router.get("/{dashboard_id}", response_model=DashboardResponse)
async def get_dashboard(
    dashboard_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardResponse:
    dashboard, permission = await _get_dashboard_for_user(
        db, dashboard_id, current_user, write=False
    )
    owner = (
        current_user
        if permission == PERMISSION_OWNER
        else (await db.execute(select(User).where(User.id == dashboard.owner_id))).scalar_one()
    )
    result = await db.execute(
        select(DashboardWidget)
        .where(DashboardWidget.dashboard_id == dashboard.id)
        .order_by(DashboardWidget.position)
    )
    widgets = list(result.scalars().all())
    summary = _dashboard_summary(dashboard, owner, permission)
    reviews = await review_widgets(db, widgets)
    hidden = await hidden_hitl_widgets(db, reviews, current_user.id, dashboard.owner_id)
    widgets = [w for w in widgets if w.id not in hidden]
    reachable = await _reachable_links(db, widgets, current_user)
    return DashboardResponse(
        **summary.model_dump(),
        widgets=[_widget_to_response(w, reachable, reviews.get(w.id)) for w in widgets],
    )


@router.patch("/{dashboard_id}", response_model=DashboardSummaryResponse)
async def update_dashboard(
    dashboard_id: uuid.UUID,
    body: DashboardUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardSummaryResponse:
    dashboard = await _get_owned_dashboard(db, dashboard_id, current_user)
    if body.name is not None:
        dashboard.name = body.name
    if body.record_format is not None:
        dashboard.record_format = body.record_format
    await db.commit()
    await db.refresh(dashboard)
    audit(
        action="dashboard.update",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        record_format=dashboard.record_format,
    )
    return _dashboard_summary(dashboard, current_user, PERMISSION_OWNER)


@router.delete("/{dashboard_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dashboard(
    dashboard_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a dashboard with its widgets and their hidden workflows."""
    dashboard = await _get_owned_dashboard(db, dashboard_id, current_user)
    owned_count = (
        await db.execute(
            select(func.count(Dashboard.id)).where(Dashboard.owner_id == current_user.id)
        )
    ).scalar() or 0
    if owned_count <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot delete your only dashboard",
        )
    widget_workflows = (
        (
            await db.execute(
                select(Workflow)
                .join(DashboardWidget, DashboardWidget.workflow_id == Workflow.id)
                .where(
                    DashboardWidget.dashboard_id == dashboard.id,
                    Workflow.kind == "dashboard_widget",
                )
            )
        )
        .scalars()
        .all()
    )
    audit(
        action="dashboard.delete",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        widgets=len(widget_workflows),
    )
    for workflow in widget_workflows:
        await db.delete(workflow)
    await db.delete(dashboard)
    await db.commit()


@router.post(
    "/{dashboard_id}/widgets",
    response_model=DashboardWidgetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_widget(
    dashboard_id: uuid.UUID,
    body: WidgetCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardWidgetResponse:
    dashboard, _ = await _get_dashboard_for_user(db, dashboard_id, current_user, write=True)
    if body.chart_type == FILE_RUN_WIDGET_TYPE:
        workflow = await _file_run_workflow(db, body.workflow_id, dashboard, current_user)
    else:
        if body.data_table_id is not None:
            nodes, edges = await _table_widget_graph(
                db, body.data_table_id, body, dashboard, current_user
            )
        else:
            nodes, edges = _seed_widget_nodes(body.chart_type)
            if body.chart_type == HITL_WIDGET_TYPE:
                nodes = await with_review_settings(
                    db,
                    nodes,
                    current_user.id,
                    sources=body.hitl_sources,
                    layout=body.hitl_layout,
                )
        workflow = Workflow(
            name=body.title,
            description=body.description,
            owner_id=dashboard.owner_id,
            kind="dashboard_widget",
            nodes=nodes,
            edges=edges,
        )
        db.add(workflow)
        await db.flush()
    widget = DashboardWidget(
        dashboard_id=dashboard.id,
        workflow_id=workflow.id,
        title=body.title,
        description=body.description,
        chart_type=body.chart_type,
        layout=body.layout.model_dump(),
        cache_ttl_seconds=body.cache_ttl_seconds,
    )
    db.add(widget)
    await db.commit()
    await db.refresh(widget)
    audit(
        action="dashboard.widget_create",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        widget_id=widget.id,
        widget_title=widget.title,
    )
    return _widget_to_response(widget, reviews=review_widget(widget, workflow.nodes))


@router.post(
    "/widgets/{widget_id}/clone",
    response_model=DashboardWidgetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def clone_widget(
    widget_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardWidgetResponse:
    """Clone a dashboard widget and its private workflow graph."""
    widget, dashboard, _ = await _load_widget_for_user(db, widget_id, current_user, write=True)
    workflow = await _load_widget_workflow(db, widget)
    clone_title = f"{widget.title[:248]} (Copy)"
    if widget.chart_type == FILE_RUN_WIDGET_TYPE:
        # The copy runs the same workflow; there is no widget graph to copy.
        cloned_workflow = workflow
    else:
        cloned_nodes, cloned_edges = _clone_workflow_graph(
            list(workflow.nodes or []), list(workflow.edges or [])
        )
        cloned_workflow = Workflow(
            name=clone_title,
            description=workflow.description,
            owner_id=dashboard.owner_id,
            kind="dashboard_widget",
            nodes=cloned_nodes,
            edges=cloned_edges,
        )
        db.add(cloned_workflow)
        await db.flush()

    layout = copy.deepcopy(widget.layout or {"x": 0, "y": 0, "w": 4, "h": 4})
    layout["y"] = int(layout.get("y", 0)) + int(layout.get("h", 4))
    cloned_widget = DashboardWidget(
        dashboard_id=widget.dashboard_id,
        workflow_id=cloned_workflow.id,
        title=clone_title,
        description=widget.description,
        chart_type=widget.chart_type,
        layout=layout,
        cache_ttl_seconds=widget.cache_ttl_seconds,
        position=widget.position + 1,
        link_dashboard_id=widget.link_dashboard_id,
        link_record_field=widget.link_record_field,
        link_label_field=widget.link_label_field,
    )
    db.add(cloned_widget)
    await db.commit()
    await db.refresh(cloned_widget)
    audit(
        action="dashboard.widget_create",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        widget_id=cloned_widget.id,
        widget_title=cloned_widget.title,
        cloned_from=widget.id,
    )
    return _widget_to_response(
        cloned_widget,
        await _reachable_links(db, [cloned_widget], current_user),
        review_widget(cloned_widget, cloned_workflow.nodes),
    )


@router.patch("/widgets/{widget_id}", response_model=DashboardWidgetResponse)
async def update_widget(
    widget_id: uuid.UUID,
    body: WidgetUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardWidgetResponse:
    widget, _, _ = await _load_widget_for_user(db, widget_id, current_user, write=True)
    sync_title = body.title is not None and body.title != widget.title
    description_sent = "description" in body.model_fields_set
    sync_description = description_sent and body.description != widget.description
    if body.title is not None:
        widget.title = body.title
    if description_sent:
        widget.description = body.description
    if body.chart_type is not None:
        widget.chart_type = body.chart_type
    if body.layout is not None:
        widget.layout = body.layout.model_dump()
    if body.cache_ttl_seconds is not None:
        widget.cache_ttl_seconds = body.cache_ttl_seconds
    await _apply_row_link(db, widget, body, current_user)
    await _apply_review_settings(db, widget, body, current_user)

    # Propagate title/description onto the widget's hidden workflow so the canvas reflects them.
    # A run widget points at a real workflow, so never overwrite that workflow's description.
    if sync_title or sync_description:
        wf_result = await db.execute(select(Workflow).where(Workflow.id == widget.workflow_id))
        workflow = wf_result.scalar_one_or_none()
        if workflow is not None:
            if sync_title:
                workflow.name = widget.title
            if sync_description and workflow.kind == "dashboard_widget":
                workflow.description = widget.description

    await db.commit()
    await db.refresh(widget)
    reviews = await review_widgets(db, [widget])
    return _widget_to_response(
        widget, await _reachable_links(db, [widget], current_user), reviews.get(widget.id)
    )


@router.delete("/widgets/{widget_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_widget(
    widget_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    widget, dashboard, _ = await _load_widget_for_user(db, widget_id, current_user, write=True)
    audit(
        action="dashboard.widget_delete",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        widget_id=widget.id,
        widget_title=widget.title,
    )
    await _delete_widget(db, widget)
    await db.commit()


@router.get("/widgets/{widget_id}/data", response_model=WidgetDataResponse)
async def get_widget_data(
    widget_id: uuid.UUID,
    force: bool = Query(default=False),
    record: str | None = Query(default=None, max_length=MAX_RECORD_LENGTH),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WidgetDataResponse:
    """The widget's chart; ``record`` is the detail page's ``?record=`` value."""
    widget, dashboard, permission = await _load_widget_for_user(
        db, widget_id, current_user, write=False
    )
    if widget.chart_type == FILE_RUN_WIDGET_TYPE:
        return await _file_run_widget_data(db, widget, dashboard)
    # The record comes from a URL: check it before any workflow sees it.
    if record is not None and not is_valid_record(record, dashboard.record_format):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="This page does not accept that record",
        )
    response = await compute_widget_data(db, widget, dashboard.owner_id, force=force, record=record)
    # The chart is computed as the owner; whose reviews a HITL widget may show is the viewer's.
    response = await check_hitl_filter_access(
        db, response, current_user.id, dashboard_owner=dashboard.owner_id == current_user.id
    )
    return _widget_data_for(response, permission)


@router.post("/widgets/{widget_id}/action", response_model=WidgetDataResponse)
async def widget_action(
    widget_id: uuid.UUID,
    body: WidgetActionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WidgetDataResponse:
    """Run a saved HTML widget's Action branch with the viewer's message and JSON data."""
    widget, dashboard, _ = await _load_widget_for_user(db, widget_id, current_user, write=False)
    if body.record is not None and not is_valid_record(body.record, dashboard.record_format):
        raise HTTPException(status_code=422, detail="This page does not accept that record")
    workflow = await get_workflow_for_user(db, widget.workflow_id, dashboard.owner_id)
    if workflow is None or widget.chart_type == FILE_RUN_WIDGET_TYPE:
        raise HTTPException(status_code=404, detail="HTML widget action not found")
    if blocked := dashboard_widget_blocked_nodes_error(workflow.nodes):
        raise HTTPException(status_code=422, detail=blocked)
    nodes, _ = WidgetActionGraph(workflow.nodes or [], workflow.edges or []).branch(body.node_id)
    if not nodes:
        raise HTTPException(status_code=404, detail="HTML widget action not found")
    if any(
        node.get("type") == "chartOutput" and (node.get("data") or {}).get("chartType") != "html"
        for node in nodes
    ):
        raise HTTPException(status_code=422, detail="Action results must use the HTML chart type.")
    return await run_html_widget_action(
        db,
        widget,
        workflow,
        dashboard.owner_id,
        WidgetAction(body.node_id, body.message, body.data),
        body.record,
        current_user,
    )


@router.post("/widgets/{widget_id}/run", response_model=WidgetRunResponse)
async def run_widget(
    widget_id: uuid.UUID,
    body: WidgetRunRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WidgetRunResponse | StreamingResponse:
    """Run a run widget's workflow with the values of its start fields, or with none.

    Anyone who can open the dashboard may run it, as anyone may drop a file on a file
    widget: access to the workflow is the dashboard owner's, and the run is the owner's.
    Values for fields the workflow does not have are dropped.
    """
    widget, dashboard, _ = await _load_widget_for_user(db, widget_id, current_user, write=False)
    if widget.chart_type != FILE_RUN_WIDGET_TYPE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This widget does not run a workflow"
        )
    workflow = await get_workflow_for_user(db, widget.workflow_id, dashboard.owner_id)
    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="This workflow is no longer available"
        )
    if file_intake_service.find_file_upload_trigger(workflow.nodes or []) is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This widget takes a file"
        )
    fields = {field["key"] for field in start_input_fields(workflow.nodes, workflow.edges)}
    values = {key: value for key, value in body.inputs.items() if key in fields}
    run_inputs = {"headers": {}, "query": {}, "body": values, **actor_inputs(current_user)}
    if "text/event-stream" in request.headers.get("accept", ""):
        from app.db.session import async_session_maker

        owner_id = dashboard.owner_id
        await db.commit()

        async def detached_run() -> WidgetRunResponse:
            async with async_session_maker() as run_db:
                result, history_entry = await run_widget_workflow(
                    run_db, workflow, owner_id, run_inputs
                )
                return WidgetRunResponse(
                    run_id=history_entry.id if history_entry is not None else None,
                    status=str(result.status),
                    output=result.outputs
                    if isinstance(result.outputs, dict)
                    else {"result": result.outputs},
                )

        return stream_result(detached_run())
    result, history_entry = await run_widget_workflow(db, workflow, dashboard.owner_id, run_inputs)
    return WidgetRunResponse(
        run_id=history_entry.id if history_entry is not None else None,
        status=str(result.status),
        output=result.outputs if isinstance(result.outputs, dict) else {"result": result.outputs},
    )


@router.post("/widgets/{widget_id}/file-slot", response_model=FileRunSlotResponse)
async def create_file_run_slot(
    widget_id: uuid.UUID,
    request: Request,
    body: Annotated[FileRunSlotRequest | None, Body()] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileRunSlotResponse:
    """Mint a single-use upload link for one drop on a file-run widget.

    Anyone who can open the dashboard may drop a file, as anyone may refresh a chart:
    access to the workflow is the dashboard owner's. The upload itself goes to the
    file intake path in the link, which runs the workflow on the main instance. Values for
    the workflow's text input fields travel on the slot, so the public upload cannot set them.
    """
    widget, dashboard, _ = await _load_widget_for_user(db, widget_id, current_user, write=False)
    if widget.chart_type != FILE_RUN_WIDGET_TYPE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This widget does not take files"
        )
    workflow = await get_workflow_for_user(db, widget.workflow_id, dashboard.owner_id)
    node = (
        file_intake_service.find_file_upload_trigger(workflow.nodes or [])
        if workflow is not None
        else None
    )
    if workflow is None or node is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="This workflow no longer takes a file"
        )
    fields = {field["key"] for field in start_input_fields(workflow.nodes, workflow.edges)}
    values = {key: value for key, value in (body.inputs if body else {}).items() if key in fields}
    slot, token = await file_intake_service.mint_slot(
        db,
        workflow_id=workflow.id,
        node=node,
        created_by_user_id=current_user.id,
        mint_source="dashboard",
        initial_inputs=values,
    )
    await file_intake_service.write_audit(
        db,
        event="minted",
        slot_id=slot.id,
        workflow_id=workflow.id,
        client_ip=get_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    payload = file_intake_service.build_mint_payload(
        base_url=build_public_base_url(request),
        token=token,
        expires_at_iso=slot.expires_at.isoformat(),
        max_size_bytes=slot.max_size_bytes,
        allowed_mime=slot.allowed_mime,
        slot_id=str(slot.id),
    )
    return FileRunSlotResponse(
        upload_url=payload["upload_url"],
        expires_at=payload["expires_at"],
        max_size_mb=payload["max_size_mb"],
        allowed_types=payload["allowed_types"],
        slot_id=payload["slot_id"],
    )


@router.patch("/widgets/{widget_id}/markdown-task-toggle", response_model=WidgetDataResponse)
async def toggle_markdown_task(
    widget_id: uuid.UUID,
    body: MarkdownTaskToggleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WidgetDataResponse:
    widget, dashboard, _ = await _load_widget_for_user(db, widget_id, current_user, write=True)
    _check_page_record(body.record, dashboard)

    current = await compute_widget_data(
        db, widget, dashboard.owner_id, force=False, record=body.record
    )
    workflow = await _lock_widget_workflow(db, widget)
    displayed_text = _displayed_task_text(workflow, current.payload or {}, body.record)

    try:
        updated_text = toggle_task_item(displayed_text, body.line_index)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return await _apply_markdown_text_to_widget(
        db, widget, workflow, dashboard.owner_id, updated_text, body.record
    )


@router.patch("/widgets/{widget_id}/markdown-task-update", response_model=WidgetDataResponse)
async def update_markdown_task(
    widget_id: uuid.UUID,
    body: MarkdownTaskUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WidgetDataResponse:
    widget, dashboard, _ = await _load_widget_for_user(db, widget_id, current_user, write=True)
    _check_page_record(body.record, dashboard)

    current = await compute_widget_data(
        db, widget, dashboard.owner_id, force=False, record=body.record
    )
    workflow = await _lock_widget_workflow(db, widget)
    displayed_text = _displayed_task_text(workflow, current.payload or {}, body.record)

    try:
        updated_text = update_or_remove_task_item(displayed_text, body.line_index, body.text)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return await _apply_markdown_text_to_widget(
        db, widget, workflow, dashboard.owner_id, updated_text, body.record
    )


async def _table_contexts(
    db: AsyncSession, table_ids: list[uuid.UUID], user_id: uuid.UUID, *, for_owner: bool = False
) -> list[TableContext]:
    """The data tables an AI widget request names, as `user_id` reads them."""
    if not table_ids:
        return []
    try:
        return await load_table_contexts(db, table_ids, user_id)
    except TableUnavailableError as exc:
        if for_owner:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The dashboard's owner cannot read this data table. Share it with them first.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Data table not found"
        ) from exc


@router.post("/ai-plan", response_model=AiPlanResponse)
async def ai_plan_widgets(
    body: AiPlanRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AiPlanResponse | StreamingResponse:
    """Propose the widgets for a page described in a sentence or two.

    Nothing is saved: the client shows the proposals, and builds the chosen ones with
    ``ai-generate``, passing the same ``session_id``. With ``Accept: text/event-stream`` the
    answer is a heartbeat stream (``run_ai_operation``).
    """

    async def plan(session: AsyncSession, user: User) -> AiPlanResponse:
        credential = await get_credential_for_user(body.credential_id, user, session)
        if credential is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found"
            )
        if credential.type not in LLM_CREDENTIAL_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
            )
        tables = await _table_contexts(session, body.data_table_ids, user.id)
        proposals = await plan_dashboard_widgets(
            body.description,
            credential=credential,
            model=body.model,
            user=user,
            session_id=body.session_id,
            data_context=describe_tables(tables, with_data=True),
        )
        if not proposals:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The model proposed no widgets. Describe the page in other words.",
            )
        return AiPlanResponse(widgets=[_proposal_response(p) for p in proposals])

    return await run_ai_operation(request, db, current_user, plan)


def _proposal_response(proposal: WidgetProposal) -> WidgetProposalResponse:
    """A planned widget as the API returns it, with its detail page's widgets."""
    example = proposal.example
    detail = proposal.detail
    return WidgetProposalResponse(
        title=proposal.title,
        chart_type=proposal.chart_type,
        prompt=proposal.prompt,
        example=(WidgetExampleResponse(**asdict(example)) if example else None),
        detail=(
            DetailPageProposalResponse(
                title=detail.title,
                record_field=detail.record_field,
                label_field=detail.label_field,
                widgets=[_proposal_response(widget) for widget in detail.widgets],
            )
            if detail
            else None
        ),
    )


async def widget_create_prompt(
    db: AsyncSession,
    dashboard: Dashboard,
    user: User,
    prompt: str,
    data_table_ids: list[uuid.UUID],
) -> str:
    """What the model is told to build a new widget: the request and the page's context.

    Raises HTTPException when a named data table is out of the caller's or the owner's reach.
    """
    # The widget's workflow runs as the dashboard's owner, so they must be able to read it too.
    tables = await _table_contexts(db, data_table_ids, user.id)
    if dashboard.owner_id != user.id:
        await _table_contexts(db, data_table_ids, dashboard.owner_id, for_owner=True)
    context = describe_tables(tables, with_data=False)
    detail = await _detail_page_context(db, dashboard, user)
    # A HITL widget shows every review unless the request names a workflow it can show.
    review_sources = await list_review_sources(db, user.id)
    sources = hitl_sources_context(review_sources) if review_sources else ""
    return "\n\n".join(part for part in (prompt, detail, context, sources) if part)


async def checked_widget_chart(
    db: AsyncSession, user: User, old_nodes: list[Any], nodes: list[Any], edges: list[Any]
) -> dict[str, Any]:
    """The chartOutput node of a generated widget graph, once the graph may be saved.

    Raises HTTPException for blocked nodes, a graph without a chartOutput node, or a saved
    HITL filter the user cannot use.
    """
    blocked_error = dashboard_widget_blocked_nodes_error(nodes)
    if blocked_error is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=blocked_error,
        )
    chart = WidgetActionGraph(nodes, edges).render_chart()
    if chart is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="AI did not produce a chartOutput node",
        )
    await ensure_saved_filter_allowed(db, user.id, old_nodes, nodes, detail=AI_FILTER_ERROR)
    return chart


async def save_generated_widget(
    db: AsyncSession,
    dashboard: Dashboard,
    user: User,
    dsl: dict[str, Any],
    *,
    prompt: str,
    title: str | None = None,
    layout: dict[str, Any] | None = None,
    position: int | None = None,
) -> DashboardWidget:
    """Put a generated widget graph on ``dashboard`` as a new chart widget, and audit it.

    Raises HTTPException when the graph cannot be a widget.
    """
    nodes = dsl.get("nodes", [])
    edges = dsl.get("edges", [])
    chart_node = await checked_widget_chart(db, user, [], nodes, edges)
    chart_type = (chart_node.get("data") or {}).get("chartType", "bar")
    name = widget_title(title, dsl.get("name"), prompt)
    description = dsl.get("description") or None
    workflow = Workflow(
        name=name,
        description=description,
        owner_id=dashboard.owner_id,
        kind="dashboard_widget",
        nodes=nodes,
        edges=edges,
    )
    db.add(workflow)
    await db.flush()
    widget = DashboardWidget(
        dashboard_id=dashboard.id,
        workflow_id=workflow.id,
        title=name,
        description=description,
        chart_type=chart_type,
        layout=layout or {"x": 0, "y": 0, "w": 4, "h": 4},
        cache_ttl_seconds=300,
    )
    if position is not None:
        widget.position = position
    db.add(widget)
    await db.commit()
    await db.refresh(widget)
    audit(
        action="dashboard.widget_create",
        actor=user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        widget_id=widget.id,
        widget_title=widget.title,
    )
    return widget


def ensure_llm_credential(credential: Any) -> None:
    """Raises HTTPException unless ``credential`` exists and is an LLM credential."""
    if credential is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )


@router.post(
    "/{dashboard_id}/widgets/ai-generate",
    response_model=DashboardWidgetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ai_generate_widget(
    dashboard_id: uuid.UUID,
    body: AiWidgetRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardWidgetResponse | StreamingResponse:
    """Build a new widget from a request. ``Accept: text/event-stream``: ``run_ai_operation``."""

    async def generate(session: AsyncSession, user: User) -> DashboardWidgetResponse:
        dashboard, _ = await _get_dashboard_for_user(session, dashboard_id, user, write=True)
        credential = await get_credential_for_user(body.credential_id, user, session)
        ensure_llm_credential(credential)
        prompt = await widget_create_prompt(
            session, dashboard, user, body.prompt, body.data_table_ids
        )
        dsl = await generate_widget_dsl(
            prompt,
            credential=credential,
            model=body.model,
            user=user,
            node_label="AI Widget Create",
            session_id=body.session_id,
        )
        widget = await save_generated_widget(session, dashboard, user, dsl, prompt=body.prompt)
        return _widget_to_response(widget, reviews=review_widget(widget, dsl.get("nodes")))

    return await run_ai_operation(request, db, current_user, generate)


def ensure_refinable(widget: DashboardWidget) -> None:
    """Raises HTTPException for a widget an AI fine-tune cannot change."""
    if widget.chart_type == FILE_RUN_WIDGET_TYPE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A file-run widget runs an existing workflow; change it in the editor",
        )


def widget_workflow_snapshot(workflow: Workflow) -> dict[str, Any]:
    """The widget graph a fine-tune edits, as the model reads it."""
    return {
        "name": workflow.name,
        "description": workflow.description,
        "nodes": without_record_data(workflow.nodes),
        "edges": workflow.edges,
    }


async def widget_refine_prompt(
    db: AsyncSession,
    widget: DashboardWidget,
    dashboard: Dashboard,
    user: User,
    prompt: str,
    data_table_ids: list[uuid.UUID],
    page_kind: str | None,
) -> str:
    """What the model is told to change a widget: the request and the page's context.

    Raises HTTPException when a named data table is out of the caller's or the owner's reach.
    """
    tables = await _table_contexts(db, data_table_ids, user.id)
    if dashboard.owner_id != user.id:
        await _table_contexts(db, data_table_ids, dashboard.owner_id, for_owner=True)
    context = describe_tables(tables, with_data=True)
    detail = await _refine_page_context(db, dashboard, user, page_kind, prompt)
    sources = (
        hitl_sources_context(await list_review_sources(db, user.id))
        if widget.chart_type == HITL_WIDGET_TYPE
        else ""
    )
    return "\n\n".join(part for part in (prompt, detail, context, sources) if part)


async def apply_refined_widget(
    db: AsyncSession,
    widget: DashboardWidget,
    workflow: Workflow,
    user: User,
    dsl: dict[str, Any],
    *,
    snapshot: bool = True,
) -> int | None:
    """Replace a widget's graph with a fine-tuned one; returns the Edit History version.

    The pre-edit graph is stored first, so the fine-tune can be reverted. A caller that
    already stored the graph from before the same edit passes ``snapshot=False``: nothing
    is stored and None comes back, so the earlier snapshot stays the newest one and still
    reverts the whole edit. Raises HTTPException when the new graph cannot be a widget.
    """
    nodes = dsl.get("nodes", [])
    edges = dsl.get("edges", [])
    chart_node = await checked_widget_chart(db, user, workflow.nodes or [], nodes, edges)

    previous_version: int | None = None
    if snapshot:
        # Snapshot the pre-edit workflow so the AI fine-tune shows up in Edit History.
        previous_version = await _record_chat_workflow_edit_version(
            db=db,
            workflow=workflow,
            user_id=user.id,
            old_nodes=workflow.nodes or [],
            old_edges=workflow.edges or [],
        )

    workflow.nodes = keep_stored_record_data(nodes, workflow.nodes)
    workflow.edges = edges
    widget.chart_type = (chart_node.get("data") or {}).get("chartType", widget.chart_type)
    # Invalidate the widget cache so the next load recomputes with the new workflow.
    widget.cached_payload = None
    widget.cached_at = None
    widget.cached_workflow_version = None
    await db.commit()
    await db.refresh(widget)
    return previous_version if isinstance(previous_version, int) else None


@router.post("/widgets/{widget_id}/ai-refine", response_model=DashboardWidgetResponse)
async def ai_refine_widget(
    widget_id: uuid.UUID,
    body: AiRefineRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardWidgetResponse | StreamingResponse:
    """Change a widget's graph from a request. ``Accept: text/event-stream``: ``run_ai_operation``."""

    async def refine(session: AsyncSession, user: User) -> DashboardWidgetResponse:
        widget, dashboard, _ = await _load_widget_for_user(session, widget_id, user, write=True)
        ensure_refinable(widget)
        credential = await get_credential_for_user(body.credential_id, user, session)
        ensure_llm_credential(credential)

        wf_result = await session.execute(select(Workflow).where(Workflow.id == widget.workflow_id))
        workflow = wf_result.scalar_one_or_none()
        if workflow is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Widget workflow not found"
            )

        prompt = await widget_refine_prompt(
            session, widget, dashboard, user, body.prompt, body.data_table_ids, body.page_kind
        )
        dsl = await generate_widget_dsl(
            prompt,
            credential=credential,
            model=body.model,
            user=user,
            current_workflow=widget_workflow_snapshot(workflow),
            workflow_id=widget.workflow_id,
            node_label="AI Widget Fine-tune",
        )
        previous_version = await apply_refined_widget(session, widget, workflow, user, dsl)
        response = _widget_to_response(widget, reviews=review_widget(widget, dsl.get("nodes", [])))
        if previous_version is not None:
            response.previous_version_number = previous_version
        return response

    return await run_ai_operation(request, db, current_user, refine)


@router.post("/widgets/{widget_id}/revert", response_model=DashboardWidgetResponse)
async def revert_widget(
    widget_id: uuid.UUID,
    body: WidgetRevertRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardWidgetResponse:
    """Undo an AI fine-tune: restore the workflow snapshot it stored before it ran.

    Only the newest snapshot can be restored, so a revert never overwrites a change made
    after the fine-tune. What it replaces is stored as the next snapshot, so Edit History
    keeps it.
    """
    widget, dashboard, _ = await _load_widget_for_user(db, widget_id, current_user, write=True)
    if widget.chart_type == FILE_RUN_WIDGET_TYPE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A file-run widget runs an existing workflow; change it in the editor",
        )
    workflow = await _load_widget_workflow(db, widget)
    version = (
        await db.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == workflow.id,
                WorkflowVersion.version_number == body.version_number,
            )
        )
    ).scalar_one_or_none()
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    newest = (
        await db.execute(
            select(func.max(WorkflowVersion.version_number)).where(
                WorkflowVersion.workflow_id == workflow.id
            )
        )
    ).scalar()
    if newest != version.version_number:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This widget changed after that edit, so it can no longer be reverted",
        )
    nodes = copy.deepcopy(version.nodes or [])
    edges = copy.deepcopy(version.edges or [])
    blocked_error = dashboard_widget_blocked_nodes_error(nodes)
    if blocked_error is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=blocked_error)
    chart = WidgetActionGraph(nodes, edges).render_chart()

    await add_workflow_version(db, workflow, WorkflowSnapshot.capture(workflow), current_user.id)
    workflow.nodes = keep_stored_record_data(nodes, workflow.nodes)
    workflow.edges = edges
    if chart is not None:
        widget.chart_type = (chart.get("data") or {}).get("chartType", widget.chart_type)
    widget.cached_payload = None
    widget.cached_at = None
    widget.cached_workflow_version = None
    await db.commit()
    await db.refresh(widget)
    audit(
        action="dashboard.widget_revert",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        widget_id=widget.id,
        widget_title=widget.title,
        version_number=version.version_number,
    )
    return _widget_to_response(widget, reviews=review_widget(widget, nodes))


# ─── Sharing ────────────────────────────────────────────────────────────────────────


@router.get("/{dashboard_id}/shares", response_model=list[DashboardShareResponse])
async def list_dashboard_shares(
    dashboard_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DashboardShareResponse]:
    dashboard = await _get_owned_dashboard(db, dashboard_id, current_user)
    result = await db.execute(
        select(DashboardShare, User)
        .join(User, DashboardShare.user_id == User.id)
        .where(DashboardShare.dashboard_id == dashboard.id)
        .order_by(DashboardShare.created_at)
    )
    return [
        DashboardShareResponse(
            id=share.id,
            user_id=user.id,
            email=user.email,
            name=user.name,
            permission=share.permission,
            shared_at=share.created_at,
        )
        for share, user in result.all()
    ]


@router.post("/{dashboard_id}/shares", response_model=DashboardShareResponse)
async def create_dashboard_share(
    dashboard_id: uuid.UUID,
    body: DashboardShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardShareResponse:
    """Share with a user, or change the permission of an existing share."""
    dashboard = await _get_owned_dashboard(db, dashboard_id, current_user)
    target = await find_user_by_email(db, body.email)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot share with yourself"
        )
    share = (
        await db.execute(
            select(DashboardShare).where(
                DashboardShare.dashboard_id == dashboard.id, DashboardShare.user_id == target.id
            )
        )
    ).scalar_one_or_none()
    downgraded = share is not None and share.permission == PERMISSION_WRITE
    if share is None:
        share = DashboardShare(dashboard_id=dashboard.id, user_id=target.id)
        db.add(share)
    share.permission = body.permission
    await db.flush()
    if downgraded and body.permission == PERMISSION_READ:
        await _revoke_widget_tokens_without_access(db, dashboard.id)
    await db.commit()
    await db.refresh(share)
    audit(
        action="dashboard.share_add",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        grantee_id=target.id,
        grantee_email=target.email,
        permission=share.permission,
    )
    return DashboardShareResponse(
        id=share.id,
        user_id=target.id,
        email=target.email,
        name=target.name,
        permission=share.permission,
        shared_at=share.created_at,
    )


@router.delete("/{dashboard_id}/shares/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dashboard_share(
    dashboard_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    dashboard = await _get_owned_dashboard(db, dashboard_id, current_user)
    share = (
        await db.execute(
            select(DashboardShare).where(
                DashboardShare.dashboard_id == dashboard.id, DashboardShare.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Share not found")
    audit(
        action="dashboard.share_remove",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        grantee_id=user_id,
    )
    await db.delete(share)
    await db.flush()
    await _revoke_widget_tokens_without_access(db, dashboard.id)
    await db.commit()


@router.get("/{dashboard_id}/team-shares", response_model=list[DashboardTeamShareResponse])
async def list_dashboard_team_shares(
    dashboard_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DashboardTeamShareResponse]:
    dashboard = await _get_owned_dashboard(db, dashboard_id, current_user)
    result = await db.execute(
        select(DashboardTeamShare, Team)
        .join(Team, DashboardTeamShare.team_id == Team.id)
        .where(DashboardTeamShare.dashboard_id == dashboard.id)
        .order_by(DashboardTeamShare.created_at)
    )
    return [
        DashboardTeamShareResponse(
            id=share.id,
            team_id=team.id,
            team_name=team.name,
            permission=share.permission,
            shared_at=share.created_at,
        )
        for share, team in result.all()
    ]


@router.post("/{dashboard_id}/team-shares", response_model=DashboardTeamShareResponse)
async def create_dashboard_team_share(
    dashboard_id: uuid.UUID,
    body: DashboardTeamShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardTeamShareResponse:
    """Share with a team the owner belongs to, or change that share's permission."""
    dashboard = await _get_owned_dashboard(db, dashboard_id, current_user)
    team = (
        await db.execute(
            select(Team)
            .join(TeamMember, TeamMember.team_id == Team.id)
            .where(Team.id == body.team_id, TeamMember.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    share = (
        await db.execute(
            select(DashboardTeamShare).where(
                DashboardTeamShare.dashboard_id == dashboard.id,
                DashboardTeamShare.team_id == team.id,
            )
        )
    ).scalar_one_or_none()
    downgraded = share is not None and share.permission == PERMISSION_WRITE
    if share is None:
        share = DashboardTeamShare(dashboard_id=dashboard.id, team_id=team.id)
        db.add(share)
    share.permission = body.permission
    await db.flush()
    if downgraded and body.permission == PERMISSION_READ:
        await _revoke_widget_tokens_without_access(db, dashboard.id)
    await db.commit()
    await db.refresh(share)
    audit(
        action="dashboard.team_share_add",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        team_id=team.id,
        team_name=team.name,
        permission=share.permission,
    )
    return DashboardTeamShareResponse(
        id=share.id,
        team_id=team.id,
        team_name=team.name,
        permission=share.permission,
        shared_at=share.created_at,
    )


@router.delete("/{dashboard_id}/team-shares/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dashboard_team_share(
    dashboard_id: uuid.UUID,
    team_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    dashboard = await _get_owned_dashboard(db, dashboard_id, current_user)
    share = (
        await db.execute(
            select(DashboardTeamShare).where(
                DashboardTeamShare.dashboard_id == dashboard.id,
                DashboardTeamShare.team_id == team_id,
            )
        )
    ).scalar_one_or_none()
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Share not found")
    audit(
        action="dashboard.team_share_remove",
        actor=current_user,
        target_type="dashboard",
        target_id=dashboard.id,
        target_name=dashboard.name,
        team_id=team_id,
    )
    await db.delete(share)
    await db.flush()
    await _revoke_widget_tokens_without_access(db, dashboard.id)
    await db.commit()
