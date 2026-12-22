"""One owner with folders and workflows on a real PostgreSQL, for the folder chat tools' tests."""

import unittest
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import chat_build
from app.api import folders as folders_api
from app.api import workflows as workflows_api
from app.api.chat_folders import call_folder_tool
from app.config import settings
from app.db.models import (
    ActiveWorkflowExecution,
    Dashboard,
    Folder,
    User,
    Workflow,
    WorkflowShare,
)
from app.services.chat_build_mode import BuildRequest
from app.services.chat_cleanup import AskedReply
from app.services.credential_catalog import CredentialPromptMode

NODES = [
    {"id": "start", "type": "textInput", "position": {"x": 0, "y": 0}, "data": {"label": "start"}}
]


class FolderChatTestCase(unittest.IsolatedAsyncioTestCase):
    """One session for a whole test, as a chat turn has (`expire_on_commit=False`)."""

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.db = AsyncSession(self.engine, expire_on_commit=False)
        self.owner = User(email=f"o-{uuid.uuid4()}@example.com", hashed_password="x", name="Owner")
        self.other = User(email=f"p-{uuid.uuid4()}@example.com", hashed_password="x", name="Other")
        self.db.add_all([self.owner, self.other])
        await self.db.commit()
        self.owner_ids = [self.owner.id, self.other.id]
        self.audits: list[dict[str, Any]] = []
        self.patches = [
            patch.object(workflows_api, "publish_event"),
            patch.object(workflows_api, "audit", lambda **kw: self.audits.append(kw)),
            patch.object(folders_api, "audit", lambda **kw: self.audits.append(kw)),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self) -> None:
        for p in self.patches:
            p.stop()
        await self.db.close()
        async with AsyncSession(self.engine) as db:
            owned = select(Workflow.id).where(Workflow.owner_id.in_(self.owner_ids))
            for statement in (
                delete(ActiveWorkflowExecution).where(
                    ActiveWorkflowExecution.workflow_id.in_(owned)
                ),
                delete(Dashboard).where(Dashboard.owner_id.in_(self.owner_ids)),
                delete(Workflow).where(Workflow.owner_id.in_(self.owner_ids)),
                delete(Folder).where(Folder.owner_id.in_(self.owner_ids)),
                delete(User).where(User.id.in_(self.owner_ids)),
            ):
                await db.execute(statement)
            await db.commit()
        await self.engine.dispose()

    async def folder(
        self, name: str, *, parent: Folder | None = None, owner: User | None = None
    ) -> Folder:
        row = Folder(
            name=name,
            owner_id=(owner or self.owner).id,
            parent_id=parent.id if parent else None,
        )
        self.db.add(row)
        await self.db.commit()
        return row

    async def workflow(
        self,
        name: str,
        *,
        folder: Folder | None = None,
        owner: User | None = None,
        **values: Any,
    ) -> Workflow:
        row = Workflow(
            id=uuid.uuid4(),
            name=name,
            owner_id=(owner or self.owner).id,
            folder_id=folder.id if folder else None,
            nodes=values.pop("nodes", NODES),
            edges=[],
            **values,
        )
        self.db.add(row)
        await self.db.commit()
        return row

    async def shared(self, name: str, *, folder: Folder | None = None) -> Workflow:
        """The other user's workflow, shared with the owner and filed in the owner's folder."""
        row = await self.workflow(name, owner=self.other)
        self.db.add(
            WorkflowShare(
                workflow_id=row.id, user_id=self.owner.id, folder_id=folder.id if folder else None
            )
        )
        await self.db.commit()
        return row

    async def call(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        return await call_folder_tool(self.db, self.owner, name, args)

    async def names(self, model: type[Workflow] | type[Folder]) -> set[str]:
        """What another session finds in the database."""
        async with AsyncSession(self.engine) as db:
            rows = await db.execute(select(model.name).where(model.owner_id.in_(self.owner_ids)))
            return set(rows.scalars())

    async def folder_of(self, workflow: Workflow) -> uuid.UUID | None:
        async with AsyncSession(self.engine) as db:
            return await db.scalar(select(Workflow.folder_id).where(Workflow.id == workflow.id))

    def turn(
        self,
        *,
        user: User | None = None,
        asked: AskedReply | None = None,
        request: BuildRequest | None = None,
        offer: bool = True,
    ) -> chat_build.ChatBuildSession:
        user = user or self.owner
        return chat_build.ChatBuildSession(
            db=self.db,
            user=user,
            request=request or BuildRequest(),
            selected_credential=SimpleNamespace(id=uuid.uuid4(), owner_id=user.id, type="openai"),
            model="gpt-5.5",
            credential_mode=CredentialPromptMode.ASK_AND_CREATE,
            public_base_url="http://localhost",
            cancel_event=None,
            llm_session_id=str(uuid.uuid4()),
            conversation_id=uuid.uuid4(),
            asked=asked,
            offer_cleanup=offer,
        )
