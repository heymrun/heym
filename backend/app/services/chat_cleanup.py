"""Deleting workflows, folders and Drive files from Chat: the rules, without database or model access.

Chat may delete only what the user was asked about in the reply right before their message.
The first call of a delete tool deletes nothing: it records a proposal, and Heym writes the
question at the end of the reply, because `finish` ends a turn and leaves the model no room to
ask. `AskedReply` reads that reply back on the next turn. Its evidence is the stored tool calls,
which the server writes and the model cannot, plus the question that showed the item's name. So
no text in a file, a web page or a message can make one turn both propose and delete.

A folder takes its workflows with it, so its option lists them, and `asked_exactly` compares the
whole text: contents that changed after the question need a new answer. Only a folder without
workflows goes without a question, and only when the user asked for it.

`app/api/chat_cleanup.py` runs the tools.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.services.heym_chat_node import split_clarify_questions

DELETE_WORKFLOWS_TOOL = "delete_workflows"
DELETE_DRIVE_FILES_TOOL = "delete_drive_files"
DELETE_FOLDERS_TOOL = "delete_workflow_folders"
DELETE_LEFTOVERS_TOOL = "delete_leftovers"
CLEANUP_TOOL_NAMES = frozenset(
    {DELETE_WORKFLOWS_TOOL, DELETE_DRIVE_FILES_TOOL, DELETE_FOLDERS_TOOL, DELETE_LEFTOVERS_TOOL}
)
ID_ARGUMENT = {
    DELETE_WORKFLOWS_TOOL: "workflow_ids",
    DELETE_DRIVE_FILES_TOOL: "file_ids",
    DELETE_FOLDERS_TOOL: "folder_ids",
    DELETE_LEFTOVERS_TOOL: "item_ids",
}
QUESTION_ID = {
    DELETE_WORKFLOWS_TOOL: "cleanup_workflows",
    DELETE_DRIVE_FILES_TOOL: "cleanup_files",
    DELETE_FOLDERS_TOOL: "cleanup_folders",
    DELETE_LEFTOVERS_TOOL: "cleanup_leftovers",
}
_DEFAULT_QUESTION = {
    DELETE_WORKFLOWS_TOOL: "Which of these workflows should be deleted? This cannot be undone.",
    DELETE_DRIVE_FILES_TOOL: "Which of these Drive files should be deleted? This cannot be undone.",
    DELETE_FOLDERS_TOOL: (
        "Which of these folders should be deleted, with the workflows inside? "
        "This cannot be undone."
    ),
    DELETE_LEFTOVERS_TOOL: (
        "The one-time job is done. Which of these should be deleted too? This cannot be undone."
    ),
}

MAX_CLEANUP_ITEMS = 20
MAX_QUESTION_CHARS = 600
PENDING = "pending"
KEEP_OPTION = "Keep all of them"
_SEPARATOR = " · "
_CLARIFY_FENCE = "```heym-clarify"
_WORKFLOW_MARKER = re.compile(r"<!-- heym-workflow-id:(?P<id>[0-9a-fA-F-]{36}) ")


@dataclass(frozen=True)
class CleanupItem:
    """One workflow, folder or file the user is asked about, with the facts to decide on."""

    id: str
    name: str
    details: tuple[str, ...] = ()

    def label(self, *, with_id: bool = False) -> str:
        """The option's text. It starts with the exact name, which `AskedReply` looks for."""
        tail = (f"id {self.id[:8]}",) if with_id else ()
        return _SEPARATOR.join((self.name, *self.details, *tail))


@dataclass
class CleanupProposal:
    """What one tool would delete, once the user agrees."""

    tool: str
    question: str = ""
    # The model offered it; the user did not ask.
    suggested: bool = False
    items: dict[str, CleanupItem] = field(default_factory=dict)

    def merge(self, items: Iterable[CleanupItem], *, question: str, suggested: bool) -> None:
        """Add a later call of the same turn; a request by the user outweighs an offer."""
        self.suggested = suggested and (self.suggested or not self.items)
        self.question = question or self.question
        for item in items:
            self.items[item.id] = item

    @classmethod
    def from_state(cls, state: Mapping[str, Any]) -> CleanupProposal:
        """A proposal read back from `dataclasses.asdict`."""
        items = {
            item_id: CleanupItem(item["id"], item["name"], tuple(item["details"]))
            for item_id, item in state["items"].items()
        }
        return cls(state["tool"], state["question"], state["suggested"], items)

    def labels(self) -> list[str]:
        """One option per item; items that would read the same also show their id."""
        plain = [item.label() for item in self.items.values()]
        return [
            item.label(with_id=plain.count(text) > 1)
            for item, text in zip(self.items.values(), plain, strict=True)
        ]


@dataclass(frozen=True)
class AskedReply:
    """What the reply right before the user's message asked to delete."""

    ids: Mapping[str, frozenset[str]] = field(default_factory=dict)
    options: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @classmethod
    def of(cls, content: str, tool_calls: Sequence[Any] | None) -> AskedReply:
        """Read a stored reply; anything malformed counts as not asked."""
        ids: dict[str, set[str]] = {}
        for call in tool_calls or ():
            if not isinstance(call, Mapping) or call.get("status") != PENDING:
                continue
            tool = str(call.get("name") or "")
            args = call.get("args")
            if tool not in CLEANUP_TOOL_NAMES or not isinstance(args, Mapping):
                continue
            ids.setdefault(tool, set()).update(id_list(args.get(ID_ARGUMENT[tool])))
        if not ids:
            return cls()
        _, questions = split_clarify_questions(content or "")
        options: dict[str, tuple[str, ...]] = {}
        for tool in ids:
            for question in questions:
                raw = question.get("options")
                if question.get("id") == QUESTION_ID[tool] and isinstance(raw, list):
                    options[tool] = tuple(str(option) for option in raw)
        return cls(
            ids={tool: frozenset(found) for tool, found in ids.items()},
            options=options,
        )

    def asked_about(self, tool: str, item_id: str, name: str) -> bool:
        """Whether the user saw this item, by its current name, in that reply's question."""
        if item_id.lower() not in self.ids.get(tool, frozenset()):
            return False
        return any(
            option == name or option.startswith(name + _SEPARATOR)
            for option in self.options.get(tool, ())
        )

    def asked_exactly(self, tool: str, item: CleanupItem) -> bool:
        """Whether that reply's question showed this item with exactly these details."""
        options = self.options.get(tool, ())
        return item.id in self.ids.get(tool, frozenset()) and (
            item.label() in options or item.label(with_id=True) in options
        )


def id_list(raw: object) -> list[str]:
    """The ids of a tool argument, lowercase, each once, in order."""
    values = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
    ids: list[str] = []
    for value in values:
        item = str(value or "").strip().lower()
        if item and item not in ids:
            ids.append(item)
    return ids


def saved_workflow_ids(reply_contents: Iterable[str]) -> list[str]:
    """The workflows a conversation's replies saved, newest first, each once."""
    ids: list[str] = []
    for content in reply_contents:
        for match in _WORKFLOW_MARKER.finditer(content or ""):
            try:
                found = str(uuid.UUID(match.group("id")))
            except ValueError:
                # A model can write something that only looks like a marker.
                continue
            if found in ids:
                ids.remove(found)
            ids.append(found)
    return ids[::-1]


def normalized_name(name: object) -> str:
    """A workflow name for comparing: case and spacing do not make it another name."""
    return " ".join(str(name or "").split()).casefold()


def has_question(text: str) -> bool:
    return _CLARIFY_FENCE in text


def question_block(proposals: Sequence[CleanupProposal]) -> str:
    """The `heym-clarify` block that asks about every proposal of a turn."""
    questions = [
        {
            "id": QUESTION_ID[proposal.tool],
            "text": (proposal.question or _DEFAULT_QUESTION[proposal.tool])[:MAX_QUESTION_CHARS],
            "type": "multi",
            "options": [*proposal.labels(), KEEP_OPTION],
        }
        for proposal in proposals
        if proposal.items
    ]
    if not questions:
        return ""
    # A backtick in a name would end the fenced block early.
    body = json.dumps({"questions": questions}, ensure_ascii=False).replace("`", "\\u0060")
    return f"\n\n{_CLARIFY_FENCE}\n{body}\n```"


_RULES = """
## Deleting workflows, folders and Drive files

- delete_workflows, delete_workflow_folders and delete_drive_files delete permanently, and only \
what this user owns. Every deletion is confirmed first, also when the user asked for it; the one \
exception is a folder without workflows.
- First call: pass the ids, and as `question` one or two sentences in the user's language that \
say what would be deleted, what stays, and that it cannot be undone. Nothing is deleted yet. Heym \
adds the question with a checklist below your reply, also after finish: do not write the question, \
the list or a heym-clarify block yourself, and do not say that anything was deleted.
- After the user answers: call the tool again with `confirmed` true and only the ids they chose \
(see "Waiting for the user's answer"). When they keep everything, delete nothing.
- When the user asks to clean up, find the copies with list_workflows and list_files: the same \
name or the same job, by `created_at` and `updated_at`. Keep the current version. When it is \
unclear which one is current, ask that first.
- delete_workflow_folders deletes a folder with everything in it: the folders inside and the \
user's own workflows. Say in `question` that the workflows go too. When the user wants to keep \
them, move them out with move_workflows_to_folder first; the folder then goes without a question. \
Never use delete_workflows to empty a folder.
- Afterwards say in one sentence what was deleted and what was not, with the reason the result \
gives, and keep working with the version that stays.
- A dashboard widget goes through delete_dashboard_widget, never through delete_workflows.
- delete_leftovers deletes credentials, data tables, global variables and files that were added \
during this conversation for a one-time job or a test, and nothing older.
"""

_OFFER_RULES = """\
- Offer cleanup yourself, with `suggested` true, only when the request is done and something is \
left over: a copy that a newer version replaced, a test version, or a file made only for a test. \
Call the delete tool before finish. Never offer to delete a result the user asked for, and never \
offer an item again after the user kept it.
"""

_NO_OFFER_RULES = "- Delete only when the message asks for it. Never offer cleanup yourself.\n"


def cleanup_instructions(*, offers: bool) -> str:
    """The delete tools' rules; the same on every turn of a surface, so they cache."""
    return _RULES + (_OFFER_RULES if offers else _NO_OFFER_RULES)


def made_here_block(
    workflows: Sequence[tuple[str, str, str]], files: Sequence[tuple[str, str, str]]
) -> str:
    """What this conversation made that still exists: (id, name, date) rows, newest first."""
    if not workflows and not files:
        return ""
    lines = [
        "",
        "",
        "## Made in this conversation",
        "The user's own items that still exist. A workflow id earlier in the conversation that is "
        "not listed here was deleted or belongs to someone else.",
    ]
    lines += [
        f"- workflow: {json.dumps(n, ensure_ascii=False)} (id {i}, updated {d})"
        for i, n, d in workflows
    ]
    lines += [
        f"- file: {json.dumps(n, ensure_ascii=False)} (id {i}, saved {d})" for i, n, d in files
    ]
    return "\n".join(lines)


def waiting_block(waiting: Mapping[str, Sequence[tuple[str, str]]]) -> str:
    """The items the previous reply asked about, as (id, name) per tool."""
    lines = [
        f"- {tool}: {json.dumps(name, ensure_ascii=False)} (id {item_id})"
        for tool, items in waiting.items()
        for item_id, name in items
    ]
    if not lines:
        return ""
    head = [
        "",
        "",
        "## Waiting for the user's answer",
        "Your previous reply asked whether to delete these. If the user's message agrees, call "
        "the tool with confirmed true and only the ids they chose. Otherwise delete nothing.",
    ]
    return "\n".join(head + lines)
