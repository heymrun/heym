"""A shared conversation opens for its team's members and nobody else."""

import unittest
import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.db.models import DashboardConversation, Team, TeamMember, User
from app.services.chat_access import SPACE_CONVERSATION_SOURCE, conversation_access_clause


class ConversationAccessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.db = AsyncSession(self.engine, expire_on_commit=False)
        self.owner, self.member, self.outsider = (
            User(email=f"{name}-{uuid.uuid4()}@example.com", hashed_password="x", name=name)
            for name in ("Owner", "Member", "Outsider")
        )
        self.db.add_all([self.owner, self.member, self.outsider])
        await self.db.flush()
        self.team = Team(name="Sales", creator_id=self.owner.id)
        self.db.add(self.team)
        await self.db.flush()
        self.db.add_all(
            [
                TeamMember(team_id=self.team.id, user_id=self.owner.id),
                TeamMember(team_id=self.team.id, user_id=self.member.id),
            ]
        )
        self.shared = DashboardConversation(
            user_id=self.owner.id, source=SPACE_CONVERSATION_SOURCE, team_id=self.team.id
        )
        self.solo = DashboardConversation(user_id=self.owner.id, source="chat")
        self.db.add_all([self.shared, self.solo])
        await self.db.commit()

    async def asyncTearDown(self) -> None:
        await self.db.execute(
            DashboardConversation.__table__.delete().where(
                DashboardConversation.user_id == self.owner.id
            )
        )
        await self.db.delete(self.team)
        for user in (self.owner, self.member, self.outsider):
            await self.db.delete(user)
        await self.db.commit()
        await self.db.close()
        await self.engine.dispose()

    async def _visible(self, user: User) -> set[uuid.UUID]:
        rows = await self.db.execute(
            select(DashboardConversation.id).where(
                DashboardConversation.id.in_([self.shared.id, self.solo.id]),
                conversation_access_clause(user.id),
            )
        )
        return set(rows.scalars())

    async def test_owner_sees_both(self) -> None:
        self.assertEqual(await self._visible(self.owner), {self.shared.id, self.solo.id})

    async def test_team_member_sees_only_the_shared_one(self) -> None:
        self.assertEqual(await self._visible(self.member), {self.shared.id})

    async def test_outsider_sees_nothing(self) -> None:
        self.assertEqual(await self._visible(self.outsider), set())

    async def test_a_member_removed_from_the_team_loses_access(self) -> None:
        row = await self.db.execute(select(TeamMember).where(TeamMember.user_id == self.member.id))
        await self.db.delete(row.scalar_one())
        await self.db.commit()
        self.assertEqual(await self._visible(self.member), set())
