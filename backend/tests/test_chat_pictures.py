"""Pictures in a chat turn: looking at one OCR cannot read, drawing one, and showing it."""

import asyncio
import base64
import json
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from app.api import chat_files, chat_pictures
from app.api.ai_assistant import FileAttachment, _build_user_message
from app.api.chat_files import ChatFileTools, reply_picture_blocks
from app.api.chat_pictures import MAX_PICTURES_PER_REPLY, last_shown_picture, shown_pictures
from app.db.models import CredentialType
from app.services import picture_look
from app.services.file_sandbox import instructions, tools
from app.services.file_sandbox import workspace as workspace_module
from app.services.file_sandbox.executor import SandboxOutcome
from app.services.file_sandbox.manifest import DriveFileRef, FileAccessError
from app.services.llm_trace import LLMTraceContext
from app.services.picture_look import ocr_found_text, picture_question
from app.services.picture_maker import MadePicture, PictureError

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PREVIEW = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"PIXELS" * 9).decode()
FILE_ID = "0b0e7a52-6a0e-4c6b-9c4e-3f1f0a2b7c11"


def _picture_md(file_id: str = FILE_ID) -> str:
    return f"![cat.png](/api/files/{file_id}/download)"


class _Session:
    def __enter__(self) -> "_Session":
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class ChatPicturesTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.source = self.dir / "photo.png"
        self.source.write_bytes(PNG)
        self.ref = DriveFileRef(
            id=uuid.UUID(FILE_ID),
            name="photo.png",
            mime="image/png",
            size=len(PNG),
            created_at=datetime.now(timezone.utc),
            source="Chat",
            workflow_id=None,
            shared=False,
            storage_path=self.source,
        )
        self.audit = MagicMock()
        self.traces: list[dict] = []
        self.store = MagicMock(side_effect=self._stored)
        for item in (
            patch.object(workspace_module, "sandbox_root", lambda: self.dir / "root"),
            patch.object(tools.FileToolbox, "_session", return_value=_Session()),
            patch.object(tools, "resolve_files", return_value=[self.ref]),
            patch.object(tools, "still_accessible", side_effect=lambda _db, _u, ids: set(ids)),
            patch.object(chat_pictures, "audit", self.audit),
            patch.object(chat_files, "audit", MagicMock()),
            patch.object(chat_pictures, "store_outputs", self.store),
            patch.object(
                picture_look, "record_llm_trace", lambda **kwargs: self.traces.append(kwargs)
            ),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.user = SimpleNamespace(id=uuid.uuid4(), email="u@example.com")
        self.own_id = uuid.uuid4()

    def _stored(self, files: list, **_kwargs: object) -> tuple[list[dict], list[str]]:
        file = files[0]
        return [
            {
                "id": FILE_ID,
                "name": file.name,
                "mime": file.mime,
                "download_path": f"/api/files/{FILE_ID}/download",
            }
        ], []

    def _tools(
        self, answer: object = "A brown dog.", *, model: str = "gemini-helium", **kwargs: object
    ) -> ChatFileTools:
        chat = ChatFileTools(user=self.user, conversation_id=uuid.uuid4(), **kwargs)
        self.client = MagicMock(base_url="https://api.example.com/v1")
        self.create = self.client.chat.completions.create
        if isinstance(answer, Exception):
            self.create.side_effect = answer
        else:
            self.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=answer))],
                usage=SimpleNamespace(prompt_tokens=900, completion_tokens=40, total_tokens=940),
            )
        chat.pictures.use_model(
            self.client,
            model,
            "Google",
            message="What is in this photo?",
            trace_context=LLMTraceContext(
                user_id=self.user.id,
                credential_id=self.own_id,
                source="dashboard_chat",
                session_id="conv-1",
            ),
        )
        return chat

    async def _inspect(
        self, chat: ChatFileTools, summary: dict, **args: object
    ) -> tuple[dict, chat_files.BuildToolOutcome]:
        outcome = SandboxOutcome(success=True, result={"kind": "image", **summary})
        with patch.object(tools, "run_in_sandbox", return_value=outcome) as run:
            answer = await chat.call("inspect_file", {"file": "photo.png", **args})
        self.payload = run.call_args.args[1]
        return json.loads(answer.result), answer


class LookTests(ChatPicturesTestCase):
    async def test_a_picture_without_text_goes_to_the_chats_model(self) -> None:
        chat = self._tools()
        result, outcome = await self._inspect(
            chat, {"text": "", "suggestion": "There is no text.", "preview": PREVIEW}
        )
        self.assertTrue(self.payload["options"]["preview"])
        self.assertEqual(result["picture"]["answer"], "A brown dog.")
        self.assertEqual(result["picture"]["seen_by"], "gemini-helium")
        self.assertIn("no further tool call is needed", result["picture"]["next"])
        self.assertNotIn("suggestion", result["summary"])
        content = self.create.call_args.kwargs["messages"][1]["content"]
        self.assertEqual(content[1]["image_url"]["url"], PREVIEW)
        self.assertIn("What is in this photo?", content[0]["text"])
        self.assertEqual(outcome.summary, "photo.png · image · looked at by gemini-helium")

    async def test_text_ocr_can_read_costs_no_model_call(self) -> None:
        chat = self._tools()
        result, _ = await self._inspect(
            chat,
            {
                "text": "Invoice total 120 EUR due Friday",
                "suggestion": "In run_python, ...",
                "preview": PREVIEW,
            },
        )
        self.assertNotIn("suggestion", result["summary"])
        self.create.assert_not_called()
        self.assertNotIn("picture", result)
        self.assertIn("Answer from this text", result["next"])

    async def test_a_question_about_the_picture_is_asked_although_there_is_text(self) -> None:
        chat = self._tools("The purple one.")
        result, _ = await self._inspect(
            chat,
            {"text": "Quarterly Sales Report 2026", "preview": PREVIEW},
            question="Which bar is the highest?",
        )
        self.assertEqual(result["picture"]["answer"], "The purple one.")
        text = self.create.call_args.kwargs["messages"][1]["content"][0]["text"]
        self.assertEqual(text, "Which bar is the highest?")

    async def test_a_model_that_takes_no_pictures_says_so_and_the_step_goes_on(self) -> None:
        chat = self._tools(RuntimeError("image input is not supported"))
        result, outcome = await self._inspect(chat, {"text": "", "preview": PREVIEW})
        self.assertEqual(outcome.status, "success")
        self.assertIn("image input is not supported", result["picture"]["error"])
        self.assertIn("gemini-helium, the model picked", result["picture"]["next"])
        self.assertIn("does not support images", result["picture"]["next"])
        self.assertEqual(self.create.call_count, 1, "no other model may be asked instead")

    async def test_an_empty_answer_is_an_error_not_an_empty_description(self) -> None:
        result, _ = await self._inspect(self._tools(""), {"text": "", "preview": PREVIEW})
        self.assertIn("gave no answer", result["picture"]["error"])

    async def test_the_picture_itself_stays_out_of_the_conversation_and_the_trace(self) -> None:
        _, outcome = await self._inspect(self._tools(), {"text": "", "preview": PREVIEW})
        pixels = PREVIEW.split(",", 1)[1]
        self.assertNotIn(pixels, outcome.result)
        [trace] = self.traces
        self.assertNotIn(pixels, json.dumps(trace, default=str))
        self.assertEqual((trace["prompt_tokens"], trace["completion_tokens"]), (900, 40))
        self.assertEqual(trace["context"].session_id, "conv-1")
        self.assertEqual(trace["context"].node_label, "Picture")

    async def test_a_document_is_never_sent_to_look_at(self) -> None:
        chat = self._tools()
        result, _ = await self._inspect(chat, {"kind": "pdf", "text": ""}, question="What colour?")
        self.create.assert_not_called()
        self.assertNotIn("picture", result)

    def test_what_counts_as_text(self) -> None:
        self.assertFalse(ocr_found_text({"text": "a | ~ x1 .. fi"}))
        self.assertFalse(ocr_found_text({"ocr_error": "tesseract"}))
        self.assertTrue(ocr_found_text({"text": "Toplam tutar 120 TL"}))

    def test_the_question_without_a_message(self) -> None:
        self.assertEqual(picture_question("", "  "), "What does this picture show?")


class GenerateTests(ChatPicturesTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.credential = SimpleNamespace(
            id=self.own_id,
            name="Mine",
            type=CredentialType.google,
            encrypted_config={"api_key": "k"},
        )
        self.db = AsyncMock()
        self.db.get.return_value = self.credential
        maker = MagicMock()
        maker.return_value.__aenter__ = AsyncMock(return_value=self.db)
        maker.return_value.__aexit__ = AsyncMock(return_value=None)
        for item in (
            patch.object(chat_pictures, "async_session_maker", maker),
            patch.object(chat_pictures, "decrypt_config", side_effect=lambda config: config),
        ):
            item.start()
            self.addCleanup(item.stop)

    def _tools(self, *args: object, model: str = "gemini-nano-banana-3", **kwargs: object) -> Any:
        return super()._tools(*args, model=model, **kwargs)

    async def _generate(
        self,
        chat: ChatFileTools,
        made: object = MadePicture(PNG, "image/png"),  # noqa: B008 - frozen
        **args: object,
    ) -> tuple[dict, chat_files.BuildToolOutcome]:
        self.make = AsyncMock(
            side_effect=made if isinstance(made, Exception) else None, return_value=made
        )
        with patch.object(chat_pictures, "make_picture", self.make):
            outcome = await chat.call("generate_image", {"prompt": "a cat", **args})
        return json.loads(outcome.result), outcome

    async def test_the_chats_model_and_credential_draw(self) -> None:
        result, outcome = await self._generate(self._tools(), aspect_ratio="16:9", filename="Kedi")
        self.assertEqual(self.make.await_args.args, (CredentialType.google, {"api_key": "k"}))
        self.assertEqual(self.make.await_args.kwargs["model"], "gemini-nano-banana-3")
        self.assertEqual(self.make.await_args.kwargs["aspect_ratio"], "16:9")
        self.assertEqual(self.db.get.await_args.args[1], self.own_id)
        self.assertRegex(result["file"]["name"], r"^kedi-\d{8}-\d{6}\.png$")
        self.assertTrue(result["file"]["markdown"].startswith("![kedi-"))
        self.assertIn("saved to Drive · gemini-nano-banana-3", outcome.summary)
        trace = self.make.await_args.kwargs["trace_context"]
        self.assertEqual((trace.credential_id, trace.session_id), (self.own_id, "conv-1"))
        audited = self.audit.call_args.kwargs
        self.assertEqual(
            (audited["action"], audited["outcome"], audited["target_name"], audited["file_id"]),
            ("chat.generate_image", "success", "Mine", FILE_ID),
        )
        self.assertNotIn("a cat", json.dumps(audited, default=str))

    async def test_a_model_that_does_not_draw_has_no_tool_and_no_stand_in(self) -> None:
        for model in ("gemini-helium", "gpt-5.4", "claude-opus-5"):
            with self.subTest(model):
                chat = self._tools(model=model)
                names = [s["function"]["name"] for s in chat.schemas()]
                self.assertNotIn("generate_image", names)
                result, outcome = await self._generate(chat, model="gemini-nano-banana-3")
                self.make.assert_not_awaited()
                self.db.get.assert_not_awaited()
                self.assertEqual(result["error"], f"{model} does not support creating images.")
                self.assertEqual(outcome.status, "error")

    async def test_a_chat_model_with_an_image_tool_draws_itself(self) -> None:
        chat = self._tools(model="openai/gpt-5-image")
        self.assertIn("generate_image", [s["function"]["name"] for s in chat.schemas()])
        await self._generate(chat)
        self.assertEqual(self.make.await_args.kwargs["model"], "openai/gpt-5-image")

    async def test_nothing_in_the_arguments_can_name_another_model_or_credential(self) -> None:
        await self._generate(self._tools(), model="gpt-image-2", credential=str(uuid.uuid4()))
        self.assertEqual(self.make.await_args.kwargs["model"], "gemini-nano-banana-3")
        self.assertEqual(self.db.get.await_args.args[1], self.own_id)

    async def test_a_deleted_credential_is_an_error(self) -> None:
        self.db.get.return_value = None
        result, _ = await self._generate(self._tools())
        self.make.assert_not_awaited()
        self.assertIn("no longer exists", result["error"])

    async def test_source_pictures_come_from_drive_by_its_own_rules(self) -> None:
        await self._generate(self._tools(), images=[FILE_ID])
        [picture] = self.make.await_args.kwargs["pictures"]
        self.assertEqual(picture, "data:image/png;base64," + base64.b64encode(PNG).decode())
        refused = FileAccessError("File not found or not accessible: x")
        with patch.object(tools, "resolve_files", side_effect=refused):
            result, _ = await self._generate(self._tools(), images=["x"])
        self.make.assert_not_awaited()
        self.assertEqual(result["error"], str(refused))

    async def test_a_team_conversation_shares_its_picture_with_the_team(self) -> None:
        team = uuid.uuid4()
        await self._generate(self._tools(team_id=team))
        self.assertEqual(self.store.call_args.kwargs["team_id"], team)
        self.assertFalse(self.store.call_args.kwargs["replace"])
        await self._generate(self._tools())
        self.assertIsNone(self.store.call_args.kwargs["team_id"])

    async def test_a_failure_is_the_providers_sentence_and_is_audited(self) -> None:
        result, outcome = await self._generate(
            self._tools(), PictureError("Google answered 429: Resource exhausted.", busy=True)
        )
        self.assertEqual(outcome.status, "error")
        self.assertEqual(result["error"], "Google answered 429: Resource exhausted.")
        self.assertEqual(self.audit.call_args.kwargs["outcome"], "failure")
        self.store.assert_not_called()

    async def test_words_instead_of_a_picture_are_no_error(self) -> None:
        result, outcome = await self._generate(self._tools(), MadePicture(b"", "", "Paris"))
        self.assertEqual((outcome.status, result["text"]), ("success", "Paris"))
        self.assertEqual(outcome.summary, "Answered without a picture")
        self.store.assert_not_called()

    async def test_one_reply_makes_a_limited_number(self) -> None:
        chat = self._tools()
        for _ in range(MAX_PICTURES_PER_REPLY):
            result, _ = await self._generate(chat)
            self.assertTrue(result["ok"])
        result, _ = await self._generate(chat)
        self.make.assert_not_awaited()
        self.assertIn("at most", result["error"])

    async def test_wrong_arguments_are_refused_before_anything_is_paid(self) -> None:
        for args in (
            {"prompt": " "},
            {"prompt": "x" * 9000},
            {"aspect_ratio": "21:9"},
            {"images": [FILE_ID] * 9},
        ):
            with self.subTest(args=list(args)):
                result, _ = await self._generate(self._tools(), **args)
                self.make.assert_not_awaited()
                self.assertFalse(result["ok"])

    async def test_a_skill_chat_does_not_draw(self) -> None:
        chat = self._tools(allow_python=False)
        self.assertNotIn("generate_image", [s["function"]["name"] for s in chat.schemas()])
        result, _ = await self._generate(chat)
        self.make.assert_not_awaited()
        self.assertIn("off in a chat that uses a skill", result["error"])


class DrawingClientTests(ChatPicturesTestCase):
    def _round(self, client: object, messages: list[dict]) -> SimpleNamespace:
        return client.chat.completions.create(model="m", messages=messages).choices[0].message

    def test_the_message_is_what_to_draw_and_the_picture_is_the_answer(self) -> None:
        chat = self._tools(model="gemini-nano-banana-3")
        client = chat.pictures.drawing_client("a red bicycle", [], [])
        user = {"role": "user", "content": "a red bicycle"}
        [call] = self._round(client, [user]).tool_calls
        arguments = json.loads(call.function.arguments)
        self.assertEqual(call.function.name, "generate_image")
        self.assertEqual(arguments, {"prompt": "a red bicycle", "filename": "a-red-bicycle"})

        for result, reply in (
            ({"ok": True, "file": {"markdown": _picture_md()}}, _picture_md()),
            (
                {"ok": True, "file": {"markdown": _picture_md()}, "model_said": "Done."},
                f"Done.\n\n{_picture_md()}",
            ),
            ({"ok": False, "text": "Paris"}, "Paris"),
            ({"ok": False, "error": "Busy."}, "The picture could not be made. Busy."),
        ):
            answer = self._round(client, [user, {"role": "tool", "content": json.dumps(result)}])
            self.assertIsNone(answer.tool_calls)
            self.assertEqual(answer.content, reply)

    def test_a_follow_up_changes_the_picture_shown_last(self) -> None:
        chat = self._tools(model="gemini-nano-banana-3")
        history = [
            {"role": "user", "content": "a bicycle"},
            {"role": "assistant", "content": _picture_md()},
            {"role": "user", "content": "make it blue"},
        ]
        client = chat.pictures.drawing_client("make it blue", [], history)
        [call] = self._round(client, history[-1:]).tool_calls
        arguments = json.loads(call.function.arguments)
        self.assertEqual(arguments["images"], [FILE_ID])
        self.assertIn("Request: make it blue", arguments["prompt"])

        attached = str(uuid.uuid4())
        client = chat.pictures.drawing_client("make it blue", [attached], history)
        [call] = self._round(client, history[-1:]).tool_calls
        arguments = json.loads(call.function.arguments)
        self.assertEqual((arguments["images"], arguments["prompt"]), ([attached], "make it blue"))

    def test_a_deleted_picture_is_not_sent_again(self) -> None:
        chat = self._tools(model="gemini-nano-banana-3")
        history = [{"role": "assistant", "content": _picture_md()}]
        with patch.object(tools, "resolve_files", side_effect=FileAccessError("gone")):
            client = chat.pictures.drawing_client("a cat", [], history)
        [call] = self._round(client, [{"role": "user", "content": "a cat"}]).tool_calls
        self.assertNotIn("images", json.loads(call.function.arguments))


class ShownPictureTests(ChatPicturesTestCase):
    def test_only_pictures_of_this_drive_are_found(self) -> None:
        other = str(uuid.uuid4())
        text = (
            f"{_picture_md()} {_picture_md()} [report](/api/files/{other}/download) "
            "![x](https://example.com/x.png)"
        )
        self.assertEqual(shown_pictures(text), [FILE_ID])
        self.assertIsNone(last_shown_picture([{"role": "user", "content": _picture_md()}]))

    async def test_an_mcp_reply_carries_small_copies_of_its_pictures(self) -> None:
        maker = MagicMock()
        maker.return_value.__aenter__ = AsyncMock(
            return_value=SimpleNamespace(get=AsyncMock(return_value=self.user))
        )
        maker.return_value.__aexit__ = AsyncMock(return_value=None)
        outcome = SandboxOutcome(success=True, result={"preview": PREVIEW})
        with (
            patch.object(chat_files, "async_session_maker", maker),
            patch.object(tools, "run_in_sandbox", return_value=outcome) as run,
        ):
            blocks = await reply_picture_blocks(self.user.id, uuid.uuid4(), [FILE_ID] * 6)
            self.assertEqual(run.call_args.args[1]["options"], {"preview": "only", "edge": 1024})
            with patch.object(tools, "resolve_files", side_effect=FileAccessError("gone")):
                self.assertEqual(
                    await reply_picture_blocks(self.user.id, uuid.uuid4(), [FILE_ID]), []
                )
        self.assertEqual(len(blocks), 4)
        self.assertEqual(
            blocks[0],
            {"type": "image", "data": PREVIEW.split(",", 1)[1], "mimeType": "image/jpeg"},
        )
        self.assertEqual(await reply_picture_blocks(self.user.id, uuid.uuid4(), []), [])


class OtherSurfacesTests(unittest.TestCase):
    """The Agent node and the canvas assistant read files with other models and stay as they are."""

    def test_only_chat_is_told_to_look_and_to_draw(self) -> None:
        chat = instructions.chat_file_instructions()
        self.assertIn("generate_image", chat)
        self.assertIn("does not support creating images", chat)
        self.assertIn("When there is text, answer from it", chat)
        self.assertIn("After looking, answer from what you saw", chat)
        self.assertNotIn("Pillow opens it", chat)
        self.assertIn("never say that you cannot see images", chat)
        for text in (
            instructions.agent_file_instructions(),
            instructions.assistant_file_instructions(),
        ):
            self.assertNotIn("generate_image", text)
            self.assertIn("say when the question is about something OCR cannot see", text)
            self.assertIn("Pillow opens it", text)

    def test_the_message_does_not_send_a_picture_to_python(self) -> None:
        def block(name: str, mime: str) -> str:
            attachment = FileAttachment(
                name=name, kind="file", content="", file_id=uuid.uuid4(), mime=mime, size=9
            )
            return _build_user_message("What is this?", [attachment])["content"]

        self.assertTrue(block("photo.png", "image/png").endswith("Open it with inspect_file."))
        self.assertTrue(
            block("q3.csv", "text/csv").endswith("Open it with inspect_file and run_python.")
        )

    def test_only_chat_can_ask_about_a_picture(self) -> None:
        def questions(schemas: list[dict]) -> list[bool]:
            return [
                "question" in schema["function"]["parameters"]["properties"]
                for schema in schemas
                if schema["function"]["name"] == "inspect_file"
            ]

        self.assertEqual(
            questions(tools.tool_schemas(include_clear=True, with_question=True)), [True]
        )
        self.assertEqual(questions(tools.tool_schemas(include_clear=True)), [False])
        self.assertEqual(questions(tools.read_tool_schemas()), [False])


class DrawingTurnTests(ChatPicturesTestCase):
    async def test_the_chat_loop_runs_the_drawing_client_to_a_shown_picture(self) -> None:
        """The real loop: one step, then the picture as the reply, and no request to a model."""
        from app.api.ai_assistant import stream_dashboard_chat

        chat = self._tools(model="gemini-nano-banana-3")
        result = {"ok": True, "file": {"markdown": _picture_md()}, "model": "gemini-nano-banana-3"}
        with patch.object(chat.pictures, "generate", AsyncMock(return_value=result)) as generate:
            chunks = [
                chunk
                async for chunk in stream_dashboard_chat(
                    chat.pictures.drawing_client("a cat", [], []),
                    "gemini-nano-banana-3",
                    "",
                    [{"role": "user", "content": "a cat"}],
                    AsyncMock(),
                    self.user,
                    "Google",
                    "https://heym.test",
                    None,
                    asyncio.Event(),
                    files=chat,
                )
            ]
        events = [json.loads(c[6:]) for c in chunks if c.startswith("data: ")]
        generate.assert_awaited_once()
        self.create.assert_not_called()
        self.assertEqual(
            "".join(e["text"] for e in events if e["type"] == "content").strip(), _picture_md()
        )
        self.assertEqual(
            [e["name"] for e in events if e["type"] == "tool_start"], ["generate_image"]
        )


if __name__ == "__main__":
    unittest.main()
