"""List values in the To/Cc/Bcc and Attachments fields of the email nodes."""

import unittest
from types import SimpleNamespace

from app.services.email_compose import envelope, resolve_email_fields
from app.services.workflow_executor import WorkflowExecutor

IDS = ["11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"]


def _fields(node_data: dict, inputs: dict):
    nodes = [{"id": "n1", "type": "sendEmail", "data": node_data}]
    executor = WorkflowExecutor(nodes=nodes, edges=[])
    ctx = SimpleNamespace(executor=executor, node_data=node_data, inputs=inputs, node_id="n1")
    return resolve_email_fields(ctx)


class EmailListFieldTests(unittest.TestCase):
    def test_list_expression_attachments(self) -> None:
        fields = _fields({"attachments": "$slack.file_ids"}, {"slack": {"file_ids": IDS}})
        self.assertEqual(fields.attachment_ids, IDS)

    def test_single_item_list(self) -> None:
        fields = _fields({"attachments": "$slack.file_ids"}, {"slack": {"file_ids": IDS[:1]}})
        self.assertEqual(fields.attachment_ids, IDS[:1])

    def test_empty_list(self) -> None:
        fields = _fields({"attachments": "$slack.file_ids"}, {"slack": {"file_ids": []}})
        self.assertEqual(fields.attachment_ids, [])

    def test_list_recipients(self) -> None:
        fields = _fields(
            {"to": "$t.recipients", "cc": "$t.recipients"},
            {"t": {"recipients": ["a@b.com", "c@d.com"]}},
        )
        self.assertEqual(envelope(fields.to), ["a@b.com", "c@d.com"])
        self.assertEqual(envelope(fields.cc), ["a@b.com", "c@d.com"])

    def test_list_in_node_data(self) -> None:
        fields = _fields({"attachments": IDS, "to": ["a@b.com"]}, {})
        self.assertEqual(fields.attachment_ids, IDS)
        self.assertEqual(envelope(fields.to), ["a@b.com"])

    def test_comma_separated_unchanged(self) -> None:
        fields = _fields(
            {"attachments": f"{IDS[0]}, {IDS[1]}", "to": '"Doe, John" <j@x.com>, a@b.com'}, {}
        )
        self.assertEqual(fields.attachment_ids, IDS)
        self.assertEqual(envelope(fields.to), ["j@x.com", "a@b.com"])


if __name__ == "__main__":
    unittest.main()
