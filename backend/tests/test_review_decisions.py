"""Every answer is stored the same way: what, by whom, where, and only the first one."""

import asyncio
import json
import uuid
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.api.ai_assistant import resolve_hitl_review_tool
from app.api.hitl import list_hitl_inbox, submit_hitl_decision
from app.db.session import async_session_maker
from app.models.review_schemas import HITLDecisionPlace
from app.models.schemas import HITLDecisionRequest
from app.services.slack_interactions import answer_for_action, heym_note, record_answer
from tests.approval_fixtures import (
    SLACK_APPROVAL,
    SLACK_BUTTONS,
    SLACK_FORM,
    DecisionCase,
)


class WhoAndWhereTest(DecisionCase):
    async def test_an_answer_on_a_page_keeps_the_person_and_the_page(self) -> None:
        request_id = await self.ask()
        page = str(uuid.uuid4())

        background = await self.decide(
            request_id,
            self.colleague_id,
            action="accept",
            place=HITLDecisionPlace(kind="page", id=page),
        )

        row = await self.request(request_id)
        self.assertEqual((row.status, row.decision), ("resolved", "accept"))
        self.assertEqual(row.decided_by_user_id, self.colleague_id)
        self.assertEqual(row.decided_by_name, "Alex Morgan")
        self.assertEqual((row.decided_in, row.decided_in_id), ("page", page))
        background.add_task.assert_called_once()

    async def test_an_answer_through_the_link_has_no_name_without_a_session(self) -> None:
        request_id = await self.ask()
        token = (await self.request(request_id)).public_token
        async with async_session_maker() as db:
            await submit_hitl_decision(
                token,
                HITLDecisionRequest(action="refuse", refusal_reason="No"),
                MagicMock(),
                db,
                None,
            )

        row = await self.request(request_id)
        self.assertEqual((row.decided_in, row.decided_by_name), ("link", None))
        self.assertEqual(row.refusal_reason, "No")

    async def test_an_answer_in_chat_keeps_the_conversation(self) -> None:
        request_id = await self.ask()
        conversation = str(uuid.uuid4())
        with patch("app.api.ai_assistant.spawn_background_task", side_effect=lambda c: c.close()):
            async with async_session_maker() as db:
                result = json.loads(
                    await resolve_hitl_review_tool(
                        db,
                        self.colleague_id,
                        action="changes",
                        request_id=str(request_id),
                        note="Shorter",
                        conversation_id=conversation,
                    )
                )

        self.assertEqual(result["decision"], "changes")
        row = await self.request(request_id)
        self.assertEqual((row.decided_in, row.decided_in_id), ("chat", conversation))
        self.assertEqual(row.decided_by_name, "Alex Morgan")
        self.assertEqual(row.answer, {"note": "Shorter"})
        self.assertEqual(row.resolved_output["decision"], "changes_requested")
        self.assertEqual(row.resolved_output["changeNote"], "Shorter")
        self.assertEqual(row.resolved_output["hitlHistory"][0]["changeNote"], "Shorter")

    async def test_an_answer_in_slack_keeps_the_slack_name_and_channel(self) -> None:
        request_id = await self.ask(original_agent_output=SLACK_BUTTONS, kind="choice")
        async with async_session_maker() as db:
            row = await db.merge(await self.request(request_id))
            answer = answer_for_action(row, "heym_choice:1", {"id": "U1", "name": "jonas"})
            self.assertTrue(await record_answer(db, row, answer))

        row = await self.request(request_id)
        self.assertEqual((row.decided_in, row.decided_in_id), ("slack", "C1"))
        self.assertEqual(row.decided_by_name, "jonas")
        self.assertEqual(row.answer, {"choice": {"label": "Munich", "value": "munich"}})
        self.assertEqual(row.resolved_output["choice"]["value"], "munich")
        self.assertEqual(row.resolved_output["answeredIn"], "slack")


class FirstAnswerCountsTest(DecisionCase):
    async def test_two_people_at_once(self) -> None:
        request_id = await self.ask()
        results = await asyncio.gather(
            self.decide(request_id, self.user_id, action="accept"),
            self.decide(request_id, self.colleague_id, action="refuse"),
            return_exceptions=True,
        )

        lost = [result for result in results if isinstance(result, HTTPException)]
        won = [result for result in results if isinstance(result, MagicMock)]
        self.assertEqual([error.status_code for error in lost], [409])
        self.assertEqual(len(won), 1)
        won[0].add_task.assert_called_once()
        row = await self.request(request_id)
        winner = (self.user_id, "accept") if results[0] in won else (self.colleague_id, "refuse")
        self.assertEqual((row.decided_by_user_id, row.decision), winner)

    async def test_heym_after_slack(self) -> None:
        request_id = await self.ask(original_agent_output=SLACK_APPROVAL)
        async with async_session_maker() as db:
            row = await db.merge(await self.request(request_id))
            answer = answer_for_action(row, "heym_approve", {"id": "U1", "name": "jonas"})
            self.assertTrue(await record_answer(db, row, answer))

        await self.refused(409, self.decide(request_id, self.user_id, action="refuse"))
        self.assertEqual((await self.request(request_id)).decided_by_name, "jonas")


class ChoiceAndFormTest(DecisionCase):
    async def test_a_choice_reaches_the_flow_from_heym(self) -> None:
        request_id = await self.ask(original_agent_output=SLACK_BUTTONS, kind="choice")

        background = await self.decide(request_id, self.user_id, action="answer", choice="berlin")

        row = await self.request(request_id)
        output = row.resolved_output
        self.assertEqual(output["choice"], {"label": "Berlin", "value": "berlin"})
        self.assertEqual(output["answeredIn"], "heym")
        self.assertEqual(output["answeredBy"], {"id": "", "name": "Concurrency fixture"})
        self.assertEqual(output["decision"], "accepted")
        self.assertNotIn("_slack", output)
        # The run goes on, and the buttons in Slack go away.
        self.assertEqual(background.add_task.call_count, 2)
        self.assertIn("*Berlin* chosen in Heym by Concurrency fixture", heym_note(row))

    async def test_a_form_reaches_the_flow_from_heym(self) -> None:
        request_id = await self.ask(original_agent_output=SLACK_FORM, kind="form")
        await self.decide(
            request_id, self.user_id, action="answer", values={"count": 40, "other": "x"}
        )
        output = (await self.request(request_id)).resolved_output
        self.assertEqual(output["values"], {"count": "40", "remark": None})

    async def test_neither_can_be_approved_empty(self) -> None:
        cases = [
            (SLACK_BUTTONS, "choice", {"action": "accept"}),
            (SLACK_BUTTONS, "choice", {"action": "edit", "edited_text": "x"}),
            (SLACK_BUTTONS, "choice", {"action": "changes", "note": "x"}),
            (SLACK_BUTTONS, "choice", {"action": "answer"}),
            (SLACK_BUTTONS, "choice", {"action": "answer", "choice": "hamburg"}),
            (SLACK_FORM, "form", {"action": "accept"}),
            (SLACK_FORM, "form", {"action": "answer", "values": {}}),
            (SLACK_FORM, "form", {"action": "answer", "values": {"count": "many"}}),
        ]
        for output, kind, body in cases:
            with self.subTest(kind=kind, body=body):
                request_id = await self.ask(original_agent_output=output, kind=kind)
                await self.refused(422, self.decide(request_id, self.user_id, **body))
                self.assertEqual((await self.request(request_id)).status, "pending")

    async def test_i_do_not_know_closes_it_without_an_answer(self) -> None:
        request_id = await self.ask(original_agent_output=SLACK_BUTTONS, kind="choice")
        await self.decide(request_id, self.user_id, action="refuse")
        output = (await self.request(request_id)).resolved_output
        self.assertEqual((output["decision"], output["choice"]), ("refused", None))

    async def test_an_approval_takes_no_answer(self) -> None:
        request_id = await self.ask()
        await self.refused(
            422, self.decide(request_id, self.user_id, action="answer", choice="berlin")
        )


class ChangesTest(DecisionCase):
    async def test_a_note_is_needed(self) -> None:
        request_id = await self.ask()
        detail = await self.refused(
            422, self.decide(request_id, self.user_id, action="changes", note="  ")
        )
        self.assertEqual(detail, "Write what should change.")

    async def test_a_slack_step_gets_what_its_own_button_sends(self) -> None:
        request_id = await self.ask(original_agent_output=SLACK_APPROVAL)
        await self.decide(request_id, self.user_id, action="changes", note="Use <!channel>")
        row = await self.request(request_id)
        self.assertEqual((row.decision, row.edited_text), ("edit", "Use <!channel>"))
        self.assertEqual(row.resolved_output["approval"], "changes_requested")
        self.assertEqual(row.resolved_output["comment"], "Use <!channel>")
        # What people write cannot ping a channel.
        self.assertIn("&lt;!channel&gt;", heym_note(row))

    async def test_a_planted_review_cannot_be_sent_back(self) -> None:
        request_id = await self.ask(question={"kind": "approval", "can_edit": True})
        await self.refused(
            422, self.decide(request_id, self.user_id, action="changes", note="Shorter")
        )

    async def test_editing_the_draft_still_works(self) -> None:
        request_id = await self.ask()
        await self.refused(422, self.decide(request_id, self.user_id, action="edit"))
        await self.decide(request_id, self.user_id, action="edit", edited_text="Dear seller")
        output = (await self.request(request_id)).resolved_output
        self.assertEqual((output["decision"], output["text"]), ("edited", "Dear seller"))


class InboxTest(DecisionCase):
    async def test_the_inbox_says_what_is_asked_without_the_slack_key(self) -> None:
        await self.ask(original_agent_output=SLACK_FORM, kind="form")
        async with async_session_maker() as db:
            inbox = await list_hitl_inbox(await self.user(self.user_id), db, None, None)
        item = inbox.items[0]
        self.assertEqual(item.question.kind, "form")
        self.assertEqual(
            [field.label for field in item.question.fields], ["People affected", "Remark"]
        )
        self.assertTrue(item.can_decide)
        self.assertNotIn("slack-key", inbox.model_dump_json())
