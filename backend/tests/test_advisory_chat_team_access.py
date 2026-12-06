"""A team conversation: members chat in it, only the owner manages it, outsiders get 404."""

import unittest
import uuid

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import chats
from app.config import settings
from app.db.models import DashboardConversation, Team, TeamMember, User
from app.models.chat_schemas import ConversationCreate, ConversationUpdate


class TeamConversationAccessTests(unittest.IsolatedAsyncioTestCase):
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
        await self.db.commit()
        created = await chats.create_conversation(
            ConversationCreate(
                title="Sales", source="space", team_id=self.team.id, instructions="Be brief."
            ),
            self.owner,
            self.db,
        )
        self.conversation_id = created.id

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

    async def _row(self) -> DashboardConversation:
        row = await self.db.get(DashboardConversation, self.conversation_id)
        await self.db.refresh(row)
        return row

    async def test_create_keeps_team_source_and_instructions(self) -> None:
        row = await self._row()
        self.assertEqual(
            (row.source, row.team_id, row.instructions), ("space", self.team.id, "Be brief.")
        )

    async def test_creator_must_belong_to_the_team(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            await chats.create_conversation(
                ConversationCreate(source="space", team_id=self.team.id), self.outsider, self.db
            )
        self.assertEqual(raised.exception.status_code, 403)

    async def test_team_fields_need_the_space_source(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            await chats.create_conversation(
                ConversationCreate(team_id=self.team.id), self.owner, self.db
            )
        self.assertEqual(raised.exception.status_code, 422)

    async def test_member_reads_the_detail_outsider_gets_404(self) -> None:
        detail = await chats.get_conversation(self.conversation_id, self.member, self.db)
        self.assertEqual(detail.team_id, self.team.id)
        with self.assertRaises(HTTPException) as raised:
            await chats.get_conversation(self.conversation_id, self.outsider, self.db)
        self.assertEqual(raised.exception.status_code, 404)

    async def test_member_cannot_move_pin_or_delete(self) -> None:
        for call in (
            chats.update_conversation(
                self.conversation_id, ConversationUpdate(team_id=self.team.id), self.member, self.db
            ),
            chats.update_conversation(
                self.conversation_id, ConversationUpdate(is_pinned=True), self.member, self.db
            ),
            chats.delete_conversation(self.conversation_id, self.member, self.db),
        ):
            with self.assertRaises(HTTPException) as raised:
                await call
            self.assertEqual(raised.exception.status_code, 404)

    async def test_member_changes_title_and_instructions(self) -> None:
        await chats.update_conversation(
            self.conversation_id,
            ConversationUpdate(title="Sales EU", instructions="New."),
            self.member,
            self.db,
        )
        row = await self._row()
        self.assertEqual((row.title, row.instructions), ("Sales EU", "New."))

    async def test_outsider_cannot_change_anything(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            await chats.update_conversation(
                self.conversation_id, ConversationUpdate(title="x"), self.outsider, self.db
            )
        self.assertEqual(raised.exception.status_code, 404)

    async def test_space_conversations_stay_out_of_the_chat_list(self) -> None:
        listed = await chats.list_conversations(self.owner, self.db)
        self.assertNotIn(self.conversation_id, [c.id for c in listed.conversations])

    async def test_clear_all_keeps_space_conversations(self) -> None:
        await chats.clear_conversations(self.owner, self.db)
        rows = await self.db.execute(
            select(DashboardConversation.id).where(DashboardConversation.id == self.conversation_id)
        )
        self.assertIsNotNone(rows.scalar_one_or_none())
