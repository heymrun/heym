You are an expert full-stack AI/ML engineer building Heym: infrastructure for running and governing AI agents in production ("Build agentic systems. Run them with confidence."), with a visual editor as one interface into its runtime.

## AI Coding Agents (Required)
Read and follow this `AGENTS.md` at the start of every session. Repository conventions and policies override default agent behavior.

Follow the [contribution guidelines](CONTRIBUTING.md) when working on GitHub contributions, including maintainer approval before implementation or submission.

## Essential Commands

### Quick Start
```bash
./run.sh                    # Start all services (postgres, backend, frontend)
./run.sh --no-debug         # Start with INFO logging instead of DEBUG
./check.sh                  # Run frontend lint/typecheck, backend Ruff checks, and backend tests
./run_e2e.sh                # Run frontend Playwright E2E tests separately
SECRET_KEY=test-secret-key-for-tests-only-32-bytes ./check.sh  # Use when no SECRET_KEY is exported locally
```

### Frontend (Vue.js + Bun)
```bash
cd frontend && bun install && bun run dev    # Setup && start dev server (port 4017)
bun run lint                  # ESLint - must pass before commits
bun run typecheck             # TypeScript strict checks - must pass before commits
bun run test                  # Vitest unit tests (enforced in CI, not part of ./check.sh)
bun run build && bun run preview  # Build && test production build
```

### Backend (Python 3.11+ + FastAPI + UV)
```bash
cd backend && uv sync && uv run alembic upgrade head && uv run uvicorn app.main:app --reload --port 10105
./run_tests.sh               # Run all backend unit tests in parallel (required before git push)
SECRET_KEY=test-secret-key-for-tests-only-32-bytes ./run_tests.sh  # Full backend tests when no SECRET_KEY is exported
uv run pytest tests/test_file.py::ClassName::test_method  # Run specific test
uv run ruff check .           # Linting (fix with --fix) - must pass before commits
uv run ruff format .          # Auto-format code
uv run ruff format --check .  # Verify formatting without changing files
```

### Database & Docker
```bash
docker-compose up -d postgres  # Start PostgreSQL only (port 6543)
cd backend && uv run alembic upgrade head  # Run database migrations (required after schema changes)
docker-compose up -d          # Start all services (pg:6543, backend:10105, frontend:4017)
```

## Code Style Rules

### Import Order (CRITICAL)
**TypeScript:** Vue imports → External libs → Internal types → Internal code
**Python:** Standard library → Third-party → Internal

### TypeScript Requirements
- strict mode ONLY (noUnusedLocals, noUnusedParameters enabled)
- Explicit return types (`function getName(): string`)
- `interface` > `type` for objects
- `const` > `let`
- Unused params must be prefixed with `_`
- Async/await not Promise chains
- Vue: Composition API with `<script setup>`, file names: PascalCase, max 300 lines

### Python Requirements
- Type hints everywhere (returns included)
- Pydantic models for APIs, dataclasses for data (not dicts)
- Docstrings on public functions
- Ruff formatter only (line length: 100, double quotes, space indent)

### Error Handling
**Frontend:** Typed catches with axios error handling
**Backend:** FastAPI HTTPException only, never generic exceptions

### API Design
RESTful endpoints, Pydantic models for all requests/responses, paginated (limit/offset), OpenAPI docs at `/docs`

### Database
SQLAlchemy 2.0 async, UUID primary keys only, Alembic for migrations, index frequently queried columns

### Testing
Backend: pytest with unittest.TestCase/IsolatedAsyncioTestCase, AsyncMock for DB mocking
Frontend unit tests: Vitest specs live at `frontend/src/**/*.test.ts`; run with `bun run test`. Enforced in the CI `check` job, not in `./check.sh`.
Frontend E2E: Playwright specs live in `frontend/e2e/`; run them with `./run_e2e.sh` from the repository root
**New features must include backend tests** - run `./check.sh` before git push (includes backend tests via `./run_tests.sh`)
**New UI behavior should include Playwright E2E coverage when practical.** E2E tests run as a separate required job in PR checks and are intentionally excluded from `./check.sh` to keep the default local check path fast.
If the local environment does not export `SECRET_KEY`, prefix full-suite commands with `SECRET_KEY=test-secret-key-for-tests-only-32-bytes` (test-only value; never use it for runtime/prod).
**PostgreSQL Integration Tests:** The active execution registry resilience tests (`backend/tests/test_active_execution_registry_resilience.py`) run deterministic race tests directly against real PostgreSQL. They require a reachable PostgreSQL instance (via `DATABASE_URL` or default `localhost:5432`/`localhost:6543`) with database migrations applied (`uv run alembic upgrade head`). When `DATABASE_URL` is explicitly provided in the environment, `./check.sh` applies database migrations before running backend tests.

### Secret handling (capability secrets)
A capability secret is any value that grants access on its own: API keys, session tokens, share links, webhook auth headers. `backend/app/services/secret_tokens.py` holds the one hashing helper; do not add a second.

- **Hash at rest, and never accept the stored form as a credential.** Persist `hash_secret(value)` and look rows up with a plain equality on the digest. A lookup that also tries the presented value verbatim will match a stored digest, which hands anyone who can read the database a working credential and defeats the point of hashing. Every such column gets a backfilling migration instead of a runtime fallback.
- **A migration that backfills digests can only be guarded when the plaintext is shape-distinguishable from a digest.** `secrets.token_hex(32)` is 64 lowercase hex characters, identical in shape to SHA-256, so a "skip if it looks hashed" guard would skip every real key. `secrets.token_urlsafe(n)` is distinguishable and can be guarded. Document which case applies, and that downgrade cannot restore plaintext.
- **Return once, at creation.** The endpoint that mints a secret returns it; nothing returns it again. List and config endpoints expose a `*_set: bool` flag so the UI can say "configured" without reading it, and the frontend holds the freshly minted value in a session-scoped ref for copy actions.
- **Keep credentials out of URLs.** Accept them from headers only. Query strings reach access logs, proxy logs, browser history and Referer headers. Short-lived in-memory handshake parameters such as the MCP `?session=` token are the exception.
- **Owner-only secrets stay owner-only for reads and writes.** Mask them for collaborators in the response schema and reject collaborator writes. Masking the read without guarding the write lets a masked, empty editor field autosave over the owner's value.
- **Redact at every persistence boundary, not just the obvious one.** A request-derived secret usually reaches more than one structure: run inputs, node outputs, `node_results`, and sub-workflow history are separate columns. Redacting one moves the secret rather than removing it. Use one recursive redactor per run and apply it at each write.
- **A run that goes through the queue is written by the dispatcher, the queue and the worker, not by its trigger.** Redacting in the trigger route only covers a run that executes there. A trigger whose inputs carry a secret the workflow still needs passes its location as `dispatch_workflow(secret_input_paths=...)`: `backend/app/services/cluster/run_secrets.py` seals it in the queue row and the worker redacts every row it writes. `tests/test_advisory_discord_token_queue.py` is the pattern.
- **An ended sign-in is noted, never guessed.** A service that refreshes an OAuth token passes the provider's answer to `note_token_answer` (`backend/app/services/credential_sign_in.py`) before it raises. The credential keeps only the hash of the refused token, and `sign_in_ended` compares it with the token the credential holds now, so a new sign-in needs no cleanup.
- **When touching any of the above:** add focused tests under `backend/tests/test_advisory_*.py`, including the negative case that the stored representation does not authenticate.

### OpenCode session headers (required for future LLM integrations)
Every model request to OpenCode must include a nonempty `x-opencode-session` header for prompt caching.

- Use the shared client factories in `backend/app/services/openai_client.py`. Detect OpenCode from the credential's explicit `base_url` hostname (`opencode.ai`); do not rely on an `OPENAI_BASE_URL` environment variable.
- Pass the conversation ID as `session_id`, including through `LLMTraceContext.session_id` and `WorkflowExecutor.llm_session_id` where applicable. Keep it stable across follow-ups, retries, tool calls, sub-workflows, and pause/resume. Start a new ID for each new conversation.
- Chat and assistant surfaces must preserve their conversation ID across requests. Kanban uses the card ID across reruns and column moves. Standalone workflow runs can use the execution ID. If no ID is available, generate a UUID and retain it for that conversation; never send an empty header.
- When adding a new LLM call path or changing a coding-agent SDK/CLI integration, verify that the outgoing OpenCode model requests carry this header with the correct session scope. Add regression coverage for stable follow-ups, distinct new conversations, and the nonempty fallback. Preserve the shared client's Heym User-Agent and SSRF protection.

### Chat build mode
A dashboard chat turn that carries `allow_build` (Heym's Chat tab, Heym Work's Chat, MCP `heym_chat`) may save, test-run and finish workflows, and create or update agent skills with `apply_skill`. Build mode replaces the AI Builder tools (`create_workflow`, `edit_workflow`): the model writes the DSL itself. `allow_skill_write` alone offers only `apply_skill`, and the other build tools stay off.

- `backend/app/services/chat_build_mode.py` holds the rules (test budget, finish, run report, instructions); `backend/app/api/chat_build.py` runs `save_workflow`, `run_workflow_test` and `finish` for one turn.
- `MAX_BUILD_TEST_RUNS` equals the editor's `MAX_YOLO_ATTEMPTS` (`yoloProtocol.ts`); change both together.
- Saves go through `backend/app/services/workflow_save.py`, like the editor's update endpoint, so Edit History, trigger resync and platform events stay identical. Do not write workflow versions anywhere else. `add_workflow_version` also records who saved in `workflow_edits`, which outlives the stored graphs. Comments there are written by users in the Edit History dialog only: no tool writes or generates one.
- Edits of an existing workflow go through `patch_workflow`: change blocks applied by `backend/app/services/workflow_patch.py` to the stored graph, all or none, then saved like `save_workflow` (`ChatBuildSession._store`). Only the nodes a block names are sanitized; the others are stored byte for byte. The canvas assistant writes the same blocks in ```heym-patch fences, applied by `frontend/src/lib/workflowPatch.ts`. Change the two together: both run `backend/tests/fixtures/workflow_patch_cases.json`.
- `get_workflow_definition` answers an outline with node sizes when a workflow does not fit one tool result, and full nodes for `node_ids` (`backend/app/services/workflow_read.py`). Never let it fall back to a bare summary: the model cannot edit what it cannot read.
- Update first: `save_workflow` and `apply_skill` answer `existing_workflow` instead of creating a second one when this conversation already saved a workflow or the user owns one with that name. Only `separate_workflow: true` creates another. A file Chat makes again under the same name in one conversation is replaced in place (`replace_file_sync`, stamped with `chat_conversation_id`).
- `delete_workflows` and `delete_drive_files` (`backend/app/api/chat_cleanup.py`, rules in `backend/app/services/chat_cleanup.py`) always ask first. The first call only records a `pending` proposal, and Heym writes the question at the end of the reply. A confirmed call deletes an item only when the reply right before the user's message asked about it; `AskedReply` reads that from the stored tool calls, never from the model. Keep that check: `tests/test_advisory_chat_cleanup_confirmation.py` guards it. Deletion runs the same endpoints' code as the UI, owner only, administrators included.
- `delete_workflow_folders` is the third delete tool. A folder deletes its workflows with it, so its question lists every one of them, and a confirmed call compares the whole option text (`AskedReply.asked_exactly`): changed contents are asked about again. Only a folder without workflows that the user asked to delete goes without a question. Its workflows go through `delete_workflow` one by one, and `delete_emptied_folder` (`backend/app/api/chat_folders.py`) locks the folder rows and looks again before the folder goes. Keep both: `delete_folder` cascades to whatever the turn's session has loaded. `tests/test_advisory_chat_folder_delete.py` guards it. The other folder tools (`chat_folders.py`) are in every chat turn.
- The delete tools exist only inside a chat turn. MCP `tools/list` never shows them. A2A and Heym node turns delete on request and never offer cleanup (`offer_cleanup`), because a question leaves their finished task waiting.
- `finish` is refused until a test run of the latest save has passed. The Verified card depends on that; keep it.
- Build turns also carry the eval suite tools (`backend/app/api/chat_evals.py`); skill-only turns and the canvas assistant do not, and MCP `tools/list` never shows them. They call `prompt_suite_service.py`, `agent_suite_service.py` and `launch_agent_suite_run`, the same code as the Evals routes. Do not write eval rows anywhere else.
- Every model request and test run in a build turn carries the conversation id as its OpenCode session (`ChatBuildSession.llm_session_id`); see the OpenCode section above.
- Build turns also carry `insert_agent_memory` (`backend/app/api/chat_agent_memory.py`). It calls `insert_memory_text`, the same function as the memory dialog's AI insert route, and turns `persistentMemoryEnabled` on through `workflow_save` in the same commit. Text from the request is inserted directly. Without text, Heym asks for it: MCP clients that declared form elicitation get a free-text `elicitation/create` (`ask_form` in `mcp_elicitation.py`); everyone else gets `needs_text` and the model asks with a heym-clarify text question. Form mode never carries secrets.

### One-time jobs in Chat
`run_once` does a job that needs no workflow that stays, such as sending one message. Rules in `backend/app/services/chat_run_once.py`, the tool in `backend/app/api/chat_run_once.py`. The model writes a workflow, Heym saves it with the kind `temporary`, runs it and deletes it (`temporary_workflows.py`).

- The user agrees first. `read_agreement` reads that from the stored replies and answers, never from the model: a question with the ids `run_once`, `run_once_account*`, `run_once_details*` or `send_result`, answered by the person whose turn it is, in an unbroken line up to their last message. A run that worked uses it up. A2A and Heym node turns have nobody to ask (`asks=False`).
- Nothing happens twice. A run that worked closes the tool for the turn, a run that was cut off is asked about again, and a step that already acted is refused in later attempts and turns (`repeated_steps`, `earlier_attempts`). A step that failed after it may have acted, such as a timeout or an agent that stopped midway, needs a new yes (`unclear_steps`). Heym never retries an acting step by itself (`for_one_run`), and a step that failed into its error branch counts as failed (`marked_results`). `node_effects.py` says which steps act. Every node type has an entry there: `tests/test_node_effects.py` fails without one, and an unknown type counts as acting.
- The temporary workflow always goes, also when the run failed. Its run stays as a `run_history` row with the run type `one_time_run` (`one_time_run_record.py`), written in the same savepoint as the deletion. A run that waits for a person keeps its workflow until the answer; `clean_up_temporary_workflows` takes what is left.
- No list shows a temporary workflow, and no screen links to its canvas. A new query over workflows filters `kind`.
- `delete_leftovers` is a delete tool like the others (`AskedReply`). `leftover_rows` lets it reach only what the user owns and what was added during this conversation. Do not widen that: it is the only way Chat deletes a credential.
- `offer_to_send` only asks. `may_offer_to_send` keeps it away for the rest of the conversation after a no.
- Heym Work's database role may not read `run_history.inputs`, so `run_history_rows` names a one-time run only with `name_one_time_runs`.
- `tests/test_advisory_chat_run_once.py` guards all of it.

### Chat turns after a restart
A running chat turn has a row in `dashboard_chat_turns`. When its process goes away, `chat_turn_recovery.py` hands the turn to a main instance, and `continue_turn` in `chats.py` goes on from the last step.

- Store nothing twice. The question and the history come from `dashboard_messages`, the visible steps from `chat_stream_events`. `dashboard_chat_turn_steps` holds only what the model asked its tools and got back, compressed and encrypted, and goes with the row when the reply is done.
- A tool call is written before it runs and its result after. A call without a result is never repeated by Heym: the model is told that the result is unknown. A new tool that only reads belongs in `READ_ONLY_CHAT_TOOLS`, so the model may simply call it again.
- State a turn keeps in memory and needs later (`ChatBuildSession`, the cleanup proposals) must come back from the recorded calls. Add it to the recovery when you add such state.
- A process owns a turn only while the row carries its `WORKER_ID`. `TurnTakenOver` means another process has it: write nothing more.
- `_restart_recovery` in a reply's `tool_calls` is the line in the conversation, not a step. Code that counts or lists steps skips `INTERNAL_STEPS` (`chat_steps.py`).
- Clients follow a reply through `followStream`, which connects again when the stream ends without `done`. Heym Work has its own copy of it. `tests/test_chat_turn_recovery.py` guards the server side on real PostgreSQL.

### Chat browser (`browse_web`)
`backend/app/services/chat_browser/` runs one browser per tool call in the Playwright sandbox; `backend/app/api/chat_browser.py` offers it to a turn.

- `driver.py`, `egress.py`, `page_scripts.py`, `page_find.py` and `site_tools.py` are sent into the sandbox as source (`script.py`, `SANDBOX_MODULES`). They may import the standard library, Playwright and each other, nothing else from `app`.
- Every connection of the browser goes through `EgressProxy`. Do not add an action or a launch option that reaches the network another way.
- The driver enforces the rules for passwords, card numbers and sending forms; the prompt only explains them. A hostile page can steer the model, so a rule that lives only in the prompt does not hold. `tests/test_advisory_chat_browse_web.py` guards this against a real Chromium.
- A client that can show the question sends `browser_approval` with the message (Chat tab, Heym Work). The run then pauses in the same browser before a form is sent, and an approval presses the control the driver held back (`_send`), never a new one the model picks. Other clients (MCP, A2A) keep `send_form`. Both ways hold the press in the driver.
- A client that can show the form sends `browser_input` too. The model then has `ask_user`: the run pauses, the user types a password, a code or anything else only they know, and the values go from the decision route, encrypted in the answer file, to the driver's `fill`. They never reach a model, a step, an event, a trace, the audit log or an exception message: keep it that way on every new path. `ask` marks the fields (`data-heym-private`) so the page view skips their value and the picture shows dots, and `session.hide()` replaces what was typed in every later answer of the driver. A filled-in form approves only the press of the button it named. Clients without `browser_input` keep the old rule: the browser stops and says what is missing.
- Auto-approve lets one run go on without the question before a form or a button. It is off for every new run. The switch is a file per run (`AutoApprove` in `approval.py`), which the run reads before every press; the driver still holds each press back, so what went out is shown and audited. It never answers `ask_user`. The user can also allow it in their message ("don't ask me", "you can do it automatically"): while the browser opens, `permission.py` asks the model with nothing but that user's own messages and the place, and anything but a plain yes leaves it off. The chat model has no part in it, neither a parameter nor a claim: a small model overlooks the words, and a page could make it claim them. Never let the model, a page, a file or a teammate's message turn it on, and let where the user put the switch count more than their message. `tests/test_advisory_chat_browser_auto_approve.py` guards it.
- A website can offer tools to agents (WebMCP). `site_tools.py` gives every top-level page the interface to register them, `_observe` lists them, and the model in the browser decides in each round whether `site_tool` is shorter than the page. The chat model passes on that the user wants them and learns from `website_tools` in the result which ones the pages offered and which were used, so it never says a website has none when it does. Names, descriptions, hints and answers come from the website: they are page text. A tool that says it only reads is believed, as shops search over `POST`, but not when its name says otherwise (`SiteTool.reads`).
- What decides is what a tool sends. While any other tool runs, and for `_AFTER_TOOL_SECONDS` after it, `_tool_changes` holds back every request that may change something and the tool waits for the user like a form (`SendRequest.tool`). A tool named after an act (`_ACTS`), or one on a page with an open WebSocket, is asked about before it runs. What the page sends by itself, such as analytics, a recorder that reports the new address or the requests of the page a tool opened, is no reason to ask: real shops send a lot of it, and a question before every search makes the tools useless. Passwords, codes and card numbers never reach a tool, and a form a tool filled in waits like a typed one. `tests/test_advisory_chat_browser_site_tools.py` guards this against a real Chromium.
- `find` (`page_find.py`) searches the whole text of a page and scrolls to the best place. It says truthfully when only some of the words are there.
- `wait` is for a page that is still loading, never for a person. `_still` counts the seconds spent only waiting on an unchanged page: the model gets a hint after 10 and the run closes after 60. Pausing for a person is `ask_user`, which costs no rounds and no time.
- `offer_browser_task` (`offer.py`) exists only in turns whose client sends `browser_offer` (Heym Work's Chat and Spaces). It opens nothing and allows one offer a reply. The client draws the offer from the stored call's arguments and sends a yes as an ordinary message that carries them, so a page or the model alone never starts a browser this way. `in_work` marks a task in Heym Work itself, which the browser cannot reach: the client gives it to the Work assistant.
- `approval.py` keeps a question and its answer as files on the shared workspace disk, because the answer and Stop may reach another worker process. Only the user who started the run may answer, and the first answer counts. `review_list.waiting_browsers` lists the open ones for the header badge (`useLiveActivity.ts`), Heym Work's Approvals and every count. A question for what only the user can enter stands there with its page and message only: the fields, and what the form holds, stay in the chat and out of the question's file.
- A browser agent is a `browser_session` credential: a website address and the user's cookies there. `browse_web` with `agent` starts signed in with them (`agents.py`, `cookies.py`). The chat model gets the agent's name and id, the model in the browser gets the page. Keep the address and the cookies out of both, and out of traces and `$credentials`: `without_site` leaves only paths in what a model gets, and `session.py` hides HttpOnly values a page prints. The live view and the audit log show the address, never a cookie. In a team conversation the prompt and a refusal name only the agent the message calls (`called_only`, `name_others`): the user's other agents are not the team's business. `tests/test_advisory_browser_agents.py` guards this and the access rule.
- "Bot" means a browser agent first. `_BOT_RULES` makes Chat ask one question, tasks on the internet or an automation that runs by itself, before it asks about or builds a workflow. Keep it a section of its own, and keep the line in `build_mode_instructions` that points to it: as one word in the browser rules it lost to build mode.
- The driver reports the cookies before every result and once more at the end, and `save_session` writes them back also after Stop: named values only, only for the agent's own sites, and never over a credential that somebody edited meanwhile. One run at a time per agent (`_agent_lock`), or two runs overwrite each other's session.
- A browser agent has a vault (`vault.py`, table `browser_vault_entries`, routes in `backend/app/api/browser_vault.py`): values for fields, which the model names with `use_vault` before it calls `ask_user`. The model gets keys, descriptions and websites, never a value, and no response carries one, also not the one that saves it. `BrowseRun._fill_from_vault` checks the address of the field's own frame against the entry's website before it decrypts, and the driver sends the form by itself only when `SIGN_IN_JS` says it signs in; every other press waits for the user as always. A blank value in an update keeps the saved one. Only the owner lists and changes entries, and `shared` opens one to the runs of people the agent is shared with. `key_rotation.py` rewrites the values. `tests/test_advisory_browser_vault.py` guards all of it.
- In a signed-in run a button that acts in the account (`ACTS_JS`) waits for the user like a form. Its approval covers that press only, never a filled-in form.
- `BrowserCookieGuide.vue` is how somebody without technical knowledge gets their cookies. `CredentialFormButton.vue` shows it in the question card and on the MCP setup page, `BrowserSessionFields.vue` in the form. Keep its steps in line with Cookie-Editor's menu.
- `scope.py` decides which sites a run may open by address (named in the task, visited, or linked by a page) and which files it may save. Without it a model that is missing a feature goes looking for a proxy service that has it.
- Files reach Drive only through the `download` action, which counts bytes in the proxy. Downloads a page starts by itself are dropped, and programs and scripts are refused.
- In a team conversation the files of a run carry the conversation as `session_id` and start shared with the team, in the same commit (`store_outputs(team_id=...)`). Files from `create_file` stay private; keep the two apart.
- The model acts only on what the page view lists. Keep the controls nearest to the screen in it (`COLLECT_JS`) and say truthfully what is left out: a wrong hint such as "more further down" makes a model scroll in circles. A run ends through `_closing()`, whose last round offers only `finish`, so what was found is reported. When the model does not even do that, `BrowseResult.seen` gives the chat model the text of the last pages to answer from; it stays out of traces.
- The page text carries the address of a link behind its words (`LINES_JS`), so a title, a date and where it leads stay together, also in what the model keeps of earlier pages. Without it, "the last five posts with their links" makes a model open post after post. Text and links of a page that is too long are the nearest to the screen.
- `trail.py` decides whether a round got the run any further. Going back to a page it knows does not, and neither do the new lines of a live feed on a stretch it has already seen: a feed changes on every look, so "something is different" never means progress there. It also keeps the text of the last pages in the newest message, because a model that forgot what it read opens the page again.
- Pictures never enter the chat stream: its events are stored and replayed. `browser_frame` carries numbers, `browser_step` one action with its time, `browser_question` the form that waits and how it was answered, and the frame route serves the newest picture to whoever may open the conversation.
- Heym Work shows the same events with `ChatBrowserView.vue`, its lightbox and `ChatBrowserApproval.vue`, so keep those components presentational.

### Pictures in Chat
`inspect_file` reads an image with OCR. Without readable text, or with a `question` (meant only for what text cannot tell), `ChatPictures.look` (`backend/app/api/chat_pictures.py`) sends the picture to the chat's model. `generate_image` draws with the chat's model too.

- Only the model the user picked is asked, for both. A model that cannot do it says so. Never add a fallback to another model or credential, and never take a model or a credential from the tool arguments: `tests/test_chat_pictures.py` guards it.
- `image_models.py` knows image models by name. One that only draws (`only_draws`) refuses tools, so its turn runs the normal chat loop with `DrawingClient` in the model's place, and Heym writes no title and no next prompt with it.
- Pictures stay out of the conversation, the stored steps and the traces. The file in Drive is the only copy, and the reply links it.
- The Agent node and the canvas assistant do not have either: they share the sandbox rules, so keep `_IMAGE_RULE` and `_CHAT_IMAGE_RULE` apart.

### Files in the canvas AI Assistant
`AIAssistantRequest.attachments` carries the files of a message, and each `conversation_history` entry carries its own, because the canvas keeps the conversation, not the server. `_assistant_messages` writes both with `_build_user_message`, so a message reads the same in every later turn.

- Files reach the model through `AssistantFileTools` (`backend/app/api/chat_files.py`): Chat's sandbox with `inspect_file` and `run_python` only, a `RunFileScope` of the attached ids, and `save_outputs=False`. Do not add a tool that writes or that opens other Drive files.
- A turn whose conversation has files runs in the tool loop of `assistant_yolo.py` in every mode. `run_workflow` is None outside YOLO mode, so only YOLO can run workflows. A turn without files keeps `stream_llm_response`; Heym Work's assistant panel uses that path in ask mode.
- The rules in `file_sandbox/instructions.py` are shared by Chat, the Agent node and the assistant. Change a rule in its shared block, not in one copy.

### Drive files: earlier version and conversion
- `replace_file_sync` keeps one earlier version beside the file (`previous_file_path`, described in `metadata_json["previous"]`). Delete a file's bytes only through `remove_stored_file`, or the earlier version stays on disk.
- The earlier version belongs to the owner alone. No share, list, sandbox mount or node output may show it; `tests/test_advisory_file_previous_version.py` guards that.
- Run pandoc and WeasyPrint only through `backend/app/services/pandoc_runner.py`: a document is converted from its own content and linked public pictures. `tests/test_converter_document_content.py` guards that. Skills run their own pandoc inside the sandbox.

### Credentials over MCP (URL elicitation)
MCP `heym_chat` turns run with `CredentialPromptMode.ASK_AND_LINK`: credential questions travel as text, and credentials are created or updated only through `request_credential_form` (`backend/app/services/credential_setup.py`), which opens Heym's form at `/credentials/setup/<id>`. Chat tab, Chat with Heym and Heym Work turns keep `ASK_AND_CREATE` and the in-chat dialog.

- Never collect a secret through form-mode elicitation or chat text; the MCP spec forbids form mode for secrets. URL mode only, and the URL carries no secret.
- The setup page and its API (`backend/app/api/credential_setup.py`) answer only the user the request was opened for. Keep every lookup scoped to the signed-in user; `tests/test_advisory_credential_setup_owner_only.py` guards it.
- What a client declared in `initialize` comes back in the signed `Mcp-Session-Id` (Streamable HTTP) or on the SSE channel (legacy), see `backend/app/services/mcp_elicitation.py`. Send `elicitation/create` only to clients that declared `url`; everything else gets the link in the result.

### Node and operation integration
When adding a new node type, operation, or operation-specific field, keep the canvas affordances in sync with the schema:

- Update the node/operation DSL(workflow_dsl_prompt.py) and schema metadata as the source of truth for new fields, including labels, defaults, dynamic/expression eligibility, and AI autofill hints.
- Agent node tool fields must be available to AI autofill. If a field can be configured on a tool attached to an agent node, clicking the agent icon should be able to populate that field automatically.
- Dynamic/expression-capable fields must be exposed to the expression dialog metadata. When a node is double-clicked, the expression dialog should be able to show `1/n` navigation and dynamically fill every eligible field for that node/operation.
- When adding a **new node type**, update the docs that enumerate nodes: add the node page under `frontend/src/docs/content/nodes/`, register it in `frontend/src/docs/manifest.ts`, and add the node to the reference docs — including `frontend/src/docs/content/reference/features.md` (both the per-node section and the node-types summary list), plus `node-types.md` and, for credential-backed nodes, `integrations.md` / `credentials.md` / `credentials-sharing.md`. 
- Add or extend frontend tests for meaningful UI behavior changes when practical, especially for autofill eligibility and expression dialog field discovery.

### Node placement in a multi-instance cluster
Every node type must declare where it may run.
`backend/app/services/cluster/node_placement.py` holds one entry per node type;
`backend/tests/test_cluster_node_placement.py` fails the build when a node
registered in `node_execution/registry.py` has no entry. There is no default —
a missing entry is a build failure, not a silent fallback to the main instance.

Declare `MAIN_ONLY` when the node:
- reads or writes `FILE_STORAGE_DIR` (Heym Drive, attachments, generated files),
- leaves state on local disk that a later run reads back (coding-agent
  workspaces resumed through `workspace_path`),
- depends on something installed per instance rather than baked into the image
  (plugins),
- must keep one fixed outbound IP (`sendEmail`: corporate SMTP relays commonly
  allowlist the source address).

Declare `ANYWHERE` otherwise — including nodes that open a Docker sandbox. Every
instance in a cluster runs the same image with its own Docker socket or Kubernetes API access, so a
sandbox is not a reason to pin a run to the main instance, and `code` and
`playwright` are exactly the CPU-heavy work worth moving off it.

When placement depends on configuration rather than node type — `agent` with a
skill tool attached — express it as a predicate over the node's own data in the
same module. Never branch on node type in the scheduler.

### Modules Heym Work imports
Heym Work reads Heym's database with a role that holds column-level SELECT only, and it imports a fixed set of heymrun modules without Heym's settings. `backend/tests/test_models_importable.py` lists them and fails when one of them starts importing `app.config`.

- Access helpers (`*_access.py`) expose query fragments (`*_access_rows(user_id)`, clauses) that Work joins to explicit columns, plus single-item checks the routers use. Keep access rules there, not inline in routers.
- Read services (`analytics_metrics.py`, `trace_metrics.py`, `schedule_events.py`, `run_history_list.py`) select explicit columns, never whole ORM rows, and return their own dataclasses: `app.models.schemas` imports settings. Routers map the dataclasses to their response models.
- Instance administration is a parameter, not a settings read. `workflow_access_clause`, `get_workflow_permission` and the helpers built on them take `is_admin`: Heym leaves it unset and reads `HEYM_ADMIN_EMAILS`, Work passes its own answer. `tests/test_workflow_access_admin.py` calls them without settings. A new helper that needs to know who administers the instance takes the same parameter.
- Writes stay in routers and their services; Work never writes Heym's tables.

### Audit logging stays on the main instance
`audit()` writes a line to stdout and nothing to the database — see
`backend/app/services/audit_log.py`. In a cluster that line lands on the stdout
of whichever instance ran the code, so where it is called from decides whether
the audit trail stays in one place.

Call `audit()` from `backend/app/api/` only: routers, and the chat build tools in
`chat_build.py`, which run inside the chat turn of the request that started them.
Ingress points at the main instance, so these calls keep the whole trail on one
machine, where a log shipper can collect it. Keep it that way.

Never call `audit()` from `workflow_executor.py`, a node handler, or anything
else reachable from the run queue. Those run on whichever instance claimed the
run, and the trail would split across machines without any error to notice.

When an audited action genuinely originates during execution, record it in the
run's own history instead. `execution_history` already carries
`executed_by_instance_id` and `executed_by_instance_name`, so it answers "who
did what, where" from one query. `file_intake_service.write_audit` is the
pattern: a helper that writes to a table, called from a router.

### Components Heym Work imports
Heym Work renders some of Heym's frontend components inside its own app, where `@/services/api`, the Pinia stores and the router are Work's. `frontend/src/ports/presentationalImports.test.ts` lists those components and fails when anything they import, directly or through other modules (type imports included), reaches `@/services/`, `@/stores/`, `axios`, `pinia` or `vue-router`.

- Data goes in through props; everything else comes from a port in `frontend/src/ports/` through `usePort()`. Heym provides its implementations in `installHeymPorts.ts`; Work provides its own.
- A port has the shape of what the component used to import, so the code below the injection line does not change. Logic both apps need lives in an API-free core (`createTextToSpeechPlayer`, `createInteractiveVoice`, `createClarifyDataTables`) that Heym's composable binds to Heym's API.
- Where a store supplies the props, Heym keeps a thin wrapper (`ChartRenderer` over `ChartView`, `QuickWorkflowRunPanel` over `QuickWorkflowRunView`). Put UI changes in the presentational component so both apps get them.
- Types these components need belong in `frontend/src/types/`, not in `services/api.ts`.

### Dashboard menu cards
Resting on a tab of `DashboardNav.vue` shows a card with a picture of its page and the tab's `preview` sentence. A tab has no `title`, which would open a second tooltip.

- The pictures live in `frontend/public/features/nav/`, one for each theme, made from fictional data by `bun run nav-previews` (no backend needed; `-g "board"` makes one tab). Run it again when a page changes its look.
- A new tab needs a `preview` sentence, its data in `frontend/e2e/nav-previews.data.ts` and an entry in `TABS` of `nav-previews.capture.ts`. Look at the pictures before committing: `DashboardNav.test.ts` only checks that they exist.

### Welcome tour
`frontend/src/features/welcome-tour/` introduces Heym to people who have not created a workflow yet. It opens each time the home page opens, until the workflow list has a row with `is_owner`; the browser remembers that per user. On the home page, the intro video and the automatic release tour wait until then.

- A new headline feature gets a step: its text in `welcomeTourSlides.ts` and an SVG scene in `components/scenes/`, built from the shared parts there and driven by `useSceneSteps`. The last step of a scene must be the finished picture, because people with reduced motion see only that one.
- The shared E2E user counts as having created a workflow (`e2e/global-setup.ts`). A spec that signs in as somebody else stores `welcomeTourDoneKey` first, or the tour covers the page.

### PropertiesPanel modularity
`frontend/src/components/Panels/PropertiesPanel.vue` must stay a thin shell, not a node-specific implementation file. Node configuration UI belongs under `frontend/src/components/Panels/propertiesPanel/nodes/`, with one component per node type or shared paired node form (for example, `SetJsonOutputMapperNodeProperties.vue`). Node-specific helper state, computed values, API loading, and handlers should live with that node component or a sibling composable in the same `propertiesPanel/` module. Keep only cross-node panel orchestration, shared output/run handling, and context wiring in shared properties panel composables. When adding or changing a node property field, update the node-specific component instead of adding `selectedNode.type` branches to `PropertiesPanel.vue`.

### Expression evaluation (avoid executor vs dialog drift)
The canvas **expression evaluate** dialog (`/expressions/evaluate`, `ExpressionEvaluatorService`) and **workflow execution** (`WorkflowExecutor`) must agree on the same semantics for `$…` templates.

- **Core entry points** (touch these with extra care; keep behavior aligned):
  - `WorkflowExecutor.resolve_expression` — single full `$expr` and nested `$` inside the body after the leading `$` (`_substitute_nested_dollar_refs_for_eval`).
  - `WorkflowExecutor.resolve_arithmetic_expression` — used when `_has_arithmetic` is true (e.g. set/output schema/variable value fields); nested `$` inside one span is expanded in `replace_dollar_ref` before eval.
  - `WorkflowExecutor.evaluate_message_template` — per-span `resolve_expression` for each top-level `$…` match.
  - `ExpressionEvaluatorService` (`backend/app/services/expression_evaluator.py`) — mirrors executor rules for the API; changes should stay consistent with `workflow_executor.py`.
- **When changing any of the above:** extend or add cases in `backend/tests/test_expression_evaluator_service.py` (and related executor tests if behavior crosses modules). Prefer one shared helper over node-specific string eval.
- **Anti-pattern:** Resolving user expressions with ad-hoc `eval` / string concat outside these paths — causes preview vs run mismatches.

### Adding a new expression (operator, method, or function)
An expression is only shipped when every one of these is done in the same change:

1. **Implement it on the Dot wrapper or in the function registry** in `backend/app/services/workflow_executor.py`. Add both the camelCase name and the `snake_case` alias, matching the neighbours.
2. **Add a row to `OPERATOR_CASES`** in `backend/tests/test_expression_operator_smoke.py`. `TestExpressionOperatorCoverage` fails the build when a wrapper method or a registered function has no case, so this is not optional. The matrix asserts the value three ways: through a real `set` node run, through `ExpressionEvaluatorService` (the dialog), and through `$sample` / `$vars` / `$global` so no context root can lose an operator.
3. **Add a row to `OPERATOR_CASES`** in `frontend/e2e/expression-operators.spec.ts` when the expression belongs to a new family or is likely to behave differently on the canvas. That spec runs one `set` node from the editor and replays every expression through `/api/expressions/evaluate`.
4. **Update the DSL prompt and the expression metadata** (`workflow_dsl_prompt.py`, the expression dialog's method list and autocomplete previews) so the AI assistant and the dialog can offer it.
5. **Update the docs** — the expression reference under `frontend/src/docs/content/` — plus a release tour entry if the expression is user-visible.

**Names Python reserves are a trap.** `$global` was silently broken for months because `global.x` cannot be parsed by `ast.parse`: every `$global…` expression fell through to the fallback resolver, which only knows a handful of no-argument string helpers, and returned `null` for everything else. `alias_reserved_context_names()` in `expression_syntax.py` rewrites such names before parsing, and every parse must go through `_parse_expression_tree` / `HeymExpressionEval.eval` so the rewrite is applied. If you add a context root, check it is not a Python keyword.

### OpenTelemetry tracing (keep span seams aligned)
OTel tracing is env-gated (`HEYM_OTEL_ENABLED`, disabled by default) and bootstrapped in `backend/app/observability/tracing.py` from `app/main.py`'s `setup_tracing(app)`. Spans are added at three seams only:
- `WorkflowExecutor.execute` wraps a `heym.workflow.execute` root span and stores the active OTel context in `self._otel_root_context`.
- `WorkflowExecutor.execute_node` wraps a `heym.node.execute` child span and re-attaches `self._otel_root_context` so node spans nest under the workflow span across `ThreadPoolExecutor` workers (see `tracing.run_with_context`).
- `LLMService.execute_with_tools` wraps each Agent tool invocation in a `heym.agent.tool.execute` child span while the Agent node span is active. Tool spans contain bounded identity, status, timing, and size metadata only; raw arguments and results are not span attributes.
- **When changing the executor's parallel/thread submit logic or any of these three seams:** preserve the context capture/re-attach and Agent node → tool parentage, and extend `backend/tests/test_observability_tracing.py`. Custom attributes use the `heym.*` prefix. Tracing must never break execution (failures are swallowed); the read-only status lives at `GET /api/config/observability`.

### WorkflowExecutor modularity
`backend/app/services/workflow_executor.py` must stay responsible for workflow orchestration, retries, tracing, cancellation, expression helpers, and shared result packaging. Node-specific execution logic belongs under `backend/app/services/node_execution/nodes/`, with one handler module per node type and registration in `backend/app/services/node_execution/registry.py`.

- Do not add new `node_type` branches or node-specific business logic to `WorkflowExecutor._execute_node_logic`; route new or changed node behavior through a modular node handler.
- Keep handler changes behavior-preserving unless the task explicitly asks for product behavior changes. Handlers may use `NodeExecutionContext.executor` for shared executor services, but should not duplicate retry, tracing, cancellation, or final `NodeResult` packaging.
- When adding a new node type, add its handler, register it in the node execution registry, update the node DSL/schema/docs required by the node integration policy, and add focused backend tests for the handler behavior.

### Alert type modularity
`backend/app/services/alerts/evaluator.py` owns claiming, the fire/recover state machine, event packaging, notify dispatch, and error containment. Metric computation for each alert type belongs under `backend/app/services/alerts/types/`, one module per alert type, registered in `backend/app/services/alerts/registry.py`.

- Do not add `alert_type` branches to the evaluator. A new alert type is one handler module, one registry entry, one config model in `backend/app/models/alert_schemas.py`, and focused tests.
- Handlers compute a metric over a window and return an `AlertObservation`. They must not write events, dispatch notifications, mutate alert state, or re-derive scope — `workflow_ids` arrives already resolved on the `AlertEvaluationContext`.
- Cost metrics must resolve USD through `app/services/llm_pricing.py`, and duration percentiles through `app/services/analytics_metrics.py::calculate_percentile`. An alert that disagrees with the Traces or Analytics tab about the same window is worse than no alert.
- Evaluation runs inside the leader-gated `CronScheduler` loop and claims rows with `FOR UPDATE SKIP LOCKED` while advancing `next_check_at` in the same statement. Preserve that claim when touching the loop; without it a leader handoff mid-pass double-fires.
- The frontend mirrors this: `StepCondition.vue` selects per-type field components from a lookup map, not a `v-if` chain, and node-type-style branching does not belong in `AlertsTab.vue`.
- When adding a new alert type, also update `frontend/src/docs/content/tabs/alerts-tab.md`, `reference/features.md`, and the alert tool descriptions in `backend/app/api/ai_assistant.py`.

### Release tour (announce user-visible work)
**Any change a user can see must ship with its release tour entry in the same change.** A feature nobody discovers was not delivered. This covers new UI, new node types, new tabs or panels, and reworked UX flows. Pure refactors, backend-only changes, and bug fixes with no visible surface are exempt.

The system lives in `frontend/src/features/release-tour/`, mounted through `ReleaseTourHost.vue`. It is **desktop only** (above the 768px breakpoint) and is mounted on four screens: the dashboard (every tab), Chat, Docs and Evals. The launcher button teleports into `#release-tour-launcher-slot`, which each of those views puts in `AppHeader`'s `before-docs` slot. The header button appears immediately; only the *automatic* popup waits for a screen's intro video to be dismissed. `releaseRegistry.ts` is the source of truth; `releaseTourMapper.ts` holds the pure logic and must stay side-effect free.

- Add a section to the **current unreleased** entry in `releaseRegistry.ts`: `id`, `title`, a `blocks` prose summary, and `tour` metadata (`description`, `useCases`, `tourVisual`).
- List the new section's `id` in that release's `sectionOrder`. A section missing from `sectionOrder` never reaches the tour.
- Build a matching animated mock under `components/visuals/` and register it in `tourVisuals.ts` under the same `tourVisual` key. An unregistered key silently falls back to the neutral visual, so the registry test in `releaseTourMapper.test.ts` guards this — keep it passing.
- Visuals are **mock UI, never live UI**: Tailwind semantic tokens, no production API calls, no host-page state. Animate with CSS transitions, Vue `<Transition>`, and `useCycleStep` for looping demo states; there is no motion library and adding one needs a separate decision.
- Leave `tourEnabled` out of a release entry: a release is on by default, so the automatic popup announces the work as soon as it merges and nobody flips a flag by hand. Write `tourEnabled: false` only to hold a release back on purpose. The registry still renders release notes while the flag is off; it only gates the automatic popup. The registry tests derive their expectations from the registry, so adding a section needs no test edit.
- The release tour E2E fails on any element of a visual drawn outside its 208 px frame, clipped or not, so every step of a visual's loop must fit the frame.
- Start a new release entry (new `releaseId`, newer `publishedAt`) once the previous one has shipped. Only the newest enabled release is ever shown, so old unseen releases do not queue up behind it.
- Bump `TOUR_REVISION` only to deliberately re-show an already-announced release; it invalidates every user's stored "seen" state.
- E2E: `prepareAuthenticatedPage` marks the current tour seen (`heym-release-tour-seen`, same idea as `showcase_seen_*`) so the auto-open panel does not intercept clicks. Specs that cover the popup pass `{ allowReleaseTour: true }`. Keep the seeded versioned id in `frontend/e2e/support.ts` aligned with the newest enabled `releaseId` and `TOUR_REVISION`.

## Repository Layout
```
heymrun/
├── frontend/src/
│   ├── components/{Canvas,Nodes,ui, Panels, Evals, MCP, Teams}/
│   ├── features/       # Self-contained feature modules (release-tour, showcase, templates, runbook)
│   ├── stores/         # Pinia stores (workflow, auth, folder)
│   ├── views/          # DashboardView, EditorView, ChatPortalView
│   ├── services/       # API clients
│   └── types/          # TypeScript types
├── backend/app/
│   ├── api/            # Routes: workflows, auth, mcp, portal, evals, traces
│   ├── models/         # Pydantic schemas (schemas.py, eval_schemas.py)
│   ├── services/       # Executor, LLM, RAG, agent engine
│   └── db/             # Database configuration
├── backend/tests/      # pytest unit tests
├── backend/alembic/    # Database migrations
└── run.sh / run_tests.sh / check.sh  # Development scripts
```

## Tech Guidelines
- **Vue Flow:** Use `@vue-flow/core`, custom nodes extend `BaseNode.vue`, store nodes/edges in Pinia
- **Pinia:** Stores in `frontend/src/stores/`, use composition API `defineStore`, export typed interfaces
- **FastAPI:** Use dependency injection via `app/api/deps.py`, sessions via `get_db()`, auth via `get_current_user()`
- **Testing:** Backend uses pytest (tests in `backend/tests/`, run with `uv run pytest tests/`). Frontend unit tests use Vitest (`frontend/src/**/*.test.ts`, `bun run test`, enforced in CI). Frontend E2E tests use Playwright (specs in `frontend/e2e/`, run with `./run_e2e.sh`). **New features and meaningful behavior changes must include or extend backend tests** covering the touched code paths; new UI behavior should include Playwright coverage when practical.
- **Tests use** unittest.TestCase and unittest.IsolatedAsyncioTestCase with AsyncMock for database mocking

## Tech Stack
- **Frontend:** Vue.js 3 + TypeScript (strict) + Vite + Bun + Shadcn Vue + Tailwind CSS
- **Backend:** Python 3.11+ + FastAPI + UV + SQLAlchemy 2.0 (async) + Pydantic
- **Database:** PostgreSQL 16 + AsyncPG
- **Auth:** JWT (access + refresh) + bcrypt

## MCP Tools & Skills
Use `sequentialthinking` for complex planning, `shadcn` for UI components. Always query for skills before starting. Use `heym-documentation` skill when documentation changes are involved.

## Feature Documentation Policy
Medium/large features (new UI, node types, APIs, UX) must update docs via `heym-documentation` skill. Small bug fixes/refactors do not require doc updates. The same threshold triggers a release tour entry — see **Release tour (announce user-visible work)**.

## Licensing
MIT with Commons Clause condition - open for use, not for commercial resale. See LICENSE and COMMONS-CLAUSE.md.

## Critical Notes
- **Git workflow:** Work directly on `main` branch — no worktrees, no feature branches. Commit and push to main.
- **Before git push:** Run `./check.sh` from the repo root (applies `ruff format` on the backend, then lint and tests). Commit any formatting-only diffs with your changes.
- **Schema changes:** Always run `uv run alembic upgrade head` after migrations
- **Order matters:** PostgreSQL must be running before backend starts (run.sh handles this)
- **Never commit:** Secrets, env files, or Turkish text in code/comments
- **Cursor Cloud:** Start Docker daemon → postgres → migrations → backend (PLAYWRIGHT_INSTALL_AT_STARTUP=false) → frontend
