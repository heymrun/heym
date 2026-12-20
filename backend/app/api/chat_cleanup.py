"""`delete_workflows` and `delete_drive_files`: one chat turn's delete tools.

They are part of a build turn (`ChatBuildSession`), so the Chat tab, Heym Work, MCP `heym_chat`,
A2A and the Heym node have them inside a turn, and MCP `tools/list` never shows them. Deletion
goes through the same endpoints' code as the Workflows and Drive tabs, which checks ownership and
unfinished runs, publishes the event and writes the audit line. The rules, and why a turn cannot
both ask and delete, are in `app/services/chat_cleanup.py`.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.files import delete_file_endpoint
from app.api.workflows import delete_workflow
from app.db.models import (
    Alert,
    Board,
    BoardColumn,
    BoardColumnWorkflow,
    Dashboard,
    DashboardChatQueueItem,
    DashboardWidget,
    FileTeamShare,
    GeneratedFile,
    Team,
    User,
    Workflow,
    WorkflowShare,
    WorkflowTeamShare,
)
from app.services.chat_build_mode import BuildToolOutcome, tool_error
from app.services.chat_cleanup import (
    CLEANUP_TOOL_NAMES,
    DELETE_DRIVE_FILES_TOOL,
    DELETE_WORKFLOWS_TOOL,
    ID_ARGUMENT,
    MAX_CLEANUP_ITEMS,
    PENDING,
    AskedReply,
    CleanupItem,
    CleanupProposal,
    cleanup_instructions,
    has_question,
    id_list,
    made_here_block,
    question_block,
    waiting_block,
)
from app.services.file_origin import CHAT_CONVERSATION_KEY, SESSION_KEY
from app.services.workflow_access import workflow_access_clause
from app.services.workflow_lifecycle import has_unfinished_workflow_executions
from app.services.workflow_status import compute_trigger_status

NOT_FOUND = "Not found, or it belongs to someone else. Only its owner can delete it."
WIDGET_WORKFLOW = "It is a dashboard widget's workflow: use delete_dashboard_widget instead."
TURN_TARGET = "This turn changes that workflow, so it cannot be deleted here."
NOT_ASKED = "The user was not asked about it yet. Call the tool again without confirmed."
OFFERS_OFF = "Delete only when the message asks for it."
MADE_HERE_WORKFLOWS = 10
MADE_HERE_FILES = 30
_USES_SHOWN = 3
_TRIGGER_TEXT = {
    "scheduled": "runs on a schedule",
    "listening": "trigger is on",
    "paused": "triggers paused",
}


def _schema(name: str, noun: str, id_help: str) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": (
                f"Delete {noun} permanently, after the user confirms. The first call deletes "
                "nothing and makes Heym ask the user below your reply; call again with confirmed "
                "true only after they agreed in their next message."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    ID_ARGUMENT[name]: {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": MAX_CLEANUP_ITEMS,
                        "description": id_help,
                    },
                    "question": {
                        "type": "string",
                        "description": (
                            "First call: one or two sentences in the user's language that say "
                            "what would be deleted, what stays, and that it cannot be undone."
                        ),
                    },
                    "suggested": {
                        "type": "boolean",
                        "description": "True when the user did not ask for the deletion.",
                    },
                    "confirmed": {
                        "type": "boolean",
                        "description": (
                            "True only when the user agreed, in the message you are answering, "
                            "to delete exactly these."
                        ),
                    },
                },
                "required": [ID_ARGUMENT[name]],
            },
        },
    }


CLEANUP_TOOL_SCHEMAS = [
    _schema(DELETE_WORKFLOWS_TOOL, "workflows", "Workflow ids, from list_workflows or this chat."),
    _schema(DELETE_DRIVE_FILES_TOOL, "Heym Drive files", "File ids, from list_files or this chat."),
]


def _uuids(ids: Iterable[str]) -> list[uuid.UUID]:
    found: list[uuid.UUID] = []
    for raw in ids:
        try:
            found.append(uuid.UUID(raw))
        except ValueError:
            continue
    return found


def _date(value: datetime | None) -> str:
    return value.date().isoformat() if value is not None else "unknown"


def _size(size: int | None) -> str:
    value = int(size or 0)
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.0f} KB"
    return f"{value / (1024 * 1024):.1f} MB"


def _named(prefix: str, names: Sequence[str]) -> str:
    """`used by A, B, C and 2 more`."""
    shown = ", ".join(names[:_USES_SHOWN])
    rest = len(names) - _USES_SHOWN
    return f"{prefix} {shown} and {rest} more" if rest > 0 else f"{prefix} {shown}"


class ChatCleanupTools:
    """The delete tools of one chat turn, acting as the person the turn runs for."""

    def __init__(
        self,
        *,
        db: AsyncSession,
        user: User,
        conversation_id: uuid.UUID | None,
        asked: AskedReply | None = None,
        target_workflow_id: uuid.UUID | None = None,
        offers: bool = True,
    ) -> None:
        self.db = db
        self.user = user
        self.conversation_id = conversation_id
        self.asked = asked or AskedReply()
        self.target_workflow_id = target_workflow_id
        # Off for A2A and the Heym node: a question would leave their finished task waiting.
        self.offers = offers
        self.proposals: dict[str, CleanupProposal] = {}
        self.deleted_workflow_ids: set[uuid.UUID] = set()

    @staticmethod
    def handles(name: str) -> bool:
        return name in CLEANUP_TOOL_NAMES

    @staticmethod
    def schemas() -> list[dict[str, Any]]:
        return list(CLEANUP_TOOL_SCHEMAS)

    def instructions(self) -> str:
        return cleanup_instructions(offers=self.offers)

    def step_label(self, name: str, args: dict[str, Any] | None = None) -> str:
        noun = "workflows" if name == DELETE_WORKFLOWS_TOOL else "Drive files"
        # Without an earlier question a "confirmed" call only asks, so the row must not say more.
        if (args or {}).get("confirmed") is True and self.asked.ids.get(name):
            return f"Deleting {noun}..."
        return f"Checking {noun} to delete..."

    @staticmethod
    def display_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
        """The ids and the flag. `AskedReply` reads the ids back from the stored step."""
        return {
            ID_ARGUMENT[name]: id_list(args.get(ID_ARGUMENT[name])),
            "confirmed": args.get("confirmed") is True,
        }

    async def call(self, name: str, args: dict[str, Any]) -> BuildToolOutcome:
        """Ask about the named items, or delete the ones the user agreed to."""
        ids = id_list(args.get(ID_ARGUMENT[name]))
        if not ids:
            return tool_error(f"Pass {ID_ARGUMENT[name]}: the ids to delete.")
        if len(ids) > MAX_CLEANUP_ITEMS:
            return tool_error(f"Delete at most {MAX_CLEANUP_ITEMS} at a time.")
        rows = await self._rows(name, _uuids(ids))
        refused = [{"id": i, "reason": NOT_FOUND} for i in ids if i not in rows]
        allowed: dict[str, Workflow | GeneratedFile] = {}
        for item_id, row in rows.items():
            reason = self._refusal(row)
            if reason is None:
                allowed[item_id] = row
            else:
                refused.append({"id": item_id, "name": _name(row), "reason": reason})
        if args.get("confirmed") is True:
            agreed = {
                item_id: row
                for item_id, row in allowed.items()
                if self.asked.asked_about(name, item_id, _name(row))
            }
            if agreed:
                refused += [
                    {"id": item_id, "name": _name(row), "reason": NOT_ASKED}
                    for item_id, row in allowed.items()
                    if item_id not in agreed
                ]
                return await self._delete(name, agreed, refused)
        return await self._propose(name, args, allowed, refused)

    async def _rows(
        self, name: str, ids: Sequence[uuid.UUID]
    ) -> dict[str, Workflow | GeneratedFile]:
        """The user's own items among `ids`. Administrators get no more here than anyone."""
        if not ids:
            return {}
        model = Workflow if name == DELETE_WORKFLOWS_TOOL else GeneratedFile
        result = await self.db.execute(
            select(model).where(model.id.in_(ids), model.owner_id == self.user.id)
        )
        found = {str(row.id): row for row in result.scalars().all()}
        return {str(i): found[str(i)] for i in ids if str(i) in found}

    def _refusal(self, row: Workflow | GeneratedFile) -> str | None:
        if not isinstance(row, Workflow):
            return None
        if row.kind == "dashboard_widget":
            return WIDGET_WORKFLOW
        if row.id == self.target_workflow_id:
            return TURN_TARGET
        return None

    async def _propose(
        self,
        name: str,
        args: dict[str, Any],
        rows: dict[str, Workflow | GeneratedFile],
        refused: list[dict[str, str]],
    ) -> BuildToolOutcome:
        suggested = args.get("suggested") is True
        if suggested and not self.offers:
            return tool_error(OFFERS_OFF)
        if not rows:
            return BuildToolOutcome(
                result=json.dumps({"status": "error", "refused": refused}),
                summary="Nothing to delete",
                status="error",
            )
        items = (
            await self._workflow_items(list(rows.values()))
            if name == DELETE_WORKFLOWS_TOOL
            else await self._file_items(list(rows.values()))
        )
        proposal = self.proposals.setdefault(name, CleanupProposal(tool=name))
        proposal.merge(items, question=str(args.get("question") or "").strip(), suggested=suggested)
        payload = {
            "status": PENDING,
            "requires_confirmation": True,
            "items": [{"id": i.id, "name": i.name, "details": list(i.details)} for i in items],
            "refused": refused,
            "next_step": (
                "Nothing was deleted. Heym asks the user below your reply, with one checkbox per "
                "item. Finish your reply without writing the question yourself, and call the tool "
                "with confirmed true only after their next message agrees."
            ),
        }
        names = ", ".join(f'"{item.name}"' for item in items)
        return BuildToolOutcome(
            result=json.dumps(payload, ensure_ascii=False),
            summary=f"Asking before deleting {names}"[:300],
            status=PENDING,
        )

    async def _delete(
        self,
        name: str,
        rows: dict[str, Workflow | GeneratedFile],
        refused: list[dict[str, str]],
    ) -> BuildToolOutcome:
        """Delete each item on its own, so one refusal does not stop the others."""
        # Read before the first delete commits, which expires the other rows.
        names = {item_id: _name(row) for item_id, row in rows.items()}
        deleted: list[dict[str, str]] = []
        for item_id, item_name in names.items():
            row_id = uuid.UUID(item_id)
            try:
                if name == DELETE_WORKFLOWS_TOOL:
                    await delete_workflow(row_id, current_user=self.user, db=self.db)
                    self.deleted_workflow_ids.add(row_id)
                else:
                    await delete_file_endpoint(row_id, user=self.user, db=self.db)
            except HTTPException as exc:
                refused.append({"id": item_id, "name": item_name, "reason": str(exc.detail)})
                continue
            deleted.append({"id": item_id, "name": item_name})
        payload = {
            "status": "deleted" if deleted else "error",
            "deleted": deleted,
            "refused": refused,
        }
        if not deleted:
            summary = f"Not deleted: {refused[0]['reason']}" if refused else "Nothing deleted"
        else:
            summary = "Deleted " + ", ".join(f'"{item["name"]}"' for item in deleted)
            if refused:
                summary += f" · {len(refused)} not deleted"
        return BuildToolOutcome(
            result=json.dumps(payload, ensure_ascii=False),
            summary=summary[:300],
            status="success" if deleted else "error",
        )

    async def _workflow_items(self, workflows: Sequence[Workflow]) -> list[CleanupItem]:
        ids = [workflow.id for workflow in workflows]
        uses = await self._workflow_uses(ids)
        shares = await self._workflow_shares(ids)
        items: list[CleanupItem] = []
        for workflow in workflows:
            details = [f"updated {_date(workflow.updated_at)}"]
            trigger = _TRIGGER_TEXT.get(compute_trigger_status(workflow.nodes, workflow.edges))
            if trigger:
                details.append(trigger)
            if await has_unfinished_workflow_executions(self.db, workflow.id):
                details.append("a run is not finished")
            if uses[workflow.id]:
                details.append(_named("used by", uses[workflow.id]))
            if shares[workflow.id]:
                details.append(_named("shared with", shares[workflow.id]))
            items.append(CleanupItem(str(workflow.id), workflow.name, tuple(details)))
        return items

    async def _file_items(self, files: Sequence[GeneratedFile]) -> list[CleanupItem]:
        ids = [file.id for file in files]
        uses = await self._mentions(ids)
        teams: dict[uuid.UUID, list[str]] = defaultdict(list)
        shared = await self.db.execute(
            select(FileTeamShare.file_id, Team.name)
            .join(Team, Team.id == FileTeamShare.team_id)
            .where(FileTeamShare.file_id.in_(ids))
            .order_by(Team.name)
        )
        for file_id, team in shared.all():
            teams[file_id].append(team)
        items: list[CleanupItem] = []
        for file in files:
            details = [_size(file.size_bytes), f"saved {_date(file.created_at)}"]
            if uses[file.id]:
                details.append(_named("used by", uses[file.id]))
            if teams[file.id]:
                details.append(_named("shared with", teams[file.id]))
            items.append(CleanupItem(str(file.id), file.filename, tuple(details)))
        return items

    async def _mentions(self, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
        """Names of the workflows this user can open whose nodes name one of `ids`.

        An id in a node is how an Execute node, an agent's sub-workflows or a file input refer
        to it. Workflows the user cannot open are never named.
        """
        found: dict[uuid.UUID, list[str]] = defaultdict(list)
        for item_id in ids:
            result = await self.db.execute(
                select(Workflow.name)
                .where(
                    Workflow.id != item_id,
                    workflow_access_clause(self.user.id, is_admin=False),
                    cast(Workflow.nodes, String).contains(str(item_id)),
                )
                .order_by(Workflow.name)
            )
            found[item_id] = [str(name) for name in result.scalars().all()]
        return found

    async def _workflow_uses(self, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
        """Where each workflow is used; other people's pages, boards and alerts stay unnamed."""
        uses = await self._mentions(ids)
        errors = await self.db.execute(
            select(Workflow.error_workflow_id, Workflow.name)
            .where(
                Workflow.error_workflow_id.in_(ids),
                workflow_access_clause(self.user.id, is_admin=False),
            )
            .order_by(Workflow.name)
        )
        for target, name in errors.all():
            if name not in uses[target]:
                uses[target].append(name)
        sources = (
            (
                "dashboard",
                select(DashboardWidget.workflow_id, Dashboard.name, Dashboard.owner_id)
                .join(Dashboard, Dashboard.id == DashboardWidget.dashboard_id)
                .where(DashboardWidget.workflow_id.in_(ids)),
            ),
            (
                "board",
                select(BoardColumnWorkflow.workflow_id, Board.name, Board.owner_id)
                .join(BoardColumn, BoardColumn.id == BoardColumnWorkflow.column_id)
                .join(Board, Board.id == BoardColumn.board_id)
                .where(BoardColumnWorkflow.workflow_id.in_(ids)),
            ),
            (
                "alert",
                select(Alert.workflow_id, Alert.name, Alert.owner_id).where(
                    Alert.workflow_id.in_(ids)
                ),
            ),
            (
                "alert",
                select(Alert.notify_workflow_id, Alert.name, Alert.owner_id).where(
                    Alert.notify_workflow_id.in_(ids)
                ),
            ),
        )
        for kind, query in sources:
            for target, name, owner_id in (await self.db.execute(query)).all():
                label = f"{kind} {name}" if owner_id == self.user.id else f"another user's {kind}"
                if label not in uses[target]:
                    uses[target].append(label)
        return uses

    async def _workflow_shares(self, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
        shares: dict[uuid.UUID, list[str]] = defaultdict(list)
        teams = await self.db.execute(
            select(WorkflowTeamShare.workflow_id, Team.name)
            .join(Team, Team.id == WorkflowTeamShare.team_id)
            .where(WorkflowTeamShare.workflow_id.in_(ids))
            .order_by(Team.name)
        )
        for workflow_id, team in teams.all():
            shares[workflow_id].append(team)
        people = await self.db.execute(
            select(WorkflowShare.workflow_id, func.count())
            .where(WorkflowShare.workflow_id.in_(ids), WorkflowShare.is_explicit_share.is_(True))
            .group_by(WorkflowShare.workflow_id)
        )
        for workflow_id, count in people.all():
            shares[workflow_id].append(f"{count} {'person' if count == 1 else 'people'}")
        return shares

    async def closing_question(self, reply_text: str) -> str:
        """The question Heym adds at the end of the reply, or an empty string.

        Left out beside another question, and for an offer while messages wait in the queue,
        since a question pauses the queue. The proposal then lapses: without the question in the
        stored reply nothing can be confirmed.
        """
        proposals = [proposal for proposal in self.proposals.values() if proposal.items]
        if not proposals or has_question(reply_text):
            return ""
        if any(proposal.suggested for proposal in proposals) and await self._messages_wait():
            proposals = [proposal for proposal in proposals if not proposal.suggested]
        return question_block(proposals)

    async def _messages_wait(self) -> bool:
        if self.conversation_id is None:
            return False
        result = await self.db.execute(
            select(DashboardChatQueueItem.id)
            .where(DashboardChatQueueItem.conversation_id == self.conversation_id)
            .limit(1)
        )
        return result.first() is not None

    async def context_block(self, saved_ids: Sequence[str]) -> str:
        """What this conversation made, and what its last reply asked about."""
        made = await self._made_workflows(saved_ids)
        return made_here_block(made, await self._made_files()) + waiting_block(
            await self._waiting()
        )

    async def _made_workflows(self, saved_ids: Sequence[str]) -> list[tuple[str, str, str]]:
        ids = _uuids(saved_ids)
        if not ids:
            return []
        result = await self.db.execute(
            select(Workflow.id, Workflow.name, Workflow.updated_at)
            .where(
                Workflow.id.in_(ids),
                Workflow.owner_id == self.user.id,
                Workflow.kind == "workflow",
            )
            .order_by(Workflow.updated_at.desc())
            .limit(MADE_HERE_WORKFLOWS)
        )
        return [(str(row.id), row.name, _date(row.updated_at)) for row in result.all()]

    async def _made_files(self) -> list[tuple[str, str, str]]:
        if self.conversation_id is None:
            return []
        conversation = str(self.conversation_id)
        metadata = GeneratedFile.metadata_json
        result = await self.db.execute(
            select(GeneratedFile.id, GeneratedFile.filename, GeneratedFile.created_at)
            .where(
                GeneratedFile.owner_id == self.user.id,
                or_(
                    metadata[CHAT_CONVERSATION_KEY].as_string() == conversation,
                    # Files a run wrote, such as the output of a test run.
                    metadata[SESSION_KEY].as_string() == conversation,
                ),
            )
            .order_by(GeneratedFile.created_at.desc())
            .limit(MADE_HERE_FILES)
        )
        return [(str(row.id), row.filename, _date(row.created_at)) for row in result.all()]

    async def _waiting(self) -> dict[str, list[tuple[str, str]]]:
        waiting: dict[str, list[tuple[str, str]]] = {}
        for tool, ids in self.asked.ids.items():
            rows = await self._rows(tool, _uuids(sorted(ids)))
            waiting[tool] = [
                (item_id, _name(row))
                for item_id, row in rows.items()
                if self.asked.asked_about(tool, item_id, _name(row))
            ]
        return waiting


def _name(row: Workflow | GeneratedFile) -> str:
    return row.name if isinstance(row, Workflow) else row.filename
