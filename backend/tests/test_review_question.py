"""What a waiting run asks, and which answers fit it."""

import unittest

from app.services.review_question import (
    AGENT_QUESTION,
    KIND_APPROVAL,
    KIND_CHOICE,
    KIND_FORM,
    ReviewAnswerError,
    form_values,
    picked_option,
    slack_step_question,
    stored_question,
)

BUTTONS = {
    "kind": "buttons",
    "key": "secret-key",
    "credentialId": "abc",
    "message": "Which court?",
    "buttons": [
        {"label": "Berlin", "value": "berlin", "style": "primary"},
        {"label": "Munich", "value": "munich", "style": ""},
    ],
}
FORM = {
    "kind": "form",
    "key": "secret-key",
    "message": "Missing details",
    "submitLabel": "Send",
    "fields": [
        {"name": "count", "label": "People affected", "type": "number", "required": True},
        {"name": "mail", "label": "Contact", "type": "email", "required": False},
        {"name": "day", "label": "Day", "type": "date", "required": False},
        {
            "name": "level",
            "label": "Risk",
            "type": "select",
            "required": False,
            "options": ["Low", "High"],
        },
    ],
}


class StoredQuestionTest(unittest.TestCase):
    def test_an_older_agent_review_can_be_changed_and_edited(self) -> None:
        self.assertEqual(stored_question(None), AGENT_QUESTION)
        self.assertTrue(AGENT_QUESTION.can_request_changes)
        self.assertTrue(AGENT_QUESTION.can_edit)

    def test_an_older_slack_row_says_what_it_asked(self) -> None:
        choice = stored_question(None, BUTTONS)
        self.assertEqual(choice.kind, KIND_CHOICE)
        self.assertEqual([option.value for option in choice.options], ["berlin", "munich"])
        form = stored_question(None, FORM)
        self.assertEqual(form.kind, KIND_FORM)
        self.assertEqual(form.fields[3].options, ("Low", "High"))
        approval = stored_question(None, {"kind": "approval", "message": "Send it?"})
        self.assertEqual(approval.kind, KIND_APPROVAL)
        self.assertTrue(approval.can_request_changes)
        self.assertFalse(approval.can_edit)

    def test_what_is_stored_reads_back_the_same(self) -> None:
        for internals in (BUTTONS, FORM):
            question = slack_step_question(internals, channel="#contracts")
            self.assertEqual(stored_question(question.stored()), question)

    def test_the_slack_key_is_not_part_of_the_question(self) -> None:
        self.assertNotIn("secret-key", str(slack_step_question(BUTTONS).stored()))
        self.assertNotIn("secret-key", str(slack_step_question(FORM).stored()))


class AnswerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.choice = slack_step_question(BUTTONS)
        self.form = slack_step_question(FORM)

    def test_only_an_offered_option_can_be_picked(self) -> None:
        self.assertEqual(picked_option(self.choice, "munich").label, "Munich")
        for wrong in (None, "", "Munich!", "hamburg"):
            with self.assertRaises(ReviewAnswerError):
                picked_option(self.choice, wrong)

    def test_a_form_keeps_text_and_drops_what_it_did_not_ask(self) -> None:
        values = form_values(self.form, {"count": 40, "level": "High", "admin": "yes"})
        self.assertEqual(values, {"count": "40", "mail": None, "day": None, "level": "High"})

    def test_a_form_names_the_field_that_is_wrong(self) -> None:
        cases = [
            ({}, "Fill in People affected."),
            ({"count": "   "}, "Fill in People affected."),
            ({"count": "many"}, "People affected must be a number."),
            ({"count": "nan"}, "People affected must be a number."),
            ({"count": "4", "mail": "nobody"}, "Contact must be an email address."),
            ({"count": "4", "day": "tomorrow"}, "Day must be a date."),
            ({"count": "4", "level": "Medium"}, "Pick one of the options for Risk."),
            ({"count": "4" * 10_001}, "People affected is too long."),
        ]
        for values, message in cases:
            with self.subTest(message=message), self.assertRaises(ReviewAnswerError) as caught:
                form_values(self.form, values)
            self.assertEqual(str(caught.exception), message)

    def test_nothing_at_all_is_not_an_answer(self) -> None:
        with self.assertRaises(ReviewAnswerError):
            form_values(self.form, None)


if __name__ == "__main__":
    unittest.main()
