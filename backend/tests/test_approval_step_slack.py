"""An approval step that also asks in Slack: one question in two places, and one answer."""

import uuid

from sqlalchemy import update

from app.db.models import Credential, CredentialType, HITLRequest
from app.db.session import async_session_maker
from app.services.slack_interactions import close_slack_message, remind_in_slack
from app.services.slack_service import (
    ACTION_APPROVE,
    ACTION_CHANGES,
    ACTION_CHOICE_PREFIX,
    ACTION_FORM_OPEN,
    ACTION_REJECT,
)
from tests.approval_fixtures import START, SlackFlowCase, link, step
from tests.scripted_model import ScriptedModel
from tests.test_approval_step import WAYS_OUT, RunCase, ways_out
from tests.test_approval_step_changes import SEND, STRAIGHT, letter, writer

COURTS = {
    "approvalKind": "choice",
    "message": "Which court?",
    "approvalOptions": [
        {"label": "Berlin", "value": "berlin"},
        {"label": "Munich", "value": "munich"},
    ],
}
DETAILS = {
    "approvalKind": "form",
    "message": "Something is missing",
    "approvalFields": [{"label": "People affected", "type": "number"}],
}


class SlackQuestionCase(SlackFlowCase, RunCase):
    def in_slack(self, **data: object) -> dict:
        """The step's fields that make it ask in Slack too."""
        return {"credentialId": str(self.credential_id), "slackChannel": "C0123456", **data}

    async def asked(self, **data: object) -> HITLRequest:
        return await self.run_flow(ways_out(**self.in_slack(**data)), WAYS_OUT)

    async def given(self, request: HITLRequest) -> dict:
        """What the answered step gave its flow."""
        rows = (await self.history_of(request)).node_results
        return [row["output"] for row in rows if row["node_id"] == "ask"][-1]

    def note(self) -> str:
        """What the message says instead of its buttons."""
        closed = self.sent("chat.update")[-1]
        self.assertEqual(self.buttons(closed), [])
        return closed["blocks"][-1]["elements"][0]["text"]


class MessageTest(SlackQuestionCase):
    async def test_it_shows_the_question_the_text_and_the_ways_to_answer(self) -> None:
        nodes = [
            START,
            writer(),
            letter(message="Send this back?", **self.in_slack(slackThreadTs="1.2")),
            SEND,
        ]
        with ScriptedModel("Dear buyer, we agree."):
            request = await self.run_flow(nodes, STRAIGHT)
        (message,) = self.sent()
        self.assertEqual((message["channel"], message["thread_ts"]), ("C0123456", "1.2"))
        self.assertEqual(message["text"], "Send this back?\n\nDear buyer, we agree.")
        self.assertEqual(self.buttons(), ["Approve", "Request changes", "Reject"])
        self.assertEqual(request.question["slack_channel"], "#contracts")

    async def test_every_kind_offers_its_own_answers(self) -> None:
        for data, labels in (
            ({}, ["Approve", "Reject"]),
            (COURTS, ["Berlin", "Munich", "I don't know"]),
            (DETAILS, ["Open Form", "I don't know"]),
        ):
            with self.subTest(kind=data.get("approvalKind")):
                await self.asked(**data)
                self.assertEqual(self.buttons(), labels)

    async def test_a_reminder_follows_under_the_message(self) -> None:
        owner = await self.user(self.user_id)
        self.members[owner.email] = "U7"
        request = await self.asked(approvalDeciders=owner.email)
        await remind_in_slack(request.id)
        question, reminder = self.sent()
        self.assertEqual(reminder["thread_ts"], request.original_agent_output["ts"])
        self.assertIn("<@U7>", reminder["text"])
        self.assertIn("For <@U7>", question["text"])


class AnswerInSlackTest(SlackQuestionCase):
    async def test_an_approval_goes_on_and_says_who_gave_it(self) -> None:
        request = await self.asked()
        await self.press(ACTION_APPROVE)

        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(await self.ran(), {"start", "tell", "ask", "send"})
        answered = await self.given(request)
        self.assertEqual(
            (answered["approval"], answered["answeredIn"], answered["answeredBy"]),
            ("approved", "slack", {"id": "U1", "name": "name-of-U1"}),
        )
        self.assertFalse([key for key in answered if key.startswith("_")])
        self.assertIn("Approved by <@U1>", self.note())
        row = await self.request(request.id)
        self.assertEqual(
            (row.decided_in, row.decided_in_id, row.decided_by_name), ("slack", "C1", "name-of-U1")
        )

        await self.press(ACTION_REJECT, "U2")
        self.assertEqual(self.told, ["This request is no longer waiting for an answer."])
        self.assertEqual((await self.request(request.id)).decision, "accept")

    async def test_a_rejection_stops_the_flow(self) -> None:
        await self.asked()
        await self.press(ACTION_REJECT)
        self.assertEqual(await self.ran(), {"start", "tell", "ask", "sorry"})
        # Nobody wrote a reason, so the flow gets none.
        self.assertEqual(await self.outputs_of("sorry"), [{"why": ""}])
        self.assertIn("Rejected by <@U1>", self.note())

    async def test_a_choice_and_a_form_reach_the_flow(self) -> None:
        court = await self.asked(**COURTS)
        await self.press(f"{ACTION_CHOICE_PREFIX}1")
        self.assertIn("chose *Munich*", self.note())
        details = await self.asked(**DETAILS)
        await self.press(ACTION_FORM_OPEN)
        await self.submit({"people_affected": "12"})
        self.assertIn("Form submitted by <@U1>", self.note())

        self.assertEqual(
            (await self.given(court))["choice"], {"label": "Munich", "value": "munich"}
        )
        self.assertEqual((await self.given(details))["values"], {"people_affected": "12"})
        for request in (court, details):
            self.assertIn("send", self.ran_in(await self.history_of(request)))

    async def test_somebody_who_does_not_know_leaves_through_the_other_way(self) -> None:
        for data in (COURTS, DETAILS):
            with self.subTest(kind=data["approvalKind"]):
                request = await self.asked(**data)
                await self.press(ACTION_REJECT)
                self.assertEqual(
                    self.ran_in(await self.history_of(request)), {"start", "tell", "ask", "sorry"}
                )
                self.assertIn("“I don't know” answered by <@U1>", self.note())
                self.assertIsNone((await self.request(request.id)).refusal_reason)

    async def test_a_change_request_brings_a_new_message_with_the_new_version(self) -> None:
        nodes = [START, writer(), letter(**self.in_slack()), SEND]
        with ScriptedModel("Dear Sir", "Hello Kim") as model:
            first = await self.run_flow(nodes, STRAIGHT)
            await self.press(ACTION_CHANGES)
            await self.submit({"comment": "Use the <first> name"})

            self.assertIn("Use the <first> name", model.last_request())
            self.assertIn("Use the &lt;first&gt; name", self.note())
            row = await self.request(first.id)
            self.assertEqual(
                (row.decision, row.answer["note"]), ("changes", "Use the <first> name")
            )
            old, new = self.sent()
            self.assertIn("Hello Kim", new["text"])
            keys = [message["blocks"][-1]["elements"][0]["value"] for message in (old, new)]
            self.assertNotEqual(*keys)

            await self.press(ACTION_APPROVE, key=keys[0])
            self.assertEqual(self.told, ["This request is no longer waiting for an answer."])
            await self.press(ACTION_APPROVE)
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hello Kim"}])

    async def test_a_change_nobody_can_make_is_not_taken(self) -> None:
        request = await self.asked()
        await self.press(ACTION_CHANGES)
        await self.submit({"comment": "Shorter"})
        self.assertEqual((await self.request(request.id)).status, "pending")
        self.assertEqual(self.sent("chat.update"), [])


class AnswerInHeymTest(SlackQuestionCase):
    async def test_the_message_loses_its_buttons_and_says_what_happened(self) -> None:
        owner = (await self.user(self.user_id)).name
        for data, answer, said in (
            ({}, {"action": "accept"}, f"Answered in Heym by {owner}"),
            ({}, {"action": "refuse"}, f"Rejected in Heym by {owner}"),
            (
                {"approvalDraft": "Dear Sir"},
                {"action": "edit", "edited_text": "Hello"},
                f"Approved with a changed text in Heym by {owner}",
            ),
            (
                COURTS,
                {"action": "answer", "choice": "berlin"},
                f"*Berlin* chosen in Heym by {owner}",
            ),
            (COURTS, {"action": "refuse"}, f"“I don't know” answered by {owner} in Heym"),
        ):
            with self.subTest(said):
                request = await self.asked(**data)
                background = await self.decide(request.id, self.user_id, **answer)
                background.add_task.assert_any_call(close_slack_message, request.id)
                await close_slack_message(request.id)
                self.assertIn(said, self.note())
                await self.press(ACTION_APPROVE)
                self.assertEqual(
                    self.told.pop(), "This request is no longer waiting for an answer."
                )


class WhoMayAnswerTest(SlackQuestionCase):
    """The step names people by their Heym address, and only they answer, in Slack too."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.alex = (await self.user(self.colleague_id)).email
        self.robin = (await self.user(self.stranger_id)).email

    async def test_only_the_member_with_that_address(self) -> None:
        self.members[self.alex] = "U7"
        request = await self.asked(approvalDeciders=f"{self.alex}, {self.robin}")
        self.assertIn("For <@U7>, Robin Lee", self.sent()[-1]["text"])

        for action in (ACTION_APPROVE, ACTION_REJECT):
            await self.press(action, "U1")
            self.assertEqual(
                self.told.pop(), "You are not one of the people who can answer this request."
            )
        self.assertEqual((await self.request(request.id)).status, "pending")

        await self.press(ACTION_APPROVE, "U7")
        self.assertIn("send", await self.ran())

    async def test_somebody_without_a_slack_account_answers_in_heym(self) -> None:
        request = await self.asked(approvalDeciders=self.robin)
        message = self.sent()[-1]
        self.assertIn("For Robin Lee", message["text"])
        self.assertEqual(self.buttons(), [])
        # The key never left Heym, and with it nobody in the channel answers either.
        key = request.original_agent_output["_slack"]["key"]
        self.assertNotIn(key, str(message))
        await self.press(ACTION_APPROVE, key=key)
        self.assertEqual(self.told, ["You are not one of the people who can answer this request."])
        self.assertEqual((await self.request(request.id)).status, "pending")

        await self.answer(request, self.stranger_id, action="accept")
        self.assertIn("send", await self.ran())

    async def test_a_window_somebody_else_opened_is_not_taken(self) -> None:
        self.members[self.alex] = "U7"
        request = await self.asked(approvalDeciders=self.alex, **DETAILS)
        await self.press(ACTION_FORM_OPEN, "U7")
        response = await self.submit({"people_affected": "12"}, "U1")
        self.assertIn("You are not one of the people", response.body.decode())
        self.assertEqual((await self.request(request.id)).status, "pending")


class CannotAskInSlackTest(SlackQuestionCase):
    async def refuses(self, wanted: str, **data: object) -> None:
        rows = await self.run_to_end(ways_out(**self.in_slack(**data)), WAYS_OUT)
        self.assertEqual((rows["ask"]["status"], set(rows)), ("error", {"start", "ask"}))
        self.assertIn(wanted, rows["ask"]["error"])

    async def test_nothing_is_posted_for_a_question_that_cannot_be_asked(self) -> None:
        await self.refuses("Pick the Slack Bot credential", credentialId="")
        await self.refuses("not found or not accessible", credentialId=str(uuid.uuid4()))
        await self.refuses("channel came out empty", slackChannel="$Start.text.replace('x', '')")
        await self.refuses("What Heym asks is empty", message=" ")
        await self.refuses("no active Heym account", approvalDeciders="nobody@example.com")
        self.assertEqual(self.sent(), [])

    async def test_only_a_slack_bot_credential_its_runner_may_use(self) -> None:
        for values in (
            {"type": CredentialType.openai},
            {"type": CredentialType.slack_bot, "owner_id": self.stranger_id},
        ):
            async with async_session_maker() as db:
                await db.execute(
                    update(Credential).where(Credential.id == self.credential_id).values(**values)
                )
                await db.commit()
            with self.subTest(**values):
                await self.refuses("not found or not accessible")
        self.assertEqual(self.calls, [])


class SlackStepTest(SlackQuestionCase):
    """The Slack node's own question, which goes through the same resume."""

    async def test_its_error_branch_stays_closed_after_an_answer(self) -> None:
        ask = step(
            "ask",
            "slack",
            slackOperation="requestApproval",
            message="Ship it?",
            onErrorEnabled=True,
            **self.in_slack(),
        )
        nodes = [START, ask, step("send"), step("broken")]
        edges = [link("start", "ask"), link("ask:output", "send"), link("ask:error", "broken")]
        request = await self.run_flow(nodes, edges)
        self.assertEqual(self.buttons(), ["Approve", "Request changes", "Reject"])
        await self.press(ACTION_APPROVE)
        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(await self.ran(), {"start", "ask", "send"})
        self.assertEqual((await self.request(request.id)).decision, "accept")
