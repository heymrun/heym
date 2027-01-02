# MCP / A2A Tab

The **MCP / A2A** tab configures Model Context Protocol (MCP) integration and the Heym Agent's Agent2Agent (A2A) face. MCP lets AI clients (Claude, ChatGPT, Gemini, Cursor, and any MCP-compatible tool) call your Heym workflows as tools.

Heym supports two modes: a **default server** that exposes all MCP-enabled workflows under a single endpoint, and **named servers** that give each logical group of workflows its own dedicated URL and API key.

Both modes can expose two kinds of tools: individual **workflows**, and the **Heym Agent**, the whole [Chat tab](./chat-tab.md) engine behind one `heym_chat` tool, which other agents can also reach over [A2A](../reference/a2a.md).

<img src="/features/nav/mcp-light.webp" alt="MCP page with the endpoint URL, the API key and the Heym Agent switch" loading="lazy" style="width:100%;border-radius:12px;margin:16px 0">

## Default MCP Server

The default server is available at `{origin}/api/mcp` (with backwards compatibility for existing connections at `{origin}/api/mcp/sse`). All workflows with MCP toggled on appear as tools here.

### MCP API Key

- Keys are stored as SHA-256 digests, so Heym cannot show you an existing key. The tab reports whether one is set, not what it is.
- **Generate** / **Regenerate** – The new key is displayed once, right after you create it. Copy it then; reloading the tab hides it for good.
- Use this key when connecting Claude Desktop, Cursor, or other MCP clients to Heym
- Lost a key? Regenerate it. The previous key stops working immediately.

### Connection Methods

- **API Key** – Use the MCP API key for programmatic connections. The tab can copy a ready-to-use JSON config and includes an **Add to Cursor** button for one-click Cursor setup.
- **Claude** – The tab shows the MCP server URL and setup steps for Claude. Leave OAuth Client ID and Secret blank; Claude registers automatically and authenticates via Heym OAuth.
- **ChatGPT** – The tab shows the MCP server URL and setup steps. In ChatGPT, open **Plugins** (`chatgpt.com/plugins`), select **+** and **Add custom MCP server**, paste the URL under **Connection**, choose **OAuth**, and select **Create as a plugin**; ChatGPT registers automatically. If **Add custom MCP server** is missing, turn on **Developer mode** under **Settings → Security and login** (a workspace admin may need to allow it).
- **Gemini** – The tab shows the MCP server URL and setup steps for a Gemini custom app: in gemini.google.com, **Settings → Connected Apps → Add a custom app**, paste the URL and leave **Advanced features** closed; Gemini registers automatically and authenticates via Heym OAuth. Once connected, Heym also works in the Gemini mobile app.

### Workflow MCP Toggle

Each workflow can be exposed as an MCP tool:

- **Enable** – The workflow's tools become available to all clients connected to the default server
- **Disable** – The workflow is not exposed

Workflow cards show the description and a preview of input field names so you can see what each tool expects before enabling it.

A workflow's tool name is its name in lowercase, with spaces and hyphens turned into underscores and other punctuation removed: "Invoice sync" becomes `invoice_sync`. When two exposed workflows end up with the same name, each still gets a tool of its own: one keeps the plain name and the others get `_2`, `_3` and so on. Your own workflows come before ones shared with you (on a named server, the server owner's), and within each group the oldest comes first. A workflow that ranks ahead can still take the plain name over: an older workflow of your own renamed to that name, or an older shared one when the plain name was on another shared one. A workflow whose name turns into one of Heym's own tools, `heym_chat` or `heym_execution_status`, starts at `_2`. Give exposed workflows distinct names when clients call them by name.

### Queued runs and heym_execution_status

A workflow with a [concurrency limit](../reference/webhooks.md#concurrency-limit-and-queued-runs) may be busy when a client calls it. The call then returns at once with a result that is not an error:

```json
{
  "status": "queued",
  "execution_id": "6f1c0c2e-...",
  "queue": { "position": 2, "size": 5, "running": 1, "limit": 1 },
  "next_step": "Call heym_execution_status with this execution_id every 5-10 seconds until status is success, error, cancelled or expired."
}
```

The client polls the `heym_execution_status` tool with that `execution_id`. It returns the same body as the [status URL](../reference/webhooks.md#status-url): `queued` with the current position, `running`, then `success` or `error` with the outputs. It only finds runs of workflows that the same server exposes. For a workflow with [encrypted run history](../reference/run-history-encryption.md), the queued result also carries a `run_token`; pass it to `heym_execution_status` as `run_token` to get the outputs, which otherwise come back as `null` with `encrypted: true`. The tool is listed on the default server and on each named server only while at least one of its workflows has a concurrency limit. When the workflow's queue is full, the call returns an error, "Concurrency queue is full".

### Memory tools: get_user_memory and set_user_memory

The default server always lists two more tools, with or without `heym_chat`, so any MCP client shares one memory with Heym's Chat and Heym Work. The memory is your [User Rules](../reference/user-settings.md#user-rules-as-memory).

| Tool | Arguments | Returns |
|------|-----------|---------|
| `get_user_memory` | none | `content` (your User Rules), `revision`, `length`, `max_length` |
| `set_user_memory` | `mode` (`append` or `replace`), `content`, `revision` (required for `replace`) | `status` (`added`, `replaced`, `unchanged`, `conflict`, `refused`) and the memory after the write |

- `append` adds one line.
- `replace` rewrites the whole text and only lands when `revision` matches the stored text. On `conflict`, the result carries the current text and revision to merge and retry.
- Text that looks like an API key, token, password or other credential is refused, and nothing is saved.
- Named servers do not list these tools. A workflow named `get_user_memory` or `set_user_memory` is not listed on the default server.

## Heym Agent

The **Heym Capabilities** section turns the Chat tab engine into a single MCP tool named `heym_chat`. Enable it on the default server, on any named server, or on both — each surface keeps its own toggle and model selection.

When it is on, `heym_chat` appears in `tools/list` alongside your workflow tools. An MCP client sends one natural-language message and the Heym engine takes it from there, with the same abilities the Chat tab has:

- Build a workflow, test-run it with sample inputs, fix it, and finish when a run passes (see [Build mode](#build-mode))
- Do something once, such as sending one email or Slack message, without a workflow that stays (see [One-time jobs](#one-time-jobs))
- Inspect and run your existing workflows
- Create, rename and move workflow folders, and put workflows in them (see [Chat › Organizing Workflows in Folders](./chat-tab.md#organizing-workflows-in-folders))
- Delete workflows, workflow folders and Drive files you own, after you confirm (see [Cleaning up](#cleaning-up))
- Report analytics, recent executions, and upcoming cron schedules
- Explain where workflows fail and why they are slow: the workflows that ran most, failed most and are slowest, and the node types with the most time, errors and calls, over the last 1, 3 or 6 hours, 24 hours, 7 or 30 days, or all time
- Report what your LLM calls cost and used, with the numbers, time ranges and filters of the [Traces](./traces-tab.md) page (see [Chat › Asking About LLM Spend](./chat-tab.md#asking-about-llm-spend))
- Report the run history of one workflow: how many times it ran, status counts, when it ran, and on request the inputs, outputs, and per-node errors of a single run
- Report the [Edit History](../reference/edit-history.md) of one workflow: who changed it, when, how many times, and the comments users wrote on its versions
- Report what is running right now: how many executions are active, their workflow names, how long each has been running, the node each is currently on, and a link to the live run
- Read boards, columns, and card details directly with board tools, and create cards on request. See the [Board tab](./board-tab.md).
- List your dashboards (Heym Work's pages) with the widgets on each, find which dashboard a workflow is on, rename a dashboard, add a new widget to a dashboard and build its workflow, put an existing workflow on a dashboard as a widget, rename or delete a widget, or tidy a dashboard's layout (see [Dashboard › From Chat and MCP](./dashboard-tab.md#from-chat-and-mcp))
- Inspect data tables and rows, create tables, add or remove columns, insert, update or delete rows, and wire tables into workflows
- List your knowledge bases ([vector stores](./vectorstores-tab.md)) and the documents in each, and answer questions from their content with the source documents: when a knowledge base's name or description fits a question, `heym_chat` searches it before running a workflow
- Create, edit and run prompt and agent [eval suites](./evals-tab.md#from-chat-and-mcp), including an agent's baseline: reported, built from runs, or stated as numbers. The result lists the Evals link of every suite saved in the call.
- Create or update your credentials on Heym's own page (see [Credentials](#credentials))
- Read teams and global variables, and search the documentation
- Look at pictures in your Drive when the selected model supports images, and [draw or change pictures](../reference/file-analysis.md#making-pictures) when it is an image model. The result carries the picture and its link
- When [Heym Work](../reference/heym-work.md) is connected, answer from it as you: the world's corners and their data tables, how many flows you have and how they last ran, your skills with counts and details, Discover searches and their results, start a new Discover search, organize your files in Drive folders, and search Heym Work's documentation (see [Chat › Asking About Heym Work](./chat-tab.md#asking-about-heym-work))
- Answer pending [human-in-the-loop](../reference/human-in-the-loop.md) reviews: approve, ask for changes, edit, reject, pick an answer, or fill in a form

Capabilities added to the Chat tab later become available through `heym_chat` automatically — there is no per-capability toggle to keep in sync.

These capabilities run inside `heym_chat`: `tools/list` shows `heym_chat` and your workflow tools, never the chat's internal tools such as the eval suite or delete ones. The [memory tools](#memory-tools-get_user_memory-and-set_user_memory) are the one exception: `heym_chat` uses them too, and the default server also lists them on their own.

### Build mode

`heym_chat` always runs the Chat engine in build mode, the same mode the [Chat tab](./chat-tab.md#creating-workflows) uses. In one call the assistant can save a new workflow, run it with realistic sample inputs, read the run report, fix what failed, and run it again, up to five test runs per call. When the latest run of the latest save passes, it finishes with a one-sentence summary, and the reply ends with `Verified: the latest test run of the saved workflow passed.`

When a call creates or edits a workflow, the reply lists each one with its full editor link, such as `https://heym.example.com/workflows/<id>`, and the links inside the assistant's answer are full links too. They use your configured Heym address (`FRONTEND_URL`) and open for people signed in to Heym who can access that workflow.

- Test runs are real runs. Their side effects happen, and they appear in the workflow's run history like any other run.
- Saves take the editor's path: a change to the graph keeps the previous graph in the workflow's Edit History.
- To change a workflow it built earlier, continue the thread with the same `conversation_id`. The assistant updates that workflow instead of creating a new one, and it only changes workflows you can edit. Without a `conversation_id` it looks for a workflow of yours with the same name first, and updates it when it does the same job.
- When the five test runs are used up, the assistant stops and explains what still fails.

`heym_chat` can inspect your tables and rows, create tables, add or remove columns, and insert, update or delete rows. Give it a table name, UUID or DataTable link, for example: “Add two string columns, name and surname, to `https://heym.example/?tab=datatable/<table-id>`.” It changes the table directly and preserves existing columns and values when adding columns.

Writes require ownership or **write** access through a direct or team share. Read-only access allows inspection. Row writes use the DataTable tab's type, default, required and unique checks; partial imports report rejected rows. Removing columns deletes their values from every row. As in the DataTable tab, column removal and clearing all rows ask for confirmation first; reply with the same `conversation_id` to confirm. Deleting a selected row needs no extra confirmation.

### Credentials

`heym_chat` sees the credentials you own and the ones shared with you, by name and type, the same way the Chat tab does. When a workflow it builds needs a credential, it asks which one to use, as a question in the result. Answer it with the same `conversation_id`.

To add a credential, or to update one you own, the assistant opens Heym's credential form on a Heym page, `/credentials/setup/<id>`. You sign in to Heym there, enter the key or connect the account, and press save. The value goes straight to Heym: the MCP client and its model only learn the credential's name and type. Do not paste keys into the MCP client; ask for the form instead.

How the page reaches you depends on the client:

| Client | What happens |
|--------|--------------|
| Supports MCP URL elicitation | The client asks you to open the Heym page. The call waits while you fill in the form, up to ten minutes, then continues with the new credential. |
| Anything else | The result carries the link and asks the client to call `heym_chat` again with `wait_for_credential_form`. That call waits up to five minutes while you fill in the form, then continues the conversation. If the client does not wait, save the form and reply with the same `conversation_id`; the next call knows the form was saved and which credential it created. |

The page only opens for the Heym account that started the request, so a forwarded link is useless to anyone else. A form stays open for 24 hours, and you can decline it from the page. Once you save or decline it, the step in the Chat tab conversation shows the result.

### Browser agents

Tell `heym_chat` that you want to start a browser agent, and the same form asks for the website's address and your session cookies, with pictures of how to copy them. Afterwards, name the agent in a message: "with Shop Bot, download last month's invoice". Chat works on that website signed in as you and saves the cookies again when the browser closes. Before a button acts in your account, the result asks you, unless your message already asks for that action; answer with the same `conversation_id`. See [Browser agents](../reference/file-analysis.md#browser-agents).

### One-time jobs

Ask `heym_chat` to send an email, post a message or add a row once. Nothing is sent in that call: the result says what would be sent and asks whether to run it once in a temporary workflow, and which credential to use. Reply with the answers and the same `conversation_id`. Heym runs the job, deletes the temporary workflow, and keeps the run in your history. See [Chat › Doing Something Once](./chat-tab.md#doing-something-once).

Tasks sent over [A2A](../reference/a2a.md) and messages from the [Heym node](../nodes/heym-node.md) run the job right away when the message says what to do and with which account, because nobody is there to answer a question.

### Cleaning up

Ask `heym_chat` to delete copies, test workflows, workflow folders or Drive files you no longer need. It also offers this when a build leaves a test version behind. A folder without workflows goes as soon as you ask. Anything else is not deleted in that call: the result lists the items as a question. Reply with your choice and the same `conversation_id`, and the assistant deletes only those. See [Chat › Cleaning Up Copies](./chat-tab.md#cleaning-up-copies) for what the question shows and what cannot be deleted.

The answer comes from your MCP client. Check that it shows you the question instead of answering for you. Tasks sent over [A2A](../reference/a2a.md) and messages from the [Heym node](../nodes/heym-node.md) can ask for a deletion, but the assistant never offers one there, so a finished task does not wait for an answer.

### Agent memory

Ask `heym_chat` to add knowledge to an agent, for example: “Add these product facts to the support agent's memory: …”. It inserts the text into that agent's [persistent memory graph](../reference/agent-persistent-memory.md) with the agent's own credential and model, the same way **AI insert** does in the graph editor, at most 24,000 characters per insert. When the agent's persistent memory is off, the same step turns it on as a normal save, kept in the workflow's Edit History.

When your message already contains the knowledge, it is inserted right away. When it does not, for example “Turn on the support agent's memory, I want to add some facts”, Heym asks what to insert:

| Client | What happens |
|--------|--------------|
| Supports MCP form elicitation | The client shows a free-text field naming the workflow, the agent, and whether memory turns on. The call waits up to five minutes; whatever you type is inserted. Declining or leaving it empty changes nothing. |
| Anything else | The result carries the question. Reply with the text and the same `conversation_id`, and the assistant inserts it. |

Inserting needs write access to the workflow, and the agent needs a credential and a model.

### Credential and model

`heym_chat` runs the engine on your Heym account, so it needs an LLM credential of its own:

| Field | Behavior |
|-------|----------|
| **Credential** | Pick any OpenAI, Google, or Custom credential you can access. Prefilled from the preferred credential in [Settings](../reference/user-settings.md) when you have not chosen one. |
| **Model** | Loaded from the selected credential. Prefilled from your preferred model when the credential matches. |

If either is missing, the tool still appears in `tools/list` but each call returns an error telling you to finish the setup in this tab.

LLM and Agent nodes in a workflow `heym_chat` builds run on this credential and model, including a credential someone shared with you, so test runs work without another setup step. When `heym_chat` edits a workflow, LLM and Agent nodes that already have a credential keep it, along with their model.

### Arguments and history

| Argument | Required | Description |
|----------|----------|-------------|
| `message` | Yes | The instruction or question, in natural language. |
| `user_request` | No | Your own words that led to the call, verbatim. On the first call of a conversation, Heym names the conversation after them, in their language, and Heym Work shows them as its original request. Without it, the conversation is named after `message`, with technical prefixes such as `READ ONLY` or `DEBUG` left out. |
| `conversation_id` | No | A `conversation_id` from a previous `heym_chat` result, to continue that thread. |
| `wait_for_credential_form` | No | With `conversation_id`: wait until the user saves or declines the credential form the thread opened, then send `message`. |

Every call is written to your [Chat tab](./chat-tab.md) history as a normal conversation, marked with a plug icon in the conversation list. Messages, tool cards, and clarification pauses look exactly like a conversation you started yourself, and you can open the thread and keep talking in the browser. Each result returns its `conversation_id` so the MCP client can continue the same thread instead of opening a new one on every call.

When the assistant needs clarification, it pauses and says so; reply with the answers using the same `conversation_id`.

### Enable A2A

While the Heym Agent is on, the card shows an **Enable A2A** checkbox. Tick it and other agents can send the Heym Agent tasks over the Agent2Agent protocol (A2A 1.0). The card then lists the **Agent Card** URL and the **JSON-RPC endpoint**, each with a copy button, and a `curl` that fetches the card. A2A uses the same key and OAuth sign-in as MCP. Turning the agent off turns A2A off too. See [A2A](../reference/a2a.md) for the methods, task states and an example.

### Progress

A long `heym_chat` call reports what the agent is doing as MCP progress (`notifications/progress`), in the words the Chat tab shows, for example `Testing the workflow · attempt 2/5`. Clients that reset their timeout on progress keep waiting while the agent works.

## Named MCP Servers

Named servers let you segment workflows into isolated MCP endpoints. Each server has its own URL and API key, so different AI clients, teams, or use cases can connect to exactly the workflows they need.

### Creating a Named Server

1. Type a name in the input field at the bottom of the MCP tab (e.g. **CRM Tools**)
2. Click **Create** — a new server card appears immediately
3. Click the card to expand it

### Per-Server Settings

Each server card shows:

| Setting | Description |
|---------|-------------|
| **MCP Endpoint** | Unique URL: `{origin}/api/mcp/servers/{uuid}/mcp` (new servers) or `{origin}/api/mcp/servers/{uuid}/sse` (existing servers) |
| **API Key** | Independent key, shown once when generated or regenerated. Copy it right away; it is stored hashed and cannot be revealed later |
| **How to connect** | **Copy JSON** copies the ready-to-paste MCP config; **Add to Cursor** installs it in one click |
| **Heym Capabilities** | Toggle the Heym Agent (`heym_chat`) for this server and pick its credential and model |
| **Enable A2A** | This server's own A2A switch, with its own Agent Card at `{origin}/api/a2a/servers/{uuid}/agent-card.json` |
| **Assigned Workflows** | Toggle which of your workflows this server exposes |

### Workflow Assignment

Workflow assignment is per-server and independent of the default server toggle. A workflow can be enabled on the default server and on multiple named servers simultaneously, or on none.

Toggling a workflow moves it to the top of the assigned list, so the row you just changed stays visible instead of scrolling away.

### Authentication

Named servers support the same authentication methods as the default server:

- **X-MCP-Key header** – Pass the server's API key directly (API clients, Cursor). Header only: keys are not accepted as a `?key=` query parameter, because URLs end up in access logs, proxy logs and browser history.
- **Claude, ChatGPT and Gemini OAuth** – Add the server URL to the client's connectors, plugins or custom apps; leave credentials blank and the client registers via OAuth automatically. The bearer token must travel in the `Authorization` header, not as `?token=`.
- **Session token** – Issued during the SSE handshake; scoped to the specific server so tokens from one named server cannot access another. This short-lived `?session=` parameter is unaffected.

### Deleting a Named Server

Click the **X** icon on a server card header. Deletion removes the server and all its workflow assignments; workflows themselves are not affected.

## MCP Endpoints

| Server | Endpoint |
|--------|----------|
| Default | `{origin}/api/mcp` (legacy: `{origin}/api/mcp/sse`) |
| Named (new) | `{origin}/api/mcp/servers/{server-uuid}/mcp` |
| Named (existing) | `{origin}/api/mcp/servers/{server-uuid}/sse` |

Both default and named `/mcp` endpoints support the modern Streamable HTTP transport (POST, MCP spec 2025-03-26). The legacy `/sse` endpoints also support the SSE transport (GET, MCP spec 2024-11-05). Claude, ChatGPT and Gemini use OAuth 2.1 / PKCE for secure sign-in across all endpoints.

## Related

- [Why Heym](../getting-started/why-heym.md) – MCP as a first-class primitive in Heym
- [Agent Node](../nodes/agent-node.md) – Agent node with MCP tool support
- [Agent Architecture](../reference/agent-architecture.md) – MCP client, tool dispatch, orchestrator
- [Triggers](../reference/triggers.md) – MCP as a workflow entry point
- [Chat Tab](./chat-tab.md) – The engine behind the `heym_chat` tool
- [A2A](../reference/a2a.md) – The Heym Agent over the Agent2Agent protocol
- [Workflows Tab](./workflows-tab.md) – Create and manage workflows
- [Node Types](../reference/node-types.md) – AI nodes overview
- [Contextual Showcase](../reference/contextual-showcase.md) – Compact page guide for dashboard surfaces
