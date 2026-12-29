# DataTable

The **DataTable** tab lets you create and manage structured data tables directly in Heym. Tables can be used in workflows via the [DataTable node](../nodes/datatable-node.md) for programmatic CRUD operations.

<video src="/features/showcase/datatable.webm" controls playsinline muted preload="metadata" style="width:100%;border-radius:12px;margin:16px 0"></video>
<p class="github-video-link"><a href="../../../../public/features/showcase/datatable.webm">▶ Watch DataTable demo</a></p>

## Creating a Table

1. Navigate to the DataTable tab from the dashboard
2. Click **Create DataTable**
3. Enter a name and optional description
4. Add columns with the column editor

## Searching

Use the search field above the table list, or press **Ctrl+F** (or **Cmd+F**), to filter tables by name or description as you type. Press **Escape** to clear the search.

From any page, press **Ctrl+K** (or **Cmd+K**) and type a table's name to open it directly.

## Columns

Each column has:

| Property | Description |
|----------|-------------|
| Name | Column display name |
| Type | `string`, `number`, `boolean`, `date`, or `json` |
| Required | Whether new rows must have a value in this column. `null` and an empty text count as missing; `0` and `false` are values |
| Unique | Whether values must be unique across rows |
| Default Value | Auto-filled when a row omits this column, or leaves a required column empty |

Add, edit, or remove columns from the table detail view header.

The rules apply when rows are added, imported from CSV, or created in bulk. Editing a row checks only the values the edit changes, so a row that already breaks a rule (for example one written before the rule was turned on) stays editable. Turning **Unique** on for a column, or changing the type of a unique column, is refused while two rows share a value in it, and the message names one such value. The comparison is the one rows use: `1` and `1.0` are one number, and empty values and boolean columns are skipped.

## Generate Columns with AI

Instead of adding columns by hand, you can describe the table in plain language (or paste sample JSON) and let an LLM propose the schema. Both entry points open the same dialog:

- **Generate with AI** (DataTable list header) — creates a brand-new table from your description.
- **AI columns** (table detail view, next to the column controls) — proposes *new* columns to append to the table you have open.

### How it works

1. Pick an **LLM credential** and **model** (defaults to your first LLM credential and its latest model).
2. Type a description — for example *"A table of books with title, author, page count, and whether I've read it"* — or paste a JSON sample/schema.
3. Click **Generate**. The model returns a suggested schema.
4. Review the generated columns in an editable form: change the **name**, **type**, **default**, **unique**, and **notEmpty** (required) for each, delete unwanted columns, or **Add column** manually. For a new table you can also edit the AI-suggested **name** and **description**.
5. Click **Create Table** (new table) or **Add Columns** (existing table) to save. Press **Esc** to close the dialog at any time.

### Append-only for existing tables

When generating columns for an existing table, the model sees your current columns as context and proposes **only new** columns. Existing columns and their data are never modified or removed — generated columns are appended. Duplicate names (case-insensitive) are dropped automatically.

> An LLM credential (OpenAI, Google, or Custom) is required. If you have none, add one in Settings first.

## Managing Rows

- **Add row**: Click the add button to create a new row
- **Inline edit**: Double-click any cell to edit its value. Press Enter or click away to save, Escape to cancel
- **Delete row**: Use the row action menu to remove a row
- **Pagination**: Rows display 25 per page with page navigation

## CSV Import/Export

### Import
1. Click **Import CSV** in the table detail view
2. Select a CSV file to upload
3. Preview the first 5 rows and column mapping
4. Green columns are matched to existing table columns; yellow are unmatched
5. Click Import to bulk-insert rows. If two CSV headers map to the same table column, the import stops before any rows are added.

### Export
Click **Export CSV** to download all rows as a CSV file.

## Sharing

Share tables with other users or teams:

1. Open the share dialog from the table detail view
2. Add users by email with **read** or **write** permission
3. Add teams with **read** or **write** permission
4. Read-only users can view data; write users can modify rows and columns. Renaming the table, changing its description and managing shares remain owner-only.

## Creating Tables from the AI Assistant

The canvas [AI Assistant](../reference/ai-assistant.md#data-tables), [Chat](./chat-tab.md) and the `heym_chat` tool on the [MCP tab](./mcp-tab.md) can pick one of your tables for a workflow they build, or create a new one. They propose a name and columns, and create the table when you submit the question card. The canvas assistant configures workflow nodes from table metadata. Chat and `heym_chat` can also inspect rows, add or remove columns, and insert, update or delete rows directly. Give them a table name or this tab's link. Writes require ownership or direct/team **write** access. Adding columns keeps existing data; removing columns deletes their values from every row. Column removal and clearing all rows ask for confirmation, matching this tab.

## Using in Workflows

The [DataTable node](../nodes/datatable-node.md) connects tables to workflows. Operations include find, getAll, getById, insert, update, remove, and upsert. No credentials are required.

## LLM Cost Table (system table)

A pinned **System tables** section appears above your user-created tables with a single entry: **LLM Cost Table**. This is a fixed-schema, per-user editable view of per-model pricing used by the [Traces](./traces-tab.md) cost charts.

### Where the data comes from

Heym keeps a global table of per-model prices and context windows from [models.dev](https://models.dev), an open catalog of AI models (`https://models.dev/api.json`). The sync runs in the background when Heym starts and once every 24 hours after that. Press **Refresh** to force an immediate re-sync. Set `HEYM_LLM_PRICING_SYNC_ENABLED=false` to switch it off.

Traces name only the model, so there is one price per model name: from the company that makes the model, or from a large host such as Azure or OpenRouter when the maker does not list it. If your provider charges something else, edit the row.

Models that models.dev no longer lists are not deleted, so the cost of older traces stays stable.

### Schema (read-only columns)

| Column | Meaning |
|---|---|
| Provider | `ANTHROPIC`, `OPENAI`, `GOOGLE`, … where the price comes from (informational) |
| Model | Model identifier matched against `trace.model` |
| Op | Match operator: `equals`, or `startsWith` and `includes` on some legacy rows |
| Input $/1M | USD per 1 million prompt tokens |
| Output $/1M | USD per 1 million completion tokens |
| Context | Input tokens the model takes. Heym also uses it to decide when to [compress the context](../reference/agent-architecture.md#context-compression) |
| Source | `models.dev`, `user`, or `legacy` for a row from before Heym used models.dev |

### Customizing pricing

- **Edit a row** to override its prices or its context. Your override is per-user and is marked with a `Customized` badge; future syncs leave it alone.
- **Reset to default** removes the override and restores the global value for that row.
- **Add Custom Model** opens a dialog to create a user-only row (for example, a private fine-tuned model that models.dev does not list). Enter its prices and, optionally, its context. Custom rows are marked `User added` and deleting them removes them entirely.
- **Context** takes the input tokens of the model as `200000`, `200K` or `1M`, at least 1,000. Your value counts for your own runs and chats with that model, before any size Heym knows. Clear the field to go back to the synced size. For a model Heym does not know, it asks the provider and otherwise assumes 200K, so enter the size of a self-hosted model that takes less.

### Matching against traces

When the Traces dashboard computes cost it matches each `trace.model` against:

1. Your overrides (exact match on model name) first
2. Otherwise the global table — `equals` exact match takes priority over `startsWith`/`includes`; ties within the same operator are resolved by longest matching model prefix/substring

If no row matches, the model is listed under the **Unpriced models** notice on the Traces page; its cost contribution is zero until you add a custom row or override one.

## Related

- [DataTable Node](../nodes/datatable-node.md) - Workflow node reference
- [Traces Tab](./traces-tab.md) - Uses the LLM Cost Table for the cost donut and KPI cards
- [Grist Node](../nodes/grist-node.md) - External spreadsheet alternative
- [Variables Tab](./global-variables-tab.md) - Key-value storage alternative
