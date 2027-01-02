"""One-time jobs in Chat: how the user's agreement is read back, and what may not run twice."""

import json
import unittest
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.chat_reply_versions import taken_actions
from app.services.chat_run_once import (
    Consent,
    OneTimeState,
    RunOutcome,
    SendOffer,
    acting_nodes,
    done_steps,
    failed_steps,
    for_one_run,
    marked_results,
    may_offer_to_send,
    offer_block,
    one_time_instructions,
    read_agreement,
    repeated_steps,
    run_outcome,
    send_offer,
    unclear_steps,
)
from app.services.heym_chat_node import split_clarify_questions

START = datetime(2027, 1, 2, 9, 0, tzinfo=timezone.utc)
ME, THEM = uuid.uuid4(), uuid.uuid4()
ONCE = {
    "id": "run_once",
    "text": "Send it once in a temporary workflow?",
    "type": "single",
    "options": ["Run it once", "Build a workflow I can keep"],
}
ACCOUNT = {
    "id": "run_once_account",
    "text": "Which mail account?",
    "type": "single",
    "options": ["Work mail", {"label": "New account", "create": {"type": "smtp"}}],
}


@dataclass
class Message:
    role: str
    content: str
    tool_calls: list[dict[str, Any]] | None = None
    author_user_id: uuid.UUID | None = ME
    created_at: datetime = field(default=START)


def _ask(*questions: dict[str, Any], calls: list[str] | None = None) -> Message:
    block = f"```heym-clarify\n{json.dumps({'questions': list(questions)})}\n```"
    return _reply(f"I will send it to Ada.\n\n{block}", calls)


def _reply(content: str, statuses: list[str] | None = None) -> Message:
    calls = [{"name": "run_once", "status": status} for status in statuses or []]
    return Message("assistant", content, calls, None)


def _answers(*pairs: tuple[dict[str, Any], str]) -> str:
    return "\n".join(["[Plan answers]", *(f"- {q['text']} → {a}" for q, a in pairs)])


def _talk(*messages: Message | str) -> list[Message]:
    """Messages one minute apart; a string is something the user wrote."""
    found = [Message("user", m) if isinstance(m, str) else m for m in messages]
    for index, message in enumerate(found):
        message.created_at = START + timedelta(minutes=index)
    return found


class AgreementTests(unittest.TestCase):
    def test_nothing_was_asked(self) -> None:
        for talk in (
            _talk("Email the report to Ada, just once"),
            _talk("Hi", _reply("Hello!"), "Email the report to Ada"),
            _talk("x", _ask({"id": "other", "text": "Color?", "type": "text"}), "Blue"),
            [],
        ):
            with self.subTest(talk=talk):
                self.assertEqual(read_agreement(talk).consent, Consent.NOT_ASKED)

    def test_the_first_option_agrees(self) -> None:
        talk = _talk(
            "Email Ada",
            _ask(ONCE, ACCOUNT),
            _answers((ONCE, "Run it once"), (ACCOUNT, "Work mail")),
        )
        agreement = read_agreement(talk)
        self.assertEqual(agreement.consent, Consent.AGREED)
        self.assertEqual(agreement.since, talk[0].created_at)
        self.assertEqual(agreement.agreed_at, talk[2].created_at)

    def test_every_other_answer_declines(self) -> None:
        for answer in ("Build a workflow I can keep", "(no answer)", "(skipped)"):
            with self.subTest(answer=answer):
                talk = _talk("Email Ada", _ask(ONCE), _answers((ONCE, answer)))
                self.assertEqual(read_agreement(talk).consent, Consent.DECLINED)

    def test_own_words_are_left_to_the_model(self) -> None:
        for answer in ("yes, go ahead", _answers((ONCE, 'Other: "once, but tomorrow"'))):
            with self.subTest(answer=answer):
                talk = _talk("Email Ada", _ask(ONCE), answer)
                self.assertEqual(read_agreement(talk).consent, Consent.AGREED)

    def test_the_account_question_is_enough_for_a_job_named_one_time(self) -> None:
        talk = _talk("Only this once", _ask(ACCOUNT), _answers((ACCOUNT, "Work mail")))
        self.assertEqual(read_agreement(talk).consent, Consent.AGREED)

    def test_the_agreement_lasts_while_the_job_goes_on(self) -> None:
        yes = _answers((ONCE, "Run it once"))
        talk = _talk(
            "Email Ada",
            _ask(ONCE),
            yes,
            _ask(ACCOUNT, calls=["pending"]),
            _answers((ACCOUNT, "Work mail")),
            _reply("The password is wrong.", ["error"]),
            "I changed it, try again",
        )
        agreement = read_agreement(talk)
        self.assertEqual(agreement.consent, Consent.AGREED)
        self.assertEqual(agreement.since, talk[0].created_at)
        self.assertEqual(agreement.agreed_at, talk[2].created_at)

    def test_a_second_yes_does_not_forget_what_was_sent_before_it(self) -> None:
        yes = _answers((ONCE, "Run it once"))
        talk = _talk("Email Ada", _ask(ONCE), yes, _ask(ONCE, calls=["error"]), yes)
        agreement = read_agreement(talk)
        self.assertEqual(agreement.consent, Consent.AGREED)
        self.assertEqual(agreement.agreed_at, talk[4].created_at)
        self.assertLess(agreement.since, talk[3].created_at)

    def test_a_job_that_worked_is_not_part_of_the_next_one(self) -> None:
        yes = _answers((ONCE, "Run it once"))
        talk = _talk("Email Ada", _ask(ONCE), yes, _ask(ONCE, calls=["success"]), yes)
        agreement = read_agreement(talk)
        self.assertEqual(agreement.consent, Consent.AGREED)
        self.assertEqual(agreement.since, talk[4].created_at)

    def test_a_run_that_worked_uses_the_agreement_up(self) -> None:
        yes = _answers((ONCE, "Run it once"))
        for later in ("Send it again", "Thanks!"):
            with self.subTest(later=later):
                talk = _talk("Email Ada", _ask(ONCE), yes, _reply("Sent.", ["success"]), later)
                self.assertEqual(read_agreement(talk).consent, Consent.NOT_ASKED)

    def test_another_topic_ends_it(self) -> None:
        talk = _talk(
            "Email Ada",
            _ask(ONCE),
            _answers((ONCE, "Run it once")),
            _reply("What a nice day."),
            "Email Bob",
        )
        self.assertEqual(read_agreement(talk).consent, Consent.NOT_ASKED)

    def test_a_run_that_was_cut_off_needs_a_new_yes(self) -> None:
        yes = _answers((ONCE, "Run it once"))
        cut_off = _talk("Email Ada", _ask(ONCE), yes, _reply("", ["cancelled"]), "Go on")
        self.assertEqual(read_agreement(cut_off).consent, Consent.UNKNOWN_RUN)
        asked_again = _talk("Email Ada", _ask(ONCE, calls=["cancelled"]), yes)
        self.assertEqual(read_agreement(asked_again).consent, Consent.AGREED)

    def test_a_teammate_cannot_agree_for_someone_else(self) -> None:
        talk = _talk("Email Ada", _ask(ONCE), _answers((ONCE, "Run it once")), "And be quick")
        talk[2].author_user_id = THEM
        self.assertEqual(read_agreement(talk).consent, Consent.NOT_ASKED)

    def test_the_failed_attempts_before_the_question_belong_to_the_job(self) -> None:
        talk = _talk(
            "Only this once: email Ada",
            _ask(ACCOUNT),
            _answers((ACCOUNT, "Work mail")),
            _ask({**ACCOUNT, "text": "Another account?"}, calls=["error"]),
            "Use the other one",
        )
        self.assertEqual(read_agreement(talk).since, talk[0].created_at)


class SendOfferTests(unittest.TestCase):
    OFFER = SendOffer("Send report.pdf?", ["By email", "To Slack"], "No, thanks")

    def _offered(self) -> Message:
        return _reply("Here is the report." + offer_block(self.OFFER))

    def _question(self) -> dict[str, Any]:
        return split_clarify_questions(offer_block(self.OFFER))[1][0]

    def test_a_way_to_send_it_is_the_agreement(self) -> None:
        talk = _talk("Make a PDF", self._offered(), _answers((self._question(), "To Slack")))
        self.assertEqual(read_agreement(talk).consent, Consent.AGREED)
        self.assertTrue(may_offer_to_send(talk))

    def test_a_no_is_final(self) -> None:
        for answer in (_answers((self._question(), "No, thanks")), "What is the weather?"):
            with self.subTest(answer=answer):
                talk = _talk("Make a PDF", self._offered(), answer, _reply("Ok"), "Make another")
                self.assertFalse(may_offer_to_send(talk))

    def test_a_no_is_not_an_agreement(self) -> None:
        talk = _talk("Make a PDF", self._offered(), _answers((self._question(), "No, thanks")))
        self.assertEqual(read_agreement(talk).consent, Consent.DECLINED)

    def test_an_offer_needs_a_question_a_way_and_a_no(self) -> None:
        whole = {"question": "Send it?", "options": ["Email", "No"], "decline": "No"}
        self.assertEqual(send_offer(whole), SendOffer("Send it?", ["Email"], "No"))
        for missing in ("question", "options", "decline"):
            with self.subTest(missing=missing):
                self.assertIsNone(send_offer({**whole, missing: None}))

    def test_a_backtick_does_not_end_the_block(self) -> None:
        offer = SendOffer("Send ```x``` ?", ["Email"], "No")
        self.assertEqual(
            split_clarify_questions(offer_block(offer))[1][0]["text"], "Send ```x``` ?"
        )


class RepeatTests(unittest.TestCase):
    NODES = [
        {"id": "in", "type": "textInput", "data": {"label": "start"}},
        {"id": "s", "type": "slack", "data": {"label": "Post"}},
        {"id": "m", "type": "sendEmail", "data": {"label": "Mail"}},
    ]
    RESULTS = [
        {"node_id": "in", "node_type": "textInput", "node_label": "start", "status": "success"},
        {"node_id": "s", "node_type": "slack", "node_label": "Post", "status": "success"},
        {"node_id": "m", "node_type": "sendEmail", "node_label": "Mail", "status": "error"},
        {"node_id": "x", "node_type": "set", "node_label": "x", "status": "skipped"},
    ]

    def setUp(self) -> None:
        self.acting = acting_nodes(self.NODES, [])
        self.results = marked_results(self.RESULTS, self.acting)

    def test_only_what_acted_counts_as_done(self) -> None:
        self.assertEqual(self.acting, {"s", "m"})
        self.assertEqual([step.label for step in done_steps(self.results)], ["Post"])

    def test_a_done_step_is_recognized_by_its_label_or_its_id(self) -> None:
        done = done_steps(self.results)
        renamed = [{"id": "s", "type": "slack", "data": {"label": "Post again"}}]
        other_id = [{"id": "s2", "type": "slack", "data": {"label": "post"}}]
        another = [{"id": "s2", "type": "slack", "data": {"label": "Post to sales"}}]
        self.assertEqual(repeated_steps(self.NODES, self.acting, done), ["Post"])
        self.assertEqual(repeated_steps(renamed, {"s"}, done), ["Post again"])
        self.assertEqual(repeated_steps(other_id, {"s2"}, done), ["post"])
        self.assertEqual(repeated_steps(another, {"s2"}, done), [])

    def test_an_agent_with_connected_tools_acts(self) -> None:
        nodes = [{"id": "a", "type": "agent", "data": {"label": "a"}}]
        edges = [{"source": "s", "target": "a", "targetHandle": "tool-input"}]
        self.assertEqual(acting_nodes(nodes, edges), {"a"})
        self.assertEqual(acting_nodes(nodes, []), set())

    def test_what_a_run_came_to(self) -> None:
        worked = [{**self.results[1]}]
        self.assertEqual(run_outcome("success", worked, acts=True), RunOutcome.DONE)
        self.assertEqual(run_outcome("success", [], acts=True), RunOutcome.NOTHING_DONE)
        self.assertEqual(run_outcome("success", [], acts=False), RunOutcome.DONE)
        self.assertEqual(run_outcome("pending", worked, acts=True), RunOutcome.WAITING)
        self.assertEqual(run_outcome("error", self.results, acts=True), RunOutcome.FAILED)

    def test_a_step_that_failed_into_its_error_branch_was_not_sent(self) -> None:
        # The executor calls it a success, because the workflow goes on.
        branch = {"error": "channel_not_found", "_errorBranch": True}
        results = marked_results([{**self.RESULTS[1], "output": branch}], self.acting)
        self.assertEqual(results[0]["status"], "error")
        self.assertEqual(results[0]["error"], "channel_not_found")
        self.assertEqual(done_steps(results), [])
        self.assertEqual(run_outcome("success", results, acts=True), RunOutcome.FAILED)
        # The branch did it another way: done, and the report names what failed.
        mail = {**self.results[2], "status": "success"}
        self.assertEqual(run_outcome("success", [*results, mail], acts=True), RunOutcome.DONE)
        self.assertEqual(failed_steps([*results, mail]), ["Post"])

    def test_a_reading_step_that_worked_at_the_second_try_is_no_failure(self) -> None:
        retried = {**self.RESULTS[0], "status": "error", "output": {"retry_attempt": 1}}
        results = marked_results([retried, *self.RESULTS[:2]], self.acting)
        self.assertEqual(run_outcome("success", results, acts=True), RunOutcome.DONE)
        self.assertEqual(failed_steps(results), [])

    def test_a_lost_answer_leaves_it_unclear_whether_it_was_sent(self) -> None:
        lost = {**self.results[2], "error": "The read operation timed out"}
        refused = {**self.results[2], "error": "Authentication failed"}
        self.assertEqual(unclear_steps([lost]), ["Mail"])
        self.assertEqual(unclear_steps([refused]), [])

    def test_heym_does_not_repeat_an_acting_step_by_itself(self) -> None:
        retry = {"retryEnabled": True}
        nodes = [
            {"id": "h", "type": "http", "data": {**retry, "curl": "curl https://a.test"}},
            {"id": "s", "type": "slack", "data": retry},
            {"id": "o", "type": "output", "data": {"allowDownstream": True}},
        ]
        found = {node["id"]: node["data"] for node in for_one_run(nodes, acting_nodes(nodes, []))}
        self.assertTrue(found["h"]["retryEnabled"])
        self.assertFalse(found["s"]["retryEnabled"])
        self.assertFalse(found["o"]["allowDownstream"])
        self.assertTrue(nodes[1]["data"]["retryEnabled"])


class StateAndPromptTests(unittest.TestCase):
    def test_the_state_survives_a_restart(self) -> None:
        state = OneTimeState(
            attempts=2, closed=True, unclear=True, offer=SendOffer("Send?", ["Email"], "No")
        )
        stored = json.loads(json.dumps(state.state()))
        self.assertEqual(OneTimeState.from_state(stored), state)
        self.assertEqual(OneTimeState.from_state({"from_a_newer_version": 1}), OneTimeState())

    def test_only_a_chat_with_a_person_is_told_to_ask(self) -> None:
        asking, direct = one_time_instructions(asks=True), one_time_instructions(asks=False)
        self.assertIn("offer_to_send", asking)
        self.assertIn("`run_once_account`", asking)
        self.assertNotIn("offer_to_send", direct)
        self.assertNotIn("heym-clarify", direct)

    def test_a_question_is_not_an_action_and_a_run_is(self) -> None:
        call = {"name": "run_once", "label": "Running once..."}
        self.assertEqual(taken_actions([[{**call, "status": "pending"}]]), [])
        self.assertEqual(taken_actions([[{**call, "status": "success"}]]), ["Running once"])
        self.assertEqual(taken_actions([[{"name": "offer_to_send", "status": "success"}]]), [])


if __name__ == "__main__":
    unittest.main()
