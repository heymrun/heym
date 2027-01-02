"""The list of requests: everybody finds their own, and nothing about anybody else's."""

import json
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import delete

from app.api.hitl import count_approvals, get_approval, list_approvals, list_waiting_browsers
from app.config import settings
from app.db.models import (
    Board,
    BoardCard,
    BoardCardRun,
    BoardColumn,
    Dashboard,
    DashboardConversation,
    DashboardShare,
    DashboardWidget,
    GeneratedFile,
    HITLRequest,
    Workflow,
)
from app.db.session import async_session_maker
from app.models.review_schemas import (
    ApprovalCountResponse,
    ApprovalItem,
    ApprovalListResponse,
    WaitingBrowserItem,
)
from app.services.chat_browser.approval import (
    AskedField,
    Decision,
    FormField,
    InputRequest,
    Question,
    SendRequest,
    answer_question,
)
from tests.approval_fixtures import SLACK_APPROVAL, SLACK_BUTTONS, SLACK_FORM, DecisionCase

FORM = SendRequest("https://portal.example/submit", "Submit", (FormField("Reference", "42"),))


class ApprovalListCase(DecisionCase):
    async def listed(self, user_id: uuid.UUID, **params: object) -> ApprovalListResponse:
        values = {
            "state": "waiting",
            "source": None,
            "include_others": False,
            "limit": 50,
            "offset": 0,
            **params,
        }
        async with async_session_maker() as db:
            return await list_approvals(current_user=await self.user(user_id), db=db, **values)

    async def ids(self, user_id: uuid.UUID, **params: object) -> list[uuid.UUID]:
        return [item.id for item in (await self.listed(user_id, **params)).items]

    async def one(self, user_id: uuid.UUID, request_id: uuid.UUID) -> ApprovalItem:
        async with async_session_maker() as db:
            return await get_approval(request_id, await self.user(user_id), db)

    async def counted(self, user_id: uuid.UUID) -> ApprovalCountResponse:
        async with async_session_maker() as db:
            return await count_approvals(await self.user(user_id), db)

    async def browsers(self, user_id: uuid.UUID) -> list[WaitingBrowserItem]:
        async with async_session_maker() as db:
            return await list_waiting_browsers(await self.user(user_id), db)

    async def add(self, *rows: object) -> None:
        async with async_session_maker() as db:
            for row in rows:
                db.add(row)
                await db.flush()
            await db.commit()

    async def page(
        self, name: str, owner_id: uuid.UUID | None = None, **chart: object
    ) -> uuid.UUID:
        """A page with one review widget; ``chart`` is what its settings chose."""
        owner = owner_id or self.user_id
        page_id, widget_workflow = uuid.uuid4(), uuid.uuid4()
        data = {"label": "reviews", "chartType": "hitl", **chart}
        await self.add(
            Dashboard(id=page_id, owner_id=owner, name=name),
            Workflow(
                id=widget_workflow,
                owner_id=owner,
                name=name,
                kind="dashboard_widget",
                nodes=[{"id": "chart", "type": "chartOutput", "data": data}],
                edges=[],
            ),
            DashboardWidget(dashboard_id=page_id, workflow_id=widget_workflow, chart_type="hitl"),
        )
        self.addAsyncCleanup(self._remove_page, page_id, widget_workflow)
        return page_id

    async def _remove_page(self, page_id: uuid.UUID, widget_workflow: uuid.UUID) -> None:
        async with async_session_maker() as db:
            await db.execute(delete(Dashboard).where(Dashboard.id == page_id))
            await db.execute(delete(Workflow).where(Workflow.id == widget_workflow))
            await db.commit()

    async def remove_board(self, board_id: uuid.UUID) -> None:
        async with async_session_maker() as db:
            await db.execute(delete(Board).where(Board.id == board_id))
            await db.commit()

    async def share_page(self, page_id: uuid.UUID, user_id: uuid.UUID) -> None:
        await self.add(DashboardShare(dashboard_id=page_id, user_id=user_id, permission="read"))

    async def chat(self, title: str, owner_id: uuid.UUID, **values: object) -> uuid.UUID:
        chat_id = uuid.uuid4()
        await self.add(DashboardConversation(id=chat_id, user_id=owner_id, title=title, **values))
        return chat_id


class WhoseRequestTests(ApprovalListCase):
    async def test_everyone_who_can_open_the_flow_finds_it_and_nobody_else(self) -> None:
        request_id = await self.ask()
        for user_id in (self.user_id, self.colleague_id):
            with self.subTest(user_id):
                (item,) = (await self.listed(user_id)).items
                self.assertEqual(item.id, request_id)
                self.assertTrue(item.can_decide)
                self.assertEqual(item.workflow_id, self.workflow_id)
                self.assertEqual((await self.counted(user_id)).total, 1)
                self.assertEqual(
                    (await self.counted(user_id)).workflows, {str(self.workflow_id): 1}
                )
        self.assertEqual(await self.ids(self.stranger_id), [])
        self.assertEqual((await self.counted(self.stranger_id)).total, 0)
        await self.refused(404, self.one(self.stranger_id, request_id))

    async def test_a_request_with_names_waits_only_for_those_people(self) -> None:
        request_id = await self.ask(deciders=(self.colleague_id,))
        self.assertEqual(await self.ids(self.colleague_id), [request_id])
        self.assertEqual(await self.ids(self.user_id), [])
        self.assertEqual((await self.counted(self.user_id)).total, 0)

        (item,) = (await self.listed(self.user_id, include_others=True)).items
        self.assertFalse(item.can_decide)
        self.assertEqual(item.deciders, ["Alex Morgan"])

    async def test_a_named_person_reads_the_request_but_not_which_run_it_is(self) -> None:
        request_id = await self.ask(deciders=(self.stranger_id,))
        (item,) = (await self.listed(self.stranger_id)).items
        self.assertEqual((item.id, item.can_decide), (request_id, True))
        self.assertIsNone(item.workflow_id)
        self.assertIsNone(item.execution_history_id)
        count = await self.counted(self.stranger_id)
        self.assertEqual((count.total, count.workflows), (1, {}))

    async def test_an_administrator_gets_their_own_list(self) -> None:
        request_id = await self.ask()
        stranger = await self.user(self.stranger_id)
        with patch.object(settings, "admin_emails", stranger.email):
            self.assertEqual(await self.ids(self.stranger_id), [])
            self.assertEqual(await self.ids(self.stranger_id, include_others=True), [])
            self.assertEqual(await self.ids(self.stranger_id, state="decided"), [])
            self.assertEqual((await self.counted(self.stranger_id)).total, 0)
            # They can open the flow, so a link to one request works as before.
            self.assertEqual((await self.one(self.stranger_id, request_id)).id, request_id)

    async def test_no_link_and_no_key_leaves_the_server(self) -> None:
        file = {"id": str(uuid.uuid4()), "download_url": "https://heym.example/f/secret-link"}
        request_id = await self.ask(
            public_token=f"public-token-{uuid.uuid4().hex}",
            original_agent_output={**SLACK_APPROVAL, "_generated_files": [file]},
            execution_snapshot={"seeded_review": True, "inputs": {"password": "hunter2"}},
        )
        answer = (await self.listed(self.user_id)).model_dump_json()
        answer += (await self.one(self.user_id, request_id)).model_dump_json()
        internals = SLACK_APPROVAL["_slack"]
        for secret in (
            "public-token",
            internals["key"],
            internals["credentialId"],
            "secret-link",
            "hunter2",
        ):
            self.assertNotIn(secret, answer)


class WhatIsAskedTests(ApprovalListCase):
    async def test_the_next_deadline_comes_first_and_a_past_one_is_closed(self) -> None:
        now = datetime.now(timezone.utc)
        later = await self.ask(expires_at=now + timedelta(days=5))
        soon = await self.ask(expires_at=now + timedelta(minutes=8))
        over = await self.ask(expires_at=now - timedelta(minutes=1))
        self.assertEqual(await self.ids(self.user_id), [soon, later])
        (closed,) = (await self.listed(self.user_id, state="decided")).items
        self.assertEqual((closed.id, closed.status, closed.can_decide), (over, "expired", False))
        self.assertIsNone(closed.answered)

    async def test_pages_of_the_list_add_up(self) -> None:
        now = datetime.now(timezone.utc)
        wanted = [await self.ask(expires_at=now + timedelta(hours=hour)) for hour in range(1, 6)]
        first = await self.listed(self.user_id, limit=2)
        self.assertEqual(first.total, 5)
        rest = await self.ids(self.user_id, limit=3, offset=2)
        self.assertEqual([item.id for item in first.items] + rest, wanted)

    async def test_only_the_chosen_flow_or_step(self) -> None:
        first = await self.ask(agent_node_id="a1")
        second = await self.ask(agent_node_id="b2")
        flow = str(self.workflow_id)
        self.assertCountEqual(await self.ids(self.user_id, source=[flow]), [first, second])
        self.assertEqual(await self.ids(self.user_id, source=[f"{flow}:b2"]), [second])
        self.assertEqual(await self.ids(self.user_id, source=[str(uuid.uuid4())]), [])
        # Asking for a flow by its id opens nothing.
        self.assertEqual(await self.ids(self.stranger_id, source=[flow], include_others=True), [])
        await self.refused(422, self.listed(self.user_id, source=["not-an-id"]))

    async def test_a_choice_and_a_form_come_with_their_question(self) -> None:
        await self.ask(original_agent_output=SLACK_BUTTONS)
        (item,) = (await self.listed(self.user_id)).items
        self.assertEqual(item.question.kind, "choice")
        self.assertEqual([option.value for option in item.question.options], ["berlin", "munich"])

    async def test_files_are_listed_for_whoever_can_open_them(self) -> None:
        file_id = uuid.uuid4()
        await self.add(
            GeneratedFile(
                id=file_id,
                owner_id=self.user_id,
                filename="contract.docx",
                storage_path="x/contract.docx",
                mime_type="application/msword",
                size_bytes=12,
            )
        )
        output = {"text": "Dear buyer", "_generated_files": [{"id": str(file_id)}, {"id": "x"}, 1]}
        request_id = await self.ask(original_agent_output=output)
        (file,) = (await self.one(self.user_id, request_id)).files
        self.assertEqual((file.filename, file.size_bytes), ("contract.docx", 12))
        self.assertEqual((await self.one(self.colleague_id, request_id)).files, [])


class WhereItIsAskedTests(ApprovalListCase):
    async def places(self, user_id: uuid.UUID) -> list[tuple[str, str]]:
        (item,) = (await self.listed(user_id)).items
        return [(place.kind, place.name) for place in item.asked_in]

    async def test_pages_are_named_only_for_who_can_open_them(self) -> None:
        await self.ask()
        flow = str(self.workflow_id)
        shown = await self.page("Contract review", hitlWorkflowId=flow)
        await self.page("Every review")
        await self.page("Another step", hitlWorkflowId=flow, hitlNodeId="b2")
        await self.page("Another flow", hitlWorkflowId=str(uuid.uuid4()))
        several = [{"workflowId": str(uuid.uuid4())}, {"workflowId": flow, "nodeId": "a1"}]
        await self.page("Several flows", hitlSources=several)
        self.assertEqual(
            await self.places(self.user_id),
            [("page", "Contract review"), ("page", "Every review"), ("page", "Several flows")],
        )
        self.assertEqual(await self.places(self.colleague_id), [])
        self.assertEqual((await self.counted(self.colleague_id)).pages, {})

        await self.share_page(shown, self.colleague_id)
        self.assertEqual(await self.places(self.colleague_id), [("page", "Contract review")])
        self.assertEqual((await self.counted(self.colleague_id)).pages, {str(shown): 1})

    async def test_a_page_without_a_choice_shows_only_what_its_reader_decides(self) -> None:
        await self.ask(deciders=(self.colleague_id,))
        await self.page("Every review")
        (item,) = (await self.listed(self.user_id, include_others=True)).items
        self.assertEqual(item.asked_in, [])

    async def test_slack_with_its_channel_and_the_chat_of_its_owner(self) -> None:
        chat_id = await self.chat("Tell the client", self.user_id)
        question = {"kind": "approval", "slack_channel": "#contracts"}
        await self.ask(
            original_agent_output=SLACK_APPROVAL, question=question, conversation_id=chat_id
        )
        self.assertEqual(
            await self.places(self.user_id), [("slack", "#contracts"), ("chat", "Tell the client")]
        )
        self.assertEqual(await self.places(self.colleague_id), [("slack", "#contracts")])

    async def test_the_board_its_card_is_on(self) -> None:
        request_id = await self.ask()
        run_id = (await self.request(request_id)).execution_history_id
        board_id, column_id, card_id = (uuid.uuid4() for _ in range(3))
        await self.add(
            Board(id=board_id, owner_id=self.user_id, name="Decision desk"),
            BoardColumn(id=column_id, board_id=board_id, name="Review", position=0),
            BoardCard(id=card_id, board_id=board_id, column_id=column_id, title="Contract"),
            BoardCardRun(card_id=card_id, column_id=column_id, execution_history_id=run_id),
        )
        self.addAsyncCleanup(self.remove_board, board_id)
        self.assertEqual(await self.places(self.user_id), [("board", "Decision desk")])
        self.assertEqual((await self.counted(self.user_id)).boards, {str(board_id): 1})
        self.assertEqual(await self.places(self.colleague_id), [])
        self.assertEqual((await self.counted(self.colleague_id)).boards, {})


class HowItEndedTests(ApprovalListCase):
    async def closed(self, user_id: uuid.UUID, request_id: uuid.UUID) -> ApprovalItem:
        (item,) = (await self.listed(user_id, state="decided")).items
        self.assertEqual(item, await self.one(user_id, request_id))
        return item

    async def test_everybody_sees_who_decided_and_where(self) -> None:
        page_id = await self.page("Contract review", hitlWorkflowId=str(self.workflow_id))
        request_id = await self.ask()
        place = {"kind": "page", "id": str(page_id)}
        await self.decide(request_id, self.user_id, action="accept", place=place)
        self.assertEqual(await self.ids(self.user_id), [])
        self.assertEqual((await self.counted(self.colleague_id)).total, 0)

        mine = (await self.closed(self.user_id, request_id)).answered
        self.assertTrue(mine.by_you)
        self.assertEqual((mine.place.kind, mine.place.name), ("page", "Contract review"))
        theirs = (await self.closed(self.colleague_id, request_id)).answered
        self.assertFalse(theirs.by_you)
        self.assertEqual(theirs.by_name, mine.by_name)
        # They cannot open that page: they learn that it was a page, not which one.
        self.assertEqual(
            (theirs.place.kind, theirs.place.name, theirs.place.id), ("page", "", None)
        )

    async def test_a_place_of_the_app_itself_keeps_its_id(self) -> None:
        request_id = await self.ask()
        place = {"kind": "space", "id": "a81d22ef"}
        await self.decide(request_id, self.colleague_id, action="accept", place=place)
        found = (await self.closed(self.user_id, request_id)).answered.place
        self.assertEqual((found.kind, found.id, found.name), ("space", "a81d22ef", ""))

    async def test_the_words_of_the_answer(self) -> None:
        agent, slack = {"text": "Dear buyer"}, SLACK_APPROVAL
        choice, form = SLACK_BUTTONS, SLACK_FORM
        cases = (
            (agent, {"action": "accept"}, "approved", None, None, None),
            (
                agent,
                {"action": "edit", "edited_text": "Dear Ms Weber"},
                "edited",
                None,
                "Dear Ms Weber",
                None,
            ),
            (
                agent,
                {"action": "changes", "note": "Shorter"},
                "changes_requested",
                "Shorter",
                None,
                None,
            ),
            (
                agent,
                {"action": "refuse", "refusal_reason": "Too early"},
                "rejected",
                "Too early",
                None,
                None,
            ),
            (
                slack,
                {"action": "changes", "note": "Shorter"},
                "changes_requested",
                "Shorter",
                None,
                None,
            ),
            (
                choice,
                {"action": "answer", "choice": "munich"},
                "answered",
                None,
                None,
                {"choice": {"label": "Munich", "value": "munich"}},
            ),
            (
                form,
                {"action": "answer", "values": {"count": "3"}},
                "answered",
                None,
                None,
                {"values": {"count": "3", "remark": None}},
            ),
            (form, {"action": "refuse"}, "declined", None, None, None),
        )
        for output, body, status, note, edited, answer in cases:
            with self.subTest(body, output=sorted(output)):
                request_id = await self.ask(original_agent_output=output)
                await self.decide(request_id, self.user_id, **body)
                item = await self.one(self.user_id, request_id)
                self.assertEqual(item.status, status)
                self.assertEqual(item.answered.note, note)
                self.assertEqual(item.answered.edited_text, edited)
                self.assertEqual(item.answered.answer, answer)

    async def test_the_second_one_finds_out_who_was_first(self) -> None:
        request_id = await self.ask()
        await self.decide(request_id, self.colleague_id, action="refuse")
        await self.refused(409, self.decide(request_id, self.user_id, action="accept"))
        item = await self.one(self.user_id, request_id)
        self.assertEqual((item.status, item.answered.by_name), ("rejected", "Alex Morgan"))

    async def test_a_cancelled_run_closes_its_request(self) -> None:
        request_id = await self.ask()
        async with async_session_maker() as db:
            (await db.get(HITLRequest, request_id)).status = "cancelled"
            await db.commit()
        item = await self.closed(self.user_id, request_id)
        self.assertEqual((item.status, item.can_decide, item.answered), ("cancelled", False, None))


class BrowserFormTests(ApprovalListCase):
    """The form a browser waits with is for the person who started it, in every list."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = patch("app.services.chat_browser.approval.browser_root", return_value=self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        # A team's chat: the colleague reads along but did not start the browser.
        self.chat_id = await self.chat("Upload the contract", self.user_id, team_id=self.team_id)

    def question(self, chat_id: uuid.UUID, seconds: float = 60) -> tuple[Question, uuid.UUID]:
        run_id = uuid.uuid4()
        question = Question(chat_id, run_id, self.user_id)
        question.open(FORM, seconds)
        return question, run_id

    async def test_only_the_person_who_started_it_sees_it(self) -> None:
        question, run_id = self.question(self.chat_id)
        found = await self.listed(self.user_id)
        self.assertEqual((found.total, found.items), (0, []))
        (form,) = found.browser_forms
        self.assertEqual(
            (form.question_id, form.run_id, form.conversation_id, form.conversation_title),
            (question.id, run_id, self.chat_id, "Upload the contract"),
        )
        self.assertEqual((form.url, form.button), (FORM.url, "Submit"))
        self.assertEqual([(f.name, f.value) for f in form.fields], [("Reference", "42")])
        self.assertFalse(form.tool)
        self.assertEqual((await self.counted(self.user_id)).total, 1)
        for user_id in (self.colleague_id, self.stranger_id):
            self.assertEqual((await self.listed(user_id)).browser_forms, [])
            self.assertEqual((await self.counted(user_id)).total, 0)

    async def test_a_tool_of_a_website_is_named_as_one(self) -> None:
        Question(self.chat_id, uuid.uuid4(), self.user_id).open(replace(FORM, tool=True), 60)
        (form,) = (await self.listed(self.user_id)).browser_forms
        self.assertEqual((form.tool, form.button), (True, "Submit"))

    async def test_it_stands_only_in_the_whole_list_of_what_waits(self) -> None:
        self.question(self.chat_id)
        for params in ({"source": [str(self.workflow_id)]}, {"offset": 50}, {"state": "decided"}):
            with self.subTest(params):
                self.assertEqual((await self.listed(self.user_id, **params)).browser_forms, [])

    async def test_a_password_the_browser_asks_for_is_entered_only_in_the_chat(self) -> None:
        question = Question(self.chat_id, uuid.uuid4(), self.user_id, inputs=1)
        asked = InputRequest(
            "https://portal.example/login",
            "Sign in",
            inputs=(AskedField("Password", "password"),),
            fields=(FormField("Email", "ann@test.example"),),
        )
        question.open(asked, 60)
        found = await self.listed(self.user_id)
        self.assertEqual(found.browser_forms, [])
        (waiting,) = found.browser_inputs
        self.assertEqual(
            (waiting.question_id, waiting.conversation_title, waiting.url, waiting.message),
            (question.id, "Upload the contract", asked.url, "Sign in"),
        )
        self.assertEqual((await self.counted(self.user_id)).total, 1)
        # What the page holds and asks for is in the chat, not in the list or on the disk.
        (stored,) = (self.root / "questions" / self.chat_id.hex).glob("*.json")
        for shown in (stored.read_text(), waiting.model_dump_json()):
            self.assertNotIn("ann@test.example", shown)
            self.assertNotIn("Password", shown)
        for user_id in (self.colleague_id, self.stranger_id):
            self.assertEqual((await self.listed(user_id)).browser_inputs, [])
            self.assertEqual((await self.counted(user_id)).total, 0)

    async def test_the_header_hears_only_of_the_users_own_waiting_browsers(self) -> None:
        self.question(self.chat_id)
        question = Question(self.chat_id, uuid.uuid4(), self.user_id, inputs=0)
        question.open(InputRequest("https://portal.example", "Confirm on your phone"), 30)
        waiting = await self.browsers(self.user_id)
        # The one that ends first comes first.
        self.assertEqual([browser.kind for browser in waiting], ["input", "approval"])
        self.assertEqual({browser.conversation_id for browser in waiting}, {self.chat_id})
        self.assertEqual(
            {browser.conversation_title for browser in waiting}, {"Upload the contract"}
        )
        for user_id in (self.colleague_id, self.stranger_id):
            self.assertEqual(await self.browsers(user_id), [])

    async def test_an_answer_the_end_and_a_lost_chat_take_it_away(self) -> None:
        answered, run_id = self.question(self.chat_id)
        answer_question(self.chat_id, run_id, answered.id, self.user_id, Decision("declined"))
        self.question(self.chat_id, seconds=-1)
        self.question(await self.chat("Another person's chat", self.stranger_id))
        self.question(uuid.uuid4())
        (self.root / "questions" / self.chat_id.hex / f"{uuid.uuid4().hex}.json").write_text("{")
        (self.root / "questions" / self.chat_id.hex / f"{uuid.uuid4().hex}.json").write_text(
            json.dumps({"question_id": str(uuid.uuid4()), "user_id": str(self.user_id)})
        )
        self.assertEqual((await self.listed(self.user_id)).browser_forms, [])
        self.assertEqual((await self.counted(self.user_id)).total, 0)


class PageWidgetTests(ApprovalListCase):
    """A widget on a shared page also shows a named person the requests that name them."""

    async def test_a_named_person_sees_the_widget_and_only_their_request(self) -> None:
        from app.api.dashboards import get_dashboard
        from app.api.hitl import list_hitl_inbox

        page_id = await self.page("Decision desk", hitlWorkflowId=str(self.workflow_id))
        await self.share_page(page_id, self.stranger_id)
        for_owner = await self.ask()
        stranger = await self.user(self.stranger_id)
        async with async_session_maker() as db:
            self.assertEqual((await get_dashboard(page_id, stranger, db)).widgets, [])
            with self.assertRaises(HTTPException) as refused:
                await list_hitl_inbox(stranger, db, workflow_id=self.workflow_id, node_id=None)
            self.assertEqual(refused.exception.status_code, 403)

        named = await self.ask(deciders=(self.stranger_id,))
        async with async_session_maker() as db:
            (widget,) = (await get_dashboard(page_id, stranger, db)).widgets
            self.assertEqual(widget.hitl_layout, "cards")
            inbox = await list_hitl_inbox(stranger, db, workflow_id=self.workflow_id, node_id=None)
        self.assertEqual([item.id for item in inbox.items], [named])
        self.assertNotIn(for_owner, await self.ids(self.stranger_id, include_others=True))
