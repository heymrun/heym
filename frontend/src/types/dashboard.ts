import type { ReviewQuestion } from "@/types/review";
import type { HighlightPayload } from "@/types/workflow";

export interface ChartSeries {
  name: string;
  // number[] for pie/bar/line; [x, y] tuples for scatter
  data: number[] | (number | null)[][];
}

/** One pending human review shown in a HITL widget carousel. */
export interface HitlWidgetItem {
  id: string;
  workflow_id?: string;
  execution_history_id?: string;
  workflow_name: string;
  agent_label: string;
  summary: string;
  text: string;
  created_at?: string;
  question?: ReviewQuestion;
  /** False when the step names other people to decide; `deciders` holds their names. */
  can_decide?: boolean;
  deciders?: string[];
}

/** What waits for a HITL widget's viewer: the first reviews, and how many there are in all. */
export interface HitlQueue {
  pending_total: number;
  items: HitlWidgetItem[];
}

/** Which reviews a HITL widget shows: one workflow's, or one step's of it. */
export interface HitlFilter {
  workflow_id: string;
  node_id: string | null;
}

/** A step that can leave a review waiting: an agent, a Slack question or an approval step. */
export interface HitlSourceStep {
  node_id: string;
  label: string;
  kind: "agent" | "slack" | "approval";
}

/** A workflow a HITL widget can show reviews from. */
export interface HitlSource {
  workflow_id: string;
  workflow_name: string;
  steps: HitlSourceStep[];
}

/** Tone of a status chip in a table widget's status column. */
export type StatusTone = "success" | "attention" | "failure" | "waiting" | "neutral";

export interface GanttTask {
  id: string;
  label: string;
  start: string;
  end: string;
  progress?: number;
  dependencies?: string[];
}

export interface DiagramEntity {
  id: string;
  label: string;
  fields?: { name: string; type?: string; key?: "PK" | "FK" | "PK/FK" | "" }[];
}

export interface DiagramRelation {
  source: string;
  target: string;
  sourceField?: string | null;
  targetField?: string | null;
  label?: string;
  cardinality?: "one-to-one" | "one-to-many" | "many-to-one" | "many-to-many";
}

export interface ChartPayload {
  tasks?: GanttTask[];
  entities?: DiagramEntity[];
  relations?: DiagramRelation[];
  type:
    | "pie"
    | "bar"
    | "line"
    | "area"
    | "table"
    | "numeric"
    | "gauge"
    | "scatter"
    | "proportion"
    | "gantt"
    | "erDiagram"
    | "barGauge"
    | "text"
    | "html"
    | "hitl";
  orientation?: "horizontal" | "vertical";
  labels?: string[];
  series?: ChartSeries[];
  columns?: string[];
  rows?: unknown[][];
  // Table column rendered as status chips, and the tone of each value in it.
  statusColumn?: string;
  statusTones?: Record<string, StatusTone>;
  // Table column whose cells are URLs shown as a button that opens them in a new tab.
  linkColumn?: string;
  linkLabel?: string;
  value?: number | string | null;
  // Markdown content for the `text` chart type.
  text?: string;
  // When true, GFM task list checkboxes can be toggled from the dashboard.
  text_interactive?: boolean;
  // Author HTML for the `html` chart type, rendered in a sandboxed frame (htmlWidgetDocument.ts).
  html?: string;
  html_action_node_id?: string;
  // The widget's template reads `heym.actor`, so its frame gets the viewer's name and email.
  html_actor?: boolean;
  unit?: string;
  decimals?: number;
  min?: number;
  max?: number;
  title?: string;
  // Optional external link set on the chartOutput node; rendered as an icon in the widget title.
  url?: string;
  // HITL carousel. Live widgets omit items and load the signed-in user's inbox.
  // The add-widget preview passes sample items so the carousel renders offline.
  pending_total?: number;
  items?: HitlWidgetItem[];
  // HITL carousel: only reviews from this workflow (and step). Absent shows every review.
  filter?: HitlFilter | null;
  // HITL carousel: all of its sources, when there is more than the one in `filter`.
  filters?: HitlFilter[];
}

/** A file-run widget before any drop: the file its workflow's File Upload trigger takes. */
/** A start field of the workflow a run widget runs. */
export interface RunWidgetField {
  key: string;
  defaultValue: string | null;
}

/**
 * The run widget (chart type fileRun). `mode` says what its workflow takes: a dropped file,
 * its start fields, or nothing. A payload without a mode takes a file.
 */
export interface FileRunPayload {
  type: "fileRun";
  mode?: "file" | "form" | "run";
  file_label?: string;
  max_size_mb?: number;
  allowed_types?: string[];
  input_fields?: RunWidgetField[];
}

/** A finished run widget run, shaped like a file drop's result. */
export interface WidgetRunResult {
  run_id: string | null;
  status: string;
  output: Record<string, unknown>;
}

/** Every widget is a chart, except the file-run widget that runs a workflow on a file. */
export type WidgetType = ChartPayload["type"] | "fileRun";

export type WidgetActionData = null | boolean | number | string
  | WidgetActionData[] | { [key: string]: WidgetActionData };

export interface WidgetActionEvent {
  message: string | null;
  data: WidgetActionData;
}

/** The signed-in person a widget is shown to: `heym.actor` in its HTML, `$actor` in the run they start. */
export interface WidgetActor {
  userEmail: string;
  userName: string;
}

export type RunWidgetAction = (nodeId: string, event: WidgetActionEvent) => Promise<void>;

/** A single-use upload link for one drop on a file-run widget. */
export interface FileRunSlot {
  upload_url: string;
  expires_at: string;
  max_size_mb: number;
  allowed_types: string[];
  slot_id: string;
}

export interface WidgetLayout {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface DashboardWidget {
  id: string;
  workflow_id: string;
  title: string;
  description: string | null;
  chart_type: WidgetType;
  layout: WidgetLayout;
  cache_ttl_seconds: number;
  position: number;
  /** Row link of a table widget: rows open this dashboard with ?record=<record field>. */
  link_dashboard_id: string | null;
  link_record_field: string | null;
  link_label_field: string | null;
  /** Whether the viewer can open the linked dashboard; rows are clickable only then. */
  link_accessible: boolean;
  /** HITL widgets: the workflow (and step) whose reviews it shows; null shows every review. */
  hitl_filter?: HitlFilter | null;
  /** HITL widgets: every source when there are several; `hitl_filter` is then the first. */
  hitl_sources?: HitlFilter[];
  updated_at: string;
  /** An AI fine-tune's answer only: the Edit History snapshot that reverts it. */
  previous_version_number?: number | null;
}

/** A widget change a chat turn made, from its `dashboard` stream event. */
export interface ChatWidgetChange {
  action: string;
  dashboardId: string;
  widgetId: string | null;
  /** The snapshot from before the change, when reverting to it undoes the change. */
  previousVersion: number | null;
}

/** Which `?record=` values a dashboard accepts as a detail page. */
export type RecordFormat = "id" | "number" | "uuid" | "email";

/** The caller's access to a dashboard. */
export type DashboardPermission = "owner" | "write" | "read";
export type DashboardSharePermission = "read" | "write";

export interface DashboardSummary {
  id: string;
  name: string;
  permission: DashboardPermission;
  /** Set only on dashboards shared with the caller. */
  owner_name: string | null;
  shared_by: string | null;
  record_format: RecordFormat;
  updated_at: string;
}

export interface DashboardData extends DashboardSummary {
  widgets: DashboardWidget[];
}

export interface DashboardShare {
  id: string;
  user_id: string;
  email: string;
  name: string | null;
  permission: DashboardSharePermission;
  shared_at: string;
}

export interface DashboardTeamShare {
  id: string;
  team_id: string;
  team_name: string;
  permission: DashboardSharePermission;
  shared_at: string;
}

export interface WidgetDataResponse {
  widget_id: string;
  payload: ChartPayload | FileRunPayload | null;
  cached: boolean;
  computed_at: string | null;
  error?: string | null;
  highlight?: HighlightPayload | null;
}

export interface WidgetCreateRequest {
  title: string;
  description?: string | null;
  chart_type: WidgetType;
  layout: WidgetLayout;
  cache_ttl_seconds: number;
  /** For a file-run widget: the workflow with a File Upload trigger it runs. */
  workflow_id?: string;
  /** For a table widget: the data table whose rows it shows, in `columns`, without AI. */
  data_table_id?: string;
  columns?: string[];
  /** With `data_table_id`: only the rows whose column equals the detail page's `$page.record`. */
  page_record_column?: string;
}

export interface WidgetUpdateRequest {
  title?: string;
  description?: string | null;
  chart_type?: ChartPayload["type"];
  layout?: WidgetLayout;
  cache_ttl_seconds?: number;
  /** Send with link_record_field to set the row link, or as null to remove it. */
  link_dashboard_id?: string | null;
  link_record_field?: string | null;
  link_label_field?: string | null;
  /** HITL widgets: send null to show every review; leave out to keep the current choice. */
  hitl_filter?: HitlFilter | null;
}
