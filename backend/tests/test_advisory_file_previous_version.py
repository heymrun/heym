"""The one earlier version of a file that Chat wrote again: kept, restored, owner only.

A team share covers what a file says now. What its owner took out before must not reach the
team, neither as bytes nor as a hint that something was there.
"""

import asyncio
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import files as files_api
from app.api.chat_files import ChatFileTools
from app.config import settings
from app.db.models import FileTeamShare, GeneratedFile, Team, TeamMember, User
from app.db.session import SessionLocal
from app.models.schemas import GeneratedFileResponse, RestorePreviousFileRequest
from app.services.file_sandbox.manifest import resolve_files
from app.services.file_sandbox.tools import store_outputs
from app.services.file_sandbox.workspace import CollectedFile, FileWorkspace
from app.services.file_storage import previous_file_path


class PreviousVersionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "drive"
        for patcher in (
            patch.object(settings, "file_storage_dir", str(self.root)),
            patch.object(files_api, "build_public_base_url", return_value="http://heym.test"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        audit = patch.object(files_api, "audit")
        self.audit = audit.start()
        self.addCleanup(audit.stop)
        self.conversation_id = uuid.uuid4()
        self.owner, self.member = (
            User(email=f"{role}-{uuid.uuid4()}@example.com", hashed_password="x", name=role)
            for role in ("owner", "member")
        )
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            db.add_all([self.owner, self.member])
            await db.flush()
            self.team = Team(name="Contracts", creator_id=self.owner.id)
            db.add(self.team)
            await db.flush()
            db.add_all(
                TeamMember(team_id=self.team.id, user_id=user.id)
                for user in (self.owner, self.member)
            )
            await db.commit()

    async def asyncTearDown(self) -> None:
        async with AsyncSession(self.engine) as db:
            await db.execute(delete(GeneratedFile).where(GeneratedFile.owner_id == self.owner.id))
            await db.execute(delete(TeamMember).where(TeamMember.team_id == self.team.id))
            await db.execute(delete(Team).where(Team.id == self.team.id))
            await db.execute(delete(User).where(User.id.in_([self.owner.id, self.member.id])))
            await db.commit()
        await self.engine.dispose()

    def _write(self, content: bytes, made: set[uuid.UUID] | None = None) -> uuid.UUID:
        stored, rejected = store_outputs(
            [CollectedFile(name="report.md", data=content, mime="text/markdown")],
            owner_id=self.owner.id,
            workflow_id=None,
            source_label="Chat",
            conversation_id=self.conversation_id,
            made=made,
        )
        self.assertEqual(rejected, [])
        return uuid.UUID(stored[0]["id"])

    async def _share(self, file_id: uuid.UUID) -> None:
        async with AsyncSession(self.engine) as db:
            db.add(FileTeamShare(file_id=file_id, team_id=self.team.id))
            await db.commit()

    async def _metadata(self, file_id: uuid.UUID, user: User) -> GeneratedFileResponse:
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            return await files_api.get_file_metadata(file_id, request=None, user=user, db=db)

    async def _restore(
        self, file_id: uuid.UUID, restored: bool, user: User | None = None
    ) -> GeneratedFileResponse:
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            return await files_api.restore_previous_version(
                file_id,
                RestorePreviousFileRequest(restored=restored),
                request=None,
                user=user or self.owner,
                db=db,
            )

    def _bytes(self, file_id: uuid.UUID) -> tuple[bytes, bytes | None]:
        with SessionLocal() as db:
            row = db.get(GeneratedFile, file_id)
            current, previous = self.root / row.storage_path, previous_file_path(row)
        return current.read_bytes(), previous.read_bytes() if previous.exists() else None

    async def test_a_first_version_has_nothing_to_go_back_to(self) -> None:
        file_id = self._write(b"one")
        self.assertIsNone((await self._metadata(file_id, self.owner)).previous)
        with self.assertRaises(HTTPException) as refused:
            await self._restore(file_id, True)
        self.assertEqual(refused.exception.status_code, 409)

    async def test_back_and_forth_between_two_versions(self) -> None:
        file_id = self._write(b"one")
        first = await self._metadata(file_id, self.owner)
        self._write(b"two, longer")
        second = await self._metadata(file_id, self.owner)
        self.assertEqual(self._bytes(file_id), (b"two, longer", b"one"))
        self.assertEqual(second.previous.saved_at, first.created_at)
        self.assertEqual((second.previous.size_bytes, second.previous.restored), (3, False))

        back = await self._restore(file_id, True)
        self.assertEqual(self._bytes(file_id), (b"one", b"two, longer"))
        self.assertEqual((back.size_bytes, back.previous.size_bytes), (3, 11))
        self.assertTrue(back.previous.restored)
        self.assertGreater(back.created_at, second.created_at)

        again = await self._restore(file_id, True)
        self.assertEqual(self._bytes(file_id), (b"one", b"two, longer"), "a double click")
        self.assertEqual(again.created_at, back.created_at)

        await self._restore(file_id, False)
        self.assertEqual(self._bytes(file_id), (b"two, longer", b"one"))
        self.assertEqual(
            [call.kwargs["restored"] for call in self.audit.call_args_list], [True, False]
        )

    async def test_two_requests_at_once_go_back_once(self) -> None:
        file_id = self._write(b"one")
        self._write(b"two")
        await asyncio.gather(*(self._restore(file_id, True) for _ in range(4)))
        self.assertEqual(self._bytes(file_id), (b"one", b"two"))

    async def test_only_one_earlier_version_is_kept(self) -> None:
        file_id = self._write(b"one")
        self._write(b"two")
        self._write(b"three")
        self.assertEqual(self._bytes(file_id), (b"three", b"two"))
        await self._restore(file_id, True)
        self._write(b"four")
        self.assertEqual(self._bytes(file_id), (b"four", b"two"))
        self.assertFalse((await self._metadata(file_id, self.owner)).previous.restored)

    async def test_drafts_of_one_turn_do_not_replace_the_version_the_user_saw(self) -> None:
        turn: set[uuid.UUID] = set()
        file_id = self._write(b"draft", turn)
        self._write(b"one", turn)
        self.assertIsNone((await self._metadata(file_id, self.owner)).previous)
        turn = set()
        self._write(b"second draft", turn)
        self._write(b"two", turn)
        self.assertEqual(self._bytes(file_id), (b"two", b"one"))

    async def test_the_same_content_again_keeps_the_earlier_version(self) -> None:
        file_id = self._write(b"one")
        self._write(b"two")
        self._write(b"two")
        self.assertEqual(self._bytes(file_id), (b"two", b"one"))

    async def test_a_team_member_never_reaches_the_earlier_version(self) -> None:
        file_id = self._write(b"with a private note")
        self._write(b"clean")
        await self._share(file_id)

        self.assertIsNone((await self._metadata(file_id, self.member)).previous)
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            listed = await files_api.list_files(
                request=None, user=self.member, db=db, limit=50, offset=0
            )
            self.assertEqual([(f.id, f.previous) for f in listed.files], [(file_id, None)])
            with self.assertRaises(HTTPException) as refused:
                await files_api.download_previous_version(file_id, user=self.member, db=db)
            self.assertEqual(refused.exception.status_code, 404)
        for restored in (True, False):
            with self.assertRaises(HTTPException) as refused:
                await self._restore(file_id, restored, self.member)
            self.assertEqual(refused.exception.status_code, 404)
        self.assertEqual(self._bytes(file_id), (b"clean", b"with a private note"))

        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            answer = await files_api.download_previous_version(file_id, user=self.owner, db=db)
        self.assertEqual(Path(answer.path).read_bytes(), b"with a private note")

    async def test_deleting_a_file_deletes_its_earlier_version(self) -> None:
        file_id = self._write(b"one")
        self._write(b"two")
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            await files_api.delete_file_endpoint(file_id, user=self.owner, db=db)
        self.assertEqual([path for path in self.root.rglob("*") if path.is_file()], [])

    async def test_a_missing_earlier_version_leaves_the_file_as_it_is(self) -> None:
        file_id = self._write(b"one")
        self._write(b"two")
        with SessionLocal() as db:
            previous_file_path(db.get(GeneratedFile, file_id)).unlink()
        with self.assertRaises(HTTPException) as refused:
            await self._restore(file_id, True)
        self.assertEqual(refused.exception.status_code, 409)
        self.assertEqual(self._bytes(file_id), (b"two", None))
        self.assertFalse((await self._metadata(file_id, self.owner)).previous.restored)

    async def test_the_model_hears_about_it_and_reads_the_file_again(self) -> None:
        file_id = self._write(b"one")
        self._write(b"two")
        chat = ChatFileTools(user=self.owner, conversation_id=self.conversation_id)
        self.assertEqual(chat.restored_block(), "")
        workspace = FileWorkspace(self.root.parent / "workspace", owner_id=self.owner.id)
        workspace.ensure()
        with SessionLocal() as db:
            refs = resolve_files(db, self.owner.id, [str(file_id)])
        workspace.add_inputs(refs)
        self.assertEqual(workspace.outdated(refs), set())

        await self._restore(file_id, True)

        self.assertIn(f'"report.md" (id {file_id})', chat.restored_block())
        other = ChatFileTools(user=self.owner, conversation_id=uuid.uuid4())
        self.assertEqual(other.restored_block(), "")
        with SessionLocal() as db:
            refs = resolve_files(db, self.owner.id, [str(file_id)])
        self.assertEqual(workspace.outdated(refs), {file_id})

    async def test_metadata_of_other_code_survives(self) -> None:
        file_id = self._write(b"one")
        self._write(b"two")
        async with AsyncSession(self.engine) as db:
            kept = (
                await db.execute(
                    select(GeneratedFile.metadata_json).where(GeneratedFile.id == file_id)
                )
            ).scalar_one()
        self.assertEqual(kept["chat_conversation_id"], str(self.conversation_id))


if __name__ == "__main__":
    unittest.main()
