import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    EmailStr,
    Field,
    computed_field,
    field_validator,
)

from app.config import settings
from app.models.review_schemas import HITLDecisionPlace, ReviewQuestionItem
from app.services.instance_admin import is_admin_email


def _validate_password_strength(value: str) -> str:
    """Enforce minimum password complexity."""
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters long")
    if not any(c.isupper() for c in value):
        raise ValueError("Password must contain at least one uppercase letter")
    if not any(c.islower() for c in value):
        raise ValueError("Password must contain at least one lowercase letter")
    if not any(c.isdigit() for c in value):
        raise ValueError("Password must contain at least one digit")
    return value


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    name: str = Field(min_length=1, max_length=100)

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return _validate_password_strength(v)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def new_password_strength(cls, v: str) -> str:
        return _validate_password_strength(v)


class UserUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    user_rules: str | None = Field(None, max_length=4000)
    tts_credential_id: uuid.UUID | None = None
    tts_voice_id: str | None = Field(None, max_length=64)
    preferred_credential_id: uuid.UUID | None = None
    preferred_model: str | None = Field(None, max_length=128)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    user_rules: str | None = None
    tts_credential_id: uuid.UUID | None = None
    tts_voice_id: str | None = None
    preferred_credential_id: uuid.UUID | None = None
    preferred_model: str | None = None
    created_at: datetime

    @computed_field
    @property
    def is_admin(self) -> bool:
        """Whether this account administers the instance. Derived, never stored."""
        return is_admin_email(self.email)

    class Config:
        from_attributes = True


class CodexUsageWindow(BaseModel):
    key: str  # "primary" | "secondary"
    label: str  # e.g. "5 hours", "Weekly"
    used_percent: float
    window_minutes: int
    reset_after_seconds: int | None = None
    reset_at: int | None = None


class CodexUsageCredits(BaseModel):
    has_credits: bool = False
    balance: str | None = None
    unlimited: bool = False


class CodexUsageResponse(BaseModel):
    available: bool
    plan_type: str | None = None
    active_limit: str | None = None
    windows: list[CodexUsageWindow] = []
    credits: CodexUsageCredits | None = None
    error: str | None = None


class OpenCodeUsageWindow(BaseModel):
    key: str  # "rolling" | "weekly" | "monthly"
    label: str  # e.g. "5 hours", "Weekly", "Monthly"
    used_percent: float
    status: str = "ok"  # "ok" | "rate-limited"
    resets_at: str | None = None
    reset_after_seconds: int | None = None


class OpenCodeUsageResponse(BaseModel):
    available: bool
    windows: list[OpenCodeUsageWindow] = []
    error: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class MfaSetupResponse(BaseModel):
    """A secret offered for enrolment. Shown while it is being set up, never again."""

    setup_token: str
    secret: str
    otpauth_uri: str
    qr_code: str


class MfaChallengeResponse(BaseModel):
    """The password was right; the sign-in still needs a code, or an enrolment first."""

    purpose: Literal["verify", "enroll"]
    challenge_token: str
    setup: MfaSetupResponse | None = None


class LoginResponse(BaseModel):
    """Tokens for a finished sign-in, or the challenge a second factor must answer."""

    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"
    mfa: MfaChallengeResponse | None = None
    recovery_codes: list[str] | None = None


class MfaLoginRequest(BaseModel):
    challenge_token: str = Field(min_length=1, max_length=4096)
    code: str = Field(min_length=6, max_length=32)
    setup_token: str | None = Field(default=None, max_length=4096)


class MfaStatusResponse(BaseModel):
    enabled: bool
    required: bool
    # On only with HEYM_REQUIRE_MFA, and only for accounts with a password.
    available: bool
    enabled_at: datetime | None = None
    recovery_codes_remaining: int = 0


class MfaSetupRequest(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
    # A code from the current authenticator, when one is already set up.
    code: str | None = Field(default=None, max_length=32)


class MfaEnableRequest(BaseModel):
    setup_token: str = Field(min_length=1, max_length=4096)
    code: str = Field(min_length=6, max_length=32)


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class MfaRecoveryCodesResponse(BaseModel):
    recovery_codes: list[str]


class TokenRefresh(BaseModel):
    refresh_token: str = ""


class AppVersionResponse(BaseModel):
    version: str
    latest_version: str | None = None
    update_available: bool = False
    release_url: str | None = None
    compare_url: str | None = None
    compare_label: str | None = None
    source: str = "github"
    checked_at: datetime | None = None
    error: str | None = None


def _clean_team_name(value: str) -> str:
    name = value.strip()
    if not name:
        raise ValueError("Team name cannot be empty")
    return name


TeamName = Annotated[str, Field(max_length=255), AfterValidator(_clean_team_name)]


# Team schemas
class TeamCreate(BaseModel):
    name: TeamName
    description: str | None = None


class TeamUpdate(BaseModel):
    name: TeamName | None = None
    description: str | None = None


class TeamMemberResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    name: str
    added_by: str | None = None
    joined_at: datetime


class TeamResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    creator_id: uuid.UUID
    creator_email: str
    creator_name: str
    member_count: int
    created_at: datetime


class TeamDetailResponse(TeamResponse):
    members: list[TeamMemberResponse]


class TeamMemberAddRequest(BaseModel):
    email: EmailStr


class TeamShareRequest(BaseModel):
    team_id: uuid.UUID


class TeamShareResponse(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    team_name: str
    shared_at: datetime


class TeamSharedEntityItem(BaseModel):
    id: uuid.UUID
    name: str


class TeamSharedEntitiesResponse(BaseModel):
    workflows: list[TeamSharedEntityItem]
    credentials: list[TeamSharedEntityItem]
    global_variables: list[TeamSharedEntityItem]
    vector_stores: list[TeamSharedEntityItem]
    data_tables: list[TeamSharedEntityItem] = Field(default_factory=list)
    files: list[TeamSharedEntityItem] = Field(default_factory=list)
    workflow_templates: list[TeamSharedEntityItem]
    node_templates: list[TeamSharedEntityItem]


class WorkflowAuthType(str, Enum):
    anonymous = "anonymous"
    jwt = "jwt"
    header_auth = "header_auth"


class WebhookBodyMode(str, Enum):
    legacy = "legacy"
    generic = "generic"


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None


class WorkflowUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    nodes: list[dict] | None = None
    edges: list[dict] | None = None
    auth_type: WorkflowAuthType | None = None
    auth_header_key: str | None = Field(None, max_length=255)
    auth_header_value: str | None = Field(None, max_length=1024)
    webhook_body_mode: WebhookBodyMode | None = None
    folder_id: uuid.UUID | None = None
    cache_ttl_seconds: int | None = None
    rate_limit_requests: int | None = None
    rate_limit_window_seconds: int | None = None
    http_method: str | None = None
    sse_enabled: bool | None = None
    sse_node_config: dict | None = None
    auto_recover_runs: bool | None = None
    error_workflow_id: uuid.UUID | None = None
    minutes_saved_per_run: float | None = None
    workflow_timeout_seconds: int | None = None
    # 0 clears a field; a positive value sets it.
    concurrency_limit: int | None = Field(None, ge=0)
    concurrency_max_queue: int | None = Field(None, ge=0)
    concurrency_max_wait_seconds: int | None = Field(None, ge=0)
    # Optimistic concurrency: the `updated_at` the client's edit is based on. When supplied and the
    # stored row is newer, the update is rejected with 409 instead of overwriting someone else's
    # work. Omitted means "save unconditionally" (the explicit override path).
    base_updated_at: datetime | None = None


WorkflowSharePermission = Literal["read", "write"]


class WorkflowShareRequest(BaseModel):
    email: EmailStr
    # Omitting it keeps the behavior from before permissions existed: a share can edit.
    permission: WorkflowSharePermission = "write"


class WorkflowShareResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: EmailStr
    name: str
    mcp_enabled: bool = False
    folder_id: uuid.UUID | None = None
    permission: WorkflowSharePermission = "write"
    shared_at: datetime


class WorkflowTeamShareRequest(TeamShareRequest):
    permission: WorkflowSharePermission = "write"


class WorkflowTeamShareResponse(TeamShareResponse):
    permission: WorkflowSharePermission = "write"


class WorkflowResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    kind: str = "workflow"
    nodes: list[dict]
    edges: list[dict]
    auth_type: WorkflowAuthType
    auth_header_key: str | None
    # Owner-only: masked to None for direct and team collaborators, who still
    # need to know a secret is configured so the editor can show it as set.
    auth_header_value: str | None
    auth_header_value_set: bool = False
    webhook_body_mode: WebhookBodyMode
    allow_anonymous: bool
    owner_id: uuid.UUID
    folder_id: uuid.UUID | None = None
    cache_ttl_seconds: int | None = None
    rate_limit_requests: int | None = None
    rate_limit_window_seconds: int | None = None
    http_method: str = "POST"
    sse_enabled: bool = False
    sse_node_config: dict | None = None
    auto_recover_runs: bool = True
    error_workflow_id: uuid.UUID | None = None
    minutes_saved_per_run: float | None = None
    workflow_timeout_seconds: int | None = None
    concurrency_limit: int | None = None
    concurrency_max_queue: int | None = None
    concurrency_max_wait_seconds: int | None = None
    encrypt_run_history: bool = False
    owner_name: str | None = None
    # What the requesting user may do: the owner and write shares edit, read shares view and run.
    permission: WorkflowSharePermission = "write"
    # Same audience as the portal settings endpoint: anyone who can read the workflow.
    portal_enabled: bool = False
    portal_slug: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class WorkflowVersionResponse(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    version_number: int
    name: str
    description: str | None
    nodes: list[dict]
    edges: list[dict]
    auth_type: WorkflowAuthType
    auth_header_key: str | None
    # Owner-only, same masking rule as WorkflowResponse.
    auth_header_value: str | None
    auth_header_value_set: bool = False
    webhook_body_mode: WebhookBodyMode
    cache_ttl_seconds: int | None = None
    rate_limit_requests: int | None = None
    rate_limit_window_seconds: int | None = None
    created_by_id: uuid.UUID
    created_at: datetime

    class Config:
        from_attributes = True


class VersionChange(BaseModel):
    type: str
    field: str
    old_value: dict | list | str | int | None
    new_value: dict | list | str | int | None


class NodeChange(BaseModel):
    node_id: str
    change_type: str
    old_node: dict | None = None
    new_node: dict | None = None
    changes: list[VersionChange] = []


class EdgeChange(BaseModel):
    edge_id: str | None
    change_type: str
    old_edge: dict | None = None
    new_edge: dict | None = None


class WorkflowVersionDiffResponse(BaseModel):
    version_id: uuid.UUID
    version_number: int
    compared_to_version_id: uuid.UUID | None = None
    compared_to_version_number: int | None = None
    node_changes: list[NodeChange] = []
    edge_changes: list[EdgeChange] = []
    config_changes: list[VersionChange] = []


class RevertVersionRequest(BaseModel):
    confirm: bool = True


class WorkflowEditPerson(BaseModel):
    id: uuid.UUID
    name: str


class WorkflowEditResponse(BaseModel):
    """One version of a workflow in Edit History, without its graph."""

    version_number: int
    # Set while the version's graph is stored, so it can be compared, previewed and restored.
    version_id: uuid.UUID | None = None
    is_current: bool = False
    # None when the save behind this version was not recorded.
    edited_by: WorkflowEditPerson | None = None
    edited_at: datetime | None = None
    comment: str | None = None
    comment_by: WorkflowEditPerson | None = None
    comment_at: datetime | None = None


class WorkflowEditHistoryResponse(BaseModel):
    total_edits: int
    current_version: int
    has_unrecorded_edits: bool = False
    has_more: bool = False
    items: list[WorkflowEditResponse] = []


class WorkflowEditCommentUpdate(BaseModel):
    """A blank comment removes the one that is there."""

    comment: str | None = Field(None, max_length=2000)


class InputFieldSchema(BaseModel):
    key: str
    default_value: str | None = Field(None, serialization_alias="defaultValue")


class FileInputSchema(BaseModel):
    """The file a workflow's File Upload trigger takes, for run forms with a drop zone."""

    label: str
    max_size_mb: int
    allowed_types: list[str] = []


class OutputNodeSchema(BaseModel):
    label: str
    node_type: str
    output_expression: str | None = None


class WorkflowListResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    folder_id: uuid.UUID | None = None
    first_node_type: str | None = None
    # scheduled | listening | paused | manual | api | subWorkflow | portal
    # - see app/services/workflow_status.py
    trigger_status: str = "manual"
    scheduled_for_deletion: datetime | None = None
    shared_by_team: str | None = None
    owner_email: str | None = None
    # Set by GET /workflows only, like owner_email.
    is_owner: bool | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class WorkflowListWithInputsResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    input_fields: list[InputFieldSchema] = []
    file_input: FileInputSchema | None = None
    output_node: OutputNodeSchema | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class WorkflowExecuteRequest(BaseModel):
    inputs: dict = Field(default_factory=dict)
    test_run: bool = False


class NodeResultSchema(BaseModel):
    node_id: str
    node_label: str
    node_type: str
    status: str
    output: dict
    execution_time_ms: float
    error: str | None = None
    metadata: dict = Field(default_factory=dict)


class HighlightRecordSchema(BaseModel):
    node_id: str
    node_label: str
    node_type: str
    kind: str  # "input" | "output" | "agent" | "llm" | "final"
    runs: list[str] = Field(default_factory=list)


class HighlightPayloadSchema(BaseModel):
    records: list[HighlightRecordSchema] = Field(default_factory=list)


class WorkflowExecuteResponse(BaseModel):
    workflow_id: uuid.UUID
    status: str
    outputs: dict
    node_results: list[NodeResultSchema] = []
    execution_time_ms: float
    execution_history_id: uuid.UUID | None = None
    highlight: HighlightPayloadSchema | None = None


class ExecutionHistoryResponse(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    inputs: dict
    outputs: dict
    node_results: list[NodeResultSchema] = []
    status: str
    execution_time_ms: float
    started_at: datetime
    trigger_source: str | None = None
    recovered: bool = False
    # Encrypted runs carry placeholders here; the unlock endpoint returns the real values.
    encrypted: bool = False
    highlight: HighlightPayloadSchema | None = None

    class Config:
        from_attributes = True


class ExecutionHistoryWithWorkflowResponse(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID | None
    workflow_name: str
    run_type: str = "workflow"  # workflow | dashboard_chat | workflow_assistant | one_time_run
    inputs: dict
    outputs: dict
    node_results: list[NodeResultSchema] = []
    status: str
    execution_time_ms: float
    started_at: datetime
    trigger_source: str | None = None
    recovered: bool = False
    encrypted: bool = False
    highlight: HighlightPayloadSchema | None = None


class ExecutionHistoryListResponse(BaseModel):
    """Lightweight list item without inputs/outputs/node_results."""

    id: uuid.UUID
    workflow_id: uuid.UUID | None
    workflow_name: str
    run_type: str = "workflow"
    started_at: datetime
    status: str
    execution_time_ms: float
    trigger_source: str | None = None
    recovered: bool = False
    encrypted: bool = False
    executed_by_instance_id: str | None = None
    executed_by_instance_name: str | None = None
    executed_by_user_id: uuid.UUID | None = None
    executed_by_user_name: str | None = None
    # Whether the caller may delete this run: the workflow owner, or the user whose chat run it is.
    can_delete: bool = False


class HistoryListResponse(BaseModel):
    total: int
    items: list[ExecutionHistoryListResponse]


class RunHistoryEncryptionUpdate(BaseModel):
    enabled: bool


class RunHistoryEncryptionResponse(BaseModel):
    encrypt_run_history: bool


class WorkflowExecutionQueueInfo(BaseModel):
    position: int
    size: int
    running: int
    limit: int | None


class WorkflowExecutionStatusResponse(BaseModel):
    """One run's state for callers that got a 202, or an MCP client polling."""

    execution_id: str
    workflow_id: str
    status: str
    queue: WorkflowExecutionQueueInfo | None = None
    outputs: Any | None = None
    error: str | None = None
    execution_time_ms: float | None = None
    encrypted: bool = False


class ActiveExecutionItem(BaseModel):
    """Single currently-running or pending-review execution visible to the requesting user."""

    execution_id: str
    workflow_id: str
    workflow_name: str
    started_at: datetime
    inputs: dict = Field(default_factory=dict)
    running_node_ids: list[str] = Field(default_factory=list)
    node_results: list[dict] = Field(default_factory=list)
    status: Literal["running", "pending", "queued"] = "running"
    pending_kind: Literal["hitl", "codex"] | None = None
    # A one-time job of Chat that waits for a person: its workflow is temporary, so clients
    # open the question instead of the canvas.
    one_time: bool = False
    queue_position: int | None = None
    queue_size: int | None = None


class LLMTraceListItem(BaseModel):
    id: uuid.UUID
    created_at: datetime
    source: str
    request_type: str
    provider: str | None = None
    model: str | None = None
    credential_id: uuid.UUID | None = None
    credential_name: str | None = None
    # Set when a Model Router chose the model. `model` above is what actually ran, so
    # cost stays attributed to the real model rather than to the router.
    router_credential_id: uuid.UUID | None = None
    router_label: str | None = None
    workflow_id: uuid.UUID | None = None
    workflow_name: str | None = None
    node_id: str | None = None
    node_label: str | None = None
    status: str
    elapsed_ms: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    cost_usd: Decimal | None = None
    is_priced: bool = False


class LLMTraceDetailResponse(LLMTraceListItem):
    request: dict
    response: dict
    error: str | None = None


class LLMTraceListResponse(BaseModel):
    items: list[LLMTraceListItem]
    total: int
    limit: int
    offset: int


class CredentialType(str, Enum):
    openai = "openai"
    codex = "codex"
    google = "google"
    github = "github"
    jira = "jira"
    linear = "linear"
    custom = "custom"
    bearer = "bearer"
    header = "header"
    discord = "discord"
    discord_trigger = "discord_trigger"
    telegram = "telegram"
    slack = "slack"
    slack_trigger = "slack_trigger"
    slack_bot = "slack_bot"
    imap = "imap"
    smtp = "smtp"
    redis = "redis"
    qdrant = "qdrant"
    pgvector = "pgvector"
    grist = "grist"
    rabbitmq = "rabbitmq"
    cohere = "cohere"
    flaresolverr = "flaresolverr"
    google_sheets = "google_sheets"
    bigquery = "bigquery"
    supabase = "supabase"
    notion = "notion"
    sentry = "sentry"
    s3 = "s3"
    elevenlabs = "elevenlabs"
    clickhouse = "clickhouse"
    opencode = "opencode"
    google_drive = "google_drive"
    google_meet = "google_meet"
    gmail = "gmail"
    outlook = "outlook"
    outlook_calendar = "outlook_calendar"
    rag = "rag"
    decision = "decision"
    model_router = "model_router"
    agent_mcp_login = "agent_mcp_login"
    browser_session = "browser_session"


class CredentialConfigOpenAI(BaseModel):
    api_key: str


class CredentialConfigOpenCode(BaseModel):
    api_key: str
    base_url: str | None = None


class CredentialConfigDecision(BaseModel):
    """Connection settings for a decision model endpoint (e.g. TypeSafe Jev)."""

    base_url: str
    api_key: str | None = None


class CredentialConfigCodex(BaseModel):
    access_token: str


class CredentialConfigGoogle(BaseModel):
    """Google AI Studio, or Gemini on Agent Platform (Vertex AI) when `project_id` is set."""

    api_key: str
    project_id: str | None = None
    location: str | None = None


class CredentialConfigGitHub(BaseModel):
    api_key: str
    base_url: str | None = None


class CredentialConfigJira(BaseModel):
    email: str | None = None
    api_token: str
    base_url: str
    deployment: str | None = None
    auth_mode: str | None = None
    api_version: str | None = None


class CredentialConfigLinear(BaseModel):
    api_key: str | None = None
    auth_mode: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    access_token: str | None = None
    refresh_token: str | None = None
    token_expiry: str | None = None


class CredentialConfigElevenLabs(BaseModel):
    api_key: str


class CredentialConfigCustom(BaseModel):
    base_url: str
    api_key: str


class CredentialConfigBearer(BaseModel):
    bearer_token: str


class CredentialConfigHeader(BaseModel):
    header_key: str
    header_value: str


class CredentialConfigSlack(BaseModel):
    webhook_url: str


class CredentialConfigDiscord(BaseModel):
    webhook_url: str


class CredentialConfigDiscordTrigger(BaseModel):
    public_key: str


class CredentialConfigTelegram(BaseModel):
    bot_token: str
    secret_token: str | None = None


class CredentialConfigS3(BaseModel):
    aws_access_key_id: str
    aws_secret_access_key: str
    aws_region: str
    aws_session_token: str | None = None


class CredentialConfigSupabase(BaseModel):
    supabase_url: str
    supabase_key: str
    supabase_schema: str | None = "public"


class CredentialConfigClickHouse(BaseModel):
    host: str
    port: int | None = None
    username: str | None = "default"
    password: str | None = ""
    database: str | None = "default"
    secure: bool | None = False


class CredentialConfigNotion(BaseModel):
    api_token: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    access_token: str | None = None
    auth_mode: str | None = None


class CredentialConfigSentry(BaseModel):
    api_token: str
    base_url: str | None = None


class CredentialCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: CredentialType
    config: dict


class CredentialUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    config: dict | None = None


class CredentialTestRequest(BaseModel):
    type: CredentialType
    config: dict | None = None
    credential_id: uuid.UUID | None = None


class CredentialTestResponse(BaseModel):
    success: bool
    message: str


class SupabaseTablesResponse(BaseModel):
    tables: list[str]
    success: bool = True


class SupabaseColumnsResponse(BaseModel):
    columns: list[str]
    success: bool = True


class ClickHouseColumn(BaseModel):
    name: str
    type: str


class ClickHouseColumnsResponse(BaseModel):
    columns: list[ClickHouseColumn]
    success: bool = True


class NotionDataSourceItem(BaseModel):
    id: str
    title: str
    url: str | None = None


class NotionDataSourcesResponse(BaseModel):
    data_sources: list[NotionDataSourceItem]
    next_cursor: str | None = None
    has_more: bool = False
    success: bool = True


class NotionPageItem(BaseModel):
    id: str
    title: str
    url: str | None = None


class NotionPagesResponse(BaseModel):
    pages: list[NotionPageItem]
    next_cursor: str | None = None
    has_more: bool = False
    success: bool = True


class CredentialResponse(BaseModel):
    id: uuid.UUID
    name: str
    type: CredentialType
    masked_value: str | None = None
    # `k8s:<namespace>/<secret-name>` when a Kubernetes Secret manages it (read-only).
    source: str | None = None
    # No configured key decrypts it; the owner can only delete and re-create it.
    unreadable: bool = False
    # The provider refused the stored sign-in; the owner has to connect the account again.
    sign_in_ended: bool = False
    header_key: str | None = None
    public_fields: dict[str, str | None] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CredentialListResponse(BaseModel):
    id: uuid.UUID
    name: str
    type: CredentialType
    masked_value: str | None = None
    # `k8s:<namespace>/<secret-name>` when a Kubernetes Secret manages it (read-only).
    source: str | None = None
    # No configured key decrypts it; the owner can only delete and re-create it.
    unreadable: bool = False
    # The provider refused the stored sign-in; the owner has to connect the account again.
    sign_in_ended: bool = False
    header_key: str | None = None
    public_fields: dict[str, str | None] = {}
    created_at: datetime
    is_shared: bool = False
    shared_by: str | None = None
    shared_by_team: str | None = None

    class Config:
        from_attributes = True


class CredentialForIntellisense(BaseModel):
    name: str
    type: CredentialType


class CredentialShareRequest(BaseModel):
    email: EmailStr


class CredentialShareResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    name: str
    shared_at: datetime


class GlobalVariableCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    value: str | int | float | bool | list | dict = Field(default="")
    value_type: str = Field(default="auto", max_length=20)


class GlobalVariableUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    value: str | int | float | bool | list | dict | None = None
    value_type: str | None = Field(None, max_length=20)


class GlobalVariableResponse(BaseModel):
    id: uuid.UUID
    name: str
    # null when a global Variable node's expression found nothing.
    value: str | int | float | bool | list | dict | None
    value_type: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class GlobalVariableListResponse(BaseModel):
    id: uuid.UUID
    name: str
    # null when a global Variable node's expression found nothing.
    value: str | int | float | bool | list | dict | None
    value_type: str
    created_at: datetime
    updated_at: datetime
    is_shared: bool = False
    shared_by: str | None = None
    shared_by_team: str | None = None

    class Config:
        from_attributes = True


class GlobalVariableShareRequest(BaseModel):
    email: EmailStr


class GlobalVariableShareResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    name: str
    shared_at: datetime


class GlobalVariableBulkDeleteRequest(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1)


class ModelRouterOptionResponse(BaseModel):
    id: str
    label: str
    credential_id: str
    model: str
    criteria: str = ""
    is_default: bool = False


class ModelRouterConfigResponse(BaseModel):
    """A router's stored config, returned so the dialog can edit it.

    Safe to return in full: a router references credentials by id and holds no key of
    its own, which is why there is no masked variant of this model.
    """

    decision_credential_id: str
    decision_model: str
    routing_instructions: str = ""
    options: list[ModelRouterOptionResponse] = Field(default_factory=list)
    timeout_seconds: float | None = None


class LLMModel(BaseModel):
    id: str
    name: str
    is_reasoning: bool = False
    supports_batch: bool = False
    batch_support_reason: str | None = None
    supports_responses: bool = False
    responses_support_reason: str | None = None
    context_window: int | None = None
    # The model to preselect for this credential, when it has one.
    is_default: bool = False
    # Reasoning efforts this model takes next to a temperature, unlike an `is_reasoning` model.
    reasoning_efforts: list[str] = Field(default_factory=list)


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(None, max_length=500)
    parent_id: uuid.UUID | None = None
    icon: str | None = Field(None, max_length=64)


class FolderUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(None, max_length=500)
    parent_id: uuid.UUID | None = None
    icon: str | None = Field(None, max_length=64)


class FolderResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    parent_id: uuid.UUID | None = None
    icon: str | None = None
    owner_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class FolderWithContentsResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    parent_id: uuid.UUID | None = None
    icon: str | None = None
    owner_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    children: list["FolderResponse"] = []
    workflows: list[WorkflowListResponse] = []

    class Config:
        from_attributes = True


class FolderTreeResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    parent_id: uuid.UUID | None = None
    icon: str | None = None
    children: list["FolderTreeResponse"] = []
    workflows: list[WorkflowListResponse] = []

    class Config:
        from_attributes = True


class MoveWorkflowRequest(BaseModel):
    folder_id: uuid.UUID | None = None


class CredentialConfigQdrant(BaseModel):
    qdrant_host: str
    qdrant_port: int = 6333
    qdrant_api_key: str | None = None
    openai_api_key: str


class CredentialConfigPgvector(BaseModel):
    openai_api_key: str


class CredentialConfigRag(BaseModel):
    """RAG credential: a custom embedding endpoint plus the vector store to write into."""

    embedding_base_url: str
    embedding_api_key: str | None = None
    embedding_model: str
    embedding_dimensions: int = 1536
    embedding_request_dimensions: bool = False
    db_type: str = "qdrant"
    qdrant_host: str | None = None
    qdrant_port: int = 6333
    qdrant_api_key: str | None = None


class CredentialConfigGrist(BaseModel):
    api_key: str
    server_url: str


class CredentialConfigRabbitmq(BaseModel):
    rabbitmq_host: str
    rabbitmq_port: int = 5672
    rabbitmq_username: str
    rabbitmq_password: str
    rabbitmq_vhost: str = "/"


class VectorStoreCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    credential_id: uuid.UUID
    collection_name: str | None = Field(None, min_length=1, max_length=255)


class VectorStoreUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None


class VectorStoreDeleteResponse(BaseModel):
    """Row is already gone. `warning` is a fixed sentence, never a backend error."""

    collection_dropped: bool
    reason: Literal["dropped", "missing", "failed", "skipped"]
    warning: str | None = None


class VectorStoreStatsResponse(BaseModel):
    vector_count: int
    points_count: int
    status: str


VectorStoreSharePermission = Literal["read", "write"]
VectorStorePermission = Literal["owner", "write", "read"]


class VectorStoreResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    collection_name: str
    owner_id: uuid.UUID
    credential_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    stats: VectorStoreStatsResponse | None = None
    backend: str = "qdrant"
    permission: VectorStorePermission = "owner"

    class Config:
        from_attributes = True


class VectorStoreListResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    collection_name: str
    created_at: datetime
    updated_at: datetime
    is_shared: bool = False
    shared_by: str | None = None
    shared_by_team: str | None = None
    stats: VectorStoreStatsResponse | None = None
    backend: str = "qdrant"
    permission: VectorStorePermission = "owner"

    class Config:
        from_attributes = True


class VectorStoreShareRequest(BaseModel):
    email: EmailStr
    permission: VectorStoreSharePermission = "read"


class VectorStoreShareResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    name: str
    permission: VectorStoreSharePermission
    shared_at: datetime


class VectorStoreTeamShareRequest(BaseModel):
    team_id: uuid.UUID
    permission: VectorStoreSharePermission = "read"


class VectorStoreTeamShareResponse(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    team_name: str
    permission: VectorStoreSharePermission
    shared_at: datetime


class VectorStoreUploadResponse(BaseModel):
    chunks_processed: int
    points_inserted: int
    # "queued": Heym reads the file in the background (audio, scanned PDF pages); it shows
    # under GET /vector-stores/{id}/ingest-jobs until its chunks are in the store.
    status: Literal["done", "queued"] = "done"
    job_id: uuid.UUID | None = None


class VectorStoreIngestJobResponse(BaseModel):
    id: uuid.UUID
    filename: str
    file_size: int
    kind: Literal["audio", "pdf"]
    status: Literal["queued", "processing", "failed"]
    error: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class VectorStoreIngestJobsResponse(BaseModel):
    jobs: list[VectorStoreIngestJobResponse]
    total: int


class FileCheckItem(BaseModel):
    filename: str
    file_size: int


class CheckDuplicatesRequest(BaseModel):
    files: list[FileCheckItem]


class DuplicateFile(BaseModel):
    filename: str
    file_size: int
    chunk_count: int


class CheckDuplicatesResponse(BaseModel):
    duplicates: list[DuplicateFile]


class CredentialConfigCohere(BaseModel):
    api_key: str
    base_url: str | None = None
    model: str | None = None


class VectorStoreItem(BaseModel):
    id: str
    text: str
    source: str | None = None
    metadata: dict = Field(default_factory=dict)


class VectorStoreSourceGroup(BaseModel):
    source: str
    file_size: int | None = None
    chunk_count: int
    items: list[VectorStoreItem] = Field(default_factory=list)


class VectorStoreItemsResponse(BaseModel):
    sources: list[VectorStoreSourceGroup]
    total_items: int


class VectorStoreSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(5, ge=1, le=20)


class VectorStoreSearchResult(BaseModel):
    id: str
    text: str
    score: float
    source: str | None = None
    metadata: dict = Field(default_factory=dict)


class VectorStoreSearchResponse(BaseModel):
    results: list[VectorStoreSearchResult]


class MCPToolInputProperty(BaseModel):
    type: str = "string"
    description: str | None = None


class MCPToolInputSchema(BaseModel):
    type: str = "object"
    properties: dict[str, MCPToolInputProperty] = Field(default_factory=dict)
    required: list[str] = Field(default_factory=list)


class MCPTool(BaseModel):
    name: str
    description: str | None = None
    inputSchema: MCPToolInputSchema = Field(default_factory=MCPToolInputSchema)  # noqa: N815


class MCPToolsListResponse(BaseModel):
    tools: list[MCPTool] = Field(default_factory=list)


class MCPFetchToolItem(BaseModel):
    name: str
    description: str
    inputSchema: dict | None = None  # noqa: N815


class MCPFetchToolsResponse(BaseModel):
    tools: list[MCPFetchToolItem] = Field(default_factory=list)


class MCPToolCallRequest(BaseModel):
    name: str
    arguments: dict = Field(default_factory=dict)


class MCPTextContent(BaseModel):
    type: str = "text"
    text: str


class MCPToolResult(BaseModel):
    content: list[MCPTextContent] = Field(default_factory=list)
    isError: bool = False  # noqa: N815


class MCPJSONRPCRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: int | str | None = None
    method: str
    params: dict = Field(default_factory=dict)


class MCPJSONRPCResponse(BaseModel):
    jsonrpc: str = "2.0"
    id: int | str
    result: dict | None = None
    error: dict | None = None

    model_config = {"exclude_none": True}


class MCPServerCapabilities(BaseModel):
    tools: dict = Field(default_factory=lambda: {"listChanged": True})


class MCPServerInfo(BaseModel):
    name: str = "heym-mcp"
    version: str = Field(default_factory=lambda: settings.resolved_version)


class MCPInitializeResult(BaseModel):
    protocolVersion: str = "2024-11-05"  # noqa: N815
    capabilities: MCPServerCapabilities = Field(default_factory=MCPServerCapabilities)
    serverInfo: MCPServerInfo = Field(default_factory=MCPServerInfo)  # noqa: N815


class MCPWorkflowItem(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    mcp_enabled: bool = False
    input_fields: list[InputFieldSchema] = Field(default_factory=list)
    updated_at: datetime | None = None

    class Config:
        from_attributes = True


class MCPChatToolConfig(BaseModel):
    """Heym Agent exposure settings for one MCP surface."""

    enabled: bool = False
    credential_id: uuid.UUID | None = None
    model: str | None = None
    # The agent is reachable over A2A too. Never true while `enabled` is false.
    a2a_enabled: bool = False


class MCPChatToolUpdate(BaseModel):
    enabled: bool | None = None
    credential_id: uuid.UUID | None = None
    model: str | None = Field(None, max_length=128)
    a2a_enabled: bool | None = None


class MCPConfigResponse(BaseModel):
    # Only ever populated by the regenerate endpoint. The key is hashed at rest,
    # so config reads can report that one exists but not what it is.
    mcp_api_key: str | None = None
    mcp_api_key_set: bool = False
    mcp_endpoint_url: str
    workflows: list[MCPWorkflowItem] = Field(default_factory=list)
    chat_tool: MCPChatToolConfig = Field(default_factory=MCPChatToolConfig)


class MCPToggleRequest(BaseModel):
    mcp_enabled: bool


class MCPRegenerateKeyResponse(BaseModel):
    mcp_api_key: str


class MCPServerCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class MCPServerWorkflowToggleRequest(BaseModel):
    enabled: bool


class MCPServerResponse(BaseModel):
    id: uuid.UUID
    name: str
    # Returned once, when generated or regenerated. Hashed at rest otherwise.
    api_key: str | None = None
    api_key_set: bool = False
    created_at: datetime
    workflow_ids: list[uuid.UUID] = Field(default_factory=list)
    endpoint_path: str = "mcp"
    chat_tool: MCPChatToolConfig = Field(default_factory=MCPChatToolConfig)


class MCPServerListResponse(BaseModel):
    servers: list[MCPServerResponse] = Field(default_factory=list)


class PortalFileFieldConfig(BaseModel):
    file_upload_enabled: bool = False
    allowed_types: list[str] = Field(default_factory=lambda: ["text"])
    max_size_mb: int = 5


class PortalSettingsUpdate(BaseModel):
    portal_enabled: bool | None = None
    portal_slug: str | None = Field(None, min_length=1, max_length=255, pattern=r"^[a-z0-9-]+$")
    portal_stream_enabled: bool | None = None
    portal_file_upload_enabled: bool | None = None
    portal_file_config: dict[str, PortalFileFieldConfig] | None = None


class PortalSettingsResponse(BaseModel):
    portal_enabled: bool
    portal_slug: str | None
    portal_stream_enabled: bool
    portal_file_upload_enabled: bool
    portal_file_config: dict
    input_fields: list[InputFieldSchema] = Field(default_factory=list)

    class Config:
        from_attributes = True


class PortalUserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=4)


class PortalUserResponse(BaseModel):
    id: uuid.UUID
    username: str
    created_at: datetime

    class Config:
        from_attributes = True


class PortalLoginRequest(BaseModel):
    username: str
    password: str


class PortalLoginResponse(BaseModel):
    session_token: str
    expires_at: datetime


class PortalInfoResponse(BaseModel):
    workflow_name: str
    workflow_description: str | None
    requires_auth: bool
    stream_enabled: bool
    file_upload_enabled: bool
    file_config: dict
    input_fields: list[InputFieldSchema] = Field(default_factory=list)


class ChatMessage(BaseModel):
    role: str
    content: str


class PortalExecuteRequest(BaseModel):
    inputs: dict = Field(default_factory=dict)
    conversation_history: list[ChatMessage] = Field(default_factory=list)
    conversation_id: uuid.UUID | None = None


class HITLPublicResponse(BaseModel):
    request_id: uuid.UUID
    workflow_name: str
    agent_label: str
    summary: str
    original_draft_text: str
    status: str
    decision: str | None = None
    edited_text: str | None = None
    refusal_reason: str | None = None
    resolved_output: dict = Field(default_factory=dict)
    expires_at: datetime
    resolved_at: datetime | None = None
    question: ReviewQuestionItem = Field(default_factory=ReviewQuestionItem)


class HITLDecisionRequest(BaseModel):
    """An answer. ``changes`` needs ``note``; ``answer`` needs ``choice`` or ``values``."""

    action: str = Field(pattern=r"^(accept|edit|refuse|changes|answer)$")
    edited_text: str | None = None
    refusal_reason: str | None = None
    note: str | None = Field(default=None, max_length=10_000)
    choice: str | None = Field(default=None, max_length=1_000)
    values: dict[str, Any] | None = None
    place: HITLDecisionPlace | None = None


class HITLDecisionResponse(BaseModel):
    request_id: uuid.UUID
    status: str


class HITLInboxItem(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    execution_history_id: uuid.UUID
    workflow_name: str
    agent_label: str
    summary: str
    text: str
    created_at: datetime
    expires_at: datetime | None = None
    question: ReviewQuestionItem = Field(default_factory=ReviewQuestionItem)
    can_decide: bool = True
    # Who decides when the step names people; empty means everyone who can open the workflow.
    deciders: list[str] = Field(default_factory=list)


class HITLInboxResponse(BaseModel):
    pending_total: int
    items: list[HITLInboxItem]


class HITLInboxLinkResponse(BaseModel):
    url: str


class HITLReviewSourceStep(BaseModel):
    """A step that can leave a review waiting."""

    node_id: str
    label: str
    kind: Literal["agent", "slack", "approval"]


class HITLReviewSource(BaseModel):
    """A workflow a HITL widget can show reviews from."""

    workflow_id: uuid.UUID
    workflow_name: str
    steps: list[HITLReviewSourceStep]


class HITLReviewSourcesResponse(BaseModel):
    sources: list[HITLReviewSource]


class HITLDashboardCountsResponse(BaseModel):
    """Pending reviews each dashboard's HITL widgets show the caller, by dashboard id."""

    counts: dict[str, int]


class PendingReviewSeedRequest(BaseModel):
    """A review planted on a workflow without running it."""

    summary: str = Field(min_length=1, max_length=2000)
    draft_text: str = Field(min_length=1)
    trigger_source: str | None = Field(default=None, max_length=50)
    inputs: dict = Field(default_factory=dict)


class PendingReviewSeedResponse(BaseModel):
    request_id: uuid.UUID
    execution_history_id: uuid.UUID
    status: str


class CodexFollowupPublicResponse(BaseModel):
    request_id: uuid.UUID
    workflow_name: str
    codex_label: str
    summary: str
    question: str
    task_prompt: str
    repository_url: str
    base_branch: str
    branch_name: str
    status: str
    answer_text: str | None = None
    resolved_output: dict = Field(default_factory=dict)
    expires_at: datetime
    answered_at: datetime | None = None


class CodexFollowupAnswerRequest(BaseModel):
    answer_text: str = Field(min_length=1)


class CodexFollowupAnswerResponse(BaseModel):
    request_id: uuid.UUID
    status: str


class AnalyticsStatsResponse(BaseModel):
    total_executions: int
    success_count: int
    error_count: int
    success_rate: float
    error_rate: float
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    total_executions_24h: int
    success_count_24h: int
    error_count_24h: int
    avg_latency_24h_ms: float
    time_saved_minutes: float = 0.0


class TimeSeriesMetricsResponse(BaseModel):
    time_buckets: list[str]
    executions: list[int]
    successes: list[int]
    errors: list[int]
    avg_latency_ms: list[float]


class WorkflowBreakdownItem(BaseModel):
    workflow_id: uuid.UUID
    workflow_name: str
    execution_count: int
    success_count: int
    error_count: int
    success_rate: float
    error_rate: float
    avg_latency_ms: float
    time_saved_minutes: float | None = None


class WorkflowBreakdownResponse(BaseModel):
    items: list[WorkflowBreakdownItem] = Field(default_factory=list)


class NodeTypeSeriesItem(BaseModel):
    node_type: str
    total: float
    average: float | None = None
    values: list[float | None]


class NodeTypeAnalyticsResponse(BaseModel):
    time_buckets: list[str] = Field(default_factory=list)
    most_duration: list[NodeTypeSeriesItem] = Field(default_factory=list)
    most_errors: list[NodeTypeSeriesItem] = Field(default_factory=list)
    most_calls: list[NodeTypeSeriesItem] = Field(default_factory=list)


# ── Templates ────────────────────────────────────────────────────────────────


class TemplateVisibility(str, Enum):
    everyone = "everyone"
    specific_users = "specific_users"


class WorkflowTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    nodes: list[dict] = Field(default_factory=list)
    edges: list[dict] = Field(default_factory=list)
    canvas_snapshot: str | None = None
    visibility: TemplateVisibility = TemplateVisibility.everyone
    shared_with: list[str] = Field(default_factory=list)
    shared_with_teams: list[str] = Field(default_factory=list)


class WorkflowTemplateResponse(BaseModel):
    id: uuid.UUID
    author_id: uuid.UUID
    author_name: str | None = None
    name: str
    description: str | None = None
    tags: list[str]
    nodes: list[dict]
    edges: list[dict]
    canvas_snapshot: str | None = None
    visibility: TemplateVisibility
    shared_with: list[str]
    shared_with_teams: list[str] = Field(default_factory=list)
    use_count: int
    created_at: datetime

    class Config:
        from_attributes = True


class NodeTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    node_type: str = Field(min_length=1, max_length=100)
    node_data: dict = Field(default_factory=dict)
    visibility: TemplateVisibility = TemplateVisibility.everyone
    shared_with: list[str] = Field(default_factory=list)
    shared_with_teams: list[str] = Field(default_factory=list)


class NodeTemplateResponse(BaseModel):
    id: uuid.UUID
    author_id: uuid.UUID
    author_name: str | None = None
    name: str
    description: str | None = None
    tags: list[str]
    node_type: str
    node_data: dict
    visibility: TemplateVisibility
    shared_with: list[str]
    shared_with_teams: list[str] = Field(default_factory=list)
    use_count: int
    created_at: datetime

    class Config:
        from_attributes = True


class UpdateWorkflowTemplateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    tags: list[str] | None = None
    visibility: TemplateVisibility | None = None
    shared_with: list[str] | None = None
    shared_with_teams: list[str] | None = None


class UpdateNodeTemplateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    tags: list[str] | None = None
    visibility: TemplateVisibility | None = None
    shared_with: list[str] | None = None
    shared_with_teams: list[str] | None = None


class CreateTemplateRequest(BaseModel):
    kind: str = Field(..., pattern="^(workflow|node)$")
    workflow: WorkflowTemplateCreate | None = None
    node: NodeTemplateCreate | None = None


class TemplateListResponse(BaseModel):
    workflow_templates: list[WorkflowTemplateResponse] = Field(default_factory=list)
    node_templates: list[NodeTemplateResponse] = Field(default_factory=list)


# ---------- Generated Files ----------


class PreviousFileVersion(BaseModel):
    """The one earlier version Heym keeps of a file that Chat wrote again."""

    saved_at: datetime
    size_bytes: int
    # The file is back at its earlier version, and this describes the change it left.
    restored: bool


class RestorePreviousFileRequest(BaseModel):
    # True goes back to the earlier version, false brings the change back.
    restored: bool


class GoogleDriveExportRequest(BaseModel):
    credential_id: uuid.UUID


class GoogleDriveExportResponse(BaseModel):
    id: str
    name: str
    # "file": stored as it is, a PDF for example.
    kind: Literal["document", "spreadsheet", "file"]
    url: str


class GeneratedFileResponse(BaseModel):
    id: uuid.UUID
    filename: str
    mime_type: str
    size_bytes: int
    workflow_id: uuid.UUID | None = None
    source_node_label: str | None = None
    download_url: str = ""
    authenticated_download_url: str = ""
    is_shared: bool = False
    shared_by: str | None = None
    shared_by_team: str | None = None
    shared_with_my_teams: bool = False
    created_at: datetime
    # Only its owner sees that an earlier version exists.
    previous: PreviousFileVersion | None = None


class FileTeamSharingRequest(BaseModel):
    enabled: bool
    # Only these teams, each one the owner belongs to; None means every team of the owner.
    team_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)


class FileTeamSharingResponse(BaseModel):
    enabled: bool
    shared_team_count: int


class FileAccessTokenResponse(BaseModel):
    id: uuid.UUID
    token: str
    download_url: str = ""
    basic_auth_enabled: bool = False
    expires_at: datetime | None = None
    download_count: int = 0
    max_downloads: int | None = None
    created_at: datetime


class FileUploadMintResponse(BaseModel):
    file_upload_required: bool = True
    curl: str
    upload_url: str
    expires_at: str
    max_size_mb: int
    allowed_types: list[str]
    slot_id: str
    instructions: str


MAX_FILE_SHARE_DOWNLOADS = 2_147_483_647


class _FileShareSettingsBase(BaseModel):
    expires_hours: int | None = None
    basic_auth_password: str | None = None
    max_downloads: int | None = Field(None, le=MAX_FILE_SHARE_DOWNLOADS)

    @field_validator("expires_hours")
    @classmethod
    def _validate_expires_hours(cls, value: int | None) -> int | None:
        if value is None or value <= 0:
            return value
        try:
            expiry = datetime.now(timezone.utc) + timedelta(hours=value)
        except OverflowError as exc:
            raise ValueError("expires_hours puts the expiry date after year 9999") from exc
        if expiry.year > 9999:
            raise ValueError("expires_hours puts the expiry date after year 9999")
        return value


class CreateFileShareRequest(_FileShareSettingsBase):
    pass


class BulkFileTeamSharingRequest(BaseModel):
    file_ids: list[uuid.UUID] = Field(min_length=1)
    enabled: bool


class BulkCreateFileShareRequest(_FileShareSettingsBase):
    file_ids: list[uuid.UUID] = Field(min_length=1)


class BulkFileOperationResponse(BaseModel):
    succeeded: list[uuid.UUID] = Field(default_factory=list)
    failed: list[uuid.UUID] = Field(default_factory=list)


class BulkFileDownloadRequest(BaseModel):
    file_ids: list[uuid.UUID] = Field(min_length=1)


class BulkFileDeleteRequest(BaseModel):
    file_ids: list[uuid.UUID] = Field(min_length=1)


class FileListResponse(BaseModel):
    files: list[GeneratedFileResponse] = Field(default_factory=list)
    total: int = 0


# ---------- Data Tables ----------


class DataTableColumnDef(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    name: str = Field(min_length=1, max_length=255)
    type: str = Field(default="string", pattern=r"^(string|number|boolean|date|json)$")
    required: bool = False
    defaultValue: object = None  # noqa: N815
    unique: bool = False
    order: int = 0


class DataTableCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    columns: list[DataTableColumnDef] = Field(default_factory=list)


class DataTableUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    columns: list[DataTableColumnDef] | None = None


class DataTableResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    columns: list[dict] = Field(default_factory=list)
    owner_id: uuid.UUID
    row_count: int = 0
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class DataTableListResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    column_count: int = 0
    row_count: int = 0
    owner_id: uuid.UUID
    is_shared: bool = False
    shared_by: str | None = None
    shared_by_team: str | None = None
    permission: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class DataTableSchemaGenerateRequest(BaseModel):
    credential_id: uuid.UUID
    model: str
    prompt: str = Field(min_length=1, max_length=10000)
    existing_columns: list[DataTableColumnDef] | None = None


class DataTableSchemaSuggestionResponse(BaseModel):
    name: str
    description: str | None = None
    columns: list[DataTableColumnDef] = Field(default_factory=list)


class DecisionQuestionSuggestion(BaseModel):
    """One drafted decision question, in the shape the node panel stores."""

    id: str
    type: str
    instructions: str
    criteriaTrue: str | None = None  # noqa: N815 - matches the node data shape
    criteriaFalse: str | None = None  # noqa: N815
    options: list[dict[str, str]] | None = None
    levels: list[str] | None = None


class DecisionQuestionsGenerateRequest(BaseModel):
    credential_id: uuid.UUID
    model: str
    prompt: str = Field(min_length=1, max_length=10000)
    existing_question_ids: list[str] = Field(default_factory=list)
    state_sample: str | None = None
    image_names: list[str] = Field(default_factory=list)


class DecisionQuestionsSuggestionResponse(BaseModel):
    state: str | None = None
    questions: list[DecisionQuestionSuggestion] = Field(default_factory=list)


class DataTableRowCreate(BaseModel):
    data: dict = Field(default_factory=dict)


class DataTableRowUpdate(BaseModel):
    data: dict = Field(default_factory=dict)


class DataTableRowResponse(BaseModel):
    id: uuid.UUID
    table_id: uuid.UUID
    data: dict = Field(default_factory=dict)
    created_by: uuid.UUID | None = None
    updated_by: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class DataTableShareRequest(BaseModel):
    email: EmailStr
    permission: str = Field(default="read", pattern=r"^(read|write)$")


class DataTableShareResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    name: str
    permission: str
    shared_at: datetime


class DataTableTeamShareRequest(BaseModel):
    team_id: uuid.UUID
    permission: str = Field(default="read", pattern=r"^(read|write)$")


class DataTableTeamShareResponse(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    team_name: str
    permission: str
    shared_at: datetime


class DataTableImportResponse(BaseModel):
    imported: int = 0
    errors: list[dict] = Field(default_factory=list)
    total: int = 0


class ScheduleEvent(BaseModel):
    workflow_id: uuid.UUID
    workflow_name: str
    description: str | None = None
    scheduled_at: datetime


class ScheduleListResponse(BaseModel):
    events: list[ScheduleEvent]
    total: int


class ExecutionTokenCreate(BaseModel):
    ttl_seconds: int = Field(ge=60, le=315360000)


class ExecutionTokenResponse(BaseModel):
    id: uuid.UUID
    token: str
    expires_at: datetime
    created_at: datetime
    revoked: bool

    class Config:
        from_attributes = True


class ExecutionTokenListItem(BaseModel):
    """Execution token metadata only. The token value is returned once, at creation."""

    id: uuid.UUID
    creator_id: uuid.UUID
    creator_email: str
    expires_at: datetime
    created_at: datetime
    revoked: bool


class LLMPricingRow(BaseModel):
    """Merged view: global pricing rows + this user's overrides applied."""

    id: uuid.UUID
    provider: str | None
    model: str
    operator: str
    input_per_1m_usd: Decimal
    output_per_1m_usd: Decimal
    context_window: int | None = None
    source: str
    is_override: bool
    is_custom: bool
    override_id: uuid.UUID | None = None
    updated_at: datetime


# At least 1,000, so that "128" meant as 128K does not make every run compress its context.
ContextWindow = Annotated[int, Field(ge=1_000, le=100_000_000)]


class LLMPricingPatch(BaseModel):
    # Zero is a real price: local models and some providers do not charge for a side.
    input_per_1m_usd: Decimal = Field(ge=Decimal("0"))
    output_per_1m_usd: Decimal = Field(ge=Decimal("0"))
    # Left out keeps the user's value, null goes back to what Heym knows.
    context_window: ContextWindow | None = None
    note: str | None = None


class LLMPricingCustomCreate(BaseModel):
    model: str = Field(min_length=1, max_length=200)
    input_per_1m_usd: Decimal = Field(ge=Decimal("0"))
    output_per_1m_usd: Decimal = Field(ge=Decimal("0"))
    context_window: ContextWindow | None = None
    note: str | None = None


class LLMPricingSyncStatus(BaseModel):
    last_synced_at: datetime | None
    total_rows: int
    override_rows: int


TraceTimeRange = Literal["1h", "24h", "7d", "30d", "all"]


class TraceStatsRangeMeta(BaseModel):
    start: datetime | None
    end: datetime
    bucket_seconds: int


class TraceStatsKpis(BaseModel):
    total_calls: int
    success_calls: int
    error_calls: int
    error_pct: float
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    total_cost_usd: Decimal
    avg_latency_ms: float
    unpriced_models: list[str]


class TraceStatsByModel(BaseModel):
    model: str
    provider: str | None
    calls: int
    total_tokens: int
    cost_usd: Decimal
    is_priced: bool
    is_other: bool = False
    output_tokens_per_second: float | None = None


class TraceStatsByTime(BaseModel):
    bucket_start: datetime
    calls: int
    success: int
    error: int
    total_tokens: int
    cost_usd: Decimal


class TraceStatsResponse(BaseModel):
    range: TraceStatsRangeMeta
    kpis: TraceStatsKpis
    by_model: list[TraceStatsByModel]
    by_time: list[TraceStatsByTime]


class AnalysisNoteEditor(BaseModel):
    id: uuid.UUID
    name: str


class AnalysisNoteResponse(BaseModel):
    content: str
    revision: int
    updated_by: AnalysisNoteEditor | None = None
    updated_at: datetime | None = None


class AnalysisNoteSaveRequest(BaseModel):
    content: str
    base_revision: int


class SsoSettingsUpdate(BaseModel):
    enabled: bool | None = None
    issuer: str | None = None
    client_id: str | None = None
    # Empty string means "leave the stored secret alone", which is what the masked
    # editor field posts back when the admin does not retype it.
    client_secret: str | None = None
    scopes: str | None = None
    button_label: str | None = None
    auto_provision_users: bool | None = None
    allowed_email_domains: str | None = None
    password_login_disabled: bool | None = None


class SsoSettingsResponse(BaseModel):
    enabled: bool
    issuer: str
    client_id: str
    client_secret_set: bool
    scopes: str
    button_label: str
    auto_provision_users: bool
    allowed_email_domains: str
    password_login_disabled: bool
    last_test_ok: bool
    last_test_at: datetime | None
    redirect_uri: str
    # Whether at least one instance admin could still sign in with a password if the
    # identity provider became unreachable.
    break_glass_ready: bool = False

    @classmethod
    def from_row(
        cls, row: Any, *, redirect_uri: str, break_glass_ready: bool = False
    ) -> "SsoSettingsResponse":
        """Build the admin payload. The client secret is reported, never returned."""
        return cls(
            enabled=row.enabled,
            issuer=row.issuer,
            client_id=row.client_id,
            client_secret_set=bool(row.encrypted_client_secret),
            scopes=row.scopes,
            button_label=row.button_label,
            auto_provision_users=row.auto_provision_users,
            allowed_email_domains=row.allowed_email_domains,
            password_login_disabled=row.password_login_disabled,
            last_test_ok=row.last_test_ok,
            last_test_at=row.last_test_at,
            redirect_uri=redirect_uri,
            break_glass_ready=break_glass_ready,
        )


class SsoTestRequest(BaseModel):
    # Lets an administrator test a connection before saving it. When this differs from the
    # stored issuer the result is reported but not recorded, because `last_test_ok` licenses
    # the stored configuration, not a draft one.
    issuer: str | None = None


class SsoTestResponse(BaseModel):
    ok: bool
    issuer: str | None = None
    authorization_endpoint: str | None = None
    token_endpoint: str | None = None
    jwks_uri: str | None = None
    userinfo_endpoint: str | None = None
    error: str | None = None


class SsoStatusResponse(BaseModel):
    enabled: bool
    button_label: str
    password_login_enabled: bool


class ClusterInstanceResponse(BaseModel):
    id: str
    name: str
    role: str
    enabled: bool
    weight: int
    weight_configured: bool
    version: str
    docker_ok: bool
    db_latency_ms: float
    live: bool
    compatible: bool
    # False while no process of the instance has synced its Kubernetes credentials;
    # dispatch skips it until one has. Always True when that feature is off.
    credentials_synced: bool = True
    # Fingerprints (not keys) of the key it encrypts with and every key it decrypts
    # with, so an admin can see where a key rotation stands.
    primary_fingerprint: str = ""
    decrypt_fingerprints: list[str] = []
    heartbeat_at: datetime | None = None


class ClusterInstanceUpdate(BaseModel):
    name: str
    enabled: bool
    weight: int


class ClusterSettingsResponse(BaseModel):
    cluster_enabled: bool
    automatic_weighting: bool
    instances: list[ClusterInstanceResponse]
    placement_ratio: dict[str, int]


class ClusterSettingsUpdate(BaseModel):
    automatic_weighting: bool | None = None
    instances: dict[str, ClusterInstanceUpdate] | None = None
