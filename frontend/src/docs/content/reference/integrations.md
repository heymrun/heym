# Third-Party Integrations

Heym connects to external services through **credentials**. Each credential type stores the connection details for one service and can be reused across multiple nodes and workflows. See [Credentials](./credentials.md) for an overview.

Add credentials in [Settings → Credentials](../tabs/credentials-tab.md). All values are encrypted at rest. Credentials can be [shared](./credentials-sharing.md) with other users or [Teams](./teams.md).

Some integration nodes do **not** require credentials. [WebSocket Trigger](../nodes/websocket-trigger-node.md) and [WebSocket Send](../nodes/websocket-send-node.md) connect to external sockets using the URL, headers, and subprotocols configured directly on the node.

## Credential Types at a Glance

| Type | Used By | Key Fields |
|------|---------|------------|
| **OpenAI** | [LLM](../nodes/llm-node.md), [Agent](../nodes/agent-node.md), [RAG](../nodes/rag-node.md) | `api_key` |
| **OpenAI Codex** | [Codex](../nodes/codex-node.md) | `access_token` |
| **OpenCode Go** | [OpenCode Go](../nodes/opencode-go-node.md) | `api_key`, optional `base_url` |
| **Google** | [LLM](../nodes/llm-node.md), [Agent](../nodes/agent-node.md) | `api_key` |
| **GitHub** | [GitHub](../nodes/github-node.md), [Codex](../nodes/codex-node.md), [OpenCode Go](../nodes/opencode-go-node.md), [Agent](../nodes/agent-node.md), [HTTP](../nodes/http-node.md) | `api_key`, optional `base_url` |
| **Jira** | [Jira node](../nodes/jira-node.md) | `api_token`, `base_url`, `deployment`, `auth_mode`, `email` (Basic auth only), optional `api_version` |
| **Linear** | [Linear node](../nodes/linear-node.md) | `api_key`, or `client_id` + `client_secret` OAuth2 |
| **Sentry** | [Sentry node](../nodes/sentry-node.md) | `api_token`, optional `base_url` |
| **Custom** | [LLM](../nodes/llm-node.md), [Agent](../nodes/agent-node.md) | `api_key`, `base_url` |
| **Decision Model** | [Decision](../nodes/decision-node.md), [Evals](../tabs/evals-tab.md) (LLM-as-Judge judge), [RAG](../nodes/rag-node.md#reranking) reranking | `base_url`, optional `api_key` |
| **Model Router (Auto Model)** | [LLM](../nodes/llm-node.md), [Agent](../nodes/agent-node.md), Chat, AI Defaults | a decision model credential, plus model options referencing your other credentials |
| **Cohere or Custom Reranker** | [RAG](../nodes/rag-node.md#reranking) reranking | `api_key`, optional `base_url`, optional `model` |
| **RAG: Qdrant + OpenAI** | [RAG](../nodes/rag-node.md), Vectorstores | `qdrant_host`, `openai_api_key` |
| **RAG: Psql + OpenAI** | [RAG](../nodes/rag-node.md), Vectorstores | `openai_api_key` (vectors stored in Heym's own Postgres via pgvector) |
| **RAG: Custom Embeddings** | [RAG](../nodes/rag-node.md), Vectorstores | `embedding_base_url`, `embedding_model`, `embedding_dimensions`, `db_type`, optional `embedding_api_key`, plus `qdrant_host` when `db_type` is `qdrant` |
| **Grist** | [Grist node](../nodes/grist-node.md) | `api_key`, `server_url` |
| **Google Sheets** | [Google Sheets node](../nodes/google-sheets-node.md), [Google Sheets Trigger](../nodes/google-sheets-trigger-node.md) | `client_id`, `client_secret` + OAuth2 consent |
| **Google Drive** | [Google Drive node](../nodes/google-drive-node.md), [Google Drive Trigger](../nodes/google-drive-trigger-node.md) | `client_id`, `client_secret` + OAuth2 consent (full Drive scope) |
| **Google Meet** | [Google Meet node](../nodes/google-meet-node.md) | `client_id`, `client_secret` + Google OAuth consent for Calendar events and availability |
| **Gmail** | [Gmail Trigger](../nodes/gmail-trigger-node.md), [Gmail Send](../nodes/gmail-send-node.md) | `client_id`, `client_secret` + Google OAuth consent (`gmail.modify`) |
| **Outlook Mail** | [Outlook Trigger](../nodes/outlook-trigger-node.md), [Outlook Send](../nodes/outlook-send-node.md) | `client_id`, `client_secret`, `tenant` + Microsoft OAuth consent (`Mail.ReadWrite`, `Mail.Send`, `User.Read`, `offline_access`) |
| **Outlook Calendar** | [Outlook Calendar node](../nodes/outlook-calendar-node.md) | `client_id`, `client_secret`, `tenant` + Microsoft OAuth consent (`Calendars.ReadWrite`, `User.Read`, `offline_access`) |
| **BigQuery** | [BigQuery node](../nodes/bigquery-node.md) | `client_id`, `client_secret` + OAuth2 consent |
| **Supabase** | [Supabase node](../nodes/supabase-node.md) | `supabase_url`, `supabase_key`, optional `supabase_schema` |
| **ClickHouse** | [ClickHouse node](../nodes/clickhouse-node.md) | `host`, `port`, `username`, `password`, `database`, `secure` |
| **Notion** | [Notion node](../nodes/notion-node.md) | `api_token`, or `client_id` + `client_secret` OAuth |
| **Amazon S3** | [Amazon S3 node](../nodes/amazon-s3-node.md) | `aws_access_key_id`, `aws_secret_access_key`, `aws_region` |
| **SMTP** | [Send Email](../nodes/send-email-node.md) | `host`, `port`, `email`, `password` |
| **IMAP** | [IMAP Trigger node](../nodes/imap-trigger-node.md) | `imap_host`, `imap_port`, `imap_username`, `imap_password` |
| **Telegram** | [Telegram Trigger node](../nodes/telegram-trigger-node.md), [Telegram node](../nodes/telegram-node.md) | `bot_token`, `secret_token` (required for triggers) |
| **Discord** | [Discord node](../nodes/discord-node.md) | `webhook_url` |
| **Discord Trigger** | [Discord Trigger node](../nodes/discord-trigger-node.md) | `public_key` |
| **RabbitMQ** | [RabbitMQ node](../nodes/rabbitmq-node.md) | `rabbitmq_host`, `rabbitmq_username`, `rabbitmq_password` |
| **Redis** | [Redis node](../nodes/redis-node.md) | `host`, `port`, `password` |
| **Slack** | [Slack node](../nodes/slack-node.md) | `webhook_url` |
| **Slack Trigger** | [Slack Trigger node](../nodes/slack-trigger-node.md) | `signing_secret` |
| **Slack Bot** | [Slack node](../nodes/slack-node.md) operations, [Slack Trigger node](../nodes/slack-trigger-node.md), [Approval node](../nodes/approval-node.md), [HTTP node](../nodes/http-node.md) | `bot_token`, `signing_secret` |
| **Bearer** | [HTTP node](../nodes/http-node.md) | `token` |
| **Header** | [HTTP node](../nodes/http-node.md) | `header_key`, `header_value` |
| **FlareSolverr** | [Crawler node](../nodes/crawler-node.md) | `flaresolverr_url` |
| **Browser Agent** | [Chat](./file-analysis.md#browser-agents), MCP `heym_chat` | `base_url`, `cookies` (JSON array) |

---

## GitHub

The GitHub credential stores a GitHub personal access token (PAT) so workflows can call the GitHub REST API through the [GitHub node](../nodes/github-node.md), pass the token into MCP servers such as `@modelcontextprotocol/server-github`, or use it from the [HTTP node](../nodes/http-node.md) for custom REST calls.

### Required Fields

| Field | Description |
|-------|-------------|
| `api_key` | GitHub personal access token (`github_pat_...` fine-grained PAT or classic `ghp_...` PAT) |

### Optional Fields

| Field | Description |
|-------|-------------|
| `base_url` | GitHub API base URL for GitHub Enterprise Server (for example `https://github.example.com/api/v3`) |

### Notes

- Fine-grained personal access tokens are recommended when possible because you can scope them to specific repositories and permissions.
- Leave `base_url` empty for GitHub.com. For GitHub Enterprise Server, use the full REST API
  endpoint including `/api/v3` (for example `https://github.example.com/api/v3`), not the
  server's web UI root such as `https://github.example.com`.
- This credential currently models PAT-based auth only. To access organization repositories, use a PAT that has been granted the required organization/repository permissions.
- GitHub App installation tokens and GitHub App setup flows are not first-class in the Heym UI today.
- Prefer the [GitHub node](../nodes/github-node.md) for native repository, user, issue, pull request, review, release, Actions workflow, traffic, and file operations. Use the [HTTP node](../nodes/http-node.md) only when you need endpoints or payloads the GitHub node does not cover.
- Use the [Agent node](../nodes/agent-node.md) with MCP by passing `$credentials.YourGitHubCredential` into an MCP connection environment variable such as `GITHUB_PERSONAL_ACCESS_TOKEN`.
- GitHub's REST API commonly expects `Authorization: Bearer <token>` plus `Accept: application/vnd.github+json`.
- When editing a GitHub credential, leaving the GitHub Enterprise `base_url` empty preserves the
  existing endpoint. Enter a new URL only when you want to change that endpoint.

### Used By

- [GitHub node](../nodes/github-node.md)
- [Codex node](../nodes/codex-node.md)
- [Agent node](../nodes/agent-node.md)
- [HTTP node](../nodes/http-node.md)

---

## Decision Model

A decision model answers typed questions about a state and returns probabilities instead of text. TypeSafe's Jev is the reference implementation; any endpoint that accepts the same `{model, state, questions}` body works, and the [Decision](../nodes/decision-node.md) node can send a hand-written body for one that does not.

### Required Fields

- `base_url` – the endpoint, for example `https://api.typesafe.ai`. Heym appends `/v1/systemone`.

### Optional Fields

- `api_key` – sent as `Authorization: Bearer`. Endpoints that need no key can leave this blank.

### Notes

- **Test Connection** sends one tiny question to confirm the endpoint and key work.
- Editing a credential keeps the stored key when the key field is left blank.
- Outbound requests to private and loopback addresses are blocked by default, so a self-hosted endpoint on `localhost` or a private range needs `HEYM_HTTP_ALLOW_PRIVATE_URLS=true`.
- These models are absent from the LLM pricing tables Heym syncs, so the Cost column in [Traces](../tabs/traces-tab.md) stays empty. Token counts are still recorded.

### Used By

- [Decision](../nodes/decision-node.md)
- [Evals](../tabs/evals-tab.md) – scores `LLM-as-Judge` answers against the expected output
- [RAG](../nodes/rag-node.md#reranking) – reranks search results by scoring each one against the query

## OpenAI Codex

The OpenAI Codex credential authenticates the [Codex node](../nodes/codex-node.md). It is separate from the OpenAI API key credential used by LLM, Agent, and RAG nodes.

### Authentication Modes

| Mode | Description |
|------|-------------|
| **Sign in with ChatGPT** (recommended) | OAuth (PKCE) sign-in that uses your ChatGPT Plus/Pro subscription, so runs avoid per-token API costs. Heym stores and auto-refreshes the token bundle. |
| **Access token** | A ChatGPT/Codex `access_token` passed only to the local Codex CLI process. |

### Notes

- API keys are rejected for this credential type.
- Codex tokens are not exposed through `$credentials.Name`.
- The Codex node also needs a GitHub credential for repository clone, branch push, and draft PR creation.

### Used By

- [Codex node](../nodes/codex-node.md)

## OpenCode Go

The OpenCode Go credential authenticates the [OpenCode Go node](../nodes/opencode-go-node.md). It stores an OpenCode Go gateway API key (from [opencode.ai/go](https://opencode.ai/go)) and an optional gateway base URL.

### Fields

| Field | Description |
|-------|-------------|
| **API Key** | OpenCode Go gateway API key (required). |
| **Gateway Base URL** | Optional; defaults to `https://opencode.ai/zen/go/v1`. Override only for a self-hosted or proxied gateway. |

### Notes

- The API key is passed only to the OpenCode CLI process inside a hardened container.
- The OpenCode Go node also needs a GitHub credential for repository clone, branch push, and pull request creation. The GitHub token is never placed inside the sandbox container.

### Used By

- [OpenCode Go node](../nodes/opencode-go-node.md)

---

## Linear

The Linear credential supports either a personal API key or OAuth2 for the
[Linear node](../nodes/linear-node.md). Heym sends native GraphQL queries to Linear for workspace
metadata, projects, issues, and comments.

### Setup

Choose one authentication mode:

**Personal API key**

1. In Linear, open **Settings → Security & Access → Personal API keys**.
2. Create a key with access to the workspace you want to automate.
3. Paste the key into a Linear credential in Heym and use **Test Connection** to verify it.

**OAuth2**

1. Create a Linear OAuth application.
2. Register `{FRONTEND_URL}/api/credentials/linear/oauth/callback` as the redirect URI.
3. In Heym Dashboard → **Credentials** → **New** → type **Linear**.
4. Choose **OAuth2**, enter the Client ID and Client Secret, then click **Connect**.

### Required Fields

| Mode | Field | Description |
|------|-------|-------------|
| Personal API key | `api_key` | Linear personal API key, commonly prefixed with `lin_api_` |
| OAuth2 | `client_id` | Client ID from the Linear OAuth application |
| OAuth2 | `client_secret` | Client Secret from the Linear OAuth application |

OAuth tokens (`access_token`, `refresh_token`, `token_expiry`) are stored and refreshed automatically.

### Notes

- Personal API keys and OAuth tokens act as the Linear user who created or authorized them.
- Linear OAuth uses the scopes `read,write,issues:create,comments:create`.
- Use **Test Connection** in the credential dialog to verify the API key or OAuth token against the Linear API.
- Use List Teams and List Projects in the Linear node to discover UUIDs before creating or filtering issues.
- Use List Workflow States and List Team Members to discover state and assignee UUIDs for updates.
- Rotate an API key by editing the credential and entering the replacement value. If you rotate OAuth app secrets, reconnect the credential via **Connect**.

### Used By

- [Linear node](../nodes/linear-node.md)

---

## Jira

The Jira credential stores Jira Basic auth credentials or a Data Center personal access token, Jira site base URL, deployment mode, and optional REST API version for the [Jira node](../nodes/jira-node.md). Use `cloud` for Jira Cloud or `data_center` for Jira Data Center / Server.

### Setup

**Jira Cloud**

1. In Atlassian account settings, create an API token.
2. In Heym Dashboard → **Credentials** → **New** → type **Jira**.
3. Enter the Atlassian email, API token, and Jira site URL such as `https://your-domain.atlassian.net`.
4. Use **Test Connection** to verify the credential.

**Jira Data Center / Server**

1. Select **Jira Data Center / Server** as the deployment.
2. Choose an authentication method. **Username and password** uses Basic auth. **Personal Access Token** uses `Authorization: Bearer <token>` and requires Jira Data Center / Server 8.14 or later. Create the token under **Profile → Personal Access Tokens** in Jira.
3. Enter the Jira username and password, or paste the personal access token (no username is needed).
4. Enter the Jira site URL, for example `https://jira.example.com`.
5. Use **Test Connection** to verify the credential.

### Fields

| Field | Description |
| --- | --- |
| `auth_mode` | `basic` (default when missing) or `pat`. `pat` is only valid with `data_center` |
| `email` | Jira Cloud Atlassian account email, or Jira Data Center / Server username. Not used in `pat` mode |
| `api_token` | Jira Cloud Atlassian API token, Jira Data Center / Server password for Basic auth, or the Data Center personal access token in `pat` mode |
| `base_url` | Jira site base URL |
| `deployment` | `cloud` for Jira Cloud or `data_center` for Jira Data Center / Server |
| `api_version` | REST API version; defaults to `3` for Jira Cloud. Data Center / Server uses v2 |

### Notes

- The Jira node sends issue descriptions and comments as Atlassian Document Format text
  documents for Jira Cloud REST API v3. Data Center / Server credentials send plain text.
- Data Center / Server supports username/password Basic auth and personal access token (PAT) authentication using the Bearer scheme. PAT authentication requires Jira Data Center / Server 8.14 or later.
- Attachment upload accepts base64 or data URL content and is subject to the platform file size limit (default 99 MB). Attachment download can return base64 content when enabled.
- User creation, deletion, and issue notification require the authenticated Jira account to have the relevant Jira site or organization permissions.
- Use List Projects, Search Issues, and List Transitions to discover project keys, issue keys, and transition IDs.
- For custom endpoints not covered by the Jira node, use the [HTTP node](../nodes/http-node.md) with Jira Basic Auth (`email:api_token` for Cloud or `username:password` for Data Center / Server), or PAT Bearer auth (`Authorization: Bearer <token>` for Data Center / Server). Alternatively, use a Header credential with the appropriate `Authorization` header.

See also:

- [Jira node](../nodes/jira-node.md)
- [Credentials](./credentials.md)

---

## Sentry

The Sentry credential stores an auth token for the [Sentry node](../nodes/sentry-node.md). Heym uses Sentry's REST API for organization, project, team, issue, event, and release operations.

### Required Fields

| Field | Description |
|-------|-------------|
| `api_token` | Sentry auth token with access to the organizations and projects you automate |

### Optional Fields

| Field | Description |
|-------|-------------|
| `base_url` | Optional root URL for self-hosted Sentry, for example `https://sentry.example.com` |

### Notes

- Leave `base_url` empty for Sentry SaaS.
- Use **Test Connection** to confirm the token can list visible organizations.
- For custom REST calls, use `$credentials.YourSentryCredential` as the bearer token.

### Used By

- [Sentry node](../nodes/sentry-node.md)

---

## Qdrant

[Qdrant](https://qdrant.tech) is an open-source vector database used for semantic search and RAG (Retrieval Augmented Generation).

### Required Fields

| Field | Description |
|-------|-------------|
| `qdrant_host` | Full URL to your Qdrant instance (e.g. `http://localhost:6333` or a cloud endpoint) |
| `openai_api_key` | OpenAI API key used to generate embeddings when indexing and searching documents |

### Notes

- Qdrant collections are managed from the [Vectorstores](../tabs/vectorstores-tab.md) tab. Each vector store maps to a Qdrant collection.
- The [RAG node](../nodes/rag-node.md) uses a vector store (which references a Qdrant credential) — it does not reference the credential directly.
- If your Qdrant instance requires an API key, include it in the `qdrant_host` value or configure Qdrant accordingly; the current integration does not have a separate Qdrant API key field.
- Self-hosted Qdrant: use the [official Docker image](https://hub.docker.com/r/qdrant/qdrant) and expose port `6333`.

### Used By

- [RAG node](../nodes/rag-node.md) (via vector store)
- [Vectorstores Tab](../tabs/vectorstores-tab.md)

## Custom Embeddings (RAG)

By default RAG embeddings come from OpenAI. A **RAG: Custom Embeddings** credential
points at any OpenAI-compatible embeddings endpoint instead — Ollama, vLLM, Text
Embeddings Inference, LM Studio, Together, or a hosted gateway — and names the vector
store it writes into.

### Required Fields

| Field | Description |
|-------|-------------|
| `embedding_base_url` | Endpoint URL including the `/v1` path, e.g. `http://localhost:11434/v1` |
| `embedding_api_key` | Optional. Local servers usually need no key |
| `embedding_model` | Model name as the endpoint expects it, e.g. `nomic-embed-text` |
| `embedding_dimensions` | Vector width the model returns (default `1536`) |
| `embedding_request_dimensions` | Optional. Ask the endpoint to return `embedding_dimensions` instead of the model's native width |
| `db_type` | `qdrant` or `pgvector` |
| `qdrant_host`, `qdrant_port`, `qdrant_api_key` | Qdrant connection, required when `db_type` is `qdrant` |

### Notes

- **Qdrant accepts any dimension count.** Each collection is created at the width this
  credential declares, so the Dimensions field is freely editable.
- **Postgres (pgvector) requires exactly 1536 dimensions.** Its column is a fixed
  `vector(1536)`, so the Dimensions field is pinned to 1536 and a credential declaring
  any other width is rejected at save time.
- **Shortening for pgvector.** When the store is Postgres, the dialog offers *Ask the
  endpoint to return 1536 dimensions*. This sends the `dimensions` request parameter,
  which models trained with Matryoshka representations (OpenAI `text-embedding-3-*`,
  `nomic-embed-text-v1.5`, `jina-v3` and similar) honour by returning a shortened,
  still-meaningful vector. Endpoints that do not support the parameter reject the
  request, and endpoints that accept but ignore it produce a clear error naming the
  width actually returned. Heym never truncates vectors itself, because slicing the
  output of a non-Matryoshka model degrades retrieval quality silently. The option is
  not offered for Qdrant, which can size a collection to any width.
- Use **Test Connection** in the credential dialog to embed a probe string and see the
  width the model actually returns before you create a store.
- The `dimensions` request parameter is only sent to OpenAI itself, since most
  OpenAI-compatible servers reject unknown parameters. The model's native width is
  validated against the credential instead.
- The existing **RAG: Qdrant + OpenAI** and **RAG: Psql + OpenAI** credentials are
  unchanged and keep working.

### Used By

- [RAG node](../nodes/rag-node.md) (via vector store)
- [Vectorstores Tab](../tabs/vectorstores-tab.md)

## Postgres (pgvector)

Heym can also store vectors **inside its own Postgres database** using the
[pgvector](https://github.com/pgvector/pgvector) extension — no external vector service
required. Create a **RAG: Psql + OpenAI** credential and use it when creating a vector
store, then pick **Postgres (pgvector)** in the RAG node's Database dropdown.

### Required Fields

| Field | Description |
|-------|-------------|
| `openai_api_key` | OpenAI API key used to generate embeddings when indexing and searching documents |

### Notes

- No host/port is needed — vectors are written to Heym's own database; Heym never connects to a different database.
- Every RAG feature available with Qdrant (insert, search, metadata filters, Cohere or Decision Model reranking, cloning, sharing) works identically with the Postgres backend.
- Requires the `vector` extension. Heym keeps the official `postgres:16` image unchanged (so existing data is never touched) and **auto-installs the `postgresql-16-pgvector` package at startup** — `run.sh`, `deploy.sh`, and `run_e2e.sh` all handle this. The install is non-fatal: if it cannot run (e.g. no network), Qdrant RAG keeps working and the Postgres backend stays inactive (the migration skips the table gracefully).
- If you run the published single-container image (`ghcr.io/heymrun/heym`) against **your own external Postgres**, that database must support the `vector` extension (Heym cannot install it into a database it does not manage). Without it, creating or uploading to a Postgres vector store returns a clear message and Qdrant RAG continues to work.

### Used By

- [RAG node](../nodes/rag-node.md) (via vector store)
- [Vectorstores Tab](../tabs/vectorstores-tab.md)

---

## Grist

[Grist](https://www.getgrist.com) is a spreadsheet/database hybrid that supports structured data and formulas. The Grist credential allows Heym to read and write Grist documents.

### Required Fields

| Field | Description |
|-------|-------------|
| `api_key` | Grist API key (found in **Profile → API Key** on your Grist instance) |
| `server_url` | Base URL of your Grist server (e.g. `https://docs.getgrist.com` for Grist Cloud, or your self-hosted URL) |

### Notes

- The [Grist node](../nodes/grist-node.md) requires the **Document ID** (from the Grist document URL) and **Table ID** in its configuration — these are not part of the credential.
- For self-hosted Grist, set `server_url` to your instance's domain.
- Column IDs in Grist use underscores (e.g. `User_Name`), not display labels. Use the `listColumns` operation to discover them.

### Used By

- [Grist node](../nodes/grist-node.md)

---

## Google Sheets (OAuth2)

The Google Sheets credential connects Heym to the Google Sheets API using an OAuth2 "Bring Your Own App" model. You supply a Google Cloud OAuth2 Client ID and Client Secret, then authorize access via a browser popup. Tokens are refreshed automatically in the background.

### Setup

1. Open [Google Cloud Console](https://console.cloud.google.com) → **APIs & Services** → **Library** → search for and enable **Google Sheets API**.
2. Go to **Credentials** → **Create Credentials** → **OAuth client ID** → application type **Web application**.
3. Under **Authorized redirect URIs** add: `https://your-heym-domain/api/credentials/google-sheets/oauth/callback`
4. Copy the generated **Client ID** and **Client Secret**.
5. In Heym Dashboard → **Credentials** → **New** → type **Google Sheets (OAuth2)**.
6. Enter the Client ID, Client Secret, and a name, then click **Connect** to open the Google consent popup and authorize access.

### Required Fields

| Field | Description |
|-------|-------------|
| `client_id` | OAuth2 Client ID from Google Cloud Console |
| `client_secret` | OAuth2 Client Secret from Google Cloud Console |

Tokens (`access_token`, `refresh_token`, `token_expiry`) are stored and refreshed automatically — you do not manage them directly.

### Notes

- The OAuth2 consent screen requires the spreadsheets scope (`https://www.googleapis.com/auth/spreadsheets`).
- Heym uses the refresh token to obtain new access tokens before they expire (60-second safety buffer).
- If you rotate the Client Secret in Google Cloud Console, reconnect the credential via the **Connect** button.
- **Production:** Set backend **`FRONTEND_URL`** to the exact public URL users open in the browser (scheme + host, e.g. `https://heym.example.com`). Heym builds the Google OAuth redirect URI from this value only — it does **not** trust `Origin` or `X-Forwarded-*` headers (client-controlled). Register `{FRONTEND_URL}/api/credentials/google-sheets/oauth/callback` in Google Cloud Console.

### Used By

- [Google Sheets node](../nodes/google-sheets-node.md)
- [Google Sheets Trigger node](../nodes/google-sheets-trigger-node.md)

---

## Google Drive (OAuth2)

The Google Drive credential connects Heym to the Google Drive API using the same OAuth2 "Bring Your Own App" model as Google Sheets. You supply a Google Cloud OAuth2 Client ID and Client Secret, then authorize access via a browser popup. Tokens are refreshed automatically in the background.

### Setup

1. Open [Google Cloud Console](https://console.cloud.google.com) → **APIs & Services** → **Library** → search for and enable **Google Drive API**.
2. Go to **Credentials** → **Create Credentials** → **OAuth client ID** → application type **Web application**.
3. Under **Authorized redirect URIs** add: `https://your-heym-domain/api/credentials/google-drive/oauth/callback`
4. Copy the generated **Client ID** and **Client Secret**.
5. In Heym Dashboard → **Credentials** → **New** → type **Google Drive (OAuth2)**.
6. Enter the Client ID, Client Secret, and a name, then click **Connect** to open the Google consent popup and authorize access.

### Required Fields

| Field | Description |
|-------|-------------|
| `client_id` | OAuth2 Client ID from Google Cloud Console |
| `client_secret` | OAuth2 Client Secret from Google Cloud Console |

Tokens (`access_token`, `refresh_token`, `token_expiry`) are stored and refreshed automatically — you do not manage them directly.

### Scope

Google Drive requests the **full Drive scope** (`https://www.googleapis.com/auth/drive`).

This is required because the node operates on files you already own. The narrower `drive.file` scope only grants access to files the OAuth client itself created, which would make `listFolderFiles`, `updateFile`, `removeFile`, and `removeFolder` see nothing of your existing Drive.

Because you supply your own Client ID and Secret from your own Google Cloud project, the Google app-verification requirements for this scope apply to your project, not to Heym.

### Notes

- Heym uses the refresh token to obtain new access tokens before they expire (60-second safety buffer).
- If you rotate the Client Secret in Google Cloud Console, reconnect the credential via the **Connect** button.
- Shared drives are supported — the node sets `supportsAllDrives` on every API call.
- **Production:** Set backend **`FRONTEND_URL`** to the exact public URL users open in the browser. Heym builds the Google OAuth redirect URI from this value only — it does **not** trust `Origin` or `X-Forwarded-*` headers. Register `{FRONTEND_URL}/api/credentials/google-drive/oauth/callback` in Google Cloud Console.
- See [Credential Sharing](./credentials-sharing.md) before sharing this credential with a team.

### Used By

- [Google Drive node](../nodes/google-drive-node.md)
- [Google Drive Trigger node](../nodes/google-drive-trigger-node.md)

---

## BigQuery (OAuth2)

The BigQuery credential connects Heym to the Google BigQuery API using an OAuth2 "Bring Your Own App" model. You supply a Google Cloud OAuth2 Client ID and Client Secret, then authorize access via a browser popup. Tokens are refreshed automatically in the background.

### Setup

1. Open [Google Cloud Console](https://console.cloud.google.com) → **APIs & Services** → **Library** → search for and enable **BigQuery API**.
2. Go to **Credentials** → **Create Credentials** → **OAuth client ID** → application type **Web application**.
3. Under **Authorized redirect URIs** add: `https://your-heym-domain/api/credentials/bigquery/oauth/callback`
4. Copy the generated **Client ID** and **Client Secret**.
5. In Heym Dashboard → **Credentials** → **New** → type **BigQuery (OAuth2)**.
6. Enter the Client ID, Client Secret, and a name, then click **Connect** to open the Google consent popup and authorize access.

### Required Fields

| Field | Description |
|-------|-------------|
| `client_id` | OAuth2 Client ID from Google Cloud Console |
| `client_secret` | OAuth2 Client Secret from Google Cloud Console |

Tokens (`access_token`, `refresh_token`, `token_expiry`) are stored and refreshed automatically.

### Notes

- The OAuth2 consent screen requires the BigQuery scope (`https://www.googleapis.com/auth/bigquery`).
- **Production:** Set backend **`FRONTEND_URL`** to the public URL. Register `{FRONTEND_URL}/api/credentials/bigquery/oauth/callback` in Google Cloud Console.

### Used By

- [BigQuery node](../nodes/bigquery-node.md)

---

## Supabase

The Supabase credential connects Heym to a Supabase project's PostgREST API so workflows can query and mutate Postgres-backed tables.

### Required Fields

| Field | Description |
|-------|-------------|
| `supabase_url` | Project base URL, for example `https://your-project.supabase.co` |
| `supabase_key` | API key with access to the target tables |
| `supabase_schema` | Optional default schema (defaults to `public`) |

### Notes

- The [Supabase node](../nodes/supabase-node.md) talks to `/rest/v1/<table>` and supports operator filters (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `like`, `ilike`, `is`, `in`, and related PostgREST operators) plus nested `or` / `and` logical groups.
- For write operations, prefer a key intended for trusted server-side use with the minimum required table permissions.
- Nodes can override the schema per step even if the credential defines a default schema.

### Used By

- [Supabase node](../nodes/supabase-node.md)

## ClickHouse

The ClickHouse credential connects Heym to an external ClickHouse database over its HTTP interface so workflows can run SQL, CRUD, and count operations against OLAP tables.

### Required Fields

| Field | Description |
|-------|-------------|
| `host` | HTTP host without scheme, for example `your-instance.clickhouse.cloud` |
| `port` | HTTP interface port (`8443` for HTTPS, `8123` for HTTP) |
| `username` | ClickHouse user (defaults to `default`) |
| `password` | User password (optional) |
| `database` | Target database (defaults to `default`) |
| `secure` | Use HTTPS when `true` (required for ClickHouse Cloud) |

### Notes

- The [ClickHouse node](../nodes/clickhouse-node.md) uses the official `clickhouse-connect` HTTP client and parameterizes filter and value bindings.
- `update` and `remove` map to `ALTER TABLE ... UPDATE` and `DELETE FROM`, which are asynchronous ClickHouse mutations; both require a filter.
- `upsert` performs an `INSERT` and assumes a `ReplacingMergeTree` table for merge-on-key behavior.
- Use **Test connection** in the credential dialog to verify reachability.

### Used By

- [ClickHouse node](../nodes/clickhouse-node.md)

## Notion

The Notion credential supports either an internal integration token or a public-integration OAuth
connection. OAuth lets each user authorize a Notion workspace from Heym instead of manually copying
a token.

### Required Fields

| Mode | Field | Description |
|------|-------|-------------|
| Internal token | `api_token` | Internal integration token (`ntn_...`) |
| OAuth | `client_id` | Client ID from a Notion public integration |
| OAuth | `client_secret` | Client Secret from the Notion public integration |

The OAuth callback stores `access_token`, `auth_mode`, `workspace_id`, `workspace_name`, and `bot_id`
automatically. Any previous internal `api_token` is removed when OAuth completes. Register this
redirect URI in Notion:
`{FRONTEND_URL}/api/credentials/notion/oauth/callback`.

### OAuth setup flow

1. Choose **OAuth** in the credential dialog, enter a name, Client ID, and Client Secret.
2. Click **Connect** and authorize the workspace in the Notion popup.
   - For a **new** credential, Heym creates the credential record when you click **Connect**.
   - Complete authorization in the popup, then click **Save** to return to the credentials list.
3. A connected credential shows `connected (Workspace Name)` in the list. Pending OAuth
   credentials show `Not connected` until authorization finishes.

Use **Test Connection** in the credential dialog to verify either an internal token or a completed
OAuth authorization. When editing, leaving the token field blank preserves the stored internal token.

Both internal tokens and OAuth access tokens are available through
`$credentials.CredentialName` for custom [HTTP](../nodes/http-node.md) calls that need a Notion
bearer token.

### Notes

- Internal integrations require the relevant pages, databases, and data sources to be shared.
- OAuth users choose the workspace/pages during Notion authorization.
- OAuth application credentials are encrypted inside the Notion credential. The callback reloads
  them server-side; the secret is not embedded in OAuth state.
- Connected OAuth credentials display the workspace name; pending OAuth credentials show
  `Not connected` until authorization completes.
- **Production:** Set backend **`FRONTEND_URL`** to the public browser URL (scheme + host, no
  trailing slash). The Notion redirect URI must match exactly:
  `{FRONTEND_URL}/api/credentials/notion/oauth/callback`.
- The node uses API version `2026-03-11` and current `data_source` terminology. See the
  [Notion node](../nodes/notion-node.md#api-version-notes) article for migration guidance from
  older `archived`, `after`, or database-query examples.
- Old search filters with object value `database` are normalized to `data_source`.

### Used By

- [Notion node](../nodes/notion-node.md)

---

## SMTP (Email)

The SMTP credential stores email server connection details for sending outgoing mail.

### Required Fields

| Field | Description |
|-------|-------------|
| `host` | SMTP server hostname (e.g. `smtp.gmail.com`) |
| `port` | SMTP port (typically `587` for STARTTLS, `465` for SSL) |
| `email` | Username the SMTP server signs in with; also the visible sender when `from` is blank |
| `password` | SMTP password or App Password |

### Optional Fields

| Field | Description |
|-------|-------------|
| `from` (`smtp_from`) | Visible From address. Leave blank to send as `email`. The server still signs in as `email`, so that account must be allowed to send as this address (in Gmail, a verified **Send mail as** alias). |

### Common SMTP Providers

| Provider | Host | Port | Notes |
|----------|------|------|-------|
| Gmail | `smtp.gmail.com` | `587` | Requires an [App Password](https://support.google.com/accounts/answer/185833) (2FA must be enabled). [Gmail Send](../nodes/gmail-send-node.md) needs none |
| Outlook / Office 365 | `smtp.office365.com` | `587` | Use your Microsoft account credentials. [Outlook Send](../nodes/outlook-send-node.md) signs in with OAuth instead |
| Mailgun | `smtp.mailgun.org` | `587` | Use Mailgun SMTP credentials from your domain settings |
| SendGrid | `smtp.sendgrid.net` | `587` | Use `apikey` as username and an API key as password |
| Custom / Self-hosted | your domain | `587` / `465` | Postfix, Exim, etc. |

### Notes

- Gmail requires an **App Password** instead of your regular password when 2-Step Verification is enabled.
- Port `587` uses STARTTLS (starts plaintext, upgrades to TLS). Port `465` uses implicit TLS (SSL from the start).

### Used By

- [Send Email node](../nodes/send-email-node.md)

---

## IMAP (Inbound Email)

The IMAP credential stores connection details for monitoring an inbox with the [IMAP Trigger node](../nodes/imap-trigger-node.md).

### Required Fields

| Field | Description |
|-------|-------------|
| `imap_host` | IMAP server hostname (for example `imap.gmail.com`) |
| `imap_port` | IMAP port (`993` for SSL/TLS on most providers) |
| `imap_username` | Mailbox username or full email address |
| `imap_password` | Password or provider-specific app password |

### Optional Fields

| Field | Description |
|-------|-------------|
| `imap_mailbox` | Mailbox folder to monitor (default: `INBOX`) |
| `imap_use_ssl` | Enable SSL/TLS (recommended; default: `true`) |

### Notes

- The IMAP trigger baselines the current mailbox on first poll and then only processes newer email.
- Gmail, Microsoft 365, and other hosted providers often require an **app password** or similar IMAP-specific secret.
- Attachment content is not downloaded into the workflow payload; Heym exposes attachment metadata only.

### Used By

- [IMAP Trigger node](../nodes/imap-trigger-node.md)
- [Triggers](./triggers.md) (IMAP as workflow trigger)

---

## RabbitMQ

[RabbitMQ](https://www.rabbitmq.com) is an open-source message broker. The RabbitMQ credential stores connection details for publishing to and consuming from queues and exchanges.

### Required Fields

| Field | Description |
|-------|-------------|
| `rabbitmq_host` | AMQP connection URL (e.g. `amqp://localhost:5672`) |
| `rabbitmq_username` | RabbitMQ username (default: `guest`) |
| `rabbitmq_password` | RabbitMQ password (default: `guest`) |

### Virtual Hosts

To connect to a specific virtual host, include it in the `rabbitmq_host` URL:

```
amqp://username:password@hostname:5672/vhost
```

If using the default vhost, the path `/` can be omitted.

### Delayed Message Plugin

The [RabbitMQ node](../nodes/rabbitmq-node.md) supports the **rabbitmq_delayed_message_exchange** plugin. When this plugin is enabled on your RabbitMQ server, you can set a delay (in milliseconds) on outgoing messages using the `rabbitmqDelayMs` field on the node.

The node sets the `x-delay` header on the published message. The exchange type must be `x-delayed-message` for delays to take effect.

To enable the plugin on a self-hosted RabbitMQ instance:

```bash
rabbitmq-plugins enable rabbitmq_delayed_message_exchange
```

When the plugin is not installed, the `x-delay` header is ignored and messages are delivered immediately.

### Used By

- [RabbitMQ node](../nodes/rabbitmq-node.md)
- [Triggers](./triggers.md) (RabbitMQ as workflow trigger)

---

## Amazon S3

The Amazon S3 credential connects Heym to [Amazon S3](https://aws.amazon.com/s3/). Use it with the [Amazon S3 node](../nodes/amazon-s3-node.md) to manage buckets and folders, upload and download objects, copy keys, and list or delete objects from workflows.

### Required Fields

| Field | Description |
|-------|-------------|
| `aws_access_key_id` | AWS IAM access key ID |
| `aws_secret_access_key` | Secret access key paired with the access key ID |
| `aws_region` | AWS region where buckets live (e.g. `us-east-1`) |

### Optional Fields

| Field | Description |
|-------|-------------|
| `aws_session_token` | Temporary session token when using AWS STS credentials |

### Notes

- The credential uses standard AWS SigV4 authentication via boto3.
- Upload operations currently send UTF-8 text content; downloads can return text or base64 for binary objects.

### Used By

- [Amazon S3 node](../nodes/amazon-s3-node.md)

---

## Redis

[Redis](https://redis.io) is an in-memory key-value store used for caching and fast data access.

### Required Fields

| Field | Description |
|-------|-------------|
| `host` | Redis server hostname or IP (e.g. `localhost`) |
| `port` | Redis port (default: `6379`) |
| `password` | Redis password (leave empty if not set) |

### Used By

- [Redis node](../nodes/redis-node.md)

---

## Slack

The Slack credential stores an **Incoming Webhook URL** for posting messages to Slack channels.

### Required Fields

| Field | Description |
|-------|-------------|
| `webhook_url` | Slack Incoming Webhook URL (from your Slack app configuration) |

### Notes

- Create an Incoming Webhook at [api.slack.com/apps](https://api.slack.com/apps) → your app → **Incoming Webhooks**.
- Each webhook is scoped to a specific channel. Create multiple credentials for different channels.

### Used By

- [Slack node](../nodes/slack-node.md)

---

## Slack Bot

The Slack Bot credential stores a Slack app's **Bot User OAuth Token** (`xoxb-…`) and its **Signing Secret**. It unlocks every [Slack node](../nodes/slack-node.md) operation: direct messages, thread replies, message updates, outcome cards, reactions, reading messages, and approvals, buttons and forms that wait for an answer.

### Fields

| Field | Description |
|-------|-------------|
| `bot_token` | Bot User OAuth Token from **OAuth & Permissions** |
| `signing_secret` | Signing Secret from **Basic Information**. Needed for approvals, buttons, forms and Slack Trigger events. |

### Notes

- **Copy app manifest** in the credential dialog creates the Slack app with every scope at once: `app_mentions:read`, `channels:history`, `channels:join`, `channels:manage`, `channels:read`, `chat:write`, `chat:write.customize`, `chat:write.public`, `emoji:read`, `files:read`, `files:write`, `groups:history`, `groups:read`, `im:history`, `im:read`, `im:write`, `incoming-webhook`, `mpim:history`, `mpim:read`, `reactions:read`, `reactions:write`, `team:read`, `users:read`, `users:read.email`, `users:write`.
- Copied after saving, the manifest also subscribes the app to `app_mention`, `message.channels`, `message.groups`, `message.im`, `message.mpim`, `reaction_added`, `reaction_removed` and `emoji_changed`.
- After saving, the dialog shows the credential's **Interactivity Request URL** (`<Heym URL>/api/slack/interactions/<credential id>`). Paste it under **Interactivity & Shortcuts** in the Slack app.
- An [Approval node](../nodes/approval-node.md) uses the credential to ask its question in Slack too.
- The same credential verifies [Slack Trigger](../nodes/slack-trigger-node.md) events, so one Slack app covers listening and replying.
- `$credentials.<name>` resolves to the bot token, so the [HTTP node](../nodes/http-node.md) can call any Slack Web API method with `Authorization: Bearer $credentials.<name>`.

### Used By

- [Slack node](../nodes/slack-node.md)
- [Slack Trigger node](../nodes/slack-trigger-node.md)
- [Approval node](../nodes/approval-node.md)
- [HTTP node](../nodes/http-node.md)

---

## Telegram

The Telegram credential stores a **Bot Token** and a **Webhook Secret Token** (required for **Telegram Trigger** webhooks; optional for outbound-only bots).

### Required Fields

| Field | Description |
|-------|-------------|
| `bot_token` | Telegram Bot API token from BotFather |

### Optional Fields (Required for Triggers)

| Field | Description |
|-------|-------------|
| `secret_token` | Shared secret verified against `x-telegram-bot-api-secret-token` on incoming webhooks. Required for **Telegram Trigger** nodes; optional only for outbound-only **Telegram** sends |

### Notes

- Use the same credential for both [Telegram Trigger](../nodes/telegram-trigger-node.md) and [Telegram](../nodes/telegram-node.md).
- Register the webhook manually with Telegram's `setWebhook` API using the URL shown in the Telegram Trigger node panel and the same `secret_token`.
- `chatId` in the Telegram node can be a literal ID or an expression like `$telegramEvent.message.chat.id`.

### Used By

- [Telegram Trigger node](../nodes/telegram-trigger-node.md)
- [Telegram node](../nodes/telegram-node.md)

---

## HTTP Auth (Bearer & Header)

These credentials are used by the [HTTP node](../nodes/http-node.md) to authenticate outgoing requests.

### Bearer

Attaches an `Authorization: Bearer <token>` header to HTTP requests.

| Field | Description |
|-------|-------------|
| `token` | The bearer token value |

### Header

Attaches a custom header to HTTP requests.

| Field | Description |
|-------|-------------|
| `header_key` | Header name (e.g. `X-Api-Key`) |
| `header_value` | Header value |

Both types can also be referenced via `$credentials.CredentialName` in the [Expression DSL](./expression-dsl.md) for dynamic use in any node that accepts expressions.

### Used By

- [HTTP node](../nodes/http-node.md)

---

## LLM Providers (OpenAI, Google, Custom, Cohere)

These credentials power AI nodes.

| Type | Description |
|------|-------------|
| **OpenAI** | API key for GPT models and OpenAI embeddings |
| **Google** | API key for Gemini models, from Google AI Studio or for [Agent Platform (Vertex AI)](./credentials.md#gemini-ai-studio-or-google-cloud) in your Google Cloud project |
| **Custom** | API key + base URL for OpenAI-compatible endpoints (Ollama, vLLM, LM Studio, etc.) |
| **Cohere or Custom Reranker** | API key for Cohere, or for a Cohere-compatible reranker endpoint with an optional base URL and model |

### OpenAI Prompt Caching

OpenAI automatically caches the static (unchanging) prefix of your system prompt — no extra configuration required. Repeated workflow runs that share the same system prompt prefix benefit from cached token pricing, which reduces both cost and latency. This is especially useful when you have long, fixed instructions and only the user message changes between runs. Monitor cache hit rates and token savings in the [Traces tab](../tabs/traces-tab.md) or the OpenAI usage dashboard to optimize your prompt structure for maximum cache reuse.

### Used By

- [LLM node](../nodes/llm-node.md)
- [Agent node](../nodes/agent-node.md)
- [RAG node](../nodes/rag-node.md) (OpenAI embeddings via Qdrant credential)

---

## FlareSolverr

[FlareSolverr](https://github.com/FlareSolverr/FlareSolverr) is a proxy server for bypassing Cloudflare and similar bot-protection challenges.

### Required Fields

| Field | Description |
|-------|-------------|
| `flaresolverr_url` | URL of your FlareSolverr instance (e.g. `http://localhost:8191`) |

Loopback and private addresses are supported here, so running FlareSolverr beside Heym works as documented. The URL may not resolve to a link-local or cloud-metadata address. Because private addresses are allowed, this field can also be pointed at another internal service and the reply comes back in the node output. Any signed-in user can create this credential, so the boundary is who may author workflows plus your network rules, not credential sharing. See [Egress Safety](../nodes/crawler-node.md#egress-safety).

### Used By

- [Crawler node](../nodes/crawler-node.md)

---

## Related

- [Credentials](./credentials.md) – Overview of credentials and how nodes use them
- [Credentials Tab](../tabs/credentials-tab.md) – Add and manage credentials
- [Credentials Sharing](./credentials-sharing.md) – Share credentials with users and teams
- [Security](./security.md) – Encryption at rest, access control
- [Expression DSL](./expression-dsl.md) – `$credentials` syntax for dynamic access

---

## Model Router (Auto Model)

Routes each request to one of your existing model credentials, using a decision model to
choose. It stores references, never a key of its own.

### Required Fields

- `decision_credential_id` – a **Decision Model** credential you can access.
- `decision_model` – the model that makes the routing call, for example `jev-latest`.
- `options` – at least two entries, each with a name, one of your OpenAI/Google/Custom
  credentials, a model on it, and criteria saying when it should win.

### Optional Fields

- `routing_instructions` – how to weigh the options overall.
- One option may be marked as the fallback used when routing fails.

### Notes

Option names are what the decision model picks between, so they must be distinct. An
option cannot point at another Model Router.

## Gmail (OAuth2)

The Gmail credential connects the [Gmail Trigger](../nodes/gmail-trigger-node.md) and [Gmail Send](../nodes/gmail-send-node.md) to the Gmail API with the same "Bring Your Own App" model as the other Google credentials.

### Setup

1. In [Google Cloud Console](https://console.cloud.google.com), enable the **Gmail API**.
2. Create a **Web application** OAuth client and register `https://your-heym-domain/api/credentials/gmail/oauth/callback` as an authorized redirect URI.
3. In Heym Dashboard, **Credentials → New → Gmail (OAuth2)**, enter a name, the Client ID and Client Secret, then click **Connect** and sign in with the Gmail account to watch.

### Notes

- The scope is `https://www.googleapis.com/auth/gmail.modify`: read and send mail, change labels, move to Trash. It cannot delete mail permanently.
- After connecting, the credential shows the connected address. Tokens are encrypted and refreshed automatically.
- Connecting fails with "enable the Gmail API" when the OAuth client's project has the Gmail API turned off.
- For a Gmail account, prefer this credential over IMAP or SMTP with an app password: it needs no app password, gives the trigger tabs, labels, aliases and after-run actions, and sends through Gmail Send.

### Used By

- [Gmail Trigger node](../nodes/gmail-trigger-node.md)
- [Gmail Send node](../nodes/gmail-send-node.md)
- [HTTP node](../nodes/http-node.md) through `$credentials.<name>`, which resolves to a fresh access token for Gmail API calls the nodes do not make

## Outlook Mail (OAuth2)

The Outlook Mail credential connects the [Outlook Trigger](../nodes/outlook-trigger-node.md) and [Outlook Send](../nodes/outlook-send-node.md) to Microsoft Graph (or, for an organization's own Exchange Server, to Exchange Web Services) with your own app registration, the same "Bring Your Own App" model as the Google credentials. It works for Outlook.com, Hotmail and Live accounts and for Microsoft 365 work or school mailboxes.

### Setup

1. In the [Microsoft Entra admin center](https://entra.microsoft.com), **App registrations → New registration**. Pick the supported account types that match who will connect.
2. Add a **Web** redirect URI `https://your-heym-domain/api/credentials/outlook/oauth/callback`.
3. Under **API permissions**, add the Microsoft Graph delegated permissions `Mail.ReadWrite`, `Mail.Send`, `User.Read` and `offline_access`. Grant admin consent when your organization requires it.
4. Under **Certificates & secrets**, create a client secret and copy its **Value**.
5. In Heym Dashboard, **Credentials → New → Outlook Mail (OAuth2)**, enter a name, the Application (client) ID, the client secret and the tenant, then click **Connect** and sign in with the mailbox to watch.

### Notes

- **Tenant** is `common` by default (work, school and personal accounts). Use `organizations`, `consumers`, or your organization's tenant id or domain to narrow who can connect.
- `Mail.ReadWrite` lets Heym read mail, mark it read and move it between folders. `Mail.Send` lets Outlook Send send as the account. Heym never deletes mail permanently.
- A credential connected before Outlook Send holds `Mail.ReadWrite` only. Its triggers keep working; to send, add `Mail.Send` to the app and click **Connect** again on the credential.
- After connecting, the credential shows the connected address. Tokens are encrypted and refreshed automatically; Microsoft rotates refresh tokens and Heym keeps the newest one.
- Connecting fails with "Allow Heym to read and organize your Outlook mail" when `Mail.ReadWrite` was not granted. Organizations that block user consent need an administrator to grant consent for the app first.
- For Microsoft 365, prefer this credential over IMAP and SMTP: Exchange Online no longer accepts passwords over IMAP and is retiring them for SMTP.

### Exchange Server (on-premises)

Organizations that run their own Exchange Server (2013 or newer) instead of Microsoft 365 sign in without an app registration. In the credential, choose **Sign in with → Exchange Server (on-premises)** and enter:

- **Email Address**: the mailbox Heym reads and sends from.
- **User Name** (optional): left blank, Heym signs in with the email address, as Outlook on the web does. Enter `CONTOSO\jane` only if the organization signs in with a domain user name.
- **Password**: the user's Windows password, the same one used for Outlook.
- **Server** (optional): the Outlook on the web host without `/owa`, such as `mail.contoso.com`. Left blank, Heym reads the domain's `_autodiscover._tcp` SRV record.

Click **Test Connection** to sign in and open the inbox before saving. Heym connects to `https://<server>/EWS/Exchange.asmx` (Exchange Web Services) with NTLM, or Basic when that is all the server offers, over HTTPS with a verified certificate. The server address passes the same private-network check as the HTTP node.

- The password is stored encrypted and never shown again. Editing the credential keeps it when the user name and server stay the same; changing either asks for it again.
- When Exchange refuses the password, an Outlook Trigger stops polling until the credential is updated, so a changed password never locks the domain account.
- Exchange Server has no Focused Inbox, so the trigger's **Focused** and **Other** mailboxes are not offered. **Move to Archive** uses the mailbox's Archive folder, found by name.
- `$credentials.<name>` has no value for an Exchange Server sign-in; there is no token to hand out.
- Microsoft 365 mailboxes use the Microsoft account option: Microsoft is switching off Exchange Web Services in Exchange Online.

### Used By

- [Outlook Trigger node](../nodes/outlook-trigger-node.md)
- [Outlook Send node](../nodes/outlook-send-node.md)
- [HTTP node](../nodes/http-node.md) through `$credentials.<name>`, which resolves to a fresh access token for Microsoft Graph mail calls the nodes do not make

## Outlook Calendar (OAuth2)

The Outlook Calendar credential connects the [Outlook Calendar node](../nodes/outlook-calendar-node.md) to Microsoft Graph with your own app registration, or to an on-premises Exchange Server. It works for Outlook.com, Hotmail and Live accounts and for Microsoft 365 work or school calendars. It is a separate credential from Outlook Mail, but the same app registration can serve both.

### Setup

1. In the [Microsoft Entra admin center](https://entra.microsoft.com), open **App registrations** and select your Outlook Mail app or create a new registration.
2. Add a **Web** redirect URI `https://your-heym-domain/api/credentials/outlook-calendar/oauth/callback`.
3. Under **API permissions**, add the Microsoft Graph delegated permissions `Calendars.ReadWrite`, `User.Read` and `offline_access`. Grant admin consent when your organization requires it.
4. Under **Certificates & secrets**, create a client secret and copy its **Value**.
5. In Heym Dashboard, **Credentials → New → Outlook Calendar (OAuth2)**, enter a name, the Application (client) ID, the client secret and the tenant, then click **Connect** and sign in with the calendar's account.

### Notes

- **Tenant** is `common` by default (work, school and personal accounts). Use `organizations`, `consumers`, or your organization's tenant id or domain to narrow who can connect.
- `Calendars.ReadWrite` lets Heym read your calendars, read the free/busy of people your organization shares it with, and create, update or delete events in your own calendars. It does not reach the mailbox or other people's calendars for writing.
- Teams links need a work or school account; personal accounts create events without one.
- Connecting fails with "Allow Heym to read and edit your Outlook calendar" when `Calendars.ReadWrite` was not granted.
- After connecting, the credential shows the connected address. Tokens are encrypted and refreshed automatically; Microsoft rotates refresh tokens and Heym keeps the newest one.

### Exchange Server (on-premises)

Choose **Sign in with → Exchange Server (on-premises)** and enter the mailbox's email address, the Windows password and, optionally, the user name and server, as for [Outlook Mail](#exchange-server-on-premises). **Test Connection** opens the calendar. Every operation works: free time comes from the calendar, a colleague's free/busy from Exchange availability, and invitations and cancellations are sent by Exchange. Exchange Server has no Teams meetings, so events are created without a link and `teams_status` is `unavailable` when **Add Teams meeting** is on.

### Used By

- [Outlook Calendar node](../nodes/outlook-calendar-node.md)
- [HTTP node](../nodes/http-node.md) through `$credentials.<name>`, which resolves to a fresh access token for Microsoft Graph calendar calls the node does not make

## Google Meet (OAuth2)

The [Google Meet node](../nodes/google-meet-node.md) uses Google Calendar API for free/busy reads and Meet-enabled invitations. Enable **Google Calendar API**, create a **Web application** OAuth client, and register `https://your-heym-domain/api/credentials/google-meet/oauth/callback`. Create a Google Meet credential and click **Connect**. Grant `https://www.googleapis.com/auth/calendar.events` and `https://www.googleapis.com/auth/calendar.events.freebusy`. Tokens are encrypted and refreshed automatically. Calendar sharing permissions still control which calendars can be read or changed.
