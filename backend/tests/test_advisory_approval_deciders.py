"""A request that names who decides is closed to everybody else, on every path that answers it.

The workflow's owner, an instance administrator, a colleague who may run the workflow and
somebody who holds the review link could answer any request before. Once a step names people,
none of them can, and losing the named account does not open the request again.
"""

import json
import unittest
import uuid
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from sqlalchemy import delete, select, update

from app.api.ai_assistant import resolve_hitl_review_tool
from app.api.hitl import (
    get_hitl_inbox_link,
    get_hitl_request,
    list_hitl_inbox,
    submit_hitl_decision,
)
from app.config import settings
from app.db.models import HITLRequest, HITLRequestDecider, User
from app.db.session import async_session_maker
from app.models.schemas import HITLDecisionRequest
from app.services.hitl_service import count_pending_by_step, count_pending_in_workflows
from app.services.review_deciders import resolve_people
from app.services.slack_interactions import may_answer
from tests.approval_fixtures import SLACK_APPROVAL, DecisionCase, PausingFlowCase
from tests.scripted_model import PROVIDERS, ScriptedModel

ACCEPT = {"action": "accept"}


class NamedPeopleTest(DecisionCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        # Robin Lee cannot open the workflow, and is the only one the step names.
        self.request_id = await self.ask(deciders=(self.stranger_id,))
        self.token = (await self.request(self.request_id)).public_token

    async def still_waits(self) -> None:
        row = await self.request(self.request_id)
        self.assertEqual((row.status, row.decision, row.decided_in), ("pending", None, None))

    async def by_link(self, user_id: uuid.UUID | None) -> None:
        user = await self.user(user_id) if user_id else None
        async with async_session_maker() as db:
            await submit_hitl_decision(
                self.token, HITLDecisionRequest(**ACCEPT), MagicMock(), db, user
            )

    async def test_nobody_else_answers_it_in_heym(self) -> None:
        for name, user_id in (("owner", self.user_id), ("colleague", self.colleague_id)):
            for body in (
                ACCEPT,
                {"action": "refuse"},
                {"action": "edit", "edited_text": "Mine"},
                {"action": "changes", "note": "Mine"},
            ):
                with self.subTest(who=name, action=body["action"]):
                    detail = await self.refused(403, self.decide(self.request_id, user_id, **body))
                    self.assertEqual(detail, "Only Robin Lee can answer this request.")
        await self.still_waits()

    async def test_an_administrator_does_not_either(self) -> None:
        admin = await self.user(self.colleague_id)
        with patch.object(settings, "admin_emails", admin.email):
            await self.refused(403, self.decide(self.request_id, admin.id, **ACCEPT))
        await self.still_waits()

    async def test_the_link_is_not_enough(self) -> None:
        self.assertEqual(
            await self.refused(401, self.by_link(None)), "Sign in to answer this request."
        )
        await self.refused(403, self.by_link(self.user_id))
        async with async_session_maker() as db:
            await self.refused(401, get_hitl_request(self.token, db, None))
            await self.refused(403, get_hitl_request(self.token, db, await self.user(self.user_id)))
            # The owner's inbox does not hand the link out either.
            owner = await self.user(self.user_id)
            await self.refused(404, get_hitl_inbox_link(self.request_id, owner, db))
        await self.still_waits()

    async def test_the_chat_is_not_a_way_around(self) -> None:
        for name, reference in (
            ("id", {"request_id": str(self.request_id)}),
            ("token", {"request_id": self.token}),
            ("link", {"review_url": f"http://heym.test/review/{self.token}"}),
        ):
            with self.subTest(by=name):
                async with async_session_maker() as db:
                    result = json.loads(
                        await resolve_hitl_review_tool(
                            db, self.user_id, action="accept", **reference
                        )
                    )
                self.assertEqual(result["status"], "error")
        await self.still_waits()

    async def test_the_named_person_answers_without_the_workflow(self) -> None:
        async with async_session_maker() as db:
            inbox = await list_hitl_inbox(await self.user(self.stranger_id), db, None, None)
        self.assertEqual([item.id for item in inbox.items], [self.request_id])
        self.assertTrue(inbox.items[0].can_decide)

        await self.decide(self.request_id, self.stranger_id, **ACCEPT)
        row = await self.request(self.request_id)
        self.assertEqual((row.status, row.decided_by_name), ("resolved", "Robin Lee"))

    async def test_the_named_person_may_use_the_link(self) -> None:
        async with async_session_maker() as db:
            shown = await get_hitl_request(self.token, db, await self.user(self.stranger_id))
        self.assertEqual(shown.summary, "Send the contract back")
        await self.by_link(self.stranger_id)
        self.assertEqual((await self.request(self.request_id)).decided_by_name, "Robin Lee")

    async def test_a_name_on_one_request_opens_no_other(self) -> None:
        other = await self.ask()
        await self.refused(404, self.decide(other, self.stranger_id, **ACCEPT))
        self.assertEqual((await self.request(other)).status, "pending")

    async def test_it_waits_for_nobody_else_in_the_counts(self) -> None:
        async with async_session_maker() as db:
            owner = await count_pending_by_step(db, self.user_id)
            chosen = await count_pending_in_workflows(db, self.colleague_id, [self.workflow_id])
            named = await count_pending_by_step(db, self.stranger_id)
            inbox = await list_hitl_inbox(await self.user(self.user_id), db, None, None)
            # A widget on this workflow shows it, without a way to answer.
            widget = await list_hitl_inbox(
                await self.user(self.user_id), db, self.workflow_id, None
            )
        self.assertEqual((owner, chosen), ({}, {}))
        self.assertEqual(named, {(self.workflow_id, "a1"): 1})
        self.assertEqual(inbox.items, [])
        self.assertEqual([item.can_decide for item in widget.items], [False])
        self.assertEqual(widget.items[0].deciders, ["Robin Lee"])
        self.assertNotIn(self.token, widget.model_dump_json())

    async def test_a_lost_account_does_not_open_it(self) -> None:
        async with async_session_maker() as db:
            await db.execute(delete(User).where(User.id == self.stranger_id))
            await db.commit()
            left = await db.execute(
                select(HITLRequestDecider).where(HITLRequestDecider.request_id == self.request_id)
            )
            self.assertEqual(left.all(), [])
        detail = await self.refused(403, self.decide(self.request_id, self.user_id, **ACCEPT))
        self.assertEqual(detail, "Only the people it names can answer this request.")
        await self.refused(401, self.by_link(None))
        await self.still_waits()


class SameAddressTwiceTest(unittest.TestCase):
    """Accounts from before the registration check may differ only in upper and lower case."""

    first, second = uuid.uuid4(), uuid.uuid4()
    rows = ((first, "Robin@example.com", "First"), (second, "robin@example.com", "Second"))

    def test_the_exact_spelling_wins_then_the_oldest_account(self) -> None:
        for typed, expected in (
            ("Robin@example.com", self.first),
            ("robin@example.com", self.second),
            ("ROBIN@example.com", self.first),
        ):
            with self.subTest(typed=typed):
                people = resolve_people([typed], self.rows)
                self.assertEqual([person.id for person in people], [expected])


class NamedPeopleInSlackTest(DecisionCase):
    async def test_without_their_slack_account_nobody_answers_there(self) -> None:
        open_to_all = await self.request(await self.ask(original_agent_output=SLACK_APPROVAL))
        self.assertTrue(may_answer(open_to_all, "U1"))

        named = await self.request(
            await self.ask(original_agent_output=SLACK_APPROVAL, deciders=(self.stranger_id,))
        )
        self.assertFalse(may_answer(named, "U1"))

        found = {**SLACK_APPROVAL["_slack"], "allowedUsers": ["U7"]}
        named = await self.request(
            await self.ask(
                original_agent_output={**SLACK_APPROVAL, "_slack": found},
                deciders=(self.stranger_id,),
            )
        )
        self.assertEqual([may_answer(named, user) for user in ("U1", "U7")], [False, True])


def _flow(who: object) -> tuple[list[dict], list[dict]]:
    agent = {
        "label": "Writer",
        "userMessage": "$Start.text",
        "hitlEnabled": True,
        "hitlSummary": "Always ask.",
        "hitlDeciders": who,
        **PROVIDERS["chat"],
    }
    start = {"label": "Start", "inputFields": [{"key": "text"}]}
    nodes = [
        {"id": "start", "type": "textInput", "data": start},
        {"id": "writer", "type": "agent", "data": agent},
    ]
    return nodes, [{"id": "e1", "source": "start", "target": "writer"}]


class NamedOnTheStepTest(PausingFlowCase):
    ASK = ("request_human_review", {"summary": "Send it", "review_markdown": "Dear Sir"})

    async def named(self, request_id: uuid.UUID) -> set[uuid.UUID]:
        async with async_session_maker() as db:
            rows = await db.execute(
                select(HITLRequestDecider.user_id).where(
                    HITLRequestDecider.request_id == request_id
                )
            )
            return set(rows.scalars().all())

    async def email(self, user_id: uuid.UUID) -> str:
        return (await self.user(user_id)).email

    async def test_the_step_names_them_and_the_new_version_asks_the_same_people(self) -> None:
        who = (
            f"{(await self.email(self.stranger_id)).upper()}, {await self.email(self.colleague_id)}"
        )
        with ScriptedModel(self.ASK, self.ASK):
            first = await self.run_flow(*_flow(who))
            self.assertTrue(first.deciders_only)
            self.assertEqual(await self.named(first.id), {self.stranger_id, self.colleague_id})
            await self.answer(first, self.stranger_id, action="changes", note="Shorter")
            second = await self.waiting()
        self.assertTrue(second.deciders_only)
        self.assertEqual(await self.named(second.id), {self.stranger_id, self.colleague_id})

    async def test_the_address_can_come_from_the_flow(self) -> None:
        with ScriptedModel(self.ASK):
            request = await self.run_flow(
                *_flow("$Start.text"), text=await self.email(self.stranger_id)
            )
        self.assertEqual(await self.named(request.id), {self.stranger_id})

    async def test_an_empty_field_leaves_it_to_everyone_who_can_open_the_workflow(self) -> None:
        for who in (None, "", "  "):
            with self.subTest(who=who), ScriptedModel(self.ASK):
                request = await self.run_flow(*_flow(who))
                self.assertFalse(request.deciders_only)
                await self.decide(request.id, self.colleague_id, **ACCEPT)

    async def test_nobody_to_ask_stops_the_step_before_the_model_acts(self) -> None:
        async with async_session_maker() as db:
            await db.execute(
                update(User).where(User.id == self.stranger_id).values(is_active=False)
            )
            await db.commit()
        inactive = await self.email(self.stranger_id)
        for who, message in (
            ("nobody@example.com", "no active Heym account for nobody@example.com"),
            (inactive, f"no active Heym account for {inactive}"),
            # A wrong expression must not open the request to everyone.
            ("$Start.approver", "Who decides came out empty"),
            (" , ", "Who decides came out empty"),
        ):
            with self.subTest(who=who), ScriptedModel(self.ASK) as model:
                with self.assertRaises(AssertionError) as failed:
                    await self.run_flow(*_flow(who))
                self.assertIn(message, str(failed.exception))
                self.assertEqual(model.sent, [])
        async with async_session_maker() as db:
            left = await db.execute(
                select(HITLRequest.id).where(HITLRequest.workflow_id == self.workflow_id)
            )
            self.assertEqual(left.all(), [])

    async def test_somebody_who_is_not_named_gets_the_same_answer_at_every_try(self) -> None:
        with ScriptedModel(self.ASK):
            request = await self.run_flow(*_flow(await self.email(self.stranger_id)))
        for _ in range(2):
            with self.assertRaises(HTTPException) as refused:
                await self.decide(request.id, self.user_id, **ACCEPT)
            self.assertEqual(refused.exception.status_code, 403)
