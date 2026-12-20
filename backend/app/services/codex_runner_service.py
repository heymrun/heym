from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.services.codex_catalog import CODEX_REASONING_EFFORTS
from app.services.coding_agent import pr_publish
from app.services.github_service import GitHubService
from app.services.sandbox import get_sandbox_manager
from app.services.sandbox.coding_agents import DEADLINE_ENV

# OpenAI strict structured output requires every property to appear in `required` when
# `additionalProperties` is false; optional fields are expressed as nullable instead.
CODEX_FINAL_OUTPUT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "status": {"type": "string", "enum": ["completed", "needs_input"]},
        "summary": {"type": "string"},
        "question": {"type": ["string", "null"]},
        "validation": {"type": ["string", "null"]},
        "pull_request_title": {"type": ["string", "null"]},
        "pull_request_body": {"type": ["string", "null"]},
    },
    "required": [
        "status",
        "summary",
        "question",
        "validation",
        "pull_request_title",
        "pull_request_body",
    ],
}

# Supported publish modes. ``diff_only`` and ``patch_artifact`` never touch the remote; the others
# commit and push. ``patch_artifact`` storage is handled by the node handler (needs user context).
CODEX_PUBLISH_MODES: frozenset[str] = frozenset(
    {
        "diff_only",
        "draft_pr",
        "open_pr",
        "commit_push",
        "direct_commit",
        "update_existing_pr",
        "open_or_update_pr",
        "patch_artifact",
    }
)
_CODEX_REMOTE_PUBLISH_MODES: frozenset[str] = frozenset(
    {
        "draft_pr",
        "open_pr",
        "commit_push",
        "direct_commit",
        "update_existing_pr",
        "open_or_update_pr",
    }
)
# Modes that update the agent's existing open PR when one exists, else open a new one.
# ``open_or_update_pr`` is the intuitive single mode for re-runs; ``update_existing_pr`` is kept
# for back-compat and behaves identically.
_CODEX_OPEN_OR_UPDATE_MODES: frozenset[str] = frozenset({"update_existing_pr", "open_or_update_pr"})

# Codex must only edit files on disk; Heym owns all git/GitHub operations. Codex's own GitHub
# tools/API are network calls that the sandbox blocks, which otherwise makes Codex loop on
# needs_input asking to "approve write tool calls".
_CODEX_LOCAL_ONLY_RULES = (
    "Apply ALL changes by editing files on disk in the current working directory. Do NOT run git; "
    "do NOT commit, push, or create branches; and do NOT use the GitHub API, a GitHub connector, "
    "or any remote/network tool to modify the repository — Heym performs every git and GitHub "
    "operation after you finish. If network access is available, use it only for read-only "
    "downloads or dependency lookups needed to complete the local file edits. For UI/frontend "
    "visual changes you MUST save at least one PNG screenshot under a gitignored path such as "
    "`frontend/.e2e-artifacts/` (or an equivalent gitignored artifacts directory). If frontend "
    "dependencies are missing, you MAY run a package install (for example `bun install`, "
    "`npm install`, or `pnpm install`) and start a short-lived preview/dev server solely to "
    "capture the screenshot, then stop the server. Heym uploads those images onto the pull "
    "request after you finish (do not commit screenshot binaries into source). Capture "
    "screenshots BEFORE you return your final result — never end a turn by announcing a pending "
    "step such as 'Now let me take a screenshot'; perform that step first, then return "
    "`status: completed`."
)

_PR_SCREENSHOT_RELEASE_TAG = "codex-pr-assets"


@dataclass(frozen=True)
class CodexRunRequest:
    """Input for a Codex CLI run inside a cloned repository workspace."""

    repository_url: str
    base_branch: str
    task_prompt: str
    branch_name: str
    publish_mode: str
    timeout_seconds: float
    codex_access_token: str
    github_config: dict
    codex_auth: dict = field(default_factory=dict)
    model: str = ""
    reasoning_effort: str = ""


@dataclass(frozen=True)
class CodexResumeRequest:
    """Input for resuming a paused Codex CLI thread."""

    answer_text: str
    thread_id: str | None
    workspace_path: str
    branch_name: str
    publish_mode: str
    base_branch: str
    repository_url: str
    codex_access_token: str
    github_config: dict
    timeout_seconds: float
    codex_auth: dict = field(default_factory=dict)
    model: str = ""
    reasoning_effort: str = ""


@dataclass
class CodexRunResult:
    """Normalized Codex node output."""

    status: str
    summary: str = ""
    question: str = ""
    validation: str = ""
    # ``summary`` narrowed to what may be published to GitHub (see
    # ``pr_publish.publishable_summary``). Deliberately absent from ``to_output()``: it exists
    # for the commit/PR seam, not the node output.
    publish_summary: str = ""
    pull_request_title: str = ""
    pull_request_body: str = ""
    diff: str = ""
    changed_files: list[str] = field(default_factory=list)
    thread_id: str | None = None
    workspace_path: str | None = None
    branch_name: str = ""
    pull_request_url: str | None = None
    pushed_branch: str = ""
    usage: dict | None = None
    raw_events: list[dict] = field(default_factory=list)

    def to_output(self) -> dict:
        output = {
            "status": self.status,
            "summary": self.summary,
            "question": self.question,
            "validation": self.validation,
            "diff": self.diff,
            "changedFiles": self.changed_files,
            "threadId": self.thread_id,
            "workspacePath": self.workspace_path,
            "branchName": self.branch_name,
            "pullRequestUrl": self.pull_request_url,
            "pushedBranch": self.pushed_branch,
            "usage": self.usage or {},
        }
        return {key: value for key, value in output.items() if value not in (None, "", [])}


class CodexJsonlParser:
    """Parse Codex CLI JSONL output into a stable node result."""

    def parse(self, stdout: str) -> CodexRunResult:
        events: list[dict] = []
        final_payload: dict | None = None
        thread_id: str | None = None
        usage: dict | None = None

        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            events.append(event)
            thread_id = thread_id or self._find_string_key(
                event,
                {"thread_id", "threadId", "conversation_id", "conversationId", "session_id"},
            )
            usage_candidate = self._find_dict_key(event, {"usage", "token_usage", "tokenUsage"})
            if usage_candidate is not None:
                usage = usage_candidate
            payload = self._extract_final_payload(event)
            if payload is not None:
                final_payload = payload

        if final_payload is None:
            final_payload = self._last_status_payload(events)
        if final_payload is None:
            return CodexRunResult(
                status="completed",
                summary="Codex completed without a structured final payload.",
                thread_id=thread_id,
                usage=usage,
                raw_events=events,
            )

        status = str(final_payload.get("status") or "completed").strip() or "completed"
        if status not in {"completed", "needs_input"}:
            status = "completed"
        return CodexRunResult(
            status=status,
            summary=str(final_payload.get("summary") or "").strip(),
            question=str(final_payload.get("question") or "").strip(),
            validation=str(final_payload.get("validation") or "").strip(),
            pull_request_title=str(final_payload.get("pull_request_title") or "").strip(),
            pull_request_body=str(final_payload.get("pull_request_body") or "").strip(),
            thread_id=thread_id
            or self._find_string_key(
                final_payload,
                {"thread_id", "threadId", "conversation_id", "conversationId", "session_id"},
            ),
            usage=usage,
            raw_events=events,
        )

    def _extract_final_payload(self, event: dict) -> dict | None:
        if str(event.get("status") or "") in {"completed", "needs_input"}:
            return event
        # codex exec emits the schema-conforming output as an agent_message item's `text`,
        # e.g. {"type":"item.completed","item":{"type":"agent_message","text":"{...}"}}.
        item = event.get("item")
        if isinstance(item, dict):
            text = item.get("text")
            if isinstance(text, str):
                parsed = self._parse_embedded_json(text)
                if parsed is not None and str(parsed.get("status") or "") in {
                    "completed",
                    "needs_input",
                }:
                    return parsed
        for key in ("result", "final", "final_output", "output", "data"):
            value = event.get(key)
            if isinstance(value, dict) and str(value.get("status") or "") in {
                "completed",
                "needs_input",
            }:
                return value
            if isinstance(value, str):
                parsed = self._parse_embedded_json(value)
                if parsed is not None:
                    return parsed
        return None

    def _last_status_payload(self, events: list[dict]) -> dict | None:
        for event in reversed(events):
            payload = self._extract_final_payload(event)
            if payload is not None:
                return payload
        return None

    @staticmethod
    def _parse_embedded_json(value: str) -> dict | None:
        cleaned = value.strip()
        if not cleaned.startswith("{"):
            return None
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def _find_string_key(self, value: object, keys: set[str]) -> str | None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in keys and isinstance(item, str) and item.strip():
                    return item.strip()
                found = self._find_string_key(item, keys)
                if found:
                    return found
        if isinstance(value, list):
            for item in value:
                found = self._find_string_key(item, keys)
                if found:
                    return found
        return None

    def _find_dict_key(self, value: object, keys: set[str]) -> dict | None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in keys and isinstance(item, dict):
                    return item
                found = self._find_dict_key(item, keys)
                if found is not None:
                    return found
        if isinstance(value, list):
            for item in value:
                found = self._find_dict_key(item, keys)
                if found is not None:
                    return found
        return None


class CodexRunnerService:
    """Run Codex CLI in an isolated workspace using a ChatGPT/Codex access token."""

    def __init__(self, cli_command: str | None = None, workspace_root: str | None = None) -> None:
        self.cli_command = cli_command or settings.codex_cli_command
        self.workspace_root = Path(workspace_root or settings.codex_workspace_dir)
        self.parser = CodexJsonlParser()

    def run_task(self, request: CodexRunRequest) -> CodexRunResult:
        # Resolve the real head branch of the agent's open PR for update_existing_pr, so a
        # per-run/LLM-generated branch name still updates that PR instead of opening a new one.
        request = self._resolve_update_existing_pr_request(request)
        workspace = self._prepare_workspace(request)
        self._authenticate(
            workspace, request.codex_auth, request.codex_access_token, request.timeout_seconds
        )
        prompt = self._build_prompt(request.task_prompt)
        result = self._run_codex_exec(
            workspace=workspace,
            prompt=prompt,
            timeout_seconds=request.timeout_seconds,
            resume_thread_id=None,
            codex_access_token=self._exec_token(request.codex_auth, request.codex_access_token),
            model=request.model,
            reasoning_effort=request.reasoning_effort,
        )
        return self._finalize_result(result, workspace, request)

    def resume_task(self, request: CodexResumeRequest) -> CodexRunResult:
        workspace = Path(request.workspace_path).resolve()
        if not workspace.exists() or not workspace.is_dir():
            raise ValueError("Codex workspace is no longer available")
        # Defense for workspaces created before CODEX_HOME moved out of the repo: keep any stale
        # in-repo scaffolding out of git so a resume never stages/pushes a leftover auth.json.
        self._exclude_runner_files(workspace)
        # Clones made before the token moved out of the URL still carry it in ``.git/config``.
        if request.repository_url:
            self._git_output(
                ["git", "remote", "set-url", "origin", request.repository_url], workspace
            )
        self._authenticate(
            workspace, request.codex_auth, request.codex_access_token, request.timeout_seconds
        )
        prompt = self._build_resume_prompt(request.answer_text)
        result = self._run_codex_exec(
            workspace=workspace,
            prompt=prompt,
            timeout_seconds=request.timeout_seconds,
            resume_thread_id=request.thread_id,
            codex_access_token=self._exec_token(request.codex_auth, request.codex_access_token),
            model=request.model,
            reasoning_effort=request.reasoning_effort,
        )
        run_request = CodexRunRequest(
            repository_url=request.repository_url,
            base_branch=request.base_branch,
            task_prompt=request.answer_text,
            branch_name=request.branch_name,
            publish_mode=request.publish_mode,
            timeout_seconds=request.timeout_seconds,
            codex_access_token=request.codex_access_token,
            github_config=request.github_config,
            codex_auth=request.codex_auth,
            model=request.model,
            reasoning_effort=request.reasoning_effort,
        )
        return self._finalize_result(result, workspace, run_request)

    def _resolve_update_existing_pr_request(self, request: CodexRunRequest) -> CodexRunRequest:
        """For update/open-or-update modes, swap in the head branch of the agent's open PR."""
        if request.publish_mode not in _CODEX_OPEN_OR_UPDATE_MODES:
            return request
        owner, repo = self._parse_github_owner_repo(request.repository_url)
        gh = GitHubService(request.github_config)
        try:
            branch = pr_publish.resolve_update_existing_pr_branch(
                gh,
                owner,
                repo,
                base_branch=request.base_branch,
                configured_branch=request.branch_name,
            )
        finally:
            gh.close()
        return request if branch == request.branch_name else replace(request, branch_name=branch)

    def _prepare_workspace(self, request: CodexRunRequest) -> Path:
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        workspace = (self.workspace_root / str(uuid.uuid4())).resolve()
        # update/open-or-update modes clone the existing PR branch so Codex works on top of it; if
        # that branch does not exist yet it falls back to the base branch and creates it.
        if request.publish_mode in _CODEX_OPEN_OR_UPDATE_MODES:
            try:
                self._clone_branch(workspace, request, request.branch_name)
                self._exclude_runner_files(workspace)
                return workspace
            except ValueError:
                shutil.rmtree(workspace, ignore_errors=True)
        self._clone_branch(workspace, request, request.base_branch)
        self._exclude_runner_files(workspace)
        return workspace

    def _clone_branch(self, workspace: Path, request: CodexRunRequest, branch: str) -> None:
        self._run_command(
            [
                "git",
                "clone",
                "--branch",
                branch,
                "--single-branch",
                request.repository_url,
                str(workspace),
            ],
            cwd=self.workspace_root,
            timeout_seconds=request.timeout_seconds,
            env=self._git_auth_env(request),
            sensitive_values=[request.github_config.get("api_key", "")],
        )

    @staticmethod
    def _git_auth_env(request: CodexRunRequest) -> dict[str, str]:
        return pr_publish.git_auth_env(
            pr_publish.host_git_env(os.environ), request.repository_url, request.github_config
        )

    @staticmethod
    def _exclude_runner_files(workspace: Path) -> None:
        """Keep the runner's own scaffolding out of git so commit/PR modes never stage or push it.

        ``.codex-home`` holds ``auth.json`` (the ChatGPT token bundle) and the plugin cache; the
        schema file is an internal artifact. Writing them into ``.git/info/exclude`` makes git treat
        them as ignored, so ``git add -A`` / ``git status`` skip them.
        """
        exclude = workspace / ".git" / "info" / "exclude"
        try:
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as handle:
                handle.write("\n# Heym Codex runner scaffolding\n")
                handle.write("/.codex-home/\n")
                handle.write("/.codex-output-schema.json\n")
        except OSError:
            pass

    @staticmethod
    def _codex_home_dir(workspace: Path) -> Path:
        """CODEX_HOME lives OUTSIDE the cloned repo (a sibling dir) so its auth.json token bundle
        can never be staged or pushed by commit/PR modes, on fresh runs or resumes."""
        return Path(f"{workspace}.codex-home")

    def _authenticate(
        self,
        workspace: Path,
        codex_auth: dict,
        access_token: str,
        timeout_seconds: float,
    ) -> None:
        """Authenticate the Codex CLI for this run.

        ChatGPT-subscription credentials write ``auth.json`` directly (no per-token API cost);
        access-token credentials use ``codex login --with-access-token``.
        """
        if str((codex_auth or {}).get("auth_mode") or "").strip() == "chatgpt":
            self._write_chatgpt_auth(workspace, codex_auth)
            return
        self._codex_login(workspace, access_token, timeout_seconds)

    def _write_chatgpt_auth(self, workspace: Path, codex_auth: dict) -> None:
        codex_home = self._codex_home_dir(workspace)
        codex_home.mkdir(parents=True, exist_ok=True)
        access_token = str(codex_auth.get("access_token") or "").strip()
        id_token = str(codex_auth.get("id_token") or "").strip()
        if not access_token and not id_token:
            raise ValueError("Codex ChatGPT credential is missing tokens; re-run the sign-in")
        auth_payload = {
            # `auth_mode` is required by the codex CLI (0.142.x) to recognize a ChatGPT login.
            "auth_mode": "chatgpt",
            "OPENAI_API_KEY": None,
            "tokens": {
                "id_token": id_token,
                "access_token": access_token,
                "refresh_token": str(codex_auth.get("refresh_token") or ""),
                "account_id": str(codex_auth.get("account_id") or ""),
            },
            "last_refresh": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        auth_path = codex_home / "auth.json"
        auth_path.write_text(json.dumps(auth_payload), encoding="utf-8")
        auth_path.chmod(0o600)

    def _codex_login(self, workspace: Path, access_token: str, timeout_seconds: float) -> None:
        codex_home = self._codex_home_dir(workspace)
        codex_home.mkdir(parents=True, exist_ok=True)
        env = self._codex_env(workspace, access_token)
        env[DEADLINE_ENV] = str(int(min(timeout_seconds, 120)) + 60)
        try:
            subprocess.run(
                [self.cli_command, "login", "--with-access-token"],
                input=access_token,
                text=True,
                cwd=workspace,
                env=env,
                capture_output=True,
                timeout=min(timeout_seconds, 120),
                check=True,
            )
        except FileNotFoundError as exc:
            raise ValueError("Codex CLI is not installed or not on PATH") from exc
        except subprocess.CalledProcessError as exc:
            raise ValueError(
                self._mask_sensitive(exc.stderr or exc.stdout, [access_token])
            ) from exc

    def _run_codex_exec(
        self,
        *,
        workspace: Path,
        prompt: str,
        timeout_seconds: float,
        resume_thread_id: str | None,
        codex_access_token: str,
        model: str = "",
        reasoning_effort: str = "",
    ) -> CodexRunResult:
        # Write the schema outside the repo (in CODEX_HOME) so it is never a git candidate.
        codex_home = self._codex_home_dir(workspace)
        codex_home.mkdir(parents=True, exist_ok=True)
        schema_path = codex_home / "output-schema.json"
        schema_path.write_text(json.dumps(CODEX_FINAL_OUTPUT_SCHEMA), encoding="utf-8")
        cmd = [self.cli_command, "exec"]
        if resume_thread_id:
            cmd.append("resume")
        if model.strip():
            cmd.extend(["--model", model.strip()])
        effort = reasoning_effort.strip().lower()
        if effort in CODEX_REASONING_EFFORTS:
            cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
        cmd.extend(["--json", "--output-schema", str(schema_path)])
        # `codex exec` has no --ask-for-approval flag; set the policy via config override so it
        # runs autonomously without prompting.
        cmd.extend(["-c", 'approval_policy="never"'])
        if settings.codex_network_access:
            cmd.extend(["-c", "sandbox_workspace_write.network_access=true"])
        sandbox_mode = self._codex_sandbox_mode()
        if resume_thread_id:
            # `codex exec resume` rejects --sandbox; set the sandbox via config override instead.
            cmd.extend(["-c", f'sandbox_mode="{sandbox_mode}"'])
        else:
            cmd.extend(["--sandbox", sandbox_mode])
        # Skip the plugin/skill marketplace download — the runner uses a fresh CODEX_HOME per run,
        # so leaving it on re-clones hundreds of files every execution.
        cmd.extend(["--disable", "plugins"])
        # For resume, the positional session id precedes the prompt: `resume [OPTIONS] <ID> [PROMPT]`.
        if resume_thread_id:
            cmd.append(resume_thread_id)
        cmd.append(prompt)
        exec_env = self._codex_env(workspace, codex_access_token)
        exec_env[DEADLINE_ENV] = str(int(timeout_seconds) + 60)
        try:
            completed = subprocess.run(
                cmd,
                cwd=workspace,
                env=exec_env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except FileNotFoundError as exc:
            raise ValueError(
                "Codex CLI is not installed or not on PATH (install '@openai/codex')"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"Codex timed out after {timeout_seconds:.0f} seconds") from exc

        # codex exec reports real failures as JSONL error events on stdout; the process may still
        # exit non-zero with only status noise on stderr. Prefer the stdout error message.
        stdout_error = self._extract_exec_error(completed.stdout)
        if completed.returncode != 0 or stdout_error:
            detail = (
                stdout_error
                or self._clean_codex_stderr(completed.stderr)
                or f"Codex exec failed (exit code {completed.returncode})"
            )
            raise ValueError(self._mask_sensitive(detail, [codex_access_token]))
        return self.parser.parse(completed.stdout)

    @staticmethod
    def _extract_exec_error(stdout: str) -> str:
        """Return the last error message from codex exec JSONL events, if any."""
        message = ""
        for raw_line in (stdout or "").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "error" and event.get("message"):
                message = str(event["message"]).strip()
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "error" and item.get("message"):
                message = str(item["message"]).strip()
        return message

    @staticmethod
    def _clean_codex_stderr(stderr: str) -> str:
        """Drop codex's non-error status noise (e.g. the stdin prompt) from stderr."""
        lines = [
            line
            for line in (stderr or "").splitlines()
            if line.strip() and "Reading additional input from stdin" not in line
        ]
        return "\n".join(lines).strip()

    def _finalize_result(
        self,
        result: CodexRunResult,
        workspace: Path,
        request: CodexRunRequest,
    ) -> CodexRunResult:
        result.workspace_path = str(workspace)
        result.branch_name = request.branch_name
        result.diff = self._git_output(["git", "diff", "--binary"], workspace)
        result.changed_files = self._changed_files(workspace)
        self._prepare_publishable_text(result, request.task_prompt)
        if result.status == "completed" and request.publish_mode in _CODEX_REMOTE_PUBLISH_MODES:
            # Finish a run that stopped mid-task (e.g. announced a screenshot but never took it)
            # before publishing, so the screenshot and a real summary reach the pull request.
            self._finish_incomplete_run(workspace, request, result)
            self._publish(workspace, request, result)
        return result

    def _finish_incomplete_run(
        self,
        workspace: Path,
        request: CodexRunRequest,
        result: CodexRunResult,
    ) -> None:
        """Run one more Codex exec when the first ended before finishing the task.

        The follow-up resumes in the same workspace (in-progress edits are already on disk); it
        only captures any promised screenshot and returns a real report. Best-effort: a failure
        never breaks the primary run. When a UI change still lacks a screenshot afterwards, a
        visible note is added so the gap is never silent.
        """
        try:
            has_screenshots = bool(self._discover_pr_screenshots(workspace))
            if pr_publish.needs_finishing_pass(
                will_publish=True,
                changed_files=result.changed_files,
                publish_summary=result.publish_summary,
                ui_change=pr_publish.changed_files_touch_ui(result.changed_files),
                has_screenshots=has_screenshots,
            ):
                finished = self._run_codex_exec(
                    workspace=workspace,
                    prompt=self._build_finishing_prompt(),
                    timeout_seconds=request.timeout_seconds,
                    resume_thread_id=result.thread_id,
                    codex_access_token=self._exec_token(
                        request.codex_auth, request.codex_access_token
                    ),
                    model=request.model,
                    reasoning_effort=request.reasoning_effort,
                )
                if finished.summary:
                    result.summary = finished.summary
                if finished.pull_request_title:
                    result.pull_request_title = finished.pull_request_title
                if finished.pull_request_body:
                    result.pull_request_body = finished.pull_request_body
                result.diff = self._git_output(["git", "diff", "--binary"], workspace)
                result.changed_files = self._changed_files(workspace)
                self._prepare_publishable_text(result, request.task_prompt)
        except Exception:  # noqa: BLE001 - a finishing pass must never fail the primary run
            pass
        if pr_publish.changed_files_touch_ui(
            result.changed_files
        ) and not self._discover_pr_screenshots(workspace):
            result.pull_request_body = pr_publish.note_missing_ui_screenshot(
                result.pull_request_body
            )

    def _publish(
        self,
        workspace: Path,
        request: CodexRunRequest,
        result: CodexRunResult,
    ) -> None:
        """Commit and push Codex's changes according to the requested publish mode."""
        if not result.changed_files:
            return
        mode = request.publish_mode
        if mode == "direct_commit":
            # Commit straight onto the base branch that was cloned.
            self._commit_changes(workspace, request.base_branch, result, new_branch=False)
            self._push_branch(workspace, request, request.base_branch)
            result.pushed_branch = request.base_branch
            return
        if mode in _CODEX_OPEN_OR_UPDATE_MODES:
            on_existing = self._current_branch(workspace) == request.branch_name
            self._commit_changes(workspace, request.branch_name, result, new_branch=not on_existing)
            self._push_branch(workspace, request, request.branch_name)
            result.pushed_branch = request.branch_name
            existing_url = self._open_pr_url_for_head(request, request.branch_name)
            if existing_url:
                result.pull_request_url = existing_url
                self._update_pr_body_with_screenshots(
                    workspace, request, result, request.branch_name, existing_url
                )
            else:
                result.pull_request_url = self._create_pr(
                    workspace, request, result, request.branch_name, draft=False
                )
            return

        # draft_pr / open_pr / commit_push all create and push a fresh working branch.
        self._commit_changes(workspace, request.branch_name, result, new_branch=True)
        self._push_branch(workspace, request, request.branch_name)
        result.pushed_branch = request.branch_name
        if mode == "draft_pr":
            result.pull_request_url = self._create_pr(
                workspace, request, result, request.branch_name, draft=True
            )
        elif mode == "open_pr":
            result.pull_request_url = self._create_pr(
                workspace, request, result, request.branch_name, draft=False
            )

    def _commit_changes(
        self,
        workspace: Path,
        branch: str,
        result: CodexRunResult,
        *,
        new_branch: bool,
    ) -> None:
        if new_branch:
            self._run_command(["git", "checkout", "-B", branch], cwd=workspace)
        self._run_command(["git", "add", "-A"], cwd=workspace)
        commit_cmd = [
            "git",
            *pr_publish.git_identity_args(
                settings.codex_git_author_name, settings.codex_git_author_email
            ),
            "commit",
            "-m",
            self._commit_title(result),
        ]
        body = self._commit_body(result)
        if body and body != self._commit_title(result):
            commit_cmd.extend(["-m", body])
        self._run_command(commit_cmd, cwd=workspace)

    def _push_branch(self, workspace: Path, request: CodexRunRequest, branch: str) -> None:
        auth_env = self._git_auth_env(request)
        sensitive_values = [request.github_config.get("api_key", "")]
        self._run_command(
            ["git", "remote", "set-url", "origin", request.repository_url], cwd=workspace
        )
        remote_branch = self._git_output(
            ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"],
            workspace,
            env=auth_env,
        )
        if remote_branch.strip():
            try:
                # During a rebase Git names the fetched branch "ours" and the commit being
                # replayed "theirs". Prefer the just-completed Codex change for overlapping
                # hunks while still retaining every non-conflicting remote update.
                self._run_command(
                    [
                        "git",
                        *pr_publish.git_identity_args(
                            settings.codex_git_author_name, settings.codex_git_author_email
                        ),
                        "pull",
                        "--rebase",
                        "--strategy-option=theirs",
                        "origin",
                        branch,
                    ],
                    cwd=workspace,
                    env=auth_env,
                    sensitive_values=sensitive_values,
                )
            except ValueError as exc:
                # A failed rebase leaves the workspace in an unusable state. Restore the local
                # commit while surfacing an actionable conflict error instead of attempting push.
                try:
                    self._run_command(["git", "rebase", "--abort"], cwd=workspace)
                except ValueError:
                    pass
                raise ValueError(
                    f"Could not synchronize branch '{branch}' with origin before push: {exc}"
                ) from exc
        self._run_command(
            ["git", "push", "-u", "origin", branch],
            cwd=workspace,
            env=auth_env,
            sensitive_values=sensitive_values,
        )

    def _current_branch(self, workspace: Path) -> str:
        return self._git_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], workspace).strip()

    def _create_pr(
        self,
        workspace: Path,
        request: CodexRunRequest,
        result: CodexRunResult,
        head: str,
        *,
        draft: bool,
    ) -> str | None:
        owner, repo = self._parse_github_owner_repo(request.repository_url)
        # Embed screenshots BEFORE creating the PR so it opens already containing them.
        pr_body = self._screenshot_body(workspace, request, result, head) or None
        gh = GitHubService(request.github_config)
        try:
            pr = gh.create_pull_request(
                owner,
                repo,
                self._commit_title(result),
                head,
                request.base_branch,
                body=pr_body,
                draft=draft,
            )
        finally:
            gh.close()
        return str(pr.get("html_url") or "").strip() or None

    def _open_pr_url_for_head(self, request: CodexRunRequest, head: str) -> str | None:
        owner, repo = self._parse_github_owner_repo(request.repository_url)
        gh = GitHubService(request.github_config)
        try:
            pulls = gh.list_pull_requests(owner, repo, state="open", per_page=100)
        finally:
            gh.close()
        for pr in pulls:
            if str((pr.get("head") or {}).get("ref") or "") == head:
                return str(pr.get("html_url") or "").strip() or None
        return None

    def _discover_pr_screenshots(self, workspace: Path) -> list[Path]:
        """Find local UI screenshots that Codex left on disk (gitignored / untracked only)."""
        return pr_publish.discover_pr_screenshots(workspace, self._git_output)

    def _screenshot_body(
        self,
        workspace: Path,
        request: CodexRunRequest,
        result: CodexRunResult,
        head: str,
    ) -> str:
        """Return the PR body with any UI screenshots uploaded and embedded.

        Uploads discovered screenshots as release assets (keyed on the branch, so this can run
        before the PR exists) and injects a ``## Screenshots`` section. Best-effort: on any failure
        the plain body is returned. Also updates ``result.pull_request_body``.
        """
        base_body = (
            str(result.pull_request_body or "").strip()
            or result.publish_summary
            or pr_publish.changed_files_body(result.changed_files, agent="Codex")
        )
        try:
            screenshots = self._discover_pr_screenshots(workspace)
            if screenshots:
                owner, repo = self._parse_github_owner_repo(request.repository_url)
                gh = GitHubService(request.github_config)
                try:
                    injected = pr_publish.upload_and_inject_screenshots(
                        gh,
                        screenshots=screenshots,
                        owner=owner,
                        repo=repo,
                        base_branch=request.base_branch,
                        asset_slug=head,
                        base_body=base_body,
                        release_tag=_PR_SCREENSHOT_RELEASE_TAG,
                        release_name="Codex PR screenshots",
                        release_body=(
                            "Shared bucket for Heym Codex UI screenshots attached to pull "
                            "requests. Assets are named <branch>-… and are not part of source."
                        ),
                    )
                finally:
                    gh.close()
                if injected:
                    base_body = injected
        except Exception:  # noqa: BLE001 - screenshot embedding is best-effort
            pass
        result.pull_request_body = base_body
        return base_body

    def _update_pr_body_with_screenshots(
        self,
        workspace: Path,
        request: CodexRunRequest,
        result: CodexRunResult,
        head: str,
        pr_url: str,
    ) -> None:
        """Embed screenshots and push the updated body onto an already-open PR."""
        pr_number = self._pr_number_from_url(pr_url)
        if pr_number is None:
            return
        body = self._screenshot_body(workspace, request, result, head)
        if not body:
            return
        try:
            owner, repo = self._parse_github_owner_repo(request.repository_url)
            gh = GitHubService(request.github_config)
            try:
                gh.update_issue(owner, repo, pr_number, body=body)
            finally:
                gh.close()
        except Exception:  # noqa: BLE001 - updating the body is best-effort
            return

    @staticmethod
    def _pr_number_from_url(url: str) -> int | None:
        return pr_publish.pr_number_from_url(url)

    @staticmethod
    def _release_asset_name(path: Path, slug: str, index: int) -> str:
        return pr_publish.release_asset_name(path, slug, index)

    @staticmethod
    def _inject_screenshot_markdown(body: str, images: list[tuple[str, str]]) -> str:
        return pr_publish.inject_screenshot_markdown(body, images)

    def _run_command(
        self,
        cmd: list[str],
        *,
        cwd: Path,
        timeout_seconds: float = 600,
        env: dict[str, str] | None = None,
        sensitive_values: list[object] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if env is None:
            env = pr_publish.host_git_env(os.environ) if cmd[:1] == ["git"] else self._safe_env()
        try:
            return subprocess.run(
                pr_publish.host_git_command(cmd),
                cwd=cwd,
                env=env,
                # `codex exec` appends piped stdin to the prompt; give it EOF so it never blocks
                # reading the server's stdin (git commands don't need stdin either).
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=True,
            )
        except FileNotFoundError as exc:
            binary = cmd[0] if cmd else "command"
            hint = (
                "Codex CLI is not installed or not on PATH (install '@openai/codex')"
                if binary == self.cli_command
                else f"'{binary}' is not installed or not on PATH"
            )
            raise ValueError(hint) from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"Command timed out after {timeout_seconds:.0f} seconds") from exc
        except subprocess.CalledProcessError as exc:
            values = [str(v) for v in (sensitive_values or []) if str(v)]
            detail = self._mask_sensitive(exc.stderr or exc.stdout or str(exc), values)
            raise ValueError(detail or "Command failed") from exc

    def _codex_sandbox_mode(self) -> str:
        """``danger-full-access`` only when Codex runs inside a Kubernetes sandbox pod.

        Bubblewrap cannot run in a restricted pod, so there the pod is the boundary. A host
        ``codex`` binary keeps Codex's own sandbox whatever the backend.
        """
        wrapped = Path(self.cli_command).name == "heym-codex-docker"
        if wrapped and get_sandbox_manager().backend_name == "kubernetes":
            return "danger-full-access"
        return "workspace-write"

    def _safe_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.pop("CODEX_ACCESS_TOKEN", None)
        env.pop("OPENAI_API_KEY", None)
        env["HEYM_SANDBOX_BACKEND"] = get_sandbox_manager().backend_name
        return env

    @staticmethod
    def _exec_token(codex_auth: dict, access_token: str) -> str:
        """Access token to expose to ``codex exec``; empty for ChatGPT mode (uses auth.json)."""
        if str((codex_auth or {}).get("auth_mode") or "").strip() == "chatgpt":
            return ""
        return access_token

    def _codex_env(self, workspace: Path, access_token: str) -> dict[str, str]:
        env = self._safe_env()
        env["CODEX_HOME"] = str(self._codex_home_dir(workspace))
        if access_token:
            env["CODEX_ACCESS_TOKEN"] = access_token
        return env

    def _git_output(
        self, cmd: list[str], workspace: Path, env: dict[str, str] | None = None
    ) -> str:
        try:
            completed = subprocess.run(
                pr_publish.host_git_command(cmd),
                cwd=workspace,
                env=env if env is not None else pr_publish.host_git_env(os.environ),
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        return completed.stdout

    def _changed_files(self, workspace: Path) -> list[str]:
        output = self._git_output(["git", "status", "--short"], workspace)
        return [line[3:].strip() for line in output.splitlines() if line.strip()]

    def cleanup_workspace(self, workspace_path: str | None) -> None:
        if not workspace_path:
            return
        path = Path(workspace_path).resolve()
        root = self.workspace_root.resolve()
        if path == root or root not in path.parents:
            return
        shutil.rmtree(path, ignore_errors=True)
        # Remove the external CODEX_HOME sibling (holds the token bundle) as well.
        shutil.rmtree(self._codex_home_dir(path), ignore_errors=True)

    @staticmethod
    def _build_prompt(task_prompt: str) -> str:
        return (
            "You are running as the Heym Codex node inside a local cloned git repository.\n"
            f"{_CODEX_LOCAL_ONLY_RULES}\n"
            "If you need missing requirements, secrets, or a product decision, return "
            "`status: needs_input` with one concise question. Otherwise implement the task "
            "and return `status: completed` with a summary and validation notes. Always set "
            "`pull_request_title` to a concise, complete one-line change description "
            "(imperative mood, ideally <=72 characters) suitable as a commit/PR subject. "
            "Never use placeholder titles such as Done, Fixed, or Update. Set "
            "`pull_request_body` to a `## Change Summary` section (plus `## Screenshots` when "
            "you captured any).\n"
            f"{pr_publish.PR_CONTENT_POLICY}\n\n"
            f"Task:\n{task_prompt}"
        )

    @staticmethod
    def _build_finishing_prompt() -> str:
        return (
            "You are running as the Heym Codex node inside a local cloned git repository.\n"
            f"{_CODEX_LOCAL_ONLY_RULES}\n"
            f"{pr_publish.FINISHING_PASS_PREAMBLE}\n"
            "Return `status: completed` with `summary`, `validation`, a concise imperative "
            "`pull_request_title`, and `pull_request_body` set to a `## Change Summary` section "
            "(plus `## Screenshots` when you captured any).\n"
            f"{pr_publish.PR_CONTENT_POLICY}"
        )

    @staticmethod
    def _build_resume_prompt(answer_text: str) -> str:
        return (
            "The user answered your previous follow-up question. Continue the same task.\n"
            f"{_CODEX_LOCAL_ONLY_RULES}\n"
            "Return `needs_input` only if one more user decision is truly essential.\n"
            f"{pr_publish.PR_CONTENT_POLICY}\n\n"
            f"Answer:\n{answer_text}"
        )

    @staticmethod
    def _prepare_publishable_text(result: CodexRunResult, task_prompt: str) -> None:
        """Narrow every field that can reach GitHub down to publishable content.

        Enforcement backstop for ``pr_publish.PR_CONTENT_POLICY``, shared with the OpenCode
        runner: strip task-prompt echoes, then drop a summary that only narrates the agent's own
        process. The summary feeds the commit body, and both it and ``pull_request_body`` feed
        the PR description.
        """
        result.summary = pr_publish.redact_task_prompt(result.summary, task_prompt)
        result.validation = pr_publish.redact_task_prompt(result.validation, task_prompt)
        result.pull_request_body = pr_publish.redact_task_prompt(
            result.pull_request_body, task_prompt
        )
        result.publish_summary = pr_publish.publishable_summary(result.summary)

    @staticmethod
    def _commit_title(result: CodexRunResult) -> str:
        return pr_publish.commit_title(
            result.pull_request_title, result.publish_summary, fallback="Apply Codex changes"
        )

    @staticmethod
    def _commit_body(result: CodexRunResult) -> str:
        return pr_publish.commit_body(result.publish_summary, result.validation)

    @staticmethod
    def _parse_github_owner_repo(repository_url: str) -> tuple[str, str]:
        return pr_publish.parse_github_owner_repo(repository_url)

    @staticmethod
    def _mask_sensitive(text: str, values: list[object]) -> str:
        return pr_publish.mask_sensitive(text, values)
