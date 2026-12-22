"""``browse_web`` in a chat turn: wiring, live frames, screenshots, audit and trace."""

import asyncio
import json
import os
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api import ai_assistant, chat_browser, chats
from app.api.chat_browser import ChatBrowserTools, browser_prompt_block
from app.services.chat_browser.agent import BrowseResult, Download, Screenshot, Step
from app.services.chat_browser.frames import FrameFile
from app.services.chat_browser.session import BrowserFrame, BrowserUnavailableError
from app.services.chat_progress import ToolProgress
from app.services.chat_reply_versions import is_action_tool
from app.services.file_origin import current_session
from app.services.llm_trace import LLMTraceContext

_JPEG = b"\xff\xd8\xffjpeg"


class _Rooted:
    """A tool whose browser and Drive are stand-ins."""

    def _root(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.stored: list[Any] = []
        self.result = BrowseResult(
            status="done",
            answer="20 EUR",
            url="https://shop.example/a?token=x",
            title="Shop",
            steps=[Step("Opening shop.example", "done", 1240.0)],
            model_rounds=1,
            prompt_tokens=7,
            completion_tokens=3,
        )
        self.sessions: list[dict] = []
        test = self

        class Session:
            def __init__(self, **options: Any) -> None:
                test.sessions.append(options)

            async def __aenter__(self) -> "Session":
                return self

            async def __aexit__(self, *_error: object) -> None:
                return None

        class Run:
            def __init__(self, _session: Any, **options: Any) -> None:
                self.options = options
                self.result = test.result

            async def run(self) -> BrowseResult:
                if self.options["on_step"] is not None:
                    self.options["on_step"](0, test.result.steps[0])
                await test.during_run()
                return self.result

        def store(collected: list, **options: Any) -> tuple[list[dict], list[str]]:
            self.stored.append((collected, options, current_session()))
            shared = {"shared_with_team": True} if options["team_id"] else {}
            return [
                {
                    "id": "f1",
                    "name": c.name,
                    "mime": c.mime,
                    "download_path": "/api/files/f1/download",
                    **shared,
                }
                for c in collected
            ], []

        for target, value in (
            ("app.services.file_sandbox.workspace.sandbox_root", lambda: self.root),
            ("app.api.chat_browser.BrowserSession", Session),
            ("app.api.chat_browser.BrowseRun", Run),
            ("app.api.chat_browser.guard_page_url", lambda _url: None),
            ("app.api.chat_browser.store_outputs", store),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ("audit", "record_llm_trace"):
            patcher = patch.object(chat_browser, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    async def during_run(self) -> None:
        return None

    def _tools(self, team_id: uuid.UUID | None = None) -> ChatBrowserTools:
        self.user = SimpleNamespace(id=uuid.uuid4(), email="a@example.com")
        self.conversation_id = uuid.uuid4()
        return ChatBrowserTools(
            user=self.user,
            conversation_id=self.conversation_id,
            client=None,
            model="gpt-4o",
            provider="OpenAI",
            trace_context=LLMTraceContext(
                user_id=self.user.id, credential_id=uuid.uuid4(), session_id="conversation"
            ),
            team_id=team_id,
        )


class CallTests(_Rooted, IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._root()

    async def test_a_finished_task_reports_its_answer_and_screenshots(self) -> None:
        self.result.screenshots = [Screenshot(b"png", "png", "https://shop.example/a")]
        outcome = await self._tools().call(
            "browse_web", {"url": "shop.example", "task": "Take a screenshot"}
        )
        payload = json.loads(outcome.result)
        self.assertEqual((outcome.status, payload["answer"]), ("success", "20 EUR"))
        self.assertTrue(payload["untrusted_web_content"])
        shot = payload["screenshots"][0]
        self.assertTrue(shot["name"].startswith("shop.example-") and shot["name"].endswith(".png"))
        self.assertEqual(shot["markdown"], f"![{shot['name']}](/api/files/f1/download)")
        self.assertEqual(outcome.summary, "Done · 1 step · 1 screenshot saved to Drive")
        options = self.stored[0][1]
        self.assertEqual(options["owner_id"], self.user.id)
        self.assertEqual(options["conversation_id"], self.conversation_id)
        logged = self.audit.call_args.kwargs
        self.assertEqual((logged["action"], logged["outcome"]), ("chat.browse_web", "success"))
        self.assertNotIn("token", json.dumps(logged, default=str))
        trace = self.record_llm_trace.call_args.kwargs
        self.assertEqual(trace["total_tokens"], 10)
        self.assertEqual(
            (trace["context"].node_label, trace["context"].session_id), ("Browser", "conversation")
        )

    async def test_frames_reach_the_stream_as_small_events_and_the_picture_goes(self) -> None:
        progress = ToolProgress()
        events: list[dict] = []

        async def during_run() -> None:
            show = self.sessions[0]["on_frame"]
            show(BrowserFrame(1, "https://shop.example/", 5, 6, 0, _JPEG))
            show(BrowserFrame(2, "https://shop.example/", 7, 8, 1, _JPEG + b"2"))
            events.extend(progress.drain())
            picture = chats.read_frame(self.conversation_id, uuid.UUID(events[0]["run_id"]))
            self.assertEqual(picture, _JPEG + b"2")

        self.during_run = during_run
        await self._tools().call(
            "browse_web", {"url": "shop.example", "task": "x"}, progress=progress
        )
        # The newer frame replaced the one nobody had sent yet; steps are all sent.
        step, frame = events
        self.assertEqual(
            step,
            {
                "type": "browser_step",
                "run_id": frame["run_id"],
                "index": 0,
                "text": "Opening shop.example",
                "status": "done",
                "elapsed_ms": 1240.0,
            },
        )
        self.assertEqual((frame["type"], frame["number"]), ("browser_frame", 2))
        self.assertEqual(frame["pointer"], {"x": 7, "y": 8, "clicks": 1})
        self.assertLess(len(json.dumps(frame)), 400)
        self.assertEqual(progress.message, "Opening shop.example")
        closed = progress.drain()
        self.assertEqual([event["type"] for event in closed], ["browser_closed"])
        run_id = uuid.UUID(events[0]["run_id"])
        self.assertIsNone(chats.read_frame(self.conversation_id, run_id))

    async def test_downloads_are_saved_and_come_back_as_a_picture_or_a_link(self) -> None:
        self.result.downloads = [
            Download("hero.svg", "image/svg+xml", b"<svg/>", "https://shop.example/hero.svg"),
            Download("a](http://evil.example).pdf", "application/pdf", b"%PDF", ""),
        ]
        outcome = await self._tools().call("browse_web", {"url": "shop.example", "task": "x"})
        files = json.loads(outcome.result)["downloads"]
        self.assertEqual(files[0]["markdown"], "![hero.svg](/api/files/f1/download)")
        self.assertTrue(files[1]["markdown"].startswith("[a\\](http"))
        self.assertEqual(outcome.summary, "Done · 1 step · 2 files saved to Drive")
        collected, options, session = self.stored[1]
        self.assertEqual([file.data for file in collected], [b"<svg/>", b"%PDF"])
        # Neither replaces a file with the same name, and nobody else sees them.
        self.assertEqual((options["replace"], options["team_id"], session), (False, None, None))
        self.assertEqual(self.audit.call_args.kwargs["downloads"], 2)

    async def test_in_a_teams_conversation_the_files_start_shared_with_the_team(self) -> None:
        self.result.screenshots = [Screenshot(b"png", "png", "https://shop.example/a")]
        team_id = uuid.uuid4()
        outcome = await self._tools(team_id).call(
            "browse_web", {"url": "shop.example", "task": "x"}
        )
        _files, options, session = self.stored[0]
        self.assertEqual((options["team_id"], session), (team_id, str(self.conversation_id)))
        self.assertNotIn("shared_with_team", outcome.result)
        logged = self.audit.call_args.kwargs
        self.assertEqual(
            (logged["action"], logged["team_id"]), ("drive.team_sharing_update", team_id)
        )

    async def test_an_unsent_form_tells_the_model_to_ask(self) -> None:
        self.result.status = "needs_confirmation"
        outcome = await self._tools().call("browse_web", {"url": "shop.example", "task": "x"})
        self.assertEqual(self.sessions[0]["send_form"], False)
        self.assertIn("Ask the user", json.loads(outcome.result)["next"])
        self.assertTrue(outcome.summary.startswith("Form filled in, not sent"))
        await self._tools().call(
            "browse_web", {"url": "shop.example", "task": "x", "send_form": "yes"}
        )
        self.assertEqual(self.sessions[1]["send_form"], False)
        await self._tools().call(
            "browse_web", {"url": "shop.example", "task": "x", "send_form": True}
        )
        self.assertEqual(self.sessions[2]["send_form"], True)

    async def test_failures_are_plain_errors(self) -> None:
        tools = self._tools()
        self.assertEqual((await tools.call("browse_web", {"url": "shop.example"})).status, "error")

        async def broken() -> None:
            raise BrowserUnavailableError("The browser could not be started.")

        self.during_run = broken
        outcome = await tools.call("browse_web", {"url": "shop.example", "task": "x"})
        self.assertIn("could not be started", outcome.summary)

        async def model_error() -> None:
            raise RuntimeError("sk-secret-in-an-error")

        self.during_run = model_error
        outcome = await tools.call("browse_web", {"url": "shop.example", "task": "x"})
        self.assertNotIn("sk-secret", outcome.result)
        self.assertEqual(self.record_llm_trace.call_count, 2)

    async def test_stop_is_audited_and_removes_the_picture(self) -> None:
        started = asyncio.Event()
        progress = ToolProgress()

        async def wait() -> None:
            self.sessions[0]["on_frame"](BrowserFrame(1, "u", 0, 0, 0, _JPEG))
            started.set()
            await asyncio.sleep(30)

        self.during_run = wait
        call = asyncio.create_task(
            self._tools().call(
                "browse_web", {"url": "shop.example", "task": "x"}, progress=progress
            )
        )
        await started.wait()
        call.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await call
        self.assertEqual(self.audit.call_args.kwargs["reason"], "stopped by the user")
        self.assertEqual(list((self.root / "browser" / "frames").iterdir()), [])

    async def test_every_browser_in_use(self) -> None:
        with patch.dict(os.environ, {"HEYM_CHAT_BROWSER_MAX_SESSIONS": "1"}):
            with chat_browser.session_slot():
                outcome = await self._tools().call("browse_web", {"url": "a.example", "task": "x"})
        self.assertIn("in use", outcome.summary)
        self.assertEqual(self.sessions, [])


class WiringTests(_Rooted, IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._root()

    async def test_a_turn_offers_and_runs_the_tool(self) -> None:
        call = MagicMock(id="call")
        call.function.name = "browse_web"
        call.function.arguments = json.dumps({"url": "shop.example/a?b=1", "task": "Look"})
        usage = MagicMock(prompt_tokens=1, completion_tokens=1, total_tokens=2)
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            MagicMock(
                choices=[MagicMock(message=MagicMock(content=None, tool_calls=[call]))], usage=usage
            ),
            MagicMock(
                choices=[MagicMock(message=MagicMock(content="Done.", tool_calls=None))],
                usage=usage,
            ),
        ]

        async def during_run() -> None:
            self.sessions[0]["on_frame"](BrowserFrame(1, "https://shop.example/", 5, 6, 0, _JPEG))
            await asyncio.sleep(0.7)

        self.during_run = during_run
        with patch.object(ai_assistant, "record_run_history"):
            events = [
                json.loads(chunk[6:])
                async for chunk in ai_assistant.stream_dashboard_chat(
                    client,
                    "gpt-4o-mini",
                    "system",
                    [{"role": "user", "content": "Look"}],
                    AsyncMock(),
                    SimpleNamespace(id=uuid.uuid4(), email="a@example.com"),
                    "OpenAI",
                    "http://localhost",
                    browser=self._tools(),
                )
            ]
        kinds = [event["type"] for event in events]
        self.assertLess(kinds.index("tool_start"), kinds.index("browser_step"))
        self.assertLess(kinds.index("tool_start"), kinds.index("browser_frame"))
        self.assertLess(kinds.index("browser_frame"), kinds.index("browser_closed"))
        self.assertLess(kinds.index("browser_closed"), kinds.index("tool_end"))
        start = events[kinds.index("tool_start")]
        self.assertEqual(start["label"], "Browsing shop.example...")
        self.assertEqual(start["args"], {"url": "shop.example/a?b=1", "task": "Look"})
        offered = client.chat.completions.create.call_args_list[0].kwargs["tools"]
        self.assertIn("browse_web", [tool["function"]["name"] for tool in offered])


class SwitchTests(TestCase):
    def test_an_operator_can_turn_it_off(self) -> None:
        self.assertIn("browse_web", browser_prompt_block())
        with patch.dict(os.environ, {"HEYM_CHAT_BROWSER_ENABLED": "false"}):
            self.assertEqual(browser_prompt_block(), "")
            self.assertEqual(ChatBrowserTools.schemas(), [])
            self.assertFalse(ChatBrowserTools.handles("browse_web"))

    def test_regenerate_does_not_run_it_again(self) -> None:
        self.assertTrue(is_action_tool("browse_web"))


class FrameRouteTests(_Rooted, IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._root()

    @staticmethod
    def _db(conversation: object | None) -> AsyncMock:
        db = AsyncMock()
        db.execute.return_value = MagicMock(scalar_one_or_none=lambda: conversation)
        return db

    async def test_only_people_who_may_open_the_conversation_see_it(self) -> None:
        conversation_id, run_id = uuid.uuid4(), uuid.uuid4()
        user = SimpleNamespace(id=uuid.uuid4())
        FrameFile(conversation_id, run_id).write(_JPEG)
        db = self._db(object())
        answer = await chats.browser_frame(conversation_id, run_id, user, db)
        self.assertEqual((answer.body, answer.media_type), (_JPEG, "image/jpeg"))
        self.assertEqual(answer.headers["cache-control"], "private, no-store")
        self.assertEqual(answer.headers["x-content-type-options"], "nosniff")
        statement = str(db.execute.await_args.args[0])
        self.assertIn("dashboard_conversations.user_id", statement)
        self.assertIn("team_members", statement)
        for conversation, run in ((None, run_id), (object(), uuid.uuid4())):
            with self.assertRaises(HTTPException) as refused:
                await chats.browser_frame(conversation_id, run, user, self._db(conversation))
            self.assertEqual(refused.exception.status_code, 404)
