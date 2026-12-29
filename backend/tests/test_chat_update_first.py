"""Chat changes what it already made: no second workflow and no second file with the same name."""

import json
import tempfile
import unittest
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import chat_build
from app.config import settings
from app.db.models import (
    FileAccessToken,
    FileTeamShare,
    GeneratedFile,
    Team,
    TeamMember,
    User,
    Workflow,
    WorkflowShare,
    WorkflowVersion,
)
from app.db.session import SessionLocal
from app.services.chat_build_mode import BuildRequest
from app.services.credential_catalog import CredentialPromptMode
from app.services.file_origin import CHAT_CONVERSATION_KEY, SESSION_KEY
from app.services.file_sandbox import tools
from app.services.file_sandbox.executor import SandboxOutcome
from app.services.file_sandbox.tools import FileToolbox, store_outputs
from app.services.file_sandbox.workspace import CollectedFile, FileWorkspace

DSL = {
    "name": "Lead intake",
    "description": "Saves website leads",
    "nodes": [
        {
            "id": "start",
            "type": "textInput",
            "position": {"x": 0, "y": 0},
            "data": {"label": "start", "inputFields": [{"key": "text"}]},
        }
    ],
    "edges": [],
}


class UpdateFirstWorkflowTests(unittest.IsolatedAsyncioTestCase):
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
        await self.db.flush()
        self.owner_ids = [self.owner.id, self.other.id]
        await self.db.commit()
        self.patches = [
            patch.object(chat_build, "announce_workflow_saved", AsyncMock()),
            patch.object(chat_build, "audit"),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self) -> None:
        for p in self.patches:
            p.stop()
        await self.db.rollback()
        ids = select(Workflow.id).where(Workflow.owner_id.in_(self.owner_ids))
        for model in (WorkflowVersion, WorkflowShare):
            await self.db.execute(delete(model).where(model.workflow_id.in_(ids)))
        await self.db.execute(delete(Workflow).where(Workflow.owner_id.in_(self.owner_ids)))
        await self.db.execute(delete(User).where(User.id.in_(self.owner_ids)))
        await self.db.commit()
        await self.db.close()
        await self.engine.dispose()

    async def _workflow(self, name: str, *, owner: User | None = None, **values: Any) -> Workflow:
        workflow = Workflow(
            id=uuid.uuid4(),
            name=name,
            owner_id=(owner or self.owner).id,
            nodes=[],
            edges=[],
            **values,
        )
        self.db.add(workflow)
        await self.db.commit()
        return workflow

    def _turn(self, *saved: Workflow) -> chat_build.ChatBuildSession:
        return chat_build.ChatBuildSession(
            db=self.db,
            user=self.owner,
            request=BuildRequest(),
            selected_credential=SimpleNamespace(
                id=uuid.uuid4(), owner_id=self.owner.id, type="openai"
            ),
            model="gpt-5.5",
            credential_mode=CredentialPromptMode.ASK_AND_CREATE,
            public_base_url="http://localhost",
            cancel_event=None,
            llm_session_id="conv-1",
            saved_workflow_ids=[str(workflow.id) for workflow in saved],
        )

    async def _count(self) -> int:
        rows = await self.db.execute(select(Workflow.id).where(Workflow.owner_id == self.owner.id))
        return len(rows.all())

    async def test_a_follow_up_without_an_id_is_pointed_to_the_existing_workflow(self) -> None:
        first = await self._workflow("Contact form")
        turn = self._turn(first)

        outcome = await turn.call("save_workflow", {"workflow": DSL})

        result = json.loads(outcome.result)
        self.assertEqual(result["status"], "existing_workflow")
        self.assertEqual(result["workflows"][0]["workflow_id"], str(first.id))
        self.assertEqual(result["workflows"][0]["found_in"], "this conversation")
        self.assertEqual(await self._count(), 1)
        self.assertIsNone(turn.progress.workflow_id)

        saved = await turn.call("save_workflow", {"workflow": DSL, "workflow_id": str(first.id)})

        self.assertEqual(json.loads(saved.result)["status"], "saved")
        self.assertEqual(await self._count(), 1)

    async def test_the_same_name_from_another_conversation_is_found(self) -> None:
        earlier = await self._workflow("  lead   INTAKE ")

        outcome = await self._turn().call("save_workflow", {"workflow": DSL})

        matches = json.loads(outcome.result)["workflows"]
        self.assertEqual([m["workflow_id"] for m in matches], [str(earlier.id)])
        self.assertIn("same name", matches[0]["found_in"])
        self.assertEqual(await self._count(), 1)

    async def test_a_separate_workflow_is_still_possible(self) -> None:
        first = await self._workflow("Lead intake")

        outcome = await self._turn(first).call(
            "save_workflow", {"workflow": DSL, "separate_workflow": True}
        )

        self.assertEqual(json.loads(outcome.result)["status"], "created")
        self.assertEqual(await self._count(), 2)

    async def test_other_peoples_trashed_widget_and_deleted_workflows_do_not_count(self) -> None:
        await self._workflow("Lead intake", owner=self.other)
        await self._workflow("Lead intake", kind="dashboard_widget")
        read_only = await self._workflow("Shared", owner=self.other)
        self.db.add(
            WorkflowShare(workflow_id=read_only.id, user_id=self.owner.id, permission="read")
        )
        await self.db.commit()
        gone = SimpleNamespace(id=uuid.uuid4())

        outcome = await self._turn(read_only, gone).call("save_workflow", {"workflow": DSL})

        self.assertEqual(json.loads(outcome.result)["status"], "created")

    async def test_two_saves_in_one_turn_change_one_workflow(self) -> None:
        turn = self._turn()
        await turn.call("save_workflow", {"workflow": DSL})
        again = await turn.call("save_workflow", {"workflow": {**DSL, "name": "Lead form"}})
        self.assertEqual(json.loads(again.result)["status"], "saved")
        self.assertEqual(await self._count(), 1)


class SameNameFileTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            with SessionLocal() as db:
                db.execute(text("SELECT 1"))
        except Exception:
            self.skipTest("PostgreSQL database is not reachable")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "drive"
        storage = patch.object(settings, "file_storage_dir", str(self.root))
        storage.start()
        self.addCleanup(storage.stop)
        self.conversation_id = uuid.uuid4()
        with SessionLocal() as db:
            users = [
                User(email=f"f-{uuid.uuid4()}@example.com", hashed_password="x", name="F")
                for _ in range(2)
            ]
            db.add_all(users)
            db.commit()
            self.owner_id, self.other_id = (user.id for user in users)
        self.addCleanup(self._remove)

    def _remove(self) -> None:
        ids = [self.owner_id, self.other_id]
        with SessionLocal() as db:
            db.execute(delete(GeneratedFile).where(GeneratedFile.owner_id.in_(ids)))
            db.execute(delete(User).where(User.id.in_(ids)))
            db.commit()

    def _store(
        self, *contents: bytes, name: str = "report.pdf", **values: Any
    ) -> list[dict[str, Any]]:
        stored, rejected = store_outputs(
            [CollectedFile(name=name, data=data, mime="application/pdf") for data in contents],
            owner_id=values.pop("owner_id", self.owner_id),
            workflow_id=None,
            source_label="Chat",
            **{"conversation_id": self.conversation_id, **values},
        )
        self.assertEqual(rejected, [])
        return stored

    def _content(self, file_id: str) -> bytes:
        with SessionLocal() as db:
            row = db.get(GeneratedFile, uuid.UUID(file_id))
            return (self.root / row.storage_path).read_bytes()

    def test_the_new_version_keeps_the_file_and_its_link(self) -> None:
        first = self._store(b"one")[0]
        with SessionLocal() as db:
            row = db.get(GeneratedFile, uuid.UUID(first["id"]))
            self.assertEqual(row.metadata_json, {CHAT_CONVERSATION_KEY: str(self.conversation_id)})
            token = db.execute(
                select(FileAccessToken.token).where(FileAccessToken.file_id == row.id)
            ).scalar_one()
            # The database dates the first version and Python the next, and the two clocks can
            # differ by more than the time between them.
            saved_at = row.created_at - timedelta(hours=1)
            row.created_at = saved_at
            db.commit()

        second = self._store(b"two, longer")[0]

        self.assertEqual(second["id"], first["id"])
        self.assertTrue(second["replaced"])
        self.assertNotIn("replaced", first)
        self.assertEqual(self._content(first["id"]), b"two, longer")
        with SessionLocal() as db:
            rows = db.execute(
                select(GeneratedFile).where(GeneratedFile.owner_id == self.owner_id)
            ).scalars()
            (row,) = rows
            self.assertEqual(row.size_bytes, 11)
            self.assertGreater(row.created_at, saved_at)
            self.assertEqual([t.token for t in row.access_tokens], [token])
            folder = (self.root / row.storage_path).parent
        self.assertEqual(
            {path.name for path in folder.iterdir()}, {"report.pdf", f".{first['id']}.previous"}
        )

    def test_only_this_conversations_own_files_are_replaced(self) -> None:
        first = self._store(b"one")[0]
        others = [
            self._store(b"x", conversation_id=uuid.uuid4())[0],
            self._store(b"x", owner_id=self.other_id)[0],
            self._store(b"x", name="report-2.pdf")[0],
            self._store(b"x", conversation_id=None)[0],
        ]
        self.assertEqual(len({first["id"], *(item["id"] for item in others)}), 5)
        self.assertEqual(self._content(first["id"]), b"one")
        # A run's output and an upload carry no Chat stamp, whatever their name.
        with SessionLocal() as db:
            row = db.get(GeneratedFile, uuid.UUID(first["id"]))
            row.metadata_json = {SESSION_KEY: str(self.conversation_id)}
            db.commit()
        self.assertNotIn("replaced", self._store(b"new")[0])
        self.assertEqual(self._content(first["id"]), b"one")

    def test_two_outputs_of_one_call_stay_two_files(self) -> None:
        first, second = self._store(b"a", b"b")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual((self._content(first["id"]), self._content(second["id"])), (b"a", b"b"))

    def test_files_a_browser_saved_never_replace_each_other(self) -> None:
        first = self._store(b"one", replace=False)[0]
        second = self._store(b"two", replace=False)[0]
        self.assertNotIn("replaced", second)
        self.assertEqual(
            (self._content(first["id"]), self._content(second["id"])), (b"one", b"two")
        )

    def test_a_file_starts_shared_only_with_a_team_its_owner_is_on(self) -> None:
        with SessionLocal() as db:
            teams = [Team(name=name, creator_id=self.other_id) for name in ("Own", "Foreign")]
            db.add_all(teams)
            db.flush()
            own_id, foreign_id = (team.id for team in teams)
            db.add(TeamMember(team_id=own_id, user_id=self.owner_id))
            db.commit()

        shared = self._store(b"one", replace=False, team_id=own_id)[0]
        kept = [
            self._store(b"two", replace=False, team_id=foreign_id)[0],
            self._store(b"three", replace=False)[0],
        ]

        self.assertTrue(shared["shared_with_team"])
        self.assertTrue(all("shared_with_team" not in entry for entry in kept))
        with SessionLocal() as db:
            ids = [uuid.UUID(entry["id"]) for entry in (shared, *kept)]
            rows = db.execute(
                select(FileTeamShare.file_id, FileTeamShare.team_id).where(
                    FileTeamShare.file_id.in_(ids)
                )
            ).all()
        self.assertEqual([tuple(row) for row in rows], [(ids[0], own_id)])

    def test_a_failed_write_keeps_the_old_version(self) -> None:
        first = self._store(b"one")[0]
        with (
            patch("app.services.file_storage.os.replace", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            self._store(b"two")
        self.assertEqual(self._content(first["id"]), b"one")
        with patch.object(settings, "file_max_size_mb", 0):
            _, rejected = store_outputs(
                [CollectedFile(name="report.pdf", data=b"big", mime="application/pdf")],
                owner_id=self.owner_id,
                workflow_id=None,
                source_label="Chat",
                conversation_id=self.conversation_id,
            )
        self.assertIn("size limit", rejected[0])
        self.assertEqual(self._content(first["id"]), b"one")

    def test_the_next_read_opens_the_new_content(self) -> None:
        workspace = FileWorkspace(Path(self.tmp.name) / "ws", owner_id=self.owner_id)
        toolbox = FileToolbox(
            workspace,
            self.owner_id,
            source_label="Chat",
            include_create=True,
            conversation_id=self.conversation_id,
        )
        contents = iter([b"one", b"two"])

        def sandbox(space: FileWorkspace, payload: dict[str, Any]) -> SandboxOutcome:
            if payload["mode"] == "create":
                (space.out_dir / payload["spec"]["filename"]).write_bytes(next(contents))
                return SandboxOutcome(success=True, result={})
            entry = next(iter(space.inputs()))
            copy = space.in_dir / uuid.UUID(entry["id"]).hex / entry["name"]
            return SandboxOutcome(success=True, result={"read": copy.read_bytes().decode()})

        create = {"format": "pdf", "filename": "report", "content": "x"}
        with patch.object(tools, "run_in_sandbox", side_effect=sandbox):
            made = toolbox.call("create_file", create)
            before = toolbox.call("inspect_file", {"file": "report.pdf"})
            again = toolbox.call("create_file", create)
            after = toolbox.call("inspect_file", {"file": "report.pdf"})

        self.assertEqual(made["file"]["id"], again["file"]["id"])
        self.assertEqual((before["summary"]["read"], after["summary"]["read"]), ("one", "two"))


if __name__ == "__main__":
    unittest.main()
