"""Which file a share link means: answered only to a user who reaches the file themselves.

A share link opens a file's bytes for anyone who holds it. It must not also tell its holder whose
file it is or give them the file's id, and looking a file up must not use up the link.
"""

import unittest
import uuid
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import files as files_api
from app.api.deps import get_current_user
from app.config import settings
from app.db.models import FileAccessToken, FileTeamShare, GeneratedFile, Team, TeamMember, User
from app.db.session import get_db
from app.main import app
from app.models.schemas import GeneratedFileResponse
from app.services.file_storage import create_access_token


class LinkedFileLookupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        base_url = patch.object(files_api, "build_public_base_url", return_value="http://heym.test")
        base_url.start()
        self.addCleanup(base_url.stop)
        self.owner, self.member, self.stranger = (
            User(email=f"{role}-{uuid.uuid4()}@example.com", hashed_password="x", name=role)
            for role in ("owner", "member", "stranger")
        )
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            db.add_all([self.owner, self.member, self.stranger])
            await db.flush()
            self.team = Team(name="Contracts", creator_id=self.owner.id)
            self.file = GeneratedFile(
                owner_id=self.owner.id,
                filename="offer.docx",
                storage_path=f"{uuid.uuid4()}/offer.docx",
                mime_type="application/octet-stream",
                size_bytes=3,
            )
            db.add_all([self.team, self.file])
            await db.flush()
            db.add_all(
                TeamMember(team_id=self.team.id, user_id=user.id)
                for user in (self.owner, self.member)
            )
            # A link that opens the file once: the lookup must leave that one time alone.
            link = await create_access_token(
                db, file_id=self.file.id, created_by_id=self.owner.id, max_downloads=1
            )
            self.token = link.token
            await db.commit()

    async def asyncTearDown(self) -> None:
        users = [self.owner.id, self.member.id, self.stranger.id]
        async with AsyncSession(self.engine) as db:
            await db.execute(delete(GeneratedFile).where(GeneratedFile.id == self.file.id))
            await db.execute(delete(TeamMember).where(TeamMember.team_id == self.team.id))
            await db.execute(delete(Team).where(Team.id == self.team.id))
            await db.execute(delete(User).where(User.id.in_(users)))
            await db.commit()
        await self.engine.dispose()

    async def _lookup(self, user: User, token: str | None = None) -> GeneratedFileResponse:
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            return await files_api.get_linked_file_metadata(
                token or self.token, request=None, user=user, db=db
            )

    async def _refusal(self, user: User, token: str | None = None) -> tuple[int, str]:
        with self.assertRaises(HTTPException) as refused:
            await self._lookup(user, token)
        return refused.exception.status_code, str(refused.exception.detail)

    async def test_the_owner_learns_which_file_it_is_without_using_the_link(self) -> None:
        found = await self._lookup(self.owner)
        self.assertEqual((found.id, found.filename), (self.file.id, "offer.docx"))
        self.assertFalse(found.is_shared)
        async with AsyncSession(self.engine) as db:
            count = await db.scalar(
                select(FileAccessToken.download_count).where(FileAccessToken.token == self.token)
            )
        self.assertEqual(count, 0)

    async def test_a_team_member_is_answered_only_while_the_file_is_shared(self) -> None:
        unknown = await self._refusal(self.owner, "x" * 43)
        self.assertEqual(await self._refusal(self.member), unknown)
        async with AsyncSession(self.engine) as db:
            db.add(FileTeamShare(file_id=self.file.id, team_id=self.team.id))
            await db.commit()
        found = await self._lookup(self.member)
        self.assertEqual((found.id, found.is_shared), (self.file.id, True))
        self.assertIsNone(found.previous)

    async def test_holding_the_link_gives_a_stranger_nothing(self) -> None:
        refusal = await self._refusal(self.stranger)
        self.assertEqual(refusal, (404, "File not found"))
        self.assertEqual(refusal, await self._refusal(self.stranger, "x" * 43))


class LinkedFileRouteTests(unittest.TestCase):
    """The route is reached, and only with a sign-in and the link in its header."""

    def test_the_lookup_needs_a_sign_in(self) -> None:
        answer = TestClient(app).get("/api/files/linked", headers={"X-File-Link": "x" * 43})
        self.assertEqual(answer.status_code, 401)

    def test_a_link_in_the_address_is_not_read(self) -> None:
        app.dependency_overrides[get_current_user] = lambda: User(id=uuid.uuid4())
        app.dependency_overrides[get_db] = lambda: None
        self.addCleanup(app.dependency_overrides.clear)
        answer = TestClient(app).get(f"/api/files/linked?token={'x' * 43}&X-File-Link={'x' * 43}")
        self.assertEqual(answer.status_code, 422)
        self.assertEqual(answer.json()["detail"][0]["loc"], ["header", "X-File-Link"])


if __name__ == "__main__":
    unittest.main()
