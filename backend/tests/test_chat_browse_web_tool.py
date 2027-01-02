"""``browse_web`` in a chat turn: wiring, live frames, screenshots, audit and trace."""

import asyncio
import json
import os
import tempfile
import uuid
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from app.api import ai_assistant, chat_browser, chats
from app.api.chat_browser import ChatBrowserTools, browser_prompt_block
from app.models.chat_schemas import BrowserAutoApproveRequest, BrowserDecisionRequest
from app.services.chat_browser import approval
from app.services.chat_browser.agent import BrowseResult, Download, Screenshot, Step
from app.services.chat_browser.agents import BrowserAgentError
from app.services.chat_browser.approval import AskedField, FormField, InputRequest, SendRequest
from app.services.chat_browser.frames import FrameFile
from app.services.chat_browser.permission import Permission
from app.services.chat_browser.session import BrowserFrame, BrowserUnavailableError
from app.services.chat_progress import ToolProgress
from app.services.chat_reply_versions import is_action_tool
from app.services.file_origin import current_session
from app.services.llm_trace import LLMTraceContext
from app.services.web_page_loader import WebPageBlockedError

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
                self.options = test.run_options = options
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

    def _tools(
        self,
        team_id: uuid.UUID | None = None,
        *,
        approval: bool = False,
        user_fills: bool = False,
        offer: bool = False,
    ) -> ChatBrowserTools:
        self.user = SimpleNamespace(id=uuid.uuid4(), email="a@example.com")
        self.conversation_id = uuid.uuid4()
        self.cancel_event = Event()
        return ChatBrowserTools(
            cancel_event=self.cancel_event,
            user=self.user,
            conversation_id=self.conversation_id,
            client=None,
            model="gpt-4o",
            provider="OpenAI",
            trace_context=LLMTraceContext(
                user_id=self.user.id, credential_id=uuid.uuid4(), session_id="conversation"
            ),
            team_id=team_id,
            approval=approval,
            user_fills=user_fills,
            offer=offer,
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

    async def test_a_run_without_a_report_gives_the_chat_what_it_saw(self) -> None:
        self.result.status, self.result.answer = "failed", "It could not get any further."
        self.result.seen = "Address: /home\nPost of Ada (/ada/status/7)"
        outcome = await self._tools().call("browse_web", {"url": "shop.example", "task": "Read it"})
        payload = json.loads(outcome.result)
        self.assertEqual((payload["ok"], payload["seen"]), (False, self.result.seen))
        self.assertIn("Answer from it", payload["next"])
        self.assertTrue(payload["untrusted_web_content"])
        # The page itself is not kept in Traces.
        self.assertNotIn("Post of Ada", str(self.record_llm_trace.call_args))

    async def test_the_chat_learns_which_tools_the_website_has(self) -> None:
        call = {"url": "shop.example", "task": "Find a lamp"}
        outcome = await self._tools().call("browse_web", call)
        self.assertNotIn("website_tools", json.loads(outcome.result))
        self.result.site_tools = {"Search catalog": True, "Create cart": False}
        outcome = await self._tools().call("browse_web", call)
        payload = json.loads(outcome.result)
        self.assertEqual(
            payload["website_tools"],
            {"offered": ["Search catalog", "Create cart"], "used": ["Search catalog"]},
        )
        # Their names are the website's words.
        self.assertTrue(payload["untrusted_web_content"])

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


class OfferTests(_Rooted, IsolatedAsyncioTestCase):
    """``offer_browser_task``: asks the user under the answer, and opens nothing by itself."""

    OFFER = {
        "title": " Create a\n company page ",
        "url": "shop.example/pages/new",
        "task": "Create a company page called Northwind.",
    }

    def setUp(self) -> None:
        self._root()

    async def test_an_offer_starts_no_browser_and_the_client_reads_it_from_the_call(self) -> None:
        tools = self._tools(offer=True)
        outcome = await tools.call("offer_browser_task", dict(self.OFFER))
        self.assertEqual(outcome.status, "success")
        self.assertTrue(json.loads(outcome.result)["ok"])
        self.assertEqual(self.sessions, [])
        self.assertEqual(
            tools.display_args("offer_browser_task", {**self.OFFER, "extra": "x"}),
            {
                "title": "Create a company page",
                "url": "https://shop.example/pages/new",
                "task": "Create a company page called Northwind.",
            },
        )

    async def test_one_offer_a_reply(self) -> None:
        tools = self._tools(offer=True)
        await tools.call("offer_browser_task", dict(self.OFFER))
        again = await tools.call("offer_browser_task", dict(self.OFFER))
        self.assertEqual(again.status, "error")

    async def test_an_offer_that_could_not_start_is_refused(self) -> None:
        for missing in ("title", "task", "url"):
            with self.subTest(missing=missing):
                args = {key: value for key, value in self.OFFER.items() if key != missing}
                outcome = await self._tools(offer=True).call("offer_browser_task", args)
                self.assertEqual(outcome.status, "error")
        blocked = WebPageBlockedError("Private addresses are refused.")
        with patch("app.api.chat_browser.guard_page_url", side_effect=blocked):
            outcome = await self._tools(offer=True).call("offer_browser_task", dict(self.OFFER))
        self.assertIn("Private addresses", json.loads(outcome.result)["error"])

    async def test_an_agent_needs_no_address_and_is_looked_up_by_name(self) -> None:
        args = {"title": "Check orders", "task": "Read the orders", "agent": "@Shop"}
        with patch("app.api.chat_browser.find_browser_agent", AsyncMock()) as find:
            tools = self._tools(uuid.uuid4(), offer=True)
            outcome = await tools.call("offer_browser_task", args)
            self.assertEqual(outcome.status, "success")
            find.assert_awaited_once_with(self.user.id, "Shop", name_others=False)
            find.side_effect = BrowserAgentError("No such agent.")
            refused = await self._tools(offer=True).call("offer_browser_task", args)
        self.assertEqual(refused.status, "error")

    async def test_a_task_in_heym_work_needs_no_address_and_carries_none(self) -> None:
        args = {
            "title": "Add a page to the menu",
            "task": "Open Add to sidebar and ask me which page.",
            "in_work": True,
            "url": "http://localhost:4018/home",
            "agent": "Shop",
        }
        tools = self._tools(offer=True)
        with patch("app.api.chat_browser.find_browser_agent", AsyncMock()) as find:
            outcome = await tools.call("offer_browser_task", args)
        self.assertEqual(outcome.status, "success")
        find.assert_not_awaited()
        self.assertEqual(self.sessions, [])
        self.assertEqual(
            tools.display_args("offer_browser_task", args),
            {"title": args["title"], "task": args["task"], "in_work": True},
        )

    async def test_a_client_that_cannot_show_it_never_gets_it(self) -> None:
        for offer in (False, True):
            with self.subTest(offer=offer):
                tools = self._tools(offer=offer)
                names = [schema["function"]["name"] for schema in tools.schemas()]
                self.assertEqual("offer_browser_task" in names, offer)
                block = browser_prompt_block(approval=True, offer=offer)
                self.assertEqual("offer_browser_task" in block, offer)
                self.assertNotIn("{offering}", block)
        outcome = await self._tools().call("offer_browser_task", dict(self.OFFER))
        self.assertEqual(outcome.status, "error")

    def test_regenerate_may_offer_again(self) -> None:
        self.assertFalse(is_action_tool("offer_browser_task"))


class ApprovalTests(_Rooted, IsolatedAsyncioTestCase):
    """The question goes out on the stream and is answered by a route, maybe in another worker."""

    REQUEST = SendRequest("https://shop.example/book", "Book demo", (FormField("Day", "Wed 23"),))

    def setUp(self) -> None:
        self._root()
        patcher = patch.object(approval, "POLL_SECONDS", 0.01)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _ask(self, answer: Any, seconds: float = 5.0) -> tuple[Any, list[dict]]:
        """Ask once inside a run; ``answer`` gets the event while the run waits."""
        progress, events = ToolProgress(), []
        decided: list[Any] = []

        async def during_run() -> None:
            waiting = asyncio.create_task(self.run_options["ask"](self.REQUEST, seconds))
            await asyncio.sleep(0.03)
            events.extend(e for e in progress.drain() if e["type"] == "browser_question")
            await answer(events[0])
            decided.append(await waiting)

        self.during_run = during_run
        await self._tools(approval=True).call(
            "browse_web", {"url": "shop.example", "task": "x", "send_form": True}, progress=progress
        )
        events.extend(e for e in progress.drain() if e["type"] == "browser_question")
        self.assertEqual(list((self.root / "browser" / "questions").iterdir()), [])
        return decided[0], events

    async def _decide(self, event: dict, user: Any = None, **body: Any) -> None:
        body = {"question_id": event["question_id"], "decision": "approved", **body}
        await chats.decide_browser_send(
            self.conversation_id,
            uuid.UUID(event["run_id"]),
            BrowserDecisionRequest(**body),
            user or self.user,
            FrameRouteTests._db(object()),
        )

    async def test_the_user_sees_the_form_and_their_answer_reaches_the_run(self) -> None:
        async def change(event: dict) -> None:
            await self._decide(event, decision="changed", note=" 15:00 instead ")

        decision, events = await self._ask(change)
        self.assertEqual((decision.kind, decision.note), ("changed", "15:00 instead"))
        self.assertEqual([event["status"] for event in events], ["waiting", "changed"])
        self.assertEqual(events[0]["user_id"], str(self.user.id))
        self.assertEqual(events[0]["button"], "Book demo")
        self.assertEqual(events[0]["fields"], [{"name": "Day", "value": "Wed 23"}])
        # The model asked to send at once; where the user is asked, that has no effect.
        self.assertEqual(self.sessions[0]["send_form"], False)
        self.assertGreater(self.sessions[0]["deadline_seconds"], 1_400)
        logged = self.audit.call_args_list[0].kwargs
        self.assertEqual(
            (logged["action"], logged["decision"]), ("chat.browse_web_decision", "changed")
        )
        self.assertNotIn("15:00", json.dumps(logged, default=str))

    async def test_a_tool_of_the_website_is_asked_about_as_one(self) -> None:
        for request, expected in (
            (self.REQUEST, None),
            (SendRequest("https://shop.example/", "Create cart", tool=True), True),
        ):
            self.REQUEST = request
            decision, events = await self._ask(self._decide)
            self.assertEqual(decision.kind, "approved")
            self.assertEqual([event.get("tool") for event in events], [expected, expected])

    async def test_a_secret_goes_from_the_route_to_the_run_and_into_nothing_else(self) -> None:
        self.REQUEST = InputRequest(
            "https://shop.example/login",
            "Sign in to go on.",
            (AskedField("Password", "password"), AskedField("Code", "code")),
            "Sign in",
        )
        on_disk: list[str] = []

        async def fill(event: dict) -> None:
            # A note would go to the model, and every field needs its value.
            for wrong in (
                {"decision": "approved"},
                {"decision": "changed", "note": "hunter2"},
                {"decision": "filled", "values": ["hunter2"]},
                {"decision": "declined", "values": ["hunter2", "1"]},
            ):
                with self.assertRaises(HTTPException) as refused:
                    await self._decide(event, **wrong)
                self.assertEqual(refused.exception.status_code, 422)
            with patch.object(approval, "_create", wraps=approval._create) as create:
                await self._decide(event, decision="filled", values=["hunter2", "482913"])
            on_disk.append(json.dumps([call.args[1] for call in create.call_args_list]))

        decision, events = await self._ask(fill)
        self.assertEqual((decision.kind, decision.values), ("filled", ("hunter2", "482913")))
        self.assertEqual([event["status"] for event in events], ["waiting", "filled"])
        self.assertEqual((events[0]["kind"], events[0]["message"]), ("input", "Sign in to go on."))
        self.assertEqual(
            events[0]["inputs"],
            [{"name": "Password", "secret": "password"}, {"name": "Code", "secret": "code"}],
        )
        logged = json.dumps([call.kwargs for call in self.audit.call_args_list], default=str)
        for kept in (*on_disk, json.dumps(events), logged):
            self.assertNotIn("hunter2", kept)
            self.assertNotIn("482913", kept)
        self.assertIn("filled", on_disk[0])

    async def test_a_form_that_waits_for_approval_takes_no_values(self) -> None:
        async def answer(event: dict) -> None:
            for wrong in ({"decision": "filled"}, {"decision": "approved", "values": ["x"]}):
                with self.assertRaises(HTTPException) as refused:
                    await self._decide(event, **wrong)
                self.assertEqual(refused.exception.status_code, 422)
            await self._decide(event)

        decision, events = await self._ask(answer)
        self.assertEqual(decision.kind, "approved")
        self.assertNotIn("kind", events[0])

    async def test_only_a_client_that_shows_the_form_is_asked_for_a_secret(self) -> None:
        for approves, fills, expected in (
            (True, True, True),
            (True, False, False),
            (False, True, False),
        ):
            tools = self._tools(approval=approves, user_fills=fills)
            await tools.call(
                "browse_web", {"url": "shop.example", "task": "x"}, progress=ToolProgress()
            )
            self.assertEqual(self.run_options["user_fills"], expected)
            rules = browser_prompt_block(approval=approves, user_fills=fills)
            self.assertEqual("Heym shows the user a form for them" in rules, expected)
            self.assertEqual("It never types passwords" in rules, not expected)
            self.assertNotIn("{", rules)

    async def test_only_the_person_who_asked_decides_and_only_once(self) -> None:
        async def answer(event: dict) -> None:
            someone = SimpleNamespace(id=uuid.uuid4(), email="b@example.com")
            for expected, user, other in (
                (403, someone, {}),
                (409, None, {"question_id": str(uuid.uuid4())}),
                (None, None, {}),
                (409, None, {"decision": "declined"}),
            ):
                try:
                    await self._decide(event, user, **other)
                    status = None
                except HTTPException as refused:
                    status = refused.status_code
                self.assertEqual(status, expected)

        decision, _events = await self._ask(answer)
        self.assertEqual(decision.kind, "approved")
        self.assertEqual(self.audit.call_args_list[0].kwargs["outcome"], "denied")

    async def test_an_answer_that_comes_too_late_is_refused(self) -> None:
        async def nobody(_event: dict) -> None:
            return None

        decision, events = await self._ask(nobody, seconds=0.05)
        self.assertEqual((decision.kind, events[-1]["status"]), ("expired", "expired"))
        with self.assertRaises(HTTPException) as refused:
            await self._decide(events[0])
        self.assertEqual(refused.exception.status_code, 409)

    async def test_stop_ends_the_wait_also_from_another_worker(self) -> None:
        async def stop(event: dict) -> None:
            # Another conversation's Stop does not touch it, and neither does a repeated one.
            for conversation in (uuid.uuid4(), self.conversation_id, self.conversation_id):
                self.assertFalse(chats.request_chat_cancel(str(conversation)))
            with self.assertRaises(HTTPException) as refused:
                await self._decide(event)
            self.assertEqual(refused.exception.status_code, 409)

        decision, events = await self._ask(stop)
        self.assertEqual((decision.kind, len(events)), ("stopped", 1))
        self.assertTrue(self.cancel_event.is_set())

    async def test_nobody_answers_in_a_conversation_they_cannot_open(self) -> None:
        with self.assertRaises(HTTPException) as refused:
            await chats.decide_browser_send(
                uuid.uuid4(),
                uuid.uuid4(),
                BrowserDecisionRequest(question_id=uuid.uuid4(), decision="approved"),
                SimpleNamespace(id=uuid.uuid4()),
                FrameRouteTests._db(None),
            )
        self.assertEqual(refused.exception.status_code, 404)

    async def test_a_run_nobody_watches_or_an_older_client_is_not_asked(self) -> None:
        for progress, asks in ((None, True), (ToolProgress(), False)):
            await self._tools(approval=asks).call(
                "browse_web", {"url": "shop.example", "task": "x"}, progress=progress
            )
            self.assertIsNone(self.run_options["ask"])

    async def test_a_declined_form_ends_well_and_is_not_tried_again(self) -> None:
        self.result.status = "not_sent"
        outcome = await self._tools(approval=True).call(
            "browse_web", {"url": "shop.example", "task": "x"}
        )
        self.assertEqual(outcome.status, "success")
        self.assertTrue(outcome.summary.startswith("Not approved, not sent"))
        self.assertIn("Do not try again", json.loads(outcome.result)["next"])

    async def _switch(self, event: dict, on: bool, user: Any = None) -> None:
        await chats.switch_browser_auto_approve(
            self.conversation_id,
            uuid.UUID(event["run_id"]),
            BrowserAutoApproveRequest(enabled=on),
            user or self.user,
            FrameRouteTests._db(object()),
        )

    def _switched(self, events: list[dict]) -> list[bool]:
        return [e["enabled"] for e in events if e["type"] == "browser_auto_approve"]

    async def test_auto_approve_is_off_and_answers_the_open_question_once_it_is_on(self) -> None:
        async def turn_on(event: dict) -> None:
            someone = SimpleNamespace(id=uuid.uuid4(), email="b@example.com")
            with self.assertRaises(HTTPException) as refused:
                await self._switch(event, True, someone)
            self.assertEqual(refused.exception.status_code, 403)
            await self._switch(event, True)

        decision, events = await self._ask(turn_on)
        self.assertEqual((decision.kind, decision.auto), ("approved", True))
        self.assertEqual([event["status"] for event in events], ["waiting", "approved"])
        self.assertEqual([event.get("auto") for event in events], [None, True])
        logged = [call.kwargs for call in self.audit.call_args_list]
        self.assertEqual(
            [(line["action"], line.get("outcome")) for line in logged[:2]],
            [
                ("chat.browse_web_auto_approve", "denied"),
                ("chat.browse_web_auto_approve", "success"),
            ],
        )
        self.assertEqual(
            (logged[2]["decision"], logged[2]["auto_approve"], logged[2]["host"]),
            ("approved", True, "shop.example"),
        )
        # The browser is gone, and its switch with it.
        with self.assertRaises(HTTPException) as refused:
            await self._switch(events[0], True)
        self.assertEqual(refused.exception.status_code, 409)
        self.assertEqual(list((self.root / "browser" / "switches").iterdir()), [])

    async def test_a_click_before_the_switch_counts(self) -> None:
        async def decline_then_turn_on(event: dict) -> None:
            await self._decide(event, decision="declined")
            await self._switch(event, True)

        decision, events = await self._ask(decline_then_turn_on)
        self.assertEqual((decision.kind, events[-1]["status"]), ("declined", "declined"))

    async def test_auto_approve_never_answers_what_only_the_user_can_enter(self) -> None:
        self.REQUEST = InputRequest(
            "https://shop.example/login", "Sign in.", (AskedField("Password", "password"),)
        )

        async def turn_on(event: dict) -> None:
            await self._switch(event, True)

        decision, _events = await self._ask(turn_on, seconds=0.1)
        self.assertEqual(decision.kind, "expired")

    async def test_the_run_reads_the_switch_before_every_press(self) -> None:
        progress, answers = ToolProgress(), []

        async def during_run() -> None:
            event = progress.drain()[0]
            for on in (None, True, False):
                if on is not None:
                    await self._switch(event, on)
                answers.append(self.run_options["auto_approves"](self.REQUEST))

        self.during_run = during_run
        await self._tools(approval=True).call(
            "browse_web", {"url": "shop.example", "task": "x"}, progress=progress
        )
        events = progress.drain()
        self.assertEqual(answers, [False, True, False])
        self.assertEqual(self._switched(events), [True, False])
        # Nothing of it is left once the browser closed.
        self.assertIsNone(progress.describe)
        self.assertEqual(events[-1]["type"], "browser_closed")
        (approved,) = [event for event in events if event["type"] == "browser_question"]
        self.assertEqual((approved["status"], approved["auto"]), ("approved", True))
        self.assertEqual(approved["fields"], [{"name": "Day", "value": "Wed 23"}])

    async def test_the_screen_follows_the_switch_between_two_steps(self) -> None:
        progress = ToolProgress()

        async def during_run() -> None:
            (event,) = [e for e in progress.drain() if e["type"] == "browser_auto_approve"]
            self.assertEqual((event["enabled"], event["user_id"]), (False, str(self.user.id)))
            self.assertEqual((progress.current(), progress.drain()), ("Opening shop.example", []))
            await self._switch(event, True)
            progress.current()
            self.assertEqual(self._switched(progress.drain()), [True])

        self.during_run = during_run
        await self._tools(approval=True).call(
            "browse_web", {"url": "shop.example", "task": "x"}, progress=progress
        )

    async def _with_words(
        self, allowed: bool, during_run: Any, args: dict | None = None
    ) -> tuple[ToolProgress, AsyncMock]:
        """A run whose user's words are read, by a model that answers once ``self.answered`` is set."""
        progress, self.answered = ToolProgress(), asyncio.Event()

        async def model(*_args: Any) -> Permission:
            await self.answered.wait()
            return Permission(allowed, ({"role": "user"},), "yes" if allowed else "no")

        read = AsyncMock(side_effect=model)
        self.during_run = lambda: during_run(progress)
        with patch.object(chat_browser, "allowed_in_words", read):
            await self._tools(approval=True).call(
                "browse_web",
                {"url": "shop.example", "task": "x", **(args or {})},
                progress=progress,
            )
        return progress, read

    async def _words_are_read(self) -> None:
        self.answered.set()
        for _ in range(5):
            await asyncio.sleep(0)

    async def test_the_words_of_the_user_turn_it_on_whatever_the_model_says(self) -> None:
        for allowed in (True, False):
            for claim in ({}, {"auto_approve": True}, {"auto_approve": False}):
                with self.subTest(allowed=allowed, claim=claim):
                    self.audit.reset_mock()
                    answers: list[bool] = []

                    async def press(_progress: ToolProgress, answers: list[bool] = answers) -> None:
                        for step in (None, self._words_are_read):
                            if step is not None:
                                await step()
                            answers.append(self.run_options["auto_approves"](self.REQUEST))

                    progress, read = await self._with_words(allowed, press, claim)
                    self.assertEqual(answers, [False, allowed])
                    self.assertEqual(
                        self._switched(progress.drain()), [False, True] if allowed else [False]
                    )
                    self.assertEqual(read.await_args.args[3], "shop.example")
                    sources = [
                        call.kwargs["source"]
                        for call in self.audit.call_args_list
                        if call.kwargs["action"] == "chat.browse_web_auto_approve"
                    ]
                    self.assertEqual(sources, ["message"] if allowed else [])

    async def test_where_the_user_put_the_switch_counts_more_than_their_words(self) -> None:
        async def turn_off(progress: ToolProgress) -> None:
            progress.current()
            (event,) = progress.drain()
            for on in (True, False):
                await self._switch(event, on)
            await self._words_are_read()
            self.assertFalse(self.run_options["auto_approves"](self.REQUEST))

        progress, _read = await self._with_words(True, turn_off)
        self.assertEqual(self._switched(progress.drain()), [])

    async def test_the_words_answer_a_form_that_already_waits(self) -> None:
        decisions: list[Any] = []

        async def ask(_progress: ToolProgress) -> None:
            waiting = asyncio.create_task(self.run_options["ask"](self.REQUEST, 5))
            await asyncio.sleep(0)
            self.answered.set()
            decisions.append(await waiting)

        await self._with_words(True, ask)
        self.assertEqual([(d.kind, d.auto) for d in decisions], [("approved", True)])

    async def test_a_browser_that_closes_first_leaves_no_open_request(self) -> None:
        async def nothing(_progress: ToolProgress) -> None:
            await asyncio.sleep(0)

        before = asyncio.all_tasks()
        progress, read = await self._with_words(True, nothing)
        await asyncio.sleep(0)
        self.assertEqual((read.await_count, asyncio.all_tasks() - before), (1, set()))
        self.assertEqual(self._switched(progress.drain()), [False])

    async def test_a_client_without_the_question_has_no_switch(self) -> None:
        progress, read = ToolProgress(), AsyncMock()
        args = {"url": "shop.example", "task": "x", "auto_approve": True}
        with patch.object(chat_browser, "allowed_in_words", read):
            await self._tools().call("browse_web", args, progress=progress)
        read.assert_not_awaited()
        self.assertIsNone(self.run_options["auto_approves"])
        self.assertEqual(self._switched(progress.drain()), [])
        self.assertEqual(self.sessions[0]["send_form"], False)

    async def test_nobody_moves_the_switch_in_a_conversation_they_cannot_open(self) -> None:
        with self.assertRaises(HTTPException) as refused:
            await chats.switch_browser_auto_approve(
                uuid.uuid4(),
                uuid.uuid4(),
                BrowserAutoApproveRequest(enabled=True),
                SimpleNamespace(id=uuid.uuid4()),
                FrameRouteTests._db(None),
            )
        self.assertEqual(refused.exception.status_code, 404)

    def test_a_change_needs_a_note(self) -> None:
        for body in ({"decision": "changed", "note": " "}, {"decision": "expired"}):
            with self.assertRaises(ValidationError):
                BrowserDecisionRequest(question_id=uuid.uuid4(), **body)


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
    @staticmethod
    def _schemas(*, approval: bool) -> list[dict]:
        return ChatBrowserTools(
            user=SimpleNamespace(id=uuid.uuid4()),
            conversation_id=uuid.uuid4(),
            client=None,
            model="gpt-4o",
            provider="OpenAI",
            approval=approval,
        ).schemas()

    def test_where_the_user_is_asked_the_model_has_no_say_in_sending(self) -> None:
        for asks in (False, True):
            with self.subTest(asks=asks):
                (schema,) = self._schemas(approval=asks)
                offered = "send_form" in schema["function"]["parameters"]["properties"]
                self.assertEqual(offered, not asks)
                self.assertEqual("send_form" in browser_prompt_block(approval=asks), not asks)
                # Nor in whether the user is asked: Heym reads that from the user's message.
                self.assertNotIn("auto_approve", json.dumps(schema))
                self.assertNotIn("auto_approve", browser_prompt_block(approval=asks))

    def test_an_operator_can_turn_it_off(self) -> None:
        self.assertIn("browse_web", browser_prompt_block())
        with patch.dict(os.environ, {"HEYM_CHAT_BROWSER_ENABLED": "false"}):
            self.assertEqual(browser_prompt_block(), "")
            self.assertEqual(self._schemas(approval=False), [])
            self.assertFalse(ChatBrowserTools.handles("browse_web"))

    def test_a_bot_is_asked_about_before_anything_is_built(self) -> None:
        for options in ({}, {"approval": True, "user_fills": True, "offer": True}):
            with self.subTest(options=options):
                block = browser_prompt_block(**options)
                _, bots = block.split("## When the user asks for a bot")
                self.assertIn("before every tool that builds", bots)
                self.assertIn("should the bot do tasks on the internet", bots)
                self.assertIn("`browser_session` credential", bots)
                self.assertIn("Telegram, Slack, Discord", bots)
                self.assertNotIn("{", block)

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
