"""A user's workflow folders and what is filed in each, read as plain rows.

A chat turn keeps one session with `expire_on_commit=False`, so a `Folder` loaded earlier in the
turn still lists workflows that were moved or deleted since. Column queries always show the
database.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Folder, Workflow, WorkflowShare
from app.services.workflow_access import workflow_access_clause


@dataclass(frozen=True)
class FolderRow:
    """One folder of the user."""

    id: uuid.UUID
    name: str
    description: str | None
    parent_id: uuid.UUID | None


@dataclass(frozen=True)
class FiledWorkflow:
    """A workflow in a folder; `shared` ones belong to someone else and are filed personally."""

    id: uuid.UUID
    name: str
    kind: str
    owner_id: uuid.UUID
    shared: bool


@dataclass
class FolderTree:
    """Every folder of one user, by id, with the workflows filed directly in each."""

    folders: dict[uuid.UUID, FolderRow] = field(default_factory=dict)
    filed: dict[uuid.UUID, list[FiledWorkflow]] = field(default_factory=dict)

    def path(self, folder_id: uuid.UUID) -> str:
        """`Finance / Reports`."""
        names: list[str] = []
        seen: set[uuid.UUID] = set()
        current: uuid.UUID | None = folder_id
        while current in self.folders and current not in seen:
            seen.add(current)
            names.append(self.folders[current].name)
            current = self.folders[current].parent_id
        return " / ".join(reversed(names))

    def inside(self, folder_id: uuid.UUID) -> list[uuid.UUID]:
        """The folder and every folder below it, the folder itself first."""
        found = [folder_id]
        for current in found:
            found += [
                row.id
                for row in self.folders.values()
                if row.parent_id == current and row.id not in found
            ]
        return found

    def workflows_in(self, folder_id: uuid.UUID) -> list[FiledWorkflow]:
        """The workflows in the folder and in every folder below it."""
        return [workflow for inner in self.inside(folder_id) for workflow in self.filed_in(inner)]

    def filed_in(self, folder_id: uuid.UUID) -> list[FiledWorkflow]:
        """The workflows directly in the folder."""
        return self.filed.get(folder_id, [])

    def sibling_named(
        self, name: str, parent_id: uuid.UUID | None, *, other_than: uuid.UUID | None = None
    ) -> FolderRow | None:
        """The folder in `parent_id` that already has this name; case and spacing do not count."""
        wanted = " ".join(name.split()).casefold()
        for row in self.folders.values():
            if row.parent_id != parent_id or row.id == other_than:
                continue
            if " ".join(row.name.split()).casefold() == wanted:
                return row
        return None


async def load_folder_tree(db: AsyncSession, user_id: uuid.UUID) -> FolderTree:
    """The user's folders by name, with their own workflows and the shared ones they filed."""
    folders = await db.execute(
        select(Folder.id, Folder.name, Folder.description, Folder.parent_id)
        .where(Folder.owner_id == user_id)
        .order_by(Folder.name, Folder.id)
    )
    tree = FolderTree(folders={row.id: FolderRow(*row) for row in folders.all()})
    if not tree.folders:
        return tree
    filed: dict[uuid.UUID, list[FiledWorkflow]] = defaultdict(list)
    own = await db.execute(
        select(Workflow.folder_id, Workflow.id, Workflow.name, Workflow.kind, Workflow.owner_id)
        .where(Workflow.folder_id.in_(list(tree.folders)))
        .order_by(Workflow.name, Workflow.id)
    )
    for folder_id, *values in own.all():
        filed[folder_id].append(FiledWorkflow(*values, shared=False))
    shared = await db.execute(
        select(
            WorkflowShare.folder_id, Workflow.id, Workflow.name, Workflow.kind, Workflow.owner_id
        )
        .join(Workflow, Workflow.id == WorkflowShare.workflow_id)
        .where(
            WorkflowShare.user_id == user_id,
            WorkflowShare.folder_id.in_(list(tree.folders)),
            Workflow.owner_id != user_id,
            workflow_access_clause(user_id),
        )
        .order_by(Workflow.name, Workflow.id)
    )
    for folder_id, *values in shared.all():
        filed[folder_id].append(FiledWorkflow(*values, shared=True))
    tree.filed = dict(filed)
    return tree
