"""`delete_workflows`, `delete_workflow_folders`, `delete_drive_files` and `delete_leftovers`.

They are part of a build turn (`ChatBuildSession`), so the Chat tab, Heym Work, MCP `heym_chat`,
A2A and the Heym node have them inside a turn, and MCP `tools/list` never shows them. Deletion
goes through the same endpoints' code as the Workflows and Drive tabs, which checks ownership and
unfinished runs, publishes the event and writes the audit line. A folder's workflows are deleted one
by one through that code, and the emptied folder last. The rules, and why a turn cannot both ask and
delete, are in `app/services/chat_cleanup.py`.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.chat_folders import delete_emptied_folder
from app.api.chat_leftovers import (
    LEFTOVER_NOT_FOUND,
    LeftoverRow,
    delete_leftover,
    leftover_details,
    leftover_name,
    leftover_rows,
)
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
    DELETE_FOLDERS_TOOL,
    DELETE_LEFTOVERS_TOOL,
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
from app.services.workflow_folder_tree import FiledWorkflow, FolderTree, load_folder_tree
from app.services.workflow_lifecycle import (
    close_expired_reviews,
    has_unfinished_workflow_executions,
)
from app.services.workflow_status import compute_trigger_status

_Row = Workflow | LeftoverRow

NOT_FOUND = "Not found, or it belongs to someone else. Only its owner can delete it."
WIDGET_WORKFLOW = "It is a dashboard widget's workflow: use delete_dashboard_widget instead."
TURN_TARGET = "This turn changes that workflow, so it cannot be deleted here."
NOT_ASKED = "The user was not asked about it yet. Call the tool again without confirmed."
OFFERS_OFF = "Delete only when the message asks for it."
FOLDER_NOT_FOUND = "Not found. Use an id from list_workflow_folders."
FOLDER_WIDGET_WORKFLOW = "It holds a dashboard widget's workflow. Move that one out first."
FOLDER_TURN_TARGET = "This turn changes a workflow inside it, so it cannot be deleted here."
FOLDER_FOREIGN_WORKFLOW = "It holds a workflow that belongs to someone else."
FOLDER_CHANGED = "Something was added to it meanwhile, so the folder stays. Look into it again."
MAX_FOLDER_WORKFLOWS = 20
MADE_HERE_WORKFLOWS = 10
MADE_HERE_FILES = 30
_USES_SHOWN = 3
_NOUNS = {
    DELETE_WORKFLOWS_TOOL: "workflows",
    DELETE_DRIVE_FILES_TOOL: "Drive files",
    DELETE_FOLDERS_TOOL: "folders",
    DELETE_LEFTOVERS_TOOL: "leftovers",
}
_TRIGGER_TEXT = {
    "scheduled": "runs on a schedule",
    "listening": "trigger is on",
    "paused": "triggers paused",
}


def _schema(name: str, noun: str, id_help: str, *, note: str = "") -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": (
                f"Delete {noun} permanently, after the user confirms. The first call deletes "
                "nothing and makes Heym ask the user below your reply; call again with confirmed "
                f"true only after they agreed in their next message.{note}"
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
    _schema(
        DELETE_FOLDERS_TOOL,
        "workflow folders, with the folders and the user's own workflows inside,",
        "Folder ids, from list_workflow_folders.",
        note=" A folder without workflows that the user asked to delete goes right away.",
    ),
    _schema(
        DELETE_LEFTOVERS_TOOL,
        "credentials, data tables, global variables and files added during this conversation",
        "Ids from the `leftovers` of run_once, or file ids from this chat.",
    ),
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


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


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
        noun = _NOUNS[name]
        # Without an earlier question a "confirmed" call only asks, so the row must not say more.
        if (args or {}).get("confirmed") is True and self.asked.ids.get(name):
            return f"Deleting {noun}..."
        if name == DELETE_FOLDERS_TOOL:
            # It asks, or deletes a folder without workflows; the label fits both.
            return "Folder deletion..."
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
        if name == DELETE_FOLDERS_TOOL:
            return await self._call_folders(args, ids)
        rows = await self._rows(name, _uuids(ids))
        unknown = LEFTOVER_NOT_FOUND if name == DELETE_LEFTOVERS_TOOL else NOT_FOUND
        refused = [{"id": i, "reason": unknown} for i in ids if i not in rows]
        allowed: dict[str, _Row] = {}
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
        return self._propose(name, args, await self._items(name, list(allowed.values())), refused)

    async def _items(self, name: str, rows: Sequence[_Row]) -> list[CleanupItem]:
        if name == DELETE_WORKFLOWS_TOOL:
            return await self._workflow_items(rows)
        if name == DELETE_DRIVE_FILES_TOOL:
            return await self._file_items(rows)
        return [
            CleanupItem(str(row.id), _name(row), await leftover_details(self.db, self.user, row))
            for row in rows
        ]

    async def _rows(self, name: str, ids: Sequence[uuid.UUID]) -> dict[str, _Row]:
        """The user's own items among `ids`. Administrators get no more here than anyone."""
        if not ids:
            return {}
        if name == DELETE_LEFTOVERS_TOOL:
            return await leftover_rows(self.db, self.user, self.conversation_id, ids)
        model = Workflow if name == DELETE_WORKFLOWS_TOOL else GeneratedFile
        result = await self.db.execute(
            select(model).where(model.id.in_(ids), model.owner_id == self.user.id)
        )
        found = {str(row.id): row for row in result.scalars().all()}
        return {str(i): found[str(i)] for i in ids if str(i) in found}

    def _refusal(self, row: _Row) -> str | None:
        if not isinstance(row, Workflow):
            return None
        if row.kind == "dashboard_widget":
            return WIDGET_WORKFLOW
        if row.id == self.target_workflow_id:
            return TURN_TARGET
        return None

    def _propose(
        self,
        name: str,
        args: dict[str, Any],
        items: Sequence[CleanupItem],
        refused: list[dict[str, str]],
    ) -> BuildToolOutcome:
        suggested = args.get("suggested") is True
        if suggested and not self.offers:
            return tool_error(OFFERS_OFF)
        if not items:
            return BuildToolOutcome(
                result=json.dumps({"status": "error", "refused": refused}),
                summary="Nothing to delete",
                status="error",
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
        rows: dict[str, _Row],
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
                elif name == DELETE_LEFTOVERS_TOOL:
                    await delete_leftover(self.db, self.user, rows[item_id])
                else:
                    await delete_file_endpoint(row_id, user=self.user, db=self.db)
            except HTTPException as exc:
                refused.append({"id": item_id, "name": item_name, "reason": str(exc.detail)})
                continue
            deleted.append({"id": item_id, "name": item_name})
        return _deletion_outcome(deleted, refused)

    async def _call_folders(self, args: dict[str, Any], ids: Sequence[str]) -> BuildToolOutcome:
        """Ask about folders that hold workflows; delete the agreed ones and the empty ones."""
        tree = await load_folder_tree(self.db, self.user.id)
        refused: list[dict[str, Any]] = [
            {"id": i, "reason": FOLDER_NOT_FOUND}
            for i in ids
            if not any(found in tree.folders for found in _uuids([i]))
        ]
        items: dict[uuid.UUID, CleanupItem] = {}
        for folder_id in _outermost(tree, _uuids(ids)):
            reason = self._folder_refusal(tree, folder_id)
            if reason is None:
                items[folder_id] = await self._folder_item(tree, folder_id)
            else:
                name = tree.folders[folder_id].name
                refused.append({"id": str(folder_id), "name": name, "reason": reason})
        confirmed = args.get("confirmed") is True
        agreed = {
            folder_id
            for folder_id, item in items.items()
            if confirmed and self.asked.asked_exactly(DELETE_FOLDERS_TOOL, item)
        }
        ready = agreed | {
            folder_id
            for folder_id in items
            if not tree.workflows_in(folder_id) and args.get("suggested") is not True
        }
        # Otherwise the whole call asks, so a step is a question or a deletion, never both.
        if ready and (agreed or len(ready) == len(items)):
            refused += [
                {"id": item.id, "name": item.name, "reason": NOT_ASKED}
                for folder_id, item in items.items()
                if folder_id not in ready
            ]
            return await self._delete_folders(tree, [i for i in items if i in ready], refused)
        return self._propose(DELETE_FOLDERS_TOOL, args, list(items.values()), refused)

    def _folder_refusal(self, tree: FolderTree, folder_id: uuid.UUID) -> str | None:
        own = _own_workflows(tree, folder_id)
        if len(own) > MAX_FOLDER_WORKFLOWS:
            return (
                f"It holds {len(own)} workflows. Chat deletes a folder with at most "
                f"{MAX_FOLDER_WORKFLOWS}; delete this one in the Workflows tab, or move "
                "workflows out first."
            )
        if any(workflow.owner_id != self.user.id for workflow in own):
            return FOLDER_FOREIGN_WORKFLOW
        if any(workflow.kind == "dashboard_widget" for workflow in own):
            return FOLDER_WIDGET_WORKFLOW
        if any(workflow.id == self.target_workflow_id for workflow in own):
            return FOLDER_TURN_TARGET
        return None

    async def _folder_item(self, tree: FolderTree, folder_id: uuid.UUID) -> CleanupItem:
        """The folder with everything its deletion takes; `asked_exactly` compares this text."""
        own = _own_workflows(tree, folder_id)
        stays = [workflow for workflow in tree.workflows_in(folder_id) if workflow.shared]
        below = len(tree.inside(folder_id)) - 1
        details = (
            [f"deletes {_count(len(own), 'workflow')}: {', '.join(w.name for w in own)}"]
            if own
            else ["deletes no workflow"]
        )
        if below:
            details.append(f"{_count(below, 'folder')} inside")
        if stays:
            details.append(_named("shared workflows stay:", [workflow.name for workflow in stays]))
        if own:
            ids = [workflow.id for workflow in own]
            uses = await self._workflow_uses(ids, inside=ids)
            shares = await self._workflow_shares(ids)
            for prefix, names in (("used by", uses), ("shared with", shares)):
                distinct = list(dict.fromkeys(name for i in ids for name in names[i]))
                if distinct:
                    details.append(_named(prefix, distinct))
        return CleanupItem(str(folder_id), tree.folders[folder_id].name, tuple(details))

    async def _delete_folders(
        self,
        tree: FolderTree,
        folder_ids: Sequence[uuid.UUID],
        refused: list[dict[str, Any]],
    ) -> BuildToolOutcome:
        deleted: list[dict[str, Any]] = []
        for folder_id in folder_ids:
            entry: dict[str, Any] = {
                "id": str(folder_id),
                "name": tree.folders[folder_id].name,
                "workflows_deleted": [],
            }
            reason = await self._delete_folder(tree, folder_id, entry["workflows_deleted"])
            if reason is None:
                deleted.append(entry)
            else:
                refused.append({**entry, "reason": reason})
        return _deletion_outcome(deleted, refused)

    async def _delete_folder(
        self, tree: FolderTree, folder_id: uuid.UUID, gone: list[str]
    ) -> str | None:
        """Delete the folder with the workflows in `tree`; the reason when it stays."""
        own = _own_workflows(tree, folder_id)
        for workflow in own:
            await close_expired_reviews(self.db, workflow.id)
            if await has_unfinished_workflow_executions(self.db, workflow.id):
                return (
                    f'Nothing was deleted: "{workflow.name}" has unfinished runs. Pause its '
                    "triggers, then wait for its runs to finish."
                )
        try:
            for workflow in own:
                await delete_workflow(workflow.id, current_user=self.user, db=self.db)
                self.deleted_workflow_ids.add(workflow.id)
                gone.append(workflow.name)
            emptied = await delete_emptied_folder(
                self.db, self.user, folder_id, tree.inside(folder_id)
            )
            reason = None if emptied else FOLDER_CHANGED
        except HTTPException as exc:
            reason = str(exc.detail)
        if reason and gone:
            return f"Its workflows {', '.join(gone)} were deleted, the folder was not: {reason}"
        return reason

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

    async def _mentions(
        self, ids: Sequence[uuid.UUID], *, inside: Sequence[uuid.UUID] = ()
    ) -> dict[uuid.UUID, list[str]]:
        """Names of the workflows this user can open whose nodes name one of `ids`.

        An id in a node is how an Execute node, an agent's sub-workflows or a file input refer
        to it. Workflows the user cannot open are never named.
        """
        found: dict[uuid.UUID, list[str]] = defaultdict(list)
        for item_id in ids:
            result = await self.db.execute(
                select(Workflow.name)
                .where(
                    Workflow.id.not_in([item_id, *inside]),
                    workflow_access_clause(self.user.id, is_admin=False),
                    cast(Workflow.nodes, String).contains(str(item_id)),
                )
                .order_by(Workflow.name)
            )
            found[item_id] = [str(name) for name in result.scalars().all()]
        return found

    async def _workflow_uses(
        self, ids: Sequence[uuid.UUID], *, inside: Sequence[uuid.UUID] = ()
    ) -> dict[uuid.UUID, list[str]]:
        """Where each workflow is used; other people's pages, boards and alerts stay unnamed.

        Workflows in `inside` are deleted together with these, so they do not count as uses.
        """
        uses = await self._mentions(ids, inside=inside)
        errors = await self.db.execute(
            select(Workflow.error_workflow_id, Workflow.name)
            .where(
                Workflow.error_workflow_id.in_(ids),
                Workflow.id.not_in(list(inside)),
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

    def state(self) -> list[dict[str, Any]]:
        """The proposals as JSON, so the closing question survives a restart."""
        return [asdict(proposal) for proposal in self.proposals.values()]

    def restore(self, state: Sequence[dict[str, Any]]) -> None:
        for saved in state:
            proposal = CleanupProposal.from_state(saved)
            self.proposals[proposal.tool] = proposal

    async def closing_question(self, reply_text: str) -> str:
        """The question Heym adds at the end of the reply, or an empty string.

        Left out beside another question, and for an offer while messages wait in the queue,
        since a question pauses the queue. The proposal then lapses: without the question in the
        stored reply nothing can be confirmed.
        """
        proposals = [proposal for proposal in self.proposals.values() if proposal.items]
        if not proposals or has_question(reply_text):
            return ""
        if any(proposal.suggested for proposal in proposals) and await self.messages_wait():
            proposals = [proposal for proposal in proposals if not proposal.suggested]
        return question_block(proposals)

    async def messages_wait(self) -> bool:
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
            if tool == DELETE_FOLDERS_TOOL:
                waiting[tool] = await self._waiting_folders(ids)
                continue
            rows = await self._rows(tool, _uuids(sorted(ids)))
            waiting[tool] = [
                (item_id, _name(row))
                for item_id, row in rows.items()
                if self.asked.asked_about(tool, item_id, _name(row))
            ]
        return waiting

    async def _waiting_folders(self, ids: Iterable[str]) -> list[tuple[str, str]]:
        tree = await load_folder_tree(self.db, self.user.id)
        items = [
            await self._folder_item(tree, folder_id)
            for folder_id in _uuids(sorted(ids))
            if folder_id in tree.folders
        ]
        return [
            (item.id, item.name)
            for item in items
            if self.asked.asked_exactly(DELETE_FOLDERS_TOOL, item)
        ]


def _own_workflows(tree: FolderTree, folder_id: uuid.UUID) -> list[FiledWorkflow]:
    """The workflows that go with the folder."""
    return [workflow for workflow in tree.workflows_in(folder_id) if not workflow.shared]


def _outermost(tree: FolderTree, folder_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    """The known folders among these that are not inside another one of them."""
    known = [folder_id for folder_id in folder_ids if folder_id in tree.folders]
    return [
        folder_id
        for folder_id in known
        if not any(other != folder_id and folder_id in tree.inside(other) for other in known)
    ]


def _deletion_outcome(
    deleted: Sequence[dict[str, Any]], refused: Sequence[dict[str, Any]]
) -> BuildToolOutcome:
    payload = {
        "status": "deleted" if deleted else "error",
        "deleted": list(deleted),
        "refused": list(refused),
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


def _name(row: _Row) -> str:
    return row.name if isinstance(row, Workflow) else leftover_name(row)
