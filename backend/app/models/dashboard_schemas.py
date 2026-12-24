import json
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from app.models.schemas import HighlightPayloadSchema
from app.services.diagram_payload import Entity, EntityRelation, GanttTask
from app.services.hitl_widget_filter import MAX_WIDGET_SOURCES
from app.services.page_params import MAX_RECORD_LENGTH, RecordFormat

SharePermission = Literal["read", "write"]


def _clean_dashboard_name(value: str) -> str:
    name = value.strip()
    if not name:
        raise ValueError("Dashboard name cannot be empty")
    return name


DashboardName = Annotated[str, Field(max_length=255), AfterValidator(_clean_dashboard_name)]

# Column sizes of dashboard_widgets: a longer title or a larger TTL reached PostgreSQL and
# answered 500 instead of 422.
WIDGET_TITLE_MAX_LENGTH = 255
CACHE_TTL_MAX_SECONDS = 2_147_483_647


class WidgetLayout(BaseModel):
    x: int = 0
    y: int = 0
    w: int = 4
    h: int = 4


class HitlWidgetFilterModel(BaseModel):
    """Which reviews a HITL widget shows: one workflow's, or one step's of it."""

    model_config = ConfigDict(from_attributes=True)

    workflow_id: uuid.UUID
    node_id: str | None = Field(default=None, max_length=64)


HitlWidgetSources = Annotated[
    list[HitlWidgetFilterModel],
    Field(
        max_length=MAX_WIDGET_SOURCES,
        description=(
            "HITL widgets only: the workflows, or steps of them, whose reviews it shows. "
            "An empty list shows every review."
        ),
    ),
]
HitlWidgetLayout = Annotated[
    Literal["cards", "list", "details"],
    Field(description="HITL widgets only: how the reviews are drawn."),
]


class DashboardWidgetResponse(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    title: str
    description: str | None = None
    chart_type: str
    layout: WidgetLayout
    cache_ttl_seconds: int
    position: int
    # Row link (table widgets): rows open link_dashboard_id with ?record=<link_record_field>.
    link_dashboard_id: uuid.UUID | None = None
    link_record_field: str | None = None
    link_label_field: str | None = None
    # Whether the caller can open the linked dashboard; rows are clickable only then.
    link_accessible: bool = False
    # HITL widgets: the workflow (and step) whose reviews it shows; null shows every review.
    # With several sources, the first of them.
    hitl_filter: HitlWidgetFilterModel | None = None
    hitl_sources: list[HitlWidgetFilterModel] = Field(default_factory=list)
    hitl_layout: str | None = None
    # Set only on the answer to an AI fine-tune: the Edit History snapshot of the workflow as it
    # was before, which the revert endpoint takes.
    previous_version_number: int | None = None
    updated_at: datetime


class DashboardSummaryResponse(BaseModel):
    id: uuid.UUID
    name: str
    # The caller's access: "owner", "write" or "read".
    permission: str = "owner"
    # Set only on dashboards shared with the caller.
    owner_name: str | None = None
    shared_by: str | None = None
    # Which `?record=` values the dashboard accepts as a detail page.
    record_format: RecordFormat = "id"
    updated_at: datetime


class DashboardResponse(DashboardSummaryResponse):
    widgets: list[DashboardWidgetResponse]


class DashboardCreateRequest(BaseModel):
    name: DashboardName = "Dashboard"


class DashboardUpdateRequest(BaseModel):
    name: DashboardName | None = None
    record_format: RecordFormat | None = None


class DashboardShareRequest(BaseModel):
    email: str
    permission: SharePermission = "read"


class DashboardShareResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    name: str | None = None
    permission: str
    shared_at: datetime


class DashboardTeamShareRequest(BaseModel):
    team_id: uuid.UUID
    permission: SharePermission = "read"


class DashboardTeamShareResponse(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    team_name: str
    permission: str
    shared_at: datetime


class WidgetCreateRequest(BaseModel):
    title: str = Field(default="Untitled", max_length=WIDGET_TITLE_MAX_LENGTH)
    description: str | None = None
    chart_type: str = "bar"
    layout: WidgetLayout = Field(default_factory=WidgetLayout)
    cache_ttl_seconds: int = Field(default=300, ge=0, le=CACHE_TTL_MAX_SECONDS)
    workflow_id: uuid.UUID | None = Field(
        default=None,
        description="For a fileRun widget: the workflow with a File Upload trigger it runs.",
    )
    data_table_id: uuid.UUID | None = Field(
        default=None,
        description="For a table widget: the data table whose rows it shows, without AI.",
    )
    columns: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)]] = Field(
        default_factory=list,
        max_length=50,
        description="With data_table_id: the columns the table shows, in order.",
    )
    hitl_sources: HitlWidgetSources = Field(default_factory=list)
    hitl_layout: HitlWidgetLayout | None = None
    page_record_column: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None
    ) = Field(
        default=None,
        description=(
            "With data_table_id: show only the rows whose column equals the detail page's "
            "$page.record."
        ),
    )
    count_column: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None
    ) = Field(
        default=None,
        description=(
            "With data_table_id and chart_type text: a count card, the number of rows whose "
            "column equals count_value, under the value's name."
        ),
    )
    count_value: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = (
        Field(default=None, description="With count_column: the value whose rows are counted.")
    )


class WidgetUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=WIDGET_TITLE_MAX_LENGTH)
    description: str | None = None
    chart_type: str | None = None
    layout: WidgetLayout | None = None
    cache_ttl_seconds: int | None = Field(default=None, ge=0, le=CACHE_TTL_MAX_SECONDS)
    link_dashboard_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "Row link target. Send it with link_record_field (and optionally link_label_field) "
            "to set the link, or as null to remove it; leave it out to keep the link as it is."
        ),
    )
    link_record_field: str | None = Field(default=None, max_length=255)
    link_label_field: str | None = Field(default=None, max_length=255)
    hitl_filter: HitlWidgetFilterModel | None = Field(
        default=None,
        description=(
            "HITL widgets only: the workflow, and optionally the step, whose reviews it shows. "
            "Send null to show every review; leave it out to keep the current choice."
        ),
    )
    hitl_sources: HitlWidgetSources | None = None
    hitl_layout: HitlWidgetLayout | None = None


class FileRunSlotResponse(BaseModel):
    """A single-use upload link for one drop on a file-run widget."""

    upload_url: str
    expires_at: str
    max_size_mb: int
    allowed_types: list[str] = []
    slot_id: str


class WidgetRunRequest(BaseModel):
    """The values of a run widget's start fields. Fields the workflow does not have are dropped."""

    inputs: dict[str, Annotated[str, StringConstraints(max_length=20_000)]] = Field(
        default_factory=dict, max_length=50
    )


class WidgetActionRequest(BaseModel):
    """The message and JSON data sent from an HTML widget's Action connection."""

    node_id: str = Field(min_length=1, max_length=255)
    record: str | None = Field(default=None, max_length=128)
    message: str | None = Field(default=None, min_length=1, max_length=1024)
    data: JsonValue = None

    @model_validator(mode="after")
    def validate_event(self) -> "WidgetActionRequest":
        """Require a message or data, and bound the JSON forwarded to the workflow."""
        if self.message is None and self.data is None:
            raise ValueError("Send a message or JSON data")
        if len(json.dumps(self.data, allow_nan=False)) > 65_536:
            raise ValueError("Action data exceeds 64 KiB")
        return self


class FileRunSlotRequest(BaseModel):
    """Start field values a file run sends with its file. Fields the workflow does not have are
    dropped."""

    inputs: dict[str, Annotated[str, StringConstraints(max_length=20_000)]] = Field(
        default_factory=dict, max_length=50
    )


class WidgetRunResponse(BaseModel):
    """A finished run widget run, shaped like a file drop's result so both show alike."""

    run_id: uuid.UUID | None
    status: str
    output: dict[str, Any]


class MarkdownTaskToggleRequest(BaseModel):
    line_index: int = Field(ge=0)
    # The detail page's ?record= value: the tick is saved for that record only.
    record: str | None = Field(default=None, max_length=MAX_RECORD_LENGTH)


class MarkdownTaskUpdateRequest(BaseModel):
    line_index: int = Field(ge=0)
    text: str = ""
    # The detail page's ?record= value: the edit is saved for that record only.
    record: str | None = Field(default=None, max_length=MAX_RECORD_LENGTH)


class WidgetDataResponse(BaseModel):
    widget_id: uuid.UUID
    payload: dict[str, Any] | None
    cached: bool
    computed_at: datetime | None
    error: str | None = None
    highlight: HighlightPayloadSchema | None = None


class AiWidgetRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    credential_id: uuid.UUID
    model: str = Field(min_length=1, max_length=200)
    # The conversation the widget is built in (OpenCode session); a page plan passes its own.
    session_id: uuid.UUID | None = None
    # Data tables the widget reads; the dashboard's owner must be able to read them too.
    data_table_ids: list[uuid.UUID] = Field(default_factory=list, max_length=8)


class AiPlanRequest(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    credential_id: uuid.UUID
    model: str = Field(min_length=1, max_length=200)
    session_id: uuid.UUID | None = None
    # Data tables the page is about; the plan works from their columns and values.
    data_table_ids: list[uuid.UUID] = Field(default_factory=list, max_length=8)


class WidgetExampleResponse(BaseModel):
    """A proposal's numeric, schedule or entity relationship preview."""

    labels: list[str]
    values: list[float]
    tasks: list[GanttTask] | None = Field(default=None, exclude_if=lambda value: value is None)
    entities: list[Entity] | None = Field(default=None, exclude_if=lambda value: value is None)
    relations: list[EntityRelation] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class WidgetProposalResponse(BaseModel):
    title: str
    chart_type: str
    prompt: str
    example: WidgetExampleResponse | None = None
    # Set on the one table whose rows open a detail page.
    detail: "DetailPageProposalResponse | None" = None


class DetailPageProposalResponse(BaseModel):
    """The detail page a proposed table's rows open, and the widgets to build on it."""

    title: str
    record_field: str
    label_field: str | None = None
    widgets: list[WidgetProposalResponse]


WidgetProposalResponse.model_rebuild()


class AiPlanResponse(BaseModel):
    widgets: list[WidgetProposalResponse]


class AiRefineRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    credential_id: uuid.UUID
    model: str = Field(min_length=1, max_length=200)
    # Data tables the widget reads, so a fix sees their real columns and values.
    data_table_ids: list[uuid.UUID] = Field(default_factory=list, max_length=8)
    # What the caller knows about the page: "detail" (opened with a record) or "listing".
    # Left out, a page that no table's rows open counts as a listing page.
    page_kind: Literal["listing", "detail"] | None = None


class WidgetRevertRequest(BaseModel):
    """Put a widget's workflow back to the snapshot an AI fine-tune stored before it ran."""

    version_number: int = Field(ge=1)
