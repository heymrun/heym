"""A whole chat turn with an image model, against real PostgreSQL: from the message to the picture.

Only the provider and the sandbox root are stand-ins. Requires a reachable PostgreSQL instance with
migrations applied (see AGENTS.md, "PostgreSQL Integration Tests").
"""

import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import delete, select

from app.api import chat_pictures, chats
from app.config import settings
from app.db.models import (
    Credential,
    CredentialType,
    DashboardConversation,
    DashboardMessage,
    GeneratedFile,
    User,
)
from app.db.session import async_session_maker, engine
from app.services.encryption import encrypt_config
from app.services.file_sandbox import workspace as workspace_module
from app.services.picture_maker import MadePicture, PictureError

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
MODEL = "gemini-nano-banana-3"


class DrawingTurnPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await engine.dispose()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.user_id, self.conv_id, self.credential_id = (uuid.uuid4() for _ in range(3))
        async with async_session_maker() as session:
            session.add(
                User(
                    id=self.user_id,
                    email=f"drawing_{self.user_id.hex[:8]}@example.com",
                    hashed_password="x",
                    name="Drawing",
                )
            )
            await session.flush()
            session.add(
                Credential(
                    id=self.credential_id,
                    owner_id=self.user_id,
                    name="Gemini",
                    type=CredentialType.google,
                    encrypted_config=encrypt_config({"api_key": "g-key"}),
                )
            )
            session.add(
                DashboardConversation(id=self.conv_id, user_id=self.user_id, title="Pictures")
            )
            await session.commit()
        self.make = AsyncMock(return_value=MadePicture(PNG, "image/png"))
        for item in (
            patch.object(settings, "file_storage_dir", str(Path(tmp.name) / "files")),
            patch.object(workspace_module, "sandbox_root", lambda: Path(tmp.name) / "sandbox"),
            patch.object(chat_pictures, "make_picture", self.make),
            patch.object(chats.registry, "publish", AsyncMock()),
            patch.object(chats, "_wait_for_title", AsyncMock()),
        ):
            item.start()
            self.addCleanup(item.stop)

    async def asyncTearDown(self) -> None:
        async with async_session_maker() as session:
            for model, owner in (
                (DashboardConversation, DashboardConversation.user_id),
                (GeneratedFile, GeneratedFile.owner_id),
                (Credential, Credential.owner_id),
                (User, User.id),
            ):
                await session.execute(delete(model).where(owner == self.user_id))
            await session.commit()
        await engine.dispose()

    async def _say(self, text: str) -> str:
        async with async_session_maker() as db:
            db.add(DashboardMessage(conversation_id=self.conv_id, role="user", content=text))
            await db.commit()
        result = await chats._run_chat_turn(
            str(self.conv_id),
            self.user_id,
            chats.ChatTurn(
                content=text, credential_id=self.credential_id, model=MODEL, attachments=[]
            ),
            "http://heym.test",
        )
        async with async_session_maker() as db:
            reply = await db.get(DashboardMessage, result.assistant_message_id)
            assert reply is not None
            self.steps = reply.tool_calls
            return reply.content

    async def test_a_message_becomes_a_picture_and_the_next_one_changes_it(self) -> None:
        reply = await self._say("a red bicycle")

        async with async_session_maker() as db:
            file = await db.scalar(
                select(GeneratedFile).where(GeneratedFile.owner_id == self.user_id)
            )
        assert file is not None
        self.assertEqual(reply, f"![{file.filename}](/api/files/{file.id}/download)")
        self.assertEqual(file.mime_type, "image/png")
        self.assertEqual([step["name"] for step in self.steps], ["generate_image"])
        self.assertEqual(self.make.await_args.args, (CredentialType.google, {"api_key": "g-key"}))
        first: dict[str, Any] = self.make.await_args.kwargs
        self.assertEqual((first["model"], first["prompt"]), (MODEL, "a red bicycle"))
        self.assertEqual(first["pictures"], [])
        self.assertEqual(first["trace_context"].credential_id, self.credential_id)

        await self._say("make it blue")

        second = self.make.await_args.kwargs
        self.assertEqual(len(second["pictures"]), 1)
        self.assertIn("Request: make it blue", second["prompt"])

    async def test_a_refusal_is_the_reply(self) -> None:
        self.make.side_effect = PictureError("Google answered 403: This key may not be used.")
        reply = await self._say("a red bicycle")
        self.assertEqual(
            reply,
            "The picture could not be made. Google answered 403: This key may not be used.",
        )

    async def test_neither_the_title_nor_the_next_prompt_is_drawn(self) -> None:
        with (
            patch.object(chats, "_write_intent_title", MagicMock()) as title,
            patch.object(chats, "generate_next_prompt", AsyncMock()) as suggest,
        ):
            chats._start_intent_title(
                str(self.conv_id), self.user_id, self.credential_id, MODEL, "a bicycle", "a bicycle"
            )
            await self._say("a red bicycle")
            async with async_session_maker() as db:
                reply_id = await db.scalar(
                    select(DashboardMessage.id).where(
                        DashboardMessage.conversation_id == self.conv_id,
                        DashboardMessage.role == "assistant",
                    )
                )
            suggestion = await chats._write_next_prompt(
                str(self.conv_id), reply_id, self.user_id, self.credential_id, MODEL, False
            )
        title.assert_not_called()
        suggest.assert_not_awaited()
        self.assertIsNone(suggestion)


if __name__ == "__main__":
    unittest.main()
