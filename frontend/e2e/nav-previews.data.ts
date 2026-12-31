/** Fictional company data behind the pictures of the pages, by API path. */

/** A Thursday, so the calendar shows a full week. */
export const NOW = new Date("2026-12-17T10:30:00Z");
/** The Chat page opens UUIDs only. */
export const CHAT_ID = "00000000-0000-4000-8000-000000000001";
/** The workflow on the canvas of the editor. */
export const EDITOR_ID = "00000000-0000-4000-8000-000000000101";

const DAY = 1440;
const ago = (minutes: number): string => new Date(NOW.getTime() - minutes * 60_000).toISOString();
const ME = { id: "u-1", name: "Alex Morgan", email: "alex@example.com" };
const SAM = { id: "u-2", name: "Sam Reed", email: "sam@example.com" };
const KIM = { id: "u-3", name: "Kim Vale", email: "kim@example.com" };
const mine = { is_shared: false, shared_by: null, shared_by_team: null };

const NAMES = [
  "Answer new leads", "Check incoming invoices", "Weekly sales report", "Review supplier contracts",
  "Sort the support inbox", "Summarize customer calls",
];

const workflow = (
  id: number, description: string, first_node_type: string, trigger_status: string,
  minutes: number, folder_id: string | null = null,
): object => ({
  id: `w-${id}`, name: NAMES[id], description, folder_id, first_node_type, trigger_status,
  scheduled_for_deletion: null, created_at: ago(DAY * 20), updated_at: ago(minutes),
});
const WORKFLOWS = [
  workflow(0, "Writes a reply to every new lead and adds it to the CRM", "textInput", "api", 9),
  workflow(1, "Reads the PDF, checks the amounts and asks for approval", "imapTrigger", "listening", 48),
  workflow(2, "Collects the numbers and sends them to the sales team", "cron", "scheduled", 180),
  workflow(3, "Finds risky clauses and suggests a change", "textInput", "manual", DAY),
  workflow(4, "Answers simple questions and hands over the rest", "slackTrigger", "listening", DAY * 2, "fo-1"),
  workflow(5, "Turns a recording into decisions and next steps", "textInput", "portal", DAY * 3, "fo-1"),
];
const folder = (id: string, name: string, workflows: object[]): object => ({
  id, name, parent_id: null, icon: null, children: [], workflows,
});

const card = (id: number, column: number, position: number, title: string, fields: object = {}, run_status = "idle"): object => ({
  id: `card-${id}`, board_id: "b-1", column_id: `col-${column}`, title, content: "", position,
  run_status, card_metadata: {}, edit_version: "1", created_at: ago(DAY), updated_at: ago(30),
  fields: { assignee_user_id: null, priority: null, due_date: null, labels: [], ...fields },
});
const BOARD = {
  id: "b-1", name: "Customer requests", description: null, mapper_model: null,
  mapper_credential_id: null, mapper_credential_name: null, permission: "owner", auto_advance: false,
  updated_at: ago(5),
};

const HOURS = [2, 4, 6, 8, 10];
/** Monday to Friday of the week around NOW. */
const EVENTS = [14, 15, 16, 17, 18].flatMap((day, index) =>
  HOURS.filter((_, hour) => (hour + index) % 2 === 0).map((hour, slot) => ({
    workflow_id: `w-${(index + slot) % 6}`, workflow_name: NAMES[(index + slot) % 6], description: null,
    scheduled_at: `2026-12-${day}T${String(hour).padStart(2, "0")}:00:00Z`,
  })));

const BUCKETS = Array.from({ length: 7 }, (_, index) => ago(DAY * (6 - index)));
const RUNS = [118, 132, 127, 164, 151, 178, 192];
const FAILED = [4, 3, 6, 2, 3, 2, 1];
const COST = ["1.40", "1.72", "1.55", "2.20", "1.90", "2.41", "2.60"];
const MODELS = ["gpt-5", "claude-sonnet-5", "gemini-3-flash"];

const trace = (id: number, node_label: string, elapsed_ms: number, total_tokens: number, cost_usd: string, status = "success"): object => ({
  id: `t-${id}`, created_at: ago(4 + id * 11), source: "workflow", request_type: "chat.completions",
  provider: "openai", model: MODELS[id % 3], credential_id: "c-1", credential_name: "OpenAI",
  workflow_id: `w-${id % 6}`, workflow_name: NAMES[id % 6], node_id: "n", node_label, status, elapsed_ms,
  prompt_tokens: total_tokens - 320, completion_tokens: 320, total_tokens, cost_usd, is_priced: true,
});

const alert = (id: number, name: string, alert_type: string, condition_summary: string, config: object, state: string, value: number): object => ({
  id: `a-${id}`, owner_id: ME.id, name, description: null, alert_type,
  scope: id % 2 ? "system" : "workflow", workflow_id: id % 2 ? null : `w-${id}`,
  workflow_name: id % 2 ? null : NAMES[id], config, condition_summary, enabled: true,
  notify_workflow_id: null, notify_workflow_name: null, state, renotify_mode: "on_recovery",
  cooldown_minutes: null, check_interval_seconds: 60, last_evaluated_at: ago(1),
  last_triggered_at: ago(id ? DAY * id : 12), last_observed_value: value,
  unacknowledged_count: state === "triggered" ? 1 : 0, is_owner: true, created_at: ago(DAY * 9),
  updated_at: ago(DAY),
});

const table = (id: number, name: string, description: string, column_count: number, row_count: number, minutes: number, shared_by: string | null = null): object => ({
  id: `dt-${id}`, name, description, column_count, row_count, owner_id: ME.id, is_shared: !!shared_by,
  shared_by, shared_by_team: null, permission: shared_by ? "write" : null, created_at: ago(DAY * 12),
  updated_at: ago(minutes),
});

const widget = (id: string, title: string, chart_type: string, layout: object, position: number): object => ({
  id, workflow_id: `w-${id}`, title, description: null, chart_type, layout, cache_ttl_seconds: 300,
  position, link_dashboard_id: null, link_record_field: null, link_label_field: null,
  link_accessible: false, updated_at: ago(60),
});
const PAYLOADS: Record<string, object> = {
  open: { type: "numeric", value: 48 },
  won: { type: "numeric", value: 12 },
  value: { type: "numeric", value: 86400, unit: "€" },
  sources: { type: "bar", labels: ["Website", "Fair", "Email", "Partner"], series: [{ name: "Leads", data: [21, 16, 11, 7] }] },
  trend: { type: "area", labels: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], series: [{ name: "Replies", data: [14, 19, 17, 26, 24, 31, 38] }] },
};
const SALES = {
  id: "d-1", name: "Sales", permission: "owner", owner_name: null, shared_by: null, record_format: "id",
  updated_at: ago(20),
};

const store = (id: number, name: string, description: string, vector_count: number, shared_by: string | null = null): object => ({
  id: `v-${id}`, name, description, collection_name: `store_${id}`, created_at: ago(DAY * 14),
  updated_at: ago(DAY * id), is_shared: !!shared_by, shared_by, shared_by_team: null,
  stats: { vector_count, points_count: vector_count, status: "green" }, backend: "qdrant",
  permission: shared_by ? "read" : "owner",
});

const variable = (id: number, name: string, value: unknown, value_type: string): object => ({
  id: `g-${id}`, name, value, value_type, created_at: ago(DAY * 8), updated_at: ago(DAY * id + 30), ...mine,
});

const template = (id: number, name: string, description: string, tags: string[], use_count: number, types: string[]): object => ({
  id: `tp-${id}`, author_id: ME.id, author_name: [ME, SAM, KIM][id % 3].name, name, description, tags,
  nodes: types.map((type, index) => ({ id: `n-${index}`, type, position: { x: index * 260, y: (index % 2) * 90 }, data: { label: type } })),
  edges: types.slice(1).map((_, index) => ({ id: `e-${index}`, source: `n-${index}`, target: `n-${index + 1}` })),
  canvas_snapshot: null, visibility: "everyone", shared_with: [], shared_with_teams: [], use_count,
  created_at: ago(DAY * (id + 2)),
});

const file = (id: number, filename: string, mime_type: string, size_bytes: number, minutes: number, source_node_label: string | null): object => ({
  id: `f-${id}`, filename, mime_type, size_bytes, workflow_id: `w-${id}`, source_node_label,
  download_url: "", authenticated_download_url: "", shared_with_my_teams: false, created_at: ago(minutes), ...mine,
});

const credential = (id: number, name: string, type: string, masked_value: string | null, shared_by: string | null = null): object => ({
  id: `c-${id}`, name, type, masked_value, header_key: null, created_at: ago(DAY * (id + 3)),
  is_shared: !!shared_by, shared_by,
});
const CREDENTIALS = [
  credential(1, "OpenAI", "openai", "sk-...4f2a"),
  credential(2, "Support inbox", "imap", "support@example.com"),
  credential(3, "Sales Slack", "slack_bot", "xoxb-...91c0", SAM.email),
  credential(4, "Google Sheets", "google_sheets", null),
  credential(5, "Company GitHub", "github", "ghp_...7d3e"),
  credential(6, "Customer database", "supabase", "eyJh...m0Qs", KIM.email),
];

const suite = (id: number, name: string, description: string, suite_type = "prompt"): object => ({
  id: `s-${id}`, name, description, suite_type, created_at: ago(DAY * id), updated_at: ago(DAY * id),
});
const testCase = (id: number, input: string, expected_output: string): object => ({
  id: `tc-${id}`, suite_id: "s-1", input, expected_output, input_mode: "text", expected_mode: "text",
  order_index: id, created_at: ago(DAY), updated_at: ago(DAY),
});

const team = (id: number, name: string, description: string, member_count: number, by = ME): object => ({
  id: `team-${id}`, name, description, creator_id: by.id, creator_email: by.email, creator_name: by.name,
  member_count, created_at: ago(DAY * 10 * (id + 1)),
});

const LOG = [
  "INFO  Application startup complete", "INFO  Scheduler started, 12 workflows on a schedule",
  "INFO  Run started: Answer new leads", "INFO  Node finished: Agent (1.8 s)",
  "INFO  Run finished: Answer new leads (4.2 s)", "INFO  Run started: Check incoming invoices",
  "WARN  Retry 1 of 3: HTTP node answered 503", "INFO  Node finished: HTTP (0.9 s)",
  "INFO  Waiting for approval: Check incoming invoices", "INFO  Run started: Weekly sales report",
  "INFO  Node finished: DataTable (0.1 s)", "INFO  Node finished: LLM (2.6 s)",
  "INFO  File saved to Drive: sales-week-51.xlsx", "INFO  Run finished: Weekly sales report (21.4 s)",
  "INFO  Alert recovered: Invoice errors", "INFO  Run started: Sort the support inbox",
  "INFO  Node finished: Agent (2.2 s)", "INFO  Run finished: Sort the support inbox (3.9 s)",
];

const conversation = (id: number, title: string, minutes: number, is_pinned = false): object => ({
  id: CHAT_ID.replace(/1$/, String(id)), title, source: "chat", client: null, is_pinned, is_running: false, has_unread: false,
  created_at: ago(minutes + 3), updated_at: ago(minutes),
});
const CONVERSATIONS = [
  conversation(1, "Compare the two printer offers", 3),
  conversation(2, "Weekly sales report", 95),
  conversation(3, "Answer new leads by email", DAY),
  conversation(4, "Onboarding checklist", DAY * 2),
  conversation(5, "Clean up the customer table", DAY * 3),
];

const step = (label: string, type: string, x: number, y: number, data: object = {}): object => ({
  id: label, type, position: { x, y }, data: { label, ...data },
});
const connect = (source: string, target: string, handles: object = {}): object => ({
  id: `${source}-${target}`, source, target, ...handles,
});
const asTool = { sourceHandle: "tool-output", targetHandle: "tool-input" };
/** The tools sit above the agent, because its tools handle is on the top edge. */
const REFUND = {
  ...workflow(4, "Checks the order and the rules, then a person approves the refund", "textInput", "manual", 25),
  id: EDITOR_ID, name: "Refund requests", owner_id: ME.id, owner_name: ME.name, permission: "owner",
  auth_type: "jwt", auth_header_key: null, auth_header_value: null, auth_header_value_set: false,
  webhook_body_mode: "legacy", allow_anonymous: false, cache_ttl_seconds: null, rate_limit_requests: null,
  rate_limit_window_seconds: null, sse_enabled: false, sse_node_config: {}, auto_recover_runs: false,
  error_workflow_id: null, minutes_saved_per_run: 6, workflow_timeout_seconds: null,
  nodes: [
    step("refundRequest", "textInput", 0, 200, { value: "", inputFields: [{ key: "text" }] }),
    step("lookUpOrder", "dataTable", 120, 0, { dataTableId: "dt-7", dataTableOperation: "find" }),
    step("getRefundPolicy", "dataTable", 350, 0, { dataTableId: "dt-8", dataTableOperation: "find" }),
    step("supportAgent", "agent", 240, 200, {
      credentialId: "c-1", model: "gpt-5", userMessage: "$refundRequest.body.text",
      systemInstruction: "Check the order and the refund policy, then write a short proposal.",
    }),
    step("approveRefund", "approval", 480, 200, {
      approvalKind: "approval", message: "Refund this order?", approvalDraft: "$supportAgent.text",
    }),
    step("sendReply", "output", 800, 200, { message: "$approveRefund.text" }),
  ],
  edges: [
    connect("refundRequest", "supportAgent"),
    connect("lookUpOrder", "supportAgent", asTool),
    connect("getRefundPolicy", "supportAgent", asTool),
    connect("supportAgent", "approveRefund"),
    connect("approveRefund", "sendReply", { sourceHandle: "output" }),
  ],
};

const chatTool = { enabled: true, credential_id: "c-1", model: "gpt-5", a2a_enabled: false };

export const ANSWERS: Record<string, unknown> = {
  "/api/auth/me": {
    ...ME, is_admin: false, user_rules: null, tts_credential_id: null, tts_voice_id: null,
    preferred_credential_id: "c-1", preferred_model: "gpt-5", created_at: ago(DAY * 60),
  },
  "/api/version": { version: "1.0.0", latest_version: null, update_available: false },
  "/api/workflows": WORKFLOWS,
  [`/api/workflows/${EDITOR_ID}`]: REFUND,
  "/api/folders/tree": [folder("fo-1", "Customers", WORKFLOWS.slice(4))],
  "/api/boards": [{ ...BOARD, column_count: 3, card_count: 7 }],
  "/api/boards/b-1": {
    ...BOARD, has_active_runs: false,
    columns: ["New", "In progress", "Done"].map((name, position) => ({
      id: `col-${position}`, board_id: "b-1", name, position, color: null, ai_instructions: null,
      workflows: position === 1 ? [{ workflow_id: "w-0", workflow_name: NAMES[0], position: 0 }] : [],
    })),
    cards: [
      card(1, 0, 0, "Offer for 40 chairs", { priority: "high", labels: ["Offer"] }),
      card(2, 0, 1, "Question about delivery", { labels: ["Support"] }),
      card(3, 0, 2, "New logo on the invoice"),
      card(4, 1, 0, "Change the invoice address", { assignee_user_id: ME.id, labels: ["Invoice"] }, "success"),
      card(5, 1, 1, "New contract for Fabrikam", { priority: "urgent", assignee_user_id: SAM.id }, "pending"),
      card(6, 2, 0, "Return of order 1184", { assignee_user_id: KIM.id }, "success"),
      card(7, 2, 1, "Price list sent", { labels: ["Offer"] }, "success"),
    ],
  },
  "/api/boards/b-1/members": [ME, SAM, KIM].map((person) => ({ user_id: person.id, name: person.name, email: person.email, permission: "write" })),
  "/api/schedules": { events: EVENTS, total: EVENTS.length },
  "/api/traces/stats": {
    range: { start: BUCKETS[0], end: ago(0), bucket_seconds: 86_400 },
    kpis: {
      total_calls: 3480, success_calls: 3466, error_calls: 14, error_pct: 0.4, prompt_tokens: 1_800_000,
      completion_tokens: 340_000, total_tokens: 2_140_000, total_cost_usd: "13.78", avg_latency_ms: 1900,
      unpriced_models: [],
    },
    by_model: MODELS.map((model, index) => ({
      model, provider: "openai", calls: [1900, 1080, 500][index], total_tokens: [1_200_000, 700_000, 240_000][index],
      cost_usd: ["7.90", "5.10", "0.78"][index], is_priced: true, output_tokens_per_second: [84, 71, 160][index],
    })),
    by_time: BUCKETS.map((bucket_start, index) => ({
      bucket_start, calls: RUNS[index] * 3, success: RUNS[index] * 3 - FAILED[index], error: FAILED[index],
      total_tokens: RUNS[index] * 1900, cost_usd: COST[index],
    })),
  },
  "/api/traces": {
    total: 6, limit: 25, offset: 0,
    items: [
      trace(0, "Write the reply", 1800, 2420, "0.0121"), trace(1, "Read the invoice", 2600, 5130, "0.0260"),
      trace(2, "Summarize", 1400, 1980, "0.0034"), trace(3, "Find risky clauses", 4100, 9240, "0.0471"),
      trace(4, "Choose the team", 900, 1120, "0.0052"), trace(5, "Next steps", 2200, 3870, "0.0061"),
    ],
  },
  "/api/alerts": {
    total: 4,
    items: [
      alert(0, "Lead replies are slow", "workflow_duration", "p95 above 10 s in 15 minutes", { window_minutes: 15, threshold_ms: 10_000, aggregation: "p95", min_samples: 5 }, "triggered", 12_400),
      alert(1, "Daily AI budget", "token_cost", "More than $5 in 24 hours", { window_minutes: DAY, metric: "usd", threshold: 5 }, "ok", 2.6),
      alert(2, "Report errors", "error_threshold", "3 or more errors in 60 minutes", { window_minutes: 60, threshold_count: 3 }, "ok", 0),
      alert(3, "Too many runs", "execution_count", "More than 500 runs in 60 minutes", { window_minutes: 60, threshold_count: 500 }, "ok", 41),
    ],
  },
  "/api/alerts/events": { items: [], total: 0, unacknowledged: 1 },
  "/api/mcp/config": {
    mcp_api_key: null, mcp_api_key_set: true, mcp_endpoint_url: "https://heym.example.com/api/mcp/sse",
    chat_tool: chatTool,
    workflows: NAMES.map((name, index) => ({
      id: `w-${index}`, name, description: null, mcp_enabled: index < 3, input_fields: [{ key: "text" }], updated_at: ago(index * 60),
    })),
  },
  "/api/mcp/servers": { servers: [] },
  "/api/chats": { conversations: CONVERSATIONS },
  [`/api/chats/${CHAT_ID}`]: {
    ...CONVERSATIONS[0], last_credential_id: "c-1", last_model: "gpt-5", queued_messages: [], first_request: null,
    messages: [
      { id: "m-1", role: "user", content: "Compare the two printer offers and tell me which one to take.", created_at: ago(5) },
      {
        id: "m-2", role: "assistant", created_at: ago(4), next_prompt: "",
        content: "**Take the offer from Northwind.** It costs less over three years.\n\n| | Northwind | Fabrikam |\n|---|---|---|\n| Price | 2,400 € | 2,150 € |\n| Toner per year | 310 € | 480 € |\n| Three years | **3,330 €** | 3,590 € |\n\nShall I write the order email?",
      },
    ],
  },
  "/api/chats/quick-prompts": { prompts: [] },
  "/api/analytics/stats": {
    total_executions: 1062, success_count: 1041, error_count: 21, success_rate: 98, error_rate: 2,
    avg_latency_ms: 3900, p50_latency_ms: 2800, p95_latency_ms: 11_600, p99_latency_ms: 19_000,
    total_executions_24h: 192, success_count_24h: 191, error_count_24h: 1, avg_latency_24h_ms: 3700,
    time_saved_minutes: 2400,
  },
  "/api/analytics/metrics": {
    time_buckets: BUCKETS, executions: RUNS, successes: RUNS.map((count, index) => count - FAILED[index]),
    errors: FAILED, avg_latency_ms: [4200, 4000, 4300, 3900, 3700, 3600, 3500],
  },
  "/api/analytics/workflows": {
    items: NAMES.map((workflow_name, index) => ({
      workflow_id: `w-${index}`, workflow_name, execution_count: 320 - index * 48, success_count: 314 - index * 48,
      error_count: 6 - index, success_rate: 98, error_rate: 2, avg_latency_ms: 2400 + index * 700, time_saved_minutes: 400,
    })),
  },
  "/api/analytics/nodes": { time_buckets: BUCKETS, most_duration: [], most_errors: [], most_calls: [] },
  "/api/data-tables": [
    table(1, "Leads", "People who asked for an offer", 7, 248, 9),
    table(2, "Customers", "Contacts and contract dates", 9, 1204, 60, SAM.email),
    table(3, "Invoices", "Checked and open invoices", 8, 367, 180),
    table(4, "Suppliers", "Prices and delivery times", 6, 58, DAY, KIM.email),
    table(5, "Job applications", "Applicants and their status", 7, 91, DAY * 2),
    table(6, "Products", "Names, prices and stock", 10, 412, DAY * 4),
  ],
  "/api/dashboards": [SALES],
  "/api/dashboards/d-1": {
    ...SALES,
    widgets: [
      widget("open", "Open leads", "numeric", { x: 0, y: 0, w: 4, h: 3 }, 0),
      widget("won", "Won this month", "numeric", { x: 4, y: 0, w: 4, h: 3 }, 1),
      widget("value", "Expected value", "numeric", { x: 8, y: 0, w: 4, h: 3 }, 2),
      widget("sources", "Where they come from", "bar", { x: 0, y: 3, w: 6, h: 5 }, 3),
      widget("trend", "Replies sent", "area", { x: 6, y: 3, w: 6, h: 5 }, 4),
    ],
  },
  ...Object.fromEntries(Object.entries(PAYLOADS).map(([widget_id, payload]) => [
    `/api/dashboards/widgets/${widget_id}/data`, { widget_id, payload, cached: true, computed_at: ago(2) },
  ])),
  "/api/vector-stores": [
    store(1, "Guides", "Manuals and data sheets", 1840),
    store(2, "Contracts", "Signed contracts since 2023", 920, SAM.email),
    store(3, "Help", "Answers for the support team", 2310),
    store(4, "Rules", "Travel, holidays and expenses", 410),
  ],
  "/api/global-variables": [
    variable(1, "companyName", "Northwind Trading", "string"), variable(2, "supportEmail", "support@example.com", "string"),
    variable(3, "approvalLimit", 500, "number"), variable(4, "discounts", { partner: 10, student: 15 }, "object"),
    variable(5, "holidayMode", false, "boolean"), variable(6, "regions", ["EU", "US", "UK"], "array"),
  ],
  "/api/templates": {
    node_templates: [],
    workflow_templates: [
      template(1, "Lead reply", "Answers a new lead and adds it to a table", ["sales", "email"], 34, ["textInput", "agent", "dataTable"]),
      template(2, "Invoice check", "Reads an invoice and asks a person for approval", ["finance"], 27, ["imapTrigger", "llm", "condition"]),
      template(3, "Morning report", "Sends the numbers of yesterday to Slack", ["report"], 19, ["cron", "http", "slack"]),
      template(4, "Support triage", "Sorts messages and picks the right team", ["support"], 16, ["slackTrigger", "agent", "slack"]),
      template(5, "Contract review", "Finds risky clauses in a contract", ["legal"], 12, ["textInput", "rag", "agent"]),
      template(6, "Meeting notes", "Turns a recording into next steps", ["team"], 9, ["textInput", "llm", "output"]),
    ],
  },
  "/api/files": {
    total: 6,
    files: [
      file(1, "offer-northwind.pdf", "application/pdf", 184_000, 14, "Offer writer"),
      file(2, "sales-week-51.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", 46_000, 95, "Report"),
      file(3, "newsletter.png", "image/png", 612_000, 240, "Image"),
      file(4, "supplier-contract.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", 88_000, DAY, "Contract writer"),
      file(5, "meeting-notes.md", "text/markdown", 5_200, DAY * 2, "Notes"),
      file(0, "leads.csv", "text/csv", 21_000, DAY * 3, "Export"),
    ],
  },
  "/api/credentials": CREDENTIALS,
  "/api/credentials/available": CREDENTIALS,
  "/api/credentials/llm": [CREDENTIALS[0]],
  "/api/credentials/c-1/models": [{ id: "gpt-5", name: "gpt-5", is_reasoning: true, supports_batch: true }],
  "/api/evals/suites": [
    suite(1, "Support answers", "Tone and facts of the replies"), suite(2, "Lead agent", "Uses the right tools", "agent"),
    suite(3, "Invoice reader", "Finds number, date and amount"), suite(4, "Summaries", "Short and complete"),
  ],
  "/api/evals/suites/s-1": {
    ...suite(1, "Support answers", "Tone and facts of the replies"), scoring_method: "llm_judge",
    system_prompt: "You answer customer questions. Be friendly and short, and say so when you are not sure.",
    test_cases: [
      testCase(1, "Where is my order 1184?", "It ships today and arrives on Friday."),
      testCase(2, "Can I return a chair?", "Yes, within 30 days and free of charge."),
      testCase(3, "Do you deliver to Austria?", "Yes, delivery takes three to five days."),
    ],
  },
  "/api/teams": [
    team(0, "Sales", "Leads, offers and customers", 8), team(1, "Finance", "Invoices and reports", 4, KIM),
    team(2, "Support", "Customer questions", 6, SAM), team(3, "Operations", "Suppliers and delivery", 5),
  ],
  "/api/logs/docker/heym-backend": {
    container: "heym-backend",
    logs: LOG.map((line, index) => `2026-12-17 10:${String(10 + index).padStart(2, "0")}:07  ${line}`).join("\n"),
  },
};
