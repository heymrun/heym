"""Chat build mode tools: save, test-run and finish a workflow from the dashboard chat.

One `ChatBuildSession` belongs to one chat turn that may build. The chat engine
(`stream_dashboard_chat`) offers its tools and hands their calls here. Saves go through
`workflow_save`, like the editor's, and are audited here in the API layer: chat turns run
on the instance that received the request, so the audit trail stays where AGENTS.md wants it.
"""

import asyncio
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from threading import Event
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.ai_assistant import (
    _CREDENTIAL_CHOICES_SCHEMA,
    _DATA_TABLE_CHOICES_SCHEMA,
    MAX_TOOL_RESULT_CHARS,
    FileAttachment,
    _build_saved_workflow_payload,
    _builder_credential_mode,
    _extract_generated_workflow_config,
    _find_injection_field,
    _load_installed_plugins,
    _sanitize_generated_workflow_nodes,
    _saved_workflow_extra,
    get_workflows_for_user_with_inputs,
    run_execute_workflow_tool,
)
from app.api.chat_agent_memory import INSERT_AGENT_MEMORY_TOOL_SCHEMA, ChatAgentMemoryTool
from app.api.chat_cleanup import ChatCleanupTools
from app.api.chat_evals import ChatEvalTools
from app.api.chat_run_once import ChatRunOnceTool, WorkflowRun
from app.api.chat_team_share import report_workflow_share, share_new_workflow
from app.api.workflows import extract_input_fields_from_workflow, get_workflow_for_user
from app.db.models import Credential, Team, User, Workflow
from app.services import file_intake_service, template_service
from app.services.audit_log import audit
from app.services.chat_attachments import run_attachment
from app.services.chat_build_mode import (
    AI_BUILDER_TOOL_NAMES,
    BUDGET_SPENT_MESSAGE,
    BUILD_TOOL_NAMES,
    FINISH_TOOL,
    INSERT_AGENT_MEMORY_TOOL,
    MAX_BUILD_TEST_RUNS,
    PATCH_WORKFLOW_TOOL,
    RUN_WORKFLOW_TEST_TOOL,
    SAVE_WORKFLOW_TOOL,
    BuildProgress,
    BuildRequest,
    BuildToolOutcome,
    build_mode_instructions,
    build_run_report,
    tool_error,
)
from app.services.chat_cleanup import AskedReply, normalized_name
from app.services.chat_eval_mode import eval_instructions
from app.services.chat_image_input import image_input
from app.services.chat_progress import ToolProgress
from app.services.chat_run_once import Agreement
from app.services.chat_skill_turn import (
    page_loader_problem,
    skill_save_problem,
    skill_use_instructions,
)
from app.services.chat_turns import TurnJournal
from app.services.collab.saves import queue_collab_saved
from app.services.credential_access import load_accessible_credential_ids
from app.services.credential_catalog import (
    CredentialPromptMode,
    format_credentials_prompt,
    load_credential_catalog,
)
from app.services.credential_setup import (
    REQUEST_CREDENTIAL_FORM_TOOL,
    REQUEST_CREDENTIAL_FORM_TOOL_SCHEMA,
    CredentialFormTool,
)
from app.services.dashboard_widget_policy import (
    DASHBOARD_WIDGET_NEEDS_CHART_ERROR,
    dashboard_widget_blocked_nodes_error,
)
from app.services.data_table_catalog import (
    DataTablePromptMode,
    format_data_tables_prompt,
    load_data_table_catalog,
)
from app.services.file_sandbox.manifest import FileAccessError, resolve_files
from app.services.file_sandbox.workspace import FileWorkspace
from app.services.generated_credentials import (
    CredentialPassResult,
    apply_generated_credentials,
    parse_credential_choices,
    requires_credentials_payload,
)
from app.services.generated_data_tables import (
    DataTablePassResult,
    apply_generated_data_tables,
    parse_data_table_choices,
    requires_data_table_payload,
)
from app.services.skill_apply import (
    FileEdit,
    new_skill_workflow,
    place_skill,
    skill_write_instructions,
    unchanged_edits,
)
from app.services.skill_archive import SkillBundle, decode_zip_payload, read_zip
from app.services.widget_record_data import keep_stored_record_data
from app.services.workflow_access import user_can_write_workflow
from app.services.workflow_dsl_prompt import build_assistant_prompt, workflow_dsl_reference
from app.services.workflow_patch import (
    CHANGE_BLOCK_RULES,
    WorkflowPatchError,
    WorkflowPatchResult,
    apply_workflow_patch,
    parse_changes,
    with_checked_nodes,
    written_nodes,
)
from app.services.workflow_save import (
    WorkflowSnapshot,
    add_workflow_version,
    announce_workflow_saved,
    sync_dashboard_widget,
)

_SEPARATE_WORKFLOW_SCHEMA: dict[str, Any] = {
    "type": "boolean",
    "description": (
        "True only to create a workflow beside an existing one the last result named, because it "
        "does a different job or the user asked for a separate one."
    ),
}

SAVE_WORKFLOW_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": SAVE_WORKFLOW_TOOL,
        "description": (
            "Save the complete workflow in the Workflow DSL format: create it, or update the "
            "target workflow when the turn has one. Pass every node and edge, not a diff."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "workflow_id": {
                    "type": "string",
                    "description": (
                        "Id of a workflow saved earlier in this conversation, to change it "
                        "instead of creating a new one. Omit it when the turn has a target."
                    ),
                },
                "workflow": {
                    "type": "object",
                    "description": "The workflow: name, description, nodes and edges.",
                    "properties": {
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "nodes": {"type": "array", "items": {"type": "object"}},
                        "edges": {"type": "array", "items": {"type": "object"}},
                    },
                    "required": ["name", "nodes", "edges"],
                },
                "credential_choices": _CREDENTIAL_CHOICES_SCHEMA,
                "data_table_choices": _DATA_TABLE_CHOICES_SCHEMA,
                "separate_workflow": _SEPARATE_WORKFLOW_SCHEMA,
            },
            "required": ["workflow"],
        },
    },
}

PATCH_WORKFLOW_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": PATCH_WORKFLOW_TOOL,
        "description": (
            "Change parts of a saved workflow with change blocks and save it. Everything the "
            "blocks do not name stays as it is, and either all of them apply or none.\n"
            + CHANGE_BLOCK_RULES
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "workflow_id": {
                    "type": "string",
                    "description": (
                        "Id of the workflow to change. Omit it when the turn has a target or "
                        "already saved the workflow."
                    ),
                },
                "changes": {
                    "type": "array",
                    "description": "The change blocks, applied in order.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "op": {
                                "type": "string",
                                "enum": [
                                    "update_node",
                                    "replace_text",
                                    "add_node",
                                    "remove_node",
                                    "add_edge",
                                    "remove_edge",
                                    "update_workflow",
                                ],
                            },
                            "id": {"type": "string"},
                            "set": {"type": "object"},
                            "unset": {"type": "array", "items": {"type": "string"}},
                            "field": {"type": "string"},
                            "old_text": {"type": "string"},
                            "new_text": {"type": "string"},
                            "replace_all": {"type": "boolean"},
                            "node": {"type": "object"},
                            "edge": {"type": "object"},
                            "source": {"type": "string"},
                            "target": {"type": "string"},
                            "sourceHandle": {"type": "string"},
                            "name": {"type": "string"},
                            "description": {"type": "string"},
                        },
                        "required": ["op"],
                    },
                },
                "credential_choices": _CREDENTIAL_CHOICES_SCHEMA,
                "data_table_choices": _DATA_TABLE_CHOICES_SCHEMA,
            },
            "required": ["changes"],
        },
    },
}

RUN_WORKFLOW_TEST_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": RUN_WORKFLOW_TEST_TOOL,
        "description": (
            "Run the saved workflow once with sample inputs and get a run report. Runs are "
            f"real. At most {MAX_BUILD_TEST_RUNS} test runs per turn."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "inputs": {
                    "type": "object",
                    "description": "Sample values keyed by the workflow's input field keys.",
                },
                "expect": {
                    "type": "string",
                    "description": "One sentence describing what a successful run returns.",
                },
                "sample_file": {
                    "type": "string",
                    "description": (
                        "Drive file id or exact name handed to the workflow's File Upload "
                        "trigger. Defaults to the file attached in this conversation."
                    ),
                },
            },
            "required": ["inputs", "expect"],
        },
    },
}

APPLY_SKILL_TOOL = "apply_skill"

APPLY_SKILL_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": APPLY_SKILL_TOOL,
        "description": (
            "Create or update an agent skill from the attached skill zip, or from file_edits. "
            "The server keeps the files. Do not paste skill files into save_workflow."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "workflow_id": {
                    "type": "string",
                    "description": "Workflow to update. Omit it to use this turn's target, or to create one.",
                },
                "agent_id": {
                    "type": "string",
                    "description": "Agent that should receive a new skill when the workflow has several.",
                },
                "skill_name": {
                    "type": "string",
                    "description": (
                        "Which skill in a zip of several, or the existing skill to patch when "
                        "there is no zip."
                    ),
                },
                "file_edits": {
                    "type": "array",
                    "description": (
                        "Files to change. Path SKILL.md replaces the skill text. Other .md and "
                        ".py paths replace or add that file. Omitted files stay."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "content": {"type": "string"},
                        },
                        "required": ["path", "content"],
                    },
                },
                "separate_workflow": _SEPARATE_WORKFLOW_SCHEMA,
            },
        },
    },
}

FINISH_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": FINISH_TOOL,
        "description": (
            "End the turn once the latest test run of the latest save shows the request is "
            "done. The chat shows the summary on a Verified card."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "One sentence on what the workflow now does.",
                },
            },
            "required": ["summary"],
        },
    },
}


MAX_EXISTING_MATCHES = 10

EXISTING_WORKFLOW = (
    "Nothing was saved, because these workflows already exist. A change, fix or new version of one "
    "from this conversation: call again with its workflow_id. The same name from elsewhere: read it "
    "with get_workflow_definition; when it does the same job, update it with its workflow_id and "
    "tell the user, and when that is unclear, ask them. A different job, or a separate workflow the "
    "user asked for: call again with separate_workflow true and a name of its own."
)


def _existing_match(workflow: Any, found_in: str) -> dict[str, Any]:
    updated = workflow.updated_at
    return {
        "workflow_id": str(workflow.id),
        "name": workflow.name,
        "updated_at": updated.isoformat() if updated is not None else None,
        "found_in": found_in,
    }


def _resolve_sample_file(user_id: uuid.UUID, ref: str) -> uuid.UUID:
    """A Drive file the Chat user reaches, by id or exact name (Chat's own access)."""
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        refs = resolve_files(db, user_id, [ref])
    if not refs:
        raise FileAccessError(f"File not found or not accessible: {ref}")
    return refs[0].id


@dataclass(frozen=True)
class CheckedNodes:
    """Nodes that may be saved, with what was filled in on the way."""

    nodes: list[dict[str, Any]]
    credentials: CredentialPassResult
    tables: DataTablePassResult


class ChatBuildSession:
    """The build tools of one chat turn and what they have done."""

    def __init__(
        self,
        *,
        db: AsyncSession,
        user: User,
        request: BuildRequest,
        selected_credential: Credential,
        model: str,
        credential_mode: CredentialPromptMode,
        public_base_url: str,
        cancel_event: Event | None,
        llm_session_id: str | None,
        attachments: Sequence[FileAttachment] = (),
        credential_form: CredentialFormTool | None = None,
        conversation_id: uuid.UUID | None = None,
        earlier_skill_names: Sequence[str] = (),
        team_id: uuid.UUID | None = None,
        saved_workflow_ids: Sequence[str] = (),
        asked: AskedReply | None = None,
        offer_cleanup: bool = True,
        agreement: Agreement | None = None,
        may_offer_to_send: bool = True,
    ) -> None:
        self.db = db
        self.user = user
        self.request = request
        self.selected_credential = selected_credential
        self.model = model
        self.credential_mode = credential_mode
        self.public_base_url = public_base_url
        self.cancel_event = cancel_event
        # Every model request and test run in the turn carries one non-empty session id.
        self.llm_session_id = llm_session_id or str(uuid.uuid4())
        self.attachments = list(attachments)
        self.conversation_id = conversation_id
        # The team the conversation is shared with; a workflow or dashboard the turn creates
        # is shared too.
        self.team_id = team_id
        # MCP turns: credentials are created on a Heym page, never in the chat.
        self.credential_form = credential_form
        self.progress = BuildProgress(workflow_id=request.target_workflow_id)
        # The skills this chat carries: this message's zips (read once, on first use) and the
        # ones earlier messages attached, so the skill rules hold for every later message.
        self.earlier_skill_names = list(earlier_skill_names)
        self._skill_names: list[str] | None = None
        # Workflows earlier replies of this conversation saved, newest first.
        self.saved_workflow_ids = list(saved_workflow_ids)
        self.cleanup = (
            None
            if request.skill_only
            else ChatCleanupTools(
                db=db,
                user=user,
                conversation_id=conversation_id,
                asked=asked,
                target_workflow_id=request.target_workflow_id,
                offers=offer_cleanup,
            )
        )
        # One-time jobs, which need no workflow that stays. A turn that changes a workflow, such
        # as an AI edit, is about that workflow.
        self.once = (
            None
            if request.skill_only or request.target_workflow_id is not None
            else ChatRunOnceTool(
                db=db,
                user=user,
                conversation_id=conversation_id,
                check_nodes=self._check_new_nodes,
                run_workflow=self._run_workflow,
                agreement=agreement,
                may_offer=may_offer_to_send,
                asks=offer_cleanup,
            )
        )
        # Eval suites are part of every build turn; a skill-only turn writes skills only.
        self.evals = (
            None
            if request.skill_only
            else ChatEvalTools(
                user=user, public_base_url=public_base_url, cancel_event=cancel_event
            )
        )
        self.memory = (
            None
            if request.skill_only
            else ChatAgentMemoryTool(
                db=db,
                user=user,
                llm_session_id=self.llm_session_id,
                client=credential_form.client if credential_form is not None else None,
                cancel_event=cancel_event,
            )
        )

    def follow(self, journal: TurnJournal) -> None:
        """Keep what the build tools remember with the turn, and take up what a restart left."""
        if journal.progress.build:
            self.progress = BuildProgress.from_state(journal.progress.build["progress"])
            if self.cleanup is not None:
                self.cleanup.restore(journal.progress.build["proposals"])
        if self.once is not None:
            self.once.take_up((journal.progress.build or {}).get("once"), journal.progress)
        journal.build_state = self._state

    def _state(self) -> dict[str, Any]:
        return {
            "progress": self.progress.state(),
            "proposals": self.cleanup.state() if self.cleanup is not None else [],
            "once": self.once.state.state() if self.once is not None else None,
        }

    def skill_names(self) -> list[str]:
        """The skills this chat carries. A chat with one runs it instead of building."""
        if self._skill_names is None:
            names: list[str] = []
            for attachment in self.attachments:
                if attachment.kind != "zip":
                    continue
                raw = decode_zip_payload(attachment.content)
                if raw is not None:
                    names.extend(skill.name for skill in read_zip(raw).skills)
            for name in self.earlier_skill_names:
                if name not in names:
                    names.append(name)
            self._skill_names = names
        return self._skill_names

    @property
    def python_allowed(self) -> bool:
        """run_python is off in a chat that uses a skill: the skill makes the files."""
        return self.request.skill_only or not self.skill_names()

    @property
    def builder_mode(self) -> CredentialPromptMode:
        return _builder_credential_mode(self.credential_mode)

    def reference(self) -> str:
        """The Workflow DSL reference, the same on every request, so it goes early and caches."""
        if self.request.skill_only:
            return ""
        return f"\n\n## Workflow DSL reference\n\n{workflow_dsl_reference()}"

    async def prompt(self, workflows: list[dict[str, Any]] | None = None) -> str:
        """The build mode instructions and this user's part of the AI Builder prompt.

        `workflows` is the user's workflow list when the caller already has it.
        """
        target = await self._target_workflow()
        skill_block = skill_write_instructions(
            target.name if target is not None else None,
            target.id if target is not None else None,
        )
        if self.request.skill_only:
            return skill_block
        current_workflow = (
            {
                "id": str(target.id),
                "name": target.name,
                "description": target.description,
                "nodes": target.nodes or [],
                "edges": target.edges or [],
            }
            if target is not None
            else None
        )
        if workflows is None:
            workflows = await get_workflows_for_user_with_inputs(self.db, self.user.id)
        templates = await template_service.list_node_templates(self.db, self.user, None)
        catalog = await load_credential_catalog(self.db, self.user.id)
        table_catalog = await load_data_table_catalog(self.db, self.user.id)
        user_context = build_assistant_prompt(
            current_workflow,
            workflows,
            None,
            available_node_templates=[
                {
                    "id": str(t.id),
                    "name": t.name,
                    "description": t.description,
                    "tags": list(t.tags or []),
                    "node_type": t.node_type,
                    "node_data": dict(t.node_data or {}),
                }
                for t in templates
            ],
            installed_plugins=await _load_installed_plugins(self.db),
            credentials_prompt=format_credentials_prompt(catalog, self.builder_mode),
            data_tables_prompt=format_data_tables_prompt(
                table_catalog, DataTablePromptMode.APPLY_CHOICES
            ),
            include_reference=False,
        )
        instructions = build_mode_instructions(
            target.name if target is not None else None,
            target.id if target is not None else None,
        )
        skills = self.skill_names()
        use_block = skill_use_instructions(skills) if skills else ""
        cleanup = self.cleanup.instructions() if self.cleanup is not None else ""
        once = self.once.instructions() if self.once is not None else ""
        return (
            f"{instructions}\n{once}{eval_instructions()}\n{cleanup}{skill_block}{use_block}"
            f"{user_context}"
        )

    async def context_block(self) -> str:
        """What this conversation made and asked about, for the changing end of the prompt."""
        if self.cleanup is None:
            return ""
        return await self.cleanup.context_block(self.saved_workflow_ids)

    async def closing_question(self, reply_text: str) -> str:
        """The question that ends the reply: a proposed deletion, or the offer to send a result."""
        question = ""
        if self.cleanup is not None:
            question = await self.cleanup.closing_question(reply_text)
        if question or self.once is None:
            return question
        if self.cleanup is not None and await self.cleanup.messages_wait():
            # A question pauses the queue, and an offer is not worth that.
            return ""
        return self.once.closing_question(reply_text)

    def tools(self, base_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The chat's own tools without the AI Builder, plus what build mode allows now."""
        tools = [t for t in base_tools if t["function"]["name"] not in AI_BUILDER_TOOL_NAMES]
        if self.credential_form is not None:
            tools.append(REQUEST_CREDENTIAL_FORM_TOOL_SCHEMA)
        if self.request.skill_only:
            return tools + [APPLY_SKILL_TOOL_SCHEMA]
        if self.evals is not None:
            tools += self.evals.schemas()
        if self.memory is not None:
            tools.append(INSERT_AGENT_MEMORY_TOOL_SCHEMA)
        if self.cleanup is not None:
            tools += self.cleanup.schemas()
        if self.once is not None:
            tools += self.once.schemas()
        if not self.progress.budget_spent:
            return tools + [
                APPLY_SKILL_TOOL_SCHEMA,
                SAVE_WORKFLOW_TOOL_SCHEMA,
                PATCH_WORKFLOW_TOOL_SCHEMA,
                RUN_WORKFLOW_TEST_TOOL_SCHEMA,
                FINISH_TOOL_SCHEMA,
            ]
        if self.progress.finish_refusal() is None:
            return tools + [APPLY_SKILL_TOOL_SCHEMA, FINISH_TOOL_SCHEMA]
        return tools + [APPLY_SKILL_TOOL_SCHEMA]

    def handles(self, name: str) -> bool:
        if name == REQUEST_CREDENTIAL_FORM_TOOL:
            return self.credential_form is not None
        if self.request.skill_only:
            return name == APPLY_SKILL_TOOL
        if self.evals is not None and self.evals.handles(name):
            return True
        if self.cleanup is not None and self.cleanup.handles(name):
            return True
        if self.once is not None and self.once.handles(name):
            return True
        if name == INSERT_AGENT_MEMORY_TOOL:
            return self.memory is not None
        return name in BUILD_TOOL_NAMES or name == APPLY_SKILL_TOOL

    def display_args(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Arguments for the step row, the stored message and the trace, without the whole DSL."""
        if self.evals is not None and self.evals.handles(name):
            return self.evals.display_args(name, args)
        if self.cleanup is not None and self.cleanup.handles(name):
            return self.cleanup.display_args(name, args)
        if self.once is not None and self.once.handles(name):
            return self.once.display_args(name, args)
        if name == INSERT_AGENT_MEMORY_TOOL:
            return ChatAgentMemoryTool.display_args(args)
        if name == APPLY_SKILL_TOOL:
            edits = args.get("file_edits") if isinstance(args.get("file_edits"), list) else []
            paths = [item.get("path") for item in edits if isinstance(item, dict)]
            return {
                "workflow_id": args.get("workflow_id"),
                "agent_id": args.get("agent_id"),
                "skill_name": args.get("skill_name"),
                "files": paths,
            }
        if name == PATCH_WORKFLOW_TOOL:
            changes = args.get("changes") if isinstance(args.get("changes"), list) else []
            return {
                "workflow_id": args.get("workflow_id"),
                "changes": [
                    {
                        "op": item.get("op"),
                        "id": item.get("id") or item.get("source"),
                        "fields": [
                            *(item["set"] if isinstance(item.get("set"), dict) else {}),
                            *([item["field"]] if item.get("field") else []),
                        ],
                    }
                    for item in changes
                    if isinstance(item, dict)
                ],
            }
        if name != SAVE_WORKFLOW_TOOL:
            return args
        workflow = args.get("workflow") if isinstance(args.get("workflow"), dict) else {}
        nodes = workflow.get("nodes")
        edges = workflow.get("edges")
        return {
            "name": workflow.get("name"),
            "nodes": len(nodes) if isinstance(nodes, list) else 0,
            "edges": len(edges) if isinstance(edges, list) else 0,
        }

    def step_label(self, name: str, args: dict[str, Any] | None = None) -> str:
        if self.evals is not None and self.evals.handles(name):
            return self.evals.step_label(name)
        if self.cleanup is not None and self.cleanup.handles(name):
            return self.cleanup.step_label(name, args)
        if self.once is not None and self.once.handles(name):
            return self.once.step_label(name)
        if name == REQUEST_CREDENTIAL_FORM_TOOL:
            return "Opening the credential form..."
        if name == INSERT_AGENT_MEMORY_TOOL:
            return "Inserting into agent memory..."
        if name == APPLY_SKILL_TOOL:
            return "Saving the skill..."
        if name == SAVE_WORKFLOW_TOOL:
            return "Saving the workflow..."
        if name == PATCH_WORKFLOW_TOOL:
            return "Editing the workflow..."
        if name == RUN_WORKFLOW_TEST_TOOL:
            attempt = min(self.progress.runs_used + 1, MAX_BUILD_TEST_RUNS)
            return f"Testing the workflow · attempt {attempt}/{MAX_BUILD_TEST_RUNS}..."
        return "Finishing..."

    async def call(
        self, name: str, args: dict[str, Any], *, progress: ToolProgress | None = None
    ) -> BuildToolOutcome:
        """Run one build tool; a test run describes its running node on `progress`."""
        if name == REQUEST_CREDENTIAL_FORM_TOOL and self.credential_form is not None:
            form = await self.credential_form.call(args, cancel_event=self.cancel_event)
            return BuildToolOutcome(result=form.result, summary=form.summary, status=form.status)
        if name == APPLY_SKILL_TOOL:
            return await self._apply_skill(args)
        if self.request.skill_only:
            return tool_error("This chat writes skills. It does not build other workflows.")
        if self.evals is not None and self.evals.handles(name):
            return await self.evals.call(name, args)
        if self.cleanup is not None and self.cleanup.handles(name):
            outcome = await self.cleanup.call(name, args)
            if self.progress.workflow_id in self.cleanup.deleted_workflow_ids:
                self.progress = BuildProgress(
                    runs_used=self.progress.runs_used, run_statuses=self.progress.run_statuses
                )
            return outcome
        if self.once is not None and self.once.handles(name):
            return await self.once.call(name, args, progress=progress)
        if name == INSERT_AGENT_MEMORY_TOOL:
            return await self._insert_agent_memory(args)
        if name == SAVE_WORKFLOW_TOOL:
            return await self._save(args)
        if name == PATCH_WORKFLOW_TOOL:
            return await self._patch(args)
        if name == RUN_WORKFLOW_TEST_TOOL:
            return await self._run_test(args, progress)
        return await self._finish(args)

    async def _target_workflow(self) -> Workflow | None:
        if self.progress.workflow_id is None:
            return None
        return await get_workflow_for_user(self.db, self.progress.workflow_id, self.user.id)

    async def _save(self, args: dict[str, Any]) -> BuildToolOutcome:
        workflow_arg = args.get("workflow")
        if not isinstance(workflow_arg, dict):
            return tool_error("Pass the workflow as an object with name, nodes and edges.")
        try:
            config = _extract_generated_workflow_config(json.dumps(workflow_arg), "Chat build")
        except ValueError as exc:
            return tool_error(str(exc))

        requested = self._requested_workflow_id(args.get("workflow_id"))
        if isinstance(requested, BuildToolOutcome):
            return requested
        workflow_id = requested or self.progress.workflow_id
        existing: Workflow | None = None
        if workflow_id is not None:
            found = await self._writable_workflow(workflow_id)
            if isinstance(found, BuildToolOutcome):
                return found
            existing = found

        if self.skill_names():
            if (
                existing is not None
                and requested is None
                and self.request.target_workflow_id is None
                and page_loader_problem(list(existing.nodes or [])) is not None
                and page_loader_problem(list(config["nodes"])) is None
            ):
                # A page loader saved after apply_skill is a new workflow beside the skill's.
                existing = None
            problem = skill_save_problem(
                list(existing.nodes or []) if existing is not None else None,
                list(config["nodes"]),
            )
            if problem is not None:
                return tool_error(problem)

        if workflow_id is None and args.get("separate_workflow") is not True:
            # A skill chat's new workflow is a page loader, never a version of the skill's own.
            matches = await self._existing_workflow(
                config["name"], from_conversation=not self.skill_names()
            )
            if matches is not None:
                return matches
        return await self._store(args, config, existing)

    async def _patch(self, args: dict[str, Any]) -> BuildToolOutcome:
        """Apply change blocks to a saved workflow and store it like any other save."""
        requested = self._requested_workflow_id(args.get("workflow_id"))
        if isinstance(requested, BuildToolOutcome):
            return requested
        workflow_id = requested or self.progress.workflow_id
        if workflow_id is None:
            return tool_error("Pass the workflow_id of the workflow to change.")
        existing = await self._writable_workflow(workflow_id)
        if isinstance(existing, BuildToolOutcome):
            return existing
        # Change blocks build on the stored graph, which someone may have saved during the turn.
        await self.db.refresh(existing)
        try:
            patched = apply_workflow_patch(
                name=existing.name,
                description=existing.description or "",
                nodes=list(existing.nodes or []),
                edges=list(existing.edges or []),
                changes=parse_changes(args.get("changes")),
            )
        except WorkflowPatchError as exc:
            return tool_error(f"Nothing was changed. {exc}")
        if self.skill_names():
            problem = skill_save_problem(list(existing.nodes or []), patched.nodes)
            if problem is not None:
                return tool_error(problem)
        config = {
            "name": patched.name,
            "description": patched.description or None,
            "nodes": patched.nodes,
            "edges": patched.edges,
        }
        return await self._store(args, config, existing, patched)

    async def _writable_workflow(self, workflow_id: uuid.UUID) -> Workflow | BuildToolOutcome:
        """The workflow when this user may change it, or why not."""
        workflow = await get_workflow_for_user(self.db, workflow_id, self.user.id)
        if workflow is None:
            return tool_error("Workflow not found or no access")
        if not await user_can_write_workflow(self.db, workflow, self.user.id):
            return tool_error("You have read-only access to this workflow")
        return workflow

    async def _check_nodes(
        self,
        args: dict[str, Any],
        written: list[dict[str, Any]],
        previous_nodes: list[dict[str, Any]] | None,
        patched: WorkflowPatchResult | None = None,
    ) -> "CheckedNodes | BuildToolOutcome":
        """Sanitize nodes the model wrote and fill in the credentials and data tables.

        Returns the question to ask when one of them has to be chosen first.
        """
        catalog = await load_credential_catalog(self.db, self.user.id)
        table_catalog = await load_data_table_catalog(self.db, self.user.id)
        nodes = _sanitize_generated_workflow_nodes(
            written_nodes(written, patched),
            accessible_credential_ids=await load_accessible_credential_ids(self.db, self.user.id),
            selected_credential=self.selected_credential,
            selected_model=self.model,
            previous_nodes=previous_nodes,
        )
        credential_pass = apply_generated_credentials(
            nodes,
            catalog=catalog,
            choices=[]
            if self.builder_mode is CredentialPromptMode.OFF
            else parse_credential_choices(args.get("credential_choices")),
            previous_nodes=previous_nodes,
            mode=self.builder_mode,
        )
        if credential_pass.needs and self.builder_mode is not CredentialPromptMode.OFF:
            payload = requires_credentials_payload(credential_pass.needs)
            return BuildToolOutcome(
                result=json.dumps(payload), summary="Needs credentials", status="pending"
            )
        table_pass = apply_generated_data_tables(
            credential_pass.nodes,
            catalog=table_catalog,
            choices=parse_data_table_choices(args.get("data_table_choices")),
            previous_nodes=previous_nodes,
        )
        if table_pass.needs:
            payload = requires_data_table_payload(table_pass.needs)
            return BuildToolOutcome(
                result=json.dumps(payload), summary="Needs a data table", status="pending"
            )
        nodes = table_pass.nodes
        if patched is not None:
            nodes = with_checked_nodes(written, nodes)
        return CheckedNodes(nodes, credential_pass, table_pass)

    async def _check_new_nodes(
        self, args: dict[str, Any], written: list[dict[str, Any]]
    ) -> list[dict[str, Any]] | BuildToolOutcome:
        """The checked nodes of a workflow that is not saved yet, for a one-time run."""
        checked = await self._check_nodes(args, written, None)
        return checked if isinstance(checked, BuildToolOutcome) else checked.nodes

    async def _store(
        self,
        args: dict[str, Any],
        config: dict[str, Any],
        existing: Workflow | None,
        patched: WorkflowPatchResult | None = None,
    ) -> BuildToolOutcome:
        """Check and save the graph in `config`, then report it.

        With `patched`, only the nodes the change blocks touched are checked; the others are
        stored exactly as they were.
        """
        checked = await self._check_nodes(
            args, config["nodes"], existing.nodes if existing is not None else None, patched
        )
        if isinstance(checked, BuildToolOutcome):
            return checked
        nodes = checked.nodes
        edges = config["edges"]

        version_number: int | None = None
        team: Team | None = None
        if existing is not None:
            if getattr(existing, "kind", "workflow") == "dashboard_widget":
                blocked = dashboard_widget_blocked_nodes_error(nodes)
                if blocked is not None:
                    return tool_error(blocked)
                if not any(node.get("type") == "chartOutput" for node in nodes):
                    return tool_error(DASHBOARD_WIDGET_NEEDS_CHART_ERROR)
            before = WorkflowSnapshot.capture(existing)
            # Per-record checklists are written only by the dashboards' markdown-task endpoints.
            nodes = keep_stored_record_data(nodes, before.nodes)
            renamed = patched is None or patched.name != existing.name
            described = patched is None or patched.description != (existing.description or "")
            existing.name = config["name"]
            existing.description = config["description"]
            existing.nodes = nodes
            existing.edges = edges
            graph_changed = before.nodes != nodes or before.edges != edges
            if graph_changed:
                version_number = await add_workflow_version(self.db, existing, before, self.user.id)
            await sync_dashboard_widget(
                self.db,
                existing,
                renamed=renamed,
                described=described,
                graph_changed=graph_changed,
            )
            workflow = existing
        else:
            workflow = Workflow(
                id=uuid.uuid4(),
                name=config["name"],
                description=config["description"],
                owner_id=self.user.id,
                nodes=nodes,
                edges=edges,
            )
            self.db.add(workflow)
            team = await share_new_workflow(self.db, self.user, workflow, self.team_id)
        if existing is not None:
            await queue_collab_saved(
                self.db, workflow.id, self.user.id, session=None, state_hash=None
            )
        await self.db.commit()
        await self.db.refresh(workflow)
        await announce_workflow_saved(workflow, self.user.id, created=existing is None)
        audit(
            action="workflow.update" if existing is not None else "workflow.create",
            actor=self.user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            source="chat_build",
            versioned=version_number is not None,
            nodes=len(workflow.nodes or []),
        )
        self.progress.record_save(workflow.id)

        extra = _saved_workflow_extra(checked.credentials, self.builder_mode, checked.tables) or {}
        extra.update(report_workflow_share(self.user, workflow, team))
        # Edit History stores what a save replaced as version N; the saved state is N + 1.
        if existing is None:
            extra["version"] = 1
        elif version_number is not None:
            extra["version"] = version_number + 1
        extra["test_runs_left"] = MAX_BUILD_TEST_RUNS - self.progress.runs_used
        input_fields = extract_input_fields_from_workflow(workflow)
        status_value = "created" if existing is None else "saved"
        result = (
            _build_saved_workflow_payload(
                workflow, nodes, edges, input_fields, {}, status_value=status_value, extra=extra
            )
            if patched is None
            else ""
        )
        if not result or len(result) > MAX_TOOL_RESULT_CHARS:
            # The model has just written what was saved; the whole graph again would only fill
            # the context, and a large one would not fit the result.
            result = json.dumps(
                {
                    "status": status_value,
                    "workflow_id": str(workflow.id),
                    "workflow_name": workflow.name,
                    **({"applied": patched.summary} if patched is not None else {}),
                    "input_fields": [f.model_dump(by_alias=True) for f in input_fields],
                    **extra,
                },
                default=str,
            )
        if existing is None:
            summary = f'Created "{workflow.name}"'
        elif version_number is not None:
            count = len(patched.summary) if patched is not None else 0
            changes = f" · {count} change{'' if count == 1 else 's'}" if count else ""
            summary = f'Saved "{workflow.name}"{changes} · version {extra["version"]}'
        else:
            summary = f'Saved "{workflow.name}" · no changes'
        event = {
            "type": "workflow_created",
            "workflow_id": str(workflow.id),
            "workflow_name": workflow.name,
            "workflow_description": workflow.description,
            "workflow_url": f"/workflows/{workflow.id}",
            "nodes": nodes,
            "edges": edges,
        }
        return BuildToolOutcome(result=result, summary=summary, status="success", events=[event])

    async def _existing_workflow(
        self, name: str, *, from_conversation: bool
    ) -> BuildToolOutcome | None:
        """The workflows a save should change instead of making another one, if there are any.

        They are the ones this conversation saved, and the user's own with the same name, which
        is how a new MCP conversation finds what an earlier one built.
        """
        matches: list[dict[str, Any]] = []
        if from_conversation:
            for raw_id in self.saved_workflow_ids[:MAX_EXISTING_MATCHES]:
                workflow = await get_workflow_for_user(self.db, uuid.UUID(raw_id), self.user.id)
                if (
                    workflow is None
                    or workflow.kind != "workflow"
                    or workflow.scheduled_for_deletion is not None
                    or not await user_can_write_workflow(self.db, workflow, self.user.id)
                ):
                    continue
                matches.append(_existing_match(workflow, "this conversation"))
        wanted = normalized_name(name)
        owned = await self.db.execute(
            select(Workflow.id, Workflow.name, Workflow.updated_at)
            .where(
                Workflow.owner_id == self.user.id,
                Workflow.kind == "workflow",
                Workflow.scheduled_for_deletion.is_(None),
            )
            .order_by(Workflow.updated_at.desc())
        )
        listed = {match["workflow_id"] for match in matches}
        same_name = [
            row
            for row in owned.all()
            if normalized_name(row.name) == wanted and str(row.id) not in listed
        ]
        matches += [
            _existing_match(row, "another conversation or the editor, same name")
            for row in same_name[:MAX_EXISTING_MATCHES]
        ]
        if not matches:
            return None
        return BuildToolOutcome(
            result=json.dumps(
                {"status": "existing_workflow", "workflows": matches, "message": EXISTING_WORKFLOW}
            ),
            summary=f'Found existing "{matches[0]["name"]}"',
            status="success",
        )

    def _attached_bundle(self, skill_name: str | None) -> SkillBundle | BuildToolOutcome | None:
        """The skill in this turn's zips, or None when the zips are ordinary context."""
        zips = [attachment for attachment in self.attachments if attachment.kind == "zip"]
        skills: list[SkillBundle] = []
        for attachment in zips:
            raw = decode_zip_payload(attachment.content)
            if raw is None:
                return tool_error(
                    "The zip could not be read."
                    if len(zips) == 1
                    else f"The zip {attachment.name} could not be read."
                )
            found = read_zip(raw).skills
            if attachment.skill_drive_files:
                found = tuple(replace(skill, drive_files=True) for skill in found)
            skills.extend(found)
        if not skills:
            return None
        if len(skills) == 1:
            return skills[0]
        if skill_name:
            matches = [skill for skill in skills if skill.name.casefold() == skill_name.casefold()]
            if len(matches) == 1:
                return matches[0]
        names = ", ".join(skill.name for skill in skills)
        source = "The zip has" if len(zips) == 1 else "The zips have"
        return BuildToolOutcome(
            result=json.dumps(
                {
                    "status": "needs_choice",
                    "message": f"{source} several skills ({names}). Pass skill_name.",
                    "skills": [skill.name for skill in skills],
                }
            ),
            summary="Needs a choice of skill",
            status="pending",
        )

    def _file_edits(self, raw: object) -> list[FileEdit]:
        if not isinstance(raw, list):
            return []
        edits: list[FileEdit] = []
        for item in raw:
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                edits.append(FileEdit(item["path"], str(item.get("content") or "")))
        return edits

    async def _apply_skill(self, args: dict[str, Any]) -> BuildToolOutcome:
        skill_name = args.get("skill_name")
        skill_name = (
            skill_name.strip() if isinstance(skill_name, str) and skill_name.strip() else None
        )
        agent_raw = args.get("agent_id")
        agent_id = agent_raw.strip() if isinstance(agent_raw, str) and agent_raw.strip() else None
        bundle = self._attached_bundle(skill_name)
        if isinstance(bundle, BuildToolOutcome):
            return bundle
        edits = self._file_edits(args.get("file_edits"))

        requested = self._requested_workflow_id(args.get("workflow_id"))
        if isinstance(requested, BuildToolOutcome):
            return requested
        workflow_id = requested or self.progress.workflow_id
        existing: Workflow | None = None
        if workflow_id is not None:
            existing = await get_workflow_for_user(self.db, workflow_id, self.user.id)
            if existing is None:
                return tool_error("Workflow not found or no access")
            if not await user_can_write_workflow(self.db, existing, self.user.id):
                return tool_error("You have read-only access to this workflow")

        if existing is None:
            if bundle is None:
                return tool_error(
                    "Attach a skill zip to create a workflow, or name the workflow to update."
                )
            title, nodes, edges = new_skill_workflow(
                bundle, str(self.selected_credential.id), self.model
            )
            if args.get("separate_workflow") is not True:
                found = await self._existing_workflow(title, from_conversation=False)
                if found is not None:
                    return found
            if edits:
                placed = place_skill(nodes, bundle, skill_name=bundle.name, edits=edits)
                if placed.status != "saved" or placed.nodes is None:
                    return tool_error(placed.message)
                nodes = placed.nodes
            return await self._persist_skill(None, title, nodes, edges)

        target_skill = bundle.name if bundle is not None else skill_name
        unchanged = (
            unchanged_edits(list(existing.nodes or []), target_skill, edits)
            if edits and target_skill
            else []
        )
        placed = place_skill(
            list(existing.nodes or []),
            bundle,
            agent_id=agent_id,
            skill_name=target_skill,
            edits=edits,
        )
        if placed.status == "needs_choice":
            return BuildToolOutcome(
                result=json.dumps(
                    {
                        "status": "needs_choice",
                        "message": placed.message,
                        "agents": list(placed.agents),
                    }
                ),
                summary="Needs a choice of agent",
                status="pending",
            )
        if placed.status != "saved" or placed.nodes is None:
            return tool_error(placed.message)
        return await self._persist_skill(
            existing, existing.name, placed.nodes, list(existing.edges or []), unchanged=unchanged
        )

    async def _persist_skill(
        self,
        existing: Workflow | None,
        name: str,
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        *,
        unchanged: list[str] | None = None,
    ) -> BuildToolOutcome:
        """Store a skill change through the same versioned save as the editor."""
        if existing is not None and getattr(existing, "kind", "workflow") == "dashboard_widget":
            blocked = dashboard_widget_blocked_nodes_error(nodes)
            if blocked is not None:
                return tool_error(blocked)
        version_number: int | None = None
        team: Team | None = None
        if existing is not None:
            before = WorkflowSnapshot.capture(existing)
            nodes = keep_stored_record_data(nodes, before.nodes)
            existing.nodes = nodes
            existing.edges = edges
            if before.nodes != nodes or before.edges != edges:
                version_number = await add_workflow_version(self.db, existing, before, self.user.id)
            workflow = existing
        else:
            workflow = Workflow(
                id=uuid.uuid4(),
                name=name,
                description=f"Agent skill {name}.",
                owner_id=self.user.id,
                nodes=nodes,
                edges=edges,
            )
            self.db.add(workflow)
            team = await share_new_workflow(self.db, self.user, workflow, self.team_id)
        if existing is not None:
            await queue_collab_saved(
                self.db, workflow.id, self.user.id, session=None, state_hash=None
            )
        await self.db.commit()
        await self.db.refresh(workflow)
        await announce_workflow_saved(workflow, self.user.id, created=existing is None)
        audit(
            action="workflow.update" if existing is not None else "workflow.create",
            actor=self.user,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            source="chat_skill",
            versioned=version_number is not None,
            nodes=len(workflow.nodes or []),
        )
        self.progress.record_save(workflow.id)
        extra: dict[str, Any] = report_workflow_share(self.user, workflow, team)
        if existing is None:
            extra["version"] = 1
        elif version_number is not None:
            extra["version"] = version_number + 1
        if unchanged:
            extra["unchanged_files"] = unchanged
            extra["note"] = (
                f"These file_edits changed nothing, their text is the same as before: "
                f"{', '.join(unchanged)}. Send the new text to change them."
            )
        result = _build_saved_workflow_payload(
            workflow,
            nodes,
            edges,
            extract_input_fields_from_workflow(workflow),
            {},
            status_value="created" if existing is None else "saved",
            extra=extra,
        )
        summary = (
            f'Created "{workflow.name}"'
            if existing is None
            else f'Saved skill on "{workflow.name}"'
        )
        event = {
            "type": "workflow_created",
            "workflow_id": str(workflow.id),
            "workflow_name": workflow.name,
            "workflow_description": workflow.description,
            "workflow_url": f"/workflows/{workflow.id}",
            "nodes": nodes,
            "edges": edges,
        }
        return BuildToolOutcome(result=result, summary=summary, status="success", events=[event])

    def _requested_workflow_id(self, raw: object) -> "uuid.UUID | BuildToolOutcome | None":
        """The workflow save_workflow should change, when the model names one."""
        if raw in (None, ""):
            return None
        try:
            requested = uuid.UUID(str(raw))
        except ValueError:
            return tool_error("workflow_id must be a workflow UUID.")
        target = self.request.target_workflow_id
        if target is not None and requested != target:
            return tool_error(f"This turn changes workflow {target}; pass that id or none.")
        return requested

    async def _insert_agent_memory(self, args: dict[str, Any]) -> BuildToolOutcome:
        if self.memory is None:
            return tool_error("This chat cannot change agent memory.")
        requested = self._requested_workflow_id(args.get("workflow_id"))
        if isinstance(requested, BuildToolOutcome):
            return requested
        workflow_id = requested or self.progress.workflow_id
        if workflow_id is None:
            return tool_error("Pass workflow_id: the workflow with the agent.")
        workflow = await get_workflow_for_user(self.db, workflow_id, self.user.id)
        if workflow is None:
            return tool_error("Workflow not found or no access")
        if not await user_can_write_workflow(self.db, workflow, self.user.id):
            return tool_error("You have read-only access to this workflow")
        inserted = await self.memory.call(workflow, args)
        # Memory turned on changes what the last test run ran: finish needs a new passing run.
        if inserted.saved and self.progress.workflow_id == workflow.id:
            self.progress.record_save(workflow.id)
        return inserted.outcome

    async def _run_workflow(
        self, workflow: Workflow, args: dict[str, Any], progress: ToolProgress | None
    ) -> WorkflowRun | BuildToolOutcome:
        """Run a stored workflow in this process with the inputs and the file a call names."""
        inputs = dict(args.get("inputs") or {}) if isinstance(args.get("inputs"), dict) else {}
        expect = str(args.get("expect") or "").strip()
        try:
            sample_file_id = await self._sample_file_id(args, workflow)
        except FileAccessError as exc:
            return tool_error(str(exc))
        run_inputs = dict(inputs)
        field_keys = [f.key for f in extract_input_fields_from_workflow(workflow)]
        attachment = self._run_attachment(args)
        if attachment is not None and attachment.kind not in ("zip", "file"):
            inject_key = _find_injection_field(field_keys, attachment.kind)
            if inject_key:
                run_inputs[inject_key] = attachment.injection_value()
        elif attachment is not None and attachment.kind == "file":
            # An image from Drive still reaches the workflow's image input as itself.
            image = await image_input(
                self.db,
                self.user.id,
                file_id=attachment.file_id,
                mime=attachment.mime,
                field_keys=field_keys,
            )
            if image is not None:
                run_inputs[image[0]] = image[1]
        raw = await run_execute_workflow_tool(
            self.db,
            self.user.id,
            str(workflow.id),
            run_inputs,
            self.public_base_url,
            self.cancel_event,
            llm_session_id=self.llm_session_id,
            progress=progress,
            sample_file_id=sample_file_id,
        )
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            result = {"status": "error", "error": "The run returned no readable result."}
        return WorkflowRun(raw=raw, result=result, inputs=inputs, expect=expect)

    async def _run_test(
        self, args: dict[str, Any], progress: ToolProgress | None = None
    ) -> BuildToolOutcome:
        if self.progress.budget_spent:
            return BuildToolOutcome(
                result=json.dumps({"status": "refused", "error": BUDGET_SPENT_MESSAGE}),
                summary=f"Stopped after {MAX_BUILD_TEST_RUNS} test runs",
                status="error",
            )
        workflow = await self._target_workflow()
        if workflow is None:
            return tool_error("Save the workflow with save_workflow before testing it.")
        run = await self._run_workflow(workflow, args, progress)
        if isinstance(run, BuildToolOutcome):
            return run
        result = run.result
        if result.get("status") == "cancelled":
            return BuildToolOutcome(result=run.raw, summary="Cancelled", status="cancelled")
        attempt = self.progress.record_run(str(result.get("status") or "error"))
        report = build_run_report(result, attempt=attempt, inputs=run.inputs, expect=run.expect)
        report["test_runs_left"] = MAX_BUILD_TEST_RUNS - self.progress.runs_used
        if result.get("sample_file"):
            report["sample_file"] = result["sample_file"]
        if self.progress.budget_spent:
            report["budget_spent"] = BUDGET_SPENT_MESSAGE
        seconds = result.get("execution_time_ms")
        duration = f" in {float(seconds) / 1000:.1f}s" if isinstance(seconds, int | float) else ""
        status = report["status"]
        return BuildToolOutcome(
            result=json.dumps(report, default=str),
            summary=f"Attempt {attempt}/{MAX_BUILD_TEST_RUNS} · {status}{duration}",
            status="success" if status == "success" else "error",
        )

    def _run_attachment(self, args: dict[str, Any]) -> FileAttachment | None:
        """The turn's attachment a test run receives: the one its inputs or sample_file name."""
        inputs = args.get("inputs") if isinstance(args.get("inputs"), dict) else {}
        return run_attachment(
            self.attachments, {"inputs": inputs, "sample_file": args.get("sample_file")}
        )

    async def _sample_file_id(self, args: dict[str, Any], workflow: Workflow) -> uuid.UUID | None:
        """The Drive file a test run hands to the workflow's File Upload trigger.

        The file the model names, else the turn's attachment its inputs name (or its first
        Drive file), else the file this
        conversation opened last (only when the workflow has an upload trigger).

        Raises:
            FileAccessError: the named file is missing or the user cannot reach it.
        """
        named = str(args.get("sample_file") or "").strip()
        if named:
            return await asyncio.to_thread(_resolve_sample_file, self.user.id, named)
        attachment = self._run_attachment(args)
        if attachment is not None and attachment.kind == "file":
            return attachment.file_id
        if self.conversation_id is None:
            return None
        if file_intake_service.find_file_upload_trigger(workflow.nodes or []) is None:
            return None
        workspace = FileWorkspace.for_chat(self.user.id, self.conversation_id)
        for entry in reversed(await asyncio.to_thread(workspace.inputs)):
            try:
                return uuid.UUID(str(entry.get("id")))
            except ValueError:
                continue
        return None

    async def _finish(self, args: dict[str, Any]) -> BuildToolOutcome:
        refusal = self.progress.finish_refusal()
        if refusal is not None:
            return tool_error(refusal)
        workflow = await self._target_workflow()
        if workflow is None:
            return tool_error("Workflow not found or no access")
        summary = str(args.get("summary") or "").strip() or (
            "The workflow is saved and its latest test run passed."
        )
        event = {
            "type": "verified",
            "summary": summary,
            "workflow_id": str(workflow.id),
            "workflow_name": workflow.name,
            "workflow_url": f"/workflows/{workflow.id}",
            "test_runs": self.progress.runs_used,
        }
        return BuildToolOutcome(
            result=json.dumps({"status": "verified", "summary": summary}),
            summary="Verified",
            status="success",
            events=[event],
            finished_summary=summary,
        )
