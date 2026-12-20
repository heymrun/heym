"""A fork copies the conversation through one message and leaves the original as it was."""

import unittest
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import chats
from app.config import settings
from app.db.models import DashboardConversation, DashboardMessage, Team, TeamMember, User
from app.models.chat_schemas import ConversationFork
from app.services.chat_message_edit import messages_from_edit


class ForkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.db = AsyncSession(self.engine, expire_on_commit=False)
        self.owner = User(email=f"o-{uuid.uuid4()}@example.com", hashed_password="x", name="O")
        self.member = User(email=f"m-{uuid.uuid4()}@example.com", hashed_password="x", name="M")
        self.db.add_all([self.owner, self.member])
        await self.db.flush()
        self.team = Team(name="Sales", creator_id=self.owner.id)
        self.db.add(self.team)
        await self.db.flush()
        self.db.add(TeamMember(team_id=self.team.id, user_id=self.member.id))
        self.conversation = DashboardConversation(
            user_id=self.owner.id,
            title="Sales",
            source="space",
            team_id=self.team.id,
            instructions="Space rules",
        )
        self.db.add(self.conversation)
        await self.db.flush()
        start = datetime.now(timezone.utc) - timedelta(minutes=10)
        self.messages = [
            DashboardMessage(
                id=uuid.uuid4(),
                conversation_id=self.conversation.id,
                role=role,
                content=content,
                created_at=start + timedelta(minutes=index),
                author_user_id=author,
            )
            for index, (role, content, author) in enumerate(
                [
                    ("user", "First", self.owner.id),
                    ("assistant", "Answer one", None),
                    ("user", "Second", self.member.id),
                    ("assistant", "Answer two", None),
                ]
            )
        ]
        self.db.add_all(self.messages)
        await self.db.commit()

    async def asyncTearDown(self) -> None:
        await self.db.execute(
            DashboardConversation.__table__.delete().where(
                DashboardConversation.user_id == self.owner.id
            )
        )
        await self.db.delete(self.team)
        await self.db.delete(self.owner)
        await self.db.delete(self.member)
        await self.db.commit()
        await self.db.close()
        await self.engine.dispose()

    async def test_member_forks_through_their_message(self) -> None:
        result = await chats.fork_conversation(
            self.conversation.id,
            ConversationFork(through_message_id=self.messages[2].id),
            self.member,
            self.db,
        )
        fork = await self.db.get(DashboardConversation, result.conversation.id)
        self.assertEqual(
            (fork.user_id, fork.team_id, fork.source, fork.instructions, fork.title),
            (self.owner.id, self.team.id, "space", "Space rules", "Sales"),
        )
        copied = (
            (
                await self.db.execute(
                    select(DashboardMessage)
                    .where(DashboardMessage.conversation_id == fork.id)
                    .order_by(DashboardMessage.created_at)
                )
            )
            .scalars()
            .all()
        )
        self.assertEqual([m.content for m in copied], ["First", "Answer one", "Second"])
        self.assertEqual(copied[2].id, result.edited_message_id)
        self.assertEqual(copied[2].author_user_id, self.member.id)
        original = (
            (
                await self.db.execute(
                    select(DashboardMessage.id).where(
                        DashboardMessage.conversation_id == self.conversation.id
                    )
                )
            )
            .scalars()
            .all()
        )
        self.assertEqual(len(original), 4)

    async def test_a_reply_is_a_fork_point_and_its_copy_is_not_editable(self) -> None:
        result = await chats.fork_conversation(
            self.conversation.id,
            ConversationFork(through_message_id=self.messages[1].id),
            self.member,
            self.db,
        )
        copied = (
            (
                await self.db.execute(
                    select(DashboardMessage)
                    .where(DashboardMessage.conversation_id == result.conversation.id)
                    .order_by(DashboardMessage.created_at)
                )
            )
            .scalars()
            .all()
        )
        self.assertEqual(
            [(m.role, m.content) for m in copied],
            [("user", "First"), ("assistant", "Answer one")],
        )
        self.assertEqual(copied[1].id, result.edited_message_id)
        self.assertIsNone(messages_from_edit(copied, result.edited_message_id))

    async def test_a_fork_through_no_message_starts_empty_with_the_same_owner(self) -> None:
        result = await chats.fork_conversation(
            self.conversation.id, ConversationFork(through_message_id=None), self.member, self.db
        )
        self.assertIsNone(result.edited_message_id)
        fork = await self.db.get(DashboardConversation, result.conversation.id)
        self.assertEqual(
            (fork.user_id, fork.started_by_user_id, fork.team_id, fork.source, fork.instructions),
            (self.owner.id, self.member.id, self.team.id, "space", "Space rules"),
        )
        copied = await self.db.execute(
            select(DashboardMessage.id).where(DashboardMessage.conversation_id == fork.id)
        )
        self.assertEqual(copied.scalars().all(), [])

    def test_leaving_the_message_out_is_refused(self) -> None:
        with self.assertRaises(ValidationError):
            ConversationFork()

    async def test_an_unknown_message_is_no_fork_point(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            await chats.fork_conversation(
                self.conversation.id,
                ConversationFork(through_message_id=uuid.uuid4()),
                self.member,
                self.db,
            )
        self.assertEqual(raised.exception.status_code, 404)

    async def test_outsider_gets_404(self) -> None:
        outsider = User(email=f"x-{uuid.uuid4()}@example.com", hashed_password="x", name="X")
        self.db.add(outsider)
        await self.db.commit()
        try:
            with self.assertRaises(HTTPException) as raised:
                await chats.fork_conversation(
                    self.conversation.id,
                    ConversationFork(through_message_id=self.messages[0].id),
                    outsider,
                    self.db,
                )
            self.assertEqual(raised.exception.status_code, 404)
        finally:
            await self.db.delete(outsider)
            await self.db.commit()
