# Credentials

Credentials store API keys and secrets used by workflow nodes. You add them in the [Credentials Tab](../tabs/credentials-tab.md) and reference them by name in node configuration.

## What Credentials Are

- **Stored per user** – Each credential belongs to a user and can be [shared](./credentials-sharing.md) with other users or [Teams](./teams.md).
- **Encrypted at rest** – Sensitive values are encrypted; the UI masks them after creation.
- **Referenced by name** – Nodes select a credential by name (or ID). The execution engine resolves the credential for the workflow owner at run time.

## How Nodes Use Them

| Node type | Typical credential | Purpose |
|-----------|--------------------|---------|
| [LLM](../nodes/llm-node.md), [Agent](../nodes/agent-node.md), [Evals](../tabs/evals-tab.md) | OpenAI, Google, Custom | API key for the model. Google also takes a Google Cloud project, see [Gemini](#gemini-ai-studio-or-google-cloud) |
| [Decision](../nodes/decision-node.md), [Evals](../tabs/evals-tab.md) judge, [RAG](../nodes/rag-node.md#reranking) reranker | Decision Model | Base URL of a decision model endpoint, plus an optional API key |
| [LLM](../nodes/llm-node.md), [Agent](../nodes/agent-node.md), Chat, AI Defaults, [Evals](../tabs/evals-tab.md) prompt suites | Model Router (Auto Model) | Picks which of your models serves each request, using a decision model |
| [Codex](../nodes/codex-node.md) | OpenAI Codex + GitHub | ChatGPT subscription sign-in (OAuth) or a Codex access token for the runner, plus a GitHub PAT for repository operations |
| [OpenCode Go](../nodes/opencode-go-node.md) | OpenCode Go + GitHub | An OpenCode Go gateway API key (optional base URL) for the runner, plus a GitHub PAT for repository operations |
| [Agent](../nodes/agent-node.md), [HTTP](../nodes/http-node.md), [GitHub](../nodes/github-node.md) | GitHub | GitHub personal access token (PAT) for GitHub API calls, GitHub node operations, and MCP integrations |
| [Agent](../nodes/agent-node.md), [MCP Call](../nodes/mcp-call-node.md) | MCP OAuth Login | Created by **OAuth Login** for one remote MCP server. Named `{agent} - {mcp}` on an agent, or `{mcp} - login` on MCP Call. Not created by hand, shared like any other credential, and not available as `$credentials`. |
| [Chat](../tabs/chat-tab.md) and MCP `heym_chat` (not a node) | Browser Agent | A website address and the session cookies of your account there. Chat works on that website signed in as you, and saves the cookies again after every run. Its [vault](./file-analysis.md#the-vault-of-a-browser-agent) holds passwords and other values it fills in by itself. See [Browser agents](./file-analysis.md#browser-agents). Not available as `$credentials` |
| [Jira](../nodes/jira-node.md) | Jira | Cloud email/API token, Data Center username/password or personal access token, Jira site base URL, deployment mode, and optional REST API version |
| [Linear](../nodes/linear-node.md) | Linear | Personal API key or OAuth2 for teams, projects, issues, and comments |
| [HTTP](../nodes/http-node.md) | Bearer, Header | Auth for requests |
| [Telegram](../nodes/telegram-node.md), [Telegram Trigger](../nodes/telegram-trigger-node.md) | Telegram | Bot token and webhook secret (secret required for Telegram Trigger; optional for outbound-only sends) |
| [Discord](../nodes/discord-node.md) | Discord | Incoming webhook URL |
| [Discord Trigger](../nodes/discord-trigger-node.md) | Discord Trigger (Public Key) | Application public key for signature verification |
| [RAG](../nodes/rag-node.md) | RAG: Qdrant + OpenAI, RAG: Psql + OpenAI, RAG: Custom Embeddings | Vector store connection (external Qdrant, or Heym's own Postgres via pgvector), with OpenAI or any OpenAI-compatible embedding endpoint |
| [Slack](../nodes/slack-node.md) | Slack Webhook, Slack Bot (Token) | Incoming webhook URL, or a bot token and signing secret for every operation |
| [Approval](../nodes/approval-node.md) | Slack Bot (Token) | Optional, to ask in Slack too |
| [IMAP Trigger](../nodes/imap-trigger-node.md) | IMAP | Inbound mailbox connection |
| [Gmail Trigger](../nodes/gmail-trigger-node.md), [Gmail Send](../nodes/gmail-send-node.md) | Gmail (OAuth2) | Client ID + Client Secret + OAuth2 consent |
| [Outlook Trigger](../nodes/outlook-trigger-node.md), [Outlook Send](../nodes/outlook-send-node.md) | Outlook Mail (OAuth2) | Application (client) ID + Client Secret + Tenant + OAuth2 consent (`Mail.Send` for sending), or an [Exchange Server sign-in](./integrations.md#exchange-server-on-premises): email, `DOMAIN\user` and password |
| [Send Email](../nodes/send-email-node.md) | SMTP | Mail server |
| [Redis](../nodes/redis-node.md) | Redis | Connection |
| [Grist](../nodes/grist-node.md) | Grist | API key + server URL |
| [Google Sheets](../nodes/google-sheets-node.md) | Google Sheets (OAuth2) | Client ID + Client Secret + OAuth2 consent |
| [Google Drive](../nodes/google-drive-node.md) | Google Drive (OAuth2) | Client ID + Client Secret + OAuth2 consent |
| **Google Meet (OAuth2)** | [Google Meet](../nodes/google-meet-node.md) | Google OAuth client ID + client secret, then Connect |
| [Outlook Calendar](../nodes/outlook-calendar-node.md) | Outlook Calendar (OAuth2) | Exchange Server sign-in (email, `DOMAIN\user`, password), or Application (client) ID + Client Secret + Tenant + OAuth2 consent |
| [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md) | Google Sheets (OAuth2) | Same credential as the Google Sheets node |
| [Google Drive Trigger](../nodes/google-drive-trigger-node.md) | Google Drive (OAuth2) | Same credential as the Google Drive node |
| [BigQuery](../nodes/bigquery-node.md) | BigQuery (OAuth2) | Client ID + Client Secret + OAuth2 consent |
| [Supabase](../nodes/supabase-node.md) | Supabase | Project URL + API key (+ optional default schema) |
| [ClickHouse](../nodes/clickhouse-node.md) | ClickHouse | Host + port + username/password + database (+ secure) |
| [Notion](../nodes/notion-node.md) | Notion | Internal integration token, or public integration Client ID + Client Secret + OAuth consent |
| [Sentry](../nodes/sentry-node.md) | Sentry | Auth token plus optional self-hosted base URL |
| [Amazon S3](../nodes/amazon-s3-node.md) | Amazon S3 | Access key, secret key, region |
| [RabbitMQ](../nodes/rabbitmq-node.md) | RabbitMQ | AMQP URL |

For detailed setup (hosts, ports, provider-specific fields), see [Third-Party Integrations](./integrations.md). That includes Telegram bot setup, inbound email via IMAP, and outbound email via SMTP.

GitHub credentials can also include an optional `base_url` when you are targeting GitHub
Enterprise Server instead of GitHub.com. When you edit a GitHub credential to rotate the token,
leaving `base_url` empty preserves the existing Enterprise endpoint. Enter a new URL only when
you want to change that endpoint.

Jira, Linear, Supabase, Notion, Sentry, and ClickHouse credentials expose **Test Connection** in the credential dialog. For Jira, the check calls Jira's current user endpoint. For Linear,
the check calls the Linear API with `getViewer` and confirms the API key or OAuth token is valid.
When editing, you can test without re-entering the API key if the stored secret is still present. For Notion,
choose **Internal token** or **OAuth** in the dialog; OAuth uses the Client ID and Client Secret
from your Notion public integration. See [Third-Party Integrations](./integrations.md#notion) for
Notion setup details.

## Coding-package usage

The **AI Defaults** tab in [Settings](./user-settings.md) shows remaining coding-package usage for your Codex credentials (owned and shared). For each Codex credential it renders a horizontal bar per active rate-limit window — typically a **5 hours** and/or **Weekly** window, depending on your plan — with the percentage of quota left and a reset countdown. The data comes from the Codex backend's rate-limit response headers, fetched on demand.

OpenCode Go credentials are listed there too, but marked **"usage unavailable"**: the OpenCode zen gateway does not expose remaining-quota data, so no bar can be shown.

## Gemini: AI Studio or Google Cloud

A **Google** credential calls Gemini in one of two places. Choose it under **Endpoint** in the credential dialog:

| Endpoint | Key | Who pays |
|----------|-----|----------|
| **Google AI Studio** (default) | API key from Google AI Studio | The project behind that key |
| **Agent Platform (Vertex AI)** | Google Cloud API key [bound to a service account](https://docs.cloud.google.com/gemini/platform/models/start/api-keys) | The Google Cloud project you enter |

For Agent Platform, fill in two more fields:

- **Project ID** – the ID of the Google Cloud project, for example `my-project-123`. This is not the project number.
- **Location** – where Google processes the request: **Global** (default), **European Union**, **United States**, or **a single region** such as `europe-west4`.

The location decides which models Heym offers. `gemini-helium` is the default in Global and United States. It is not available in the European Union, where `gemini-4-hydrogen` is the default. Single regions serve the Gemini 2.5 models. Google keeps the current list in [Locations](https://docs.cloud.google.com/gemini/platform/resources/locations).

Agent Platform does not list its models for an API key, so Heym offers a maintained list. In the LLM and Agent nodes and in Model Router options you can also type any other Gemini model ID and pick **Use "..."**.

You can change the project or the location of a saved credential without entering the key again. Answers arrive in one piece, not word by word. Batch mode and the Responses API are not available with a Google credential. Gemini keeps its reasoning across tool calls without the Responses API.

### Reasoning and temperature

On Agent Platform, the LLM and Agent nodes show **Reasoning effort** next to **Temperature**, and both apply. **Model default** leaves the choice to Google. The levels depend on the model:

| Model | Levels |
|-------|--------|
| `gemini-helium`, `gemini-4-hydrogen`, `gemini-4-neon` | Low, Medium, High, Extra high |
| `gemini-4-carbon`, `gemini-4-argon`, `gemini-3.8-flash`, `gemini-3.5-flash-lite` | Low, Medium, High |

If a node holds a level that the model does not have, for example after a change of model or from a fallback model, Heym uses the closest lower one. A model whose ID you typed runs with Google's default.

Gemini counts its thinking as output tokens. If a node has a low **Max tokens**, the thinking can use all of them and leave no answer.

If Google refuses a request, Heym shows Google's own message:

| Status | Usual reason |
|--------|--------------|
| `401` | The key is not valid, or it is not bound to a service account |
| `403` | The key is restricted to other IP addresses or APIs, or the service account has no access to Agent Platform. With an IP restriction, allow the address of the Heym server |
| `429` | The project has used up its quota for the model |

## When an Account Has to Sign In Again

A connected account can lose its sign-in: somebody removes Heym's access, changes the password, or the provider ends a sign-in that was unused for a long time. Google, Microsoft and Linear say so when Heym renews the access token, Slack when Heym uses the bot token. The run fails with that error, and Heym remembers it on the credential.

The credential endpoints then answer `sign_in_ended: true` for it, to its owner and to everybody it is shared with. Open the credential and press **Reconnect**, or enter a new Slack bot token. The workflows keep the same credential. The mark belongs to the refused token only, so it is gone as soon as the credential holds a new one.

## In Expressions

Some nodes allow expressions for auth. Use [Expression DSL](./expression-dsl.md) with `$credentials.CredentialName` to reference a credential's resolved secret inside an expression. For the header line each credential type needs in an HTTP request, see [HTTP › Authenticating with Credentials](../nodes/http-node.md#authenticating-with-credentials).

Codex credentials are intentionally excluded from `$credentials`. Whether you sign in with ChatGPT (subscription, no per-token API cost) or paste a Codex `access_token`, the tokens are only passed to the local Codex runner process. ChatGPT sign-in tokens are refreshed automatically as they expire. ChatGPT sign-in uses a short code you enter on OpenAI's page, and Heym finishes on its own once you approve. See [Signing in with ChatGPT](../nodes/codex-node.md#signing-in-with-chatgpt).

Jira credentials are also excluded from `$credentials`. The [Jira node](../nodes/jira-node.md) loads the credential by `credentialId` at run time. For custom Jira REST calls not covered by the Jira node, use the [HTTP node](../nodes/http-node.md) with Jira Basic Auth (`email:api_token` for Jira Cloud or `username:password` for Data Center / Server), for example `curl -u you@example.com:YOUR_API_TOKEN https://your-domain.atlassian.net/rest/api/3/myself`. You can also use a [Header](../nodes/http-node.md) credential with `Authorization: Basic <base64(user:secret)>`. For Jira Data Center / Server personal access tokens, send `Authorization: Bearer <token>` instead; the Jira credential itself supports this through its **Personal Access Token** auth mode.

| Credential type | Value exposed to `$credentials.Name` |
|-----------------|--------------------------------------|
| Bearer | Bearer token string |
| Header | Complete `header key: header value` line, ready to drop into a cURL `-H` argument |
| GitHub | Personal access token |
| Notion | Internal `api_token` or OAuth `access_token` (Bearer token for Notion API calls) |
| Sentry | Sentry auth token |
| Discord / Slack | Webhook URL |
| Slack Bot | Bot token (`xoxb-…`) |

Example:

```
$credentials.MyBearerToken
$credentials.MyNotionWorkspace
```

Use the Notion **node** for native database, page, and block operations. Use `$credentials` when a custom [HTTP](../nodes/http-node.md) request needs the same Notion bearer token.

## Credentials from Kubernetes Secrets

On Kubernetes, an operator can declare credentials as Secrets labelled `heym.run/credential: "true"`, with annotations for the name, type, owner and sharing. They appear on the Credentials tab with a **Kubernetes** badge and work like any other credential in nodes and `$credentials`, but they are read-only in Heym: edit, delete and share are disabled, and the masked value shows the Secret's name instead of the first characters of the value. Their values are kept in memory and never stored in Heym's database. Change them where the Secret is managed; a change takes effect without a restart.

If the Secret is deleted, the credential stays listed but unavailable, and runs that use it fail with the Secret's name. Admins see every such credential, and why one isn't usable, under **Settings → Kubernetes**, which appears while `HEYM_K8S_CREDENTIALS` is on. Setup is in the [Kubernetes guide](../getting-started/kubernetes.md#credentials-from-kubernetes-secrets).

## Creating Credentials from Chat

The [AI Assistant](./ai-assistant.md#credentials), the [Chat tab](../tabs/chat-tab.md) and [Chat with Heym](./chat-with-heym.md) can create a credential when a workflow needs one, or whenever you ask for one. The assistant suggests the type and a name, and the regular credential form opens in the conversation. Ask to update a credential you own and the same form opens on it, with its secrets masked. The assistant only sees the name and type. `heym_chat` over [MCP](../tabs/mcp-tab.md#credentials) asks the same questions as text and opens the form on a Heym page in your browser instead, so the value never passes through the MCP client.

## Related

- [Credentials Tab](../tabs/credentials-tab.md) – Add, edit, delete credentials
- [GitHub Node](../nodes/github-node.md) – Native GitHub REST operations
- [Jira Node](../nodes/jira-node.md) – Jira project, issue, comment, attachment, user, notification, and transition automation
- [Linear Node](../nodes/linear-node.md) – Linear GraphQL workspace and issue automation
- [Notion Node](../nodes/notion-node.md) – Search and manage Notion content
- [Sentry Node](../nodes/sentry-node.md) – Sentry organization, project, team, issue, event, and release automation
- [Credentials Sharing](./credentials-sharing.md) – Share with users and teams
- [Third-Party Integrations](./integrations.md) – Setup guide per credential type
- [Expression DSL](./expression-dsl.md) – `$credentials` in expressions

## Model Router (Auto Model)

A Model Router holds no key. It holds a **decision model credential**, a list of **model
options** — each an existing OpenAI, Google or Custom credential plus a model — and, for
each option, free text saying when that option should be used.

It appears in every picker that offers a model: the [LLM](../nodes/llm-node.md) and
[Agent](../nodes/agent-node.md) nodes, Chat, AI Defaults, Dashboards, the expression
builder and Data Tables. Its only model is **Auto**. Pick it, and the decision model reads
each request and routes it. [Evals](../tabs/evals-tab.md) leaves it out, because an eval
compares specific models and a router picks its own.

An agent re-routes as its tool loop progresses, so a cheap model can take the early turns
and a stronger one the turn that needs it. Identical inputs reuse the previous decision,
so a loop only pays for a decision when the conversation has actually moved.

### What it cannot do

Auto Model cannot be combined with the **Responses API**, **Batch mode**, or **image
output**. Those toggles disable themselves when a router is selected, and each says why.
Guardrail checks and the human-review policy classifier are fixed single-model calls and
never route.

### When routing fails

Mark one option **Use this option when routing fails** and a decision model outage never
stops a run; the fallback is used and the reason is recorded on the run. Without one, the
node fails rather than guessing.

### Seeing where a request went

Traces shows `Auto Model / GPT-5` rather than the model alone, and cost stays attributed
to the model that actually ran. The canvas Execution Log and Span View show the same pair,
and the Span View lists which turn went where.
