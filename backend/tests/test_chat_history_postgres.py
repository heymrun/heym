"""Chat history against real PostgreSQL: search and the late model title.

Search strips markers with Postgres regular expressions, and the model's title replaces only
the provisional one; both need the real database to prove.
"""

import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from sqlalchemy import delete

from app.api import chats
from app.db.models import Board, DashboardConversation, DashboardMessage, User
from app.db.session import async_session_maker, engine
from app.models.chat_schemas import ChatProjectRename, ConversationCreate, ConversationUpdate


class ChatHistoryPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await engine.dispose()
        self.user_id = uuid.uuid4()
        self.user = User(
            id=self.user_id,
            email=f"chat_history_{self.user_id.hex[:8]}@example.com",
            hashed_password="x",
            name="Chat History",
        )
        start = datetime.now(timezone.utc) - timedelta(hours=1)
        self.ids: dict[str, uuid.UUID] = {}
        rows: list[object] = []

        def conversation(key: str, title: str, *messages: str, source: str = "chat") -> None:
            conv_id = uuid.uuid4()
            self.ids[key] = conv_id
            rows.append(
                DashboardConversation(
                    id=conv_id,
                    user_id=self.user_id,
                    title=title,
                    source=source,
                    updated_at=start + timedelta(minutes=len(self.ids)),
                )
            )
            for index, content in enumerate(messages):
                rows.append(
                    DashboardMessage(
                        conversation_id=conv_id,
                        role="user" if index % 2 == 0 else "assistant",
                        content=content,
                        created_at=start + timedelta(seconds=index),
                    )
                )

        conversation("title", "Berlin trip expense report")
        conversation(
            "message",
            "Weekly plan",
            "Please check the invoices from Munich",
            "Done <!-- heym-workflow-id:1 heym-workflow-name:Berlin -->",
        )
        conversation(
            "envelope",
            "Page chat",
            "Make it blue\n\n<heym-work-page-context>\n"
            '{"instructions": "The Berlin page"}\n</heym-work-page-context>',
        )
        conversation("attachment", "Files", "Read this\n\n[ATTACHED FILE: notes.txt]\nBerlin notes")
        conversation(
            "annotation",
            "Annotated",
            'Shorter please\n\n[HEYM ANNOTATIONS]\n- Quote: "The Berlin office" Note: "Not Berlin"',
        )
        conversation("percent", "Growth", "Growth was 50% in Q1")
        conversation("space", "Berlin space", source="space")
        async with async_session_maker() as session:
            session.add(self.user)
            await session.flush()
            session.add_all(rows)
            await session.commit()

    async def asyncTearDown(self) -> None:
        async with async_session_maker() as session:
            await session.execute(
                delete(DashboardConversation).where(DashboardConversation.user_id == self.user_id)
            )
            await session.execute(delete(User).where(User.id == self.user_id))
            await session.commit()
        await engine.dispose()

    async def _search(self, q: str | None) -> dict[uuid.UUID, str | None]:
        async with async_session_maker() as db:
            result = await chats.list_conversations(q=q, current_user=self.user, db=db)
        return {item.id: item.match_snippet for item in result.conversations}

    async def test_pin_and_move_preserve_recency_and_each_other(self) -> None:
        async with async_session_maker() as db:
            cid = self.ids["title"]
            before = await chats.get_conversation(cid, self.user, db)
            await chats.update_conversation(
                cid, ConversationUpdate(project=" Sales "), self.user, db
            )
            pinned = await chats.update_conversation(
                cid, ConversationUpdate(is_pinned=True), self.user, db
            )
            self.assertEqual(pinned.updated_at, before.updated_at)
            self.assertEqual(pinned.project, "Sales")
            first = (await chats.list_conversations(self.user, db)).conversations[0]
            self.assertEqual(first.id, cid)
            self.assertEqual(first.project, "Sales")
            moved = await chats.update_conversation(
                cid, ConversationUpdate(project=None), self.user, db
            )
            self.assertIsNone(moved.project)
            self.assertTrue(moved.is_pinned)
            with self.assertRaises(HTTPException):
                await chats.update_conversation(
                    self.ids["space"], ConversationUpdate(project="Sales"), self.user, db
                )

    async def test_rename_project_includes_pins_and_preserves_history(self) -> None:
        async with async_session_maker() as db:
            for key in ("title", "message"):
                await chats.update_conversation(
                    self.ids[key],
                    ConversationUpdate(project="Sales", is_pinned=key == "title"),
                    self.user,
                    db,
                )
            before = (await chats.list_conversations(self.user, db)).conversations
            other = User(email=f"other_{self.user_id}@example.com", name="Other")
            db.add(other)
            await db.flush()
            private = DashboardConversation(user_id=other.id, project="Sales")
            db.add(private)
            await db.flush()
            try:
                await chats.rename_chat_project(
                    ChatProjectRename(name="Sales", new_name=" Revenue "), self.user, db
                )
                after = (await chats.list_conversations(self.user, db)).conversations
                self.assertEqual(
                    [(c.id, c.is_pinned, c.updated_at) for c in before],
                    [(c.id, c.is_pinned, c.updated_at) for c in after],
                )
                self.assertEqual(
                    {c.id for c in after if c.project == "Revenue"},
                    {self.ids["title"], self.ids["message"]},
                )
                await db.refresh(private)
                self.assertEqual(private.project, "Sales")
            finally:
                await db.execute(delete(User).where(User.id == other.id))
                await db.commit()

    async def test_project_rename_refuses_collisions_and_unknown_names(self) -> None:
        async with async_session_maker() as db:
            for key, name in (("title", "Sales"), ("message", "Legal")):
                await chats.update_conversation(
                    self.ids[key], ConversationUpdate(project=name), self.user, db
                )
            for old, new, code in (("Sales", "Legal", 409), ("Unknown", "Marketing", 404)):
                with self.assertRaises(HTTPException) as error:
                    await chats.rename_chat_project(
                        ChatProjectRename(name=old, new_name=new), self.user, db
                    )
                self.assertEqual(error.exception.status_code, code)
            detail = await chats.get_conversation(self.ids["title"], self.user, db)
            self.assertEqual(detail.project, "Sales")

    async def test_board_link_requires_access_and_leaves_history_intact(self) -> None:
        async with async_session_maker() as db:
            board = Board(owner_id=self.user_id, name="Support")
            db.add(board)
            await db.commit()
            body = ConversationCreate(board_id=board.id)
            created = await chats.create_conversation(body, self.user, db, "work")
            detail = await chats.get_conversation(created.id, self.user, db)
            self.assertEqual(detail.board_id, board.id)
            listing = await chats.list_conversations(self.user, db)
            self.assertEqual(listing.conversations[0].board_id, board.id)
            other = User(email=f"other_{self.user_id}@example.com", name="Other")
            db.add(other)
            await db.flush()
            board.owner_id = other.id
            await db.flush()
            self.assertIsNone((await chats.get_conversation(created.id, self.user, db)).board_id)
            listing = await chats.list_conversations(self.user, db)
            self.assertIsNone(listing.conversations[0].board_id)
            with self.assertRaises(HTTPException):
                await chats.create_conversation(body, self.user, db, "work")

            await db.delete(board)
            await db.flush()
            await db.delete(other)
            await db.commit()
            db.expire_all()
            self.assertIsNone((await chats.get_conversation(created.id, self.user, db)).board_id)

    async def test_without_a_query_every_listed_conversation_comes_back(self) -> None:
        found = await self._search(None)
        self.assertEqual(set(found), {v for k, v in self.ids.items() if k != "space"})

    async def test_hidden_markers_envelopes_annotations_and_attachments_do_not_match(
        self,
    ) -> None:
        found = await self._search("berlin")
        self.assertEqual(set(found), {self.ids["title"]})
        self.assertIsNone(found[self.ids["title"]])

    async def test_a_message_match_carries_its_snippet(self) -> None:
        found = await self._search("  MUNICH ")
        self.assertEqual(set(found), {self.ids["message"]})
        self.assertEqual(found[self.ids["message"]], "Please check the invoices from Munich")

    async def test_like_wildcards_are_matched_literally(self) -> None:
        self.assertEqual(set(await self._search("50%")), {self.ids["percent"]})
        self.assertEqual(set(await self._search("%")), {self.ids["percent"]})
        self.assertEqual(await self._search("_"), {})

    async def _title(self, provisional: str, current: str) -> tuple[str, datetime, AsyncMock]:
        conv_id = self.ids["title"]
        async with async_session_maker() as db:
            row = await db.get(DashboardConversation, conv_id)
            assert row is not None
            row.title = current
            await db.commit()
            await db.refresh(row)
            before = row.updated_at
        publish = AsyncMock()
        with (
            patch.object(chats, "get_accessible_credential", AsyncMock(return_value=object())),
            patch.object(chats, "generate_intent_title", AsyncMock(return_value="Plan the week")),
            patch.object(chats.registry, "publish", publish),
        ):
            await chats._write_intent_title(
                str(conv_id), self.user_id, uuid.uuid4(), "gpt-4.1", "plan my week", provisional
            )
        async with async_session_maker() as db:
            row = await db.get(DashboardConversation, conv_id)
            assert row is not None
            self.assertEqual(row.updated_at, before)
            return row.title, row.updated_at, publish

    async def test_the_model_title_replaces_the_provisional_one(self) -> None:
        title, _, publish = await self._title("plan my week...", "plan my week...")
        self.assertEqual(title, "Plan the week")
        publish.assert_awaited_once_with(
            str(self.ids["title"]), {"type": "title", "title": "Plan the week"}
        )

    async def test_a_rename_in_between_wins(self) -> None:
        title, _, publish = await self._title("plan my week...", "My own name")
        self.assertEqual(title, "My own name")
        publish.assert_not_awaited()
