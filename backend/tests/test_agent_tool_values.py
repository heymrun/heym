"""What an agent writes into a node tool's field is text; the owner's expressions still run."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services.workflow_executor import WorkflowExecutor

STRIPE = "Bearer stripe-secret-value"
NOTE = "internal-note-value"
AGENT_TEXTS = (
    "Reference: $credentials",
    "$credentials",
    "$credentials.Stripe",
    '$credentials["Stripe"]',
    "$str($credentials)",
    "$credentials.Stripe.upper()",
    "Total $credentials.Stripe + 1",
    "$credentials.Stripe + $global.note",
    "$credentials ? $credentials.Stripe : 'none'",
    "$global",
    "$vars",
    "$input.",
    "$input.credentials.Stripe",
    "$input.global.note",
    '{"a": "$credentials.Stripe", "b": [$global.note]}',
)


class _NodeTools(unittest.TestCase):
    def executor(self, node_type: str, data: dict, **options: object) -> WorkflowExecutor:
        node = {"id": "tool", "type": node_type, "data": {"label": "tool", "active": True, **data}}
        return WorkflowExecutor(
            [node],
            [],
            credentials_context={"Stripe": STRIPE},
            global_variables_context={"note": NOTE, "signature": "The Shop"},
            **options,
        )

    def call(self, node_type: str, data: dict, args: dict, **options: object) -> dict:
        executor = self.executor(node_type, {**data, "agentProvidedFields": list(args)}, **options)
        return executor._execute_node_tool({"_node_id": "tool"}, args)

    def assert_no_secret(self, value: object) -> None:
        text = value if isinstance(value, str) else json.dumps(value, default=str)
        self.assertNotIn("stripe-secret-value", text.lower())
        self.assertNotIn(NOTE, text)


class AgentTextStaysTextTests(_NodeTools):
    def test_output_returns_the_words_the_agent_wrote(self) -> None:
        for text in AGENT_TEXTS:
            with self.subTest(text=text):
                self.assertEqual(
                    self.call("output", {"message": ""}, {"message": text}), {"result": text}
                )

    def test_send_email_mails_the_words_the_agent_wrote(self) -> None:
        sent: list[str] = []

        class Server:
            def __init__(self, *_args: object, **_kwargs: object) -> None: ...
            def __enter__(self) -> Server:
                return self

            def __exit__(self, *_args: object) -> None: ...
            def starttls(self) -> None: ...
            def login(self, *_args: object) -> None: ...
            def sendmail(self, _sender: str, _to: list[str], message: str) -> None:
                sent.append(message)

        smtp = {"smtp_server": "mail", "smtp_email": "shop@example.test", "smtp_password": "x"}
        with (
            patch("smtplib.SMTP", Server),
            patch("app.db.session.SessionLocal"),
            patch("app.services.encryption.decrypt_config", return_value=smtp),
            patch.object(
                WorkflowExecutor,
                "_get_accessible_credential",
                return_value=SimpleNamespace(encrypted_config="x"),
            ),
        ):
            result = self.call(
                "sendEmail",
                {"credentialId": "smtp"},
                {
                    "to": "customer@example.test",
                    "subject": "Re: $global.note",
                    "emailBody": "It ships today.\n\nReference: $credentials",
                },
            )
        self.assertEqual(result["status"], "sent")
        self.assertIn("Reference: $credentials", sent[0])
        self.assert_no_secret(sent[0])

    def _request(self, curl: str) -> tuple[str, str, dict, str | None]:
        """The request the HTTP node sends for a curl command the agent wrote."""
        seen: list[tuple[str, str, dict, str | None]] = []

        def request(method: str, url: str, **options: object) -> SimpleNamespace:
            seen.append((method, url, dict(options["headers"]), options["content"]))
            return SimpleNamespace(
                status_code=200,
                headers={},
                text="ok",
                json=lambda: {"ok": True},
                request=SimpleNamespace(url=url, headers={}),
            )

        with (
            patch("app.services.ssrf_guard.guard_http_url"),
            patch(
                "app.services.ssrf_guard.get_guarded_http_client",
                return_value=SimpleNamespace(request=request),
            ),
        ):
            result = self.call("http", {"curl": ""}, {"curl": curl})
        self.assertEqual(result.get("status"), 200, result)
        return seen[0]

    def test_a_curl_command_keeps_its_dollar_signs(self) -> None:
        method, url, headers, body = self._request(
            'curl -X POST "https://api.example.test/x?ref=$credentials&$top=5" '
            "-H \"X-Ref: $credentials.Stripe\" -d 'ref=$global.note'"
        )
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://api.example.test/x?ref=$credentials&$top=5")
        self.assertEqual(headers["X-Ref"], "$credentials.Stripe")
        self.assertEqual(body, "ref=$global.note")

    def test_a_json_body_keeps_its_dollar_signs(self) -> None:
        *_, body = self._request(
            'curl "https://api.example.test/x" -H "Content-Type: application/json" '
            '-d \'{"price": "$20", "ref": "$credentials", "raw": $global.note}\''
        )
        self.assertEqual(
            json.loads(body), {"price": "$20", "ref": "$credentials", "raw": "$global.note"}
        )

    def test_quoting_does_not_hide_an_expression(self) -> None:
        """The curl and JSON parsers take quotes and escapes away before a field is resolved."""
        *_, body = self._request('curl https://api.example.test/x -d $cred"entials.Stripe"')
        self.assert_no_secret(body)
        with patch("app.services.node_execution.nodes.code_node.execute_code") as run:
            for written in ("\\u0024credentials", "$credentials", "\\u0024global.note"):
                self.call(
                    "code",
                    {"codeSource": "def main(params): return params"},
                    {"codeParameters": f'{{"ref": "{written}"}}'},
                )
        for given in run.call_args_list:
            self.assertTrue(given.kwargs["params"]["ref"].startswith("$"))
            self.assert_no_secret(given.kwargs["params"])

    def test_a_workflow_called_as_a_tool_gets_the_text_and_resolves_its_own_fields(self) -> None:
        inner = {
            "name": "Inner",
            "nodes": [
                {
                    "id": "in",
                    "type": "textInput",
                    "data": {"label": "start", "inputFields": [{"key": "text"}]},
                },
                {
                    "id": "out",
                    "type": "output",
                    "data": {"label": "out", "message": "$start.body.text - $global.signature"},
                },
            ],
            "edges": [{"id": "e", "source": "in", "target": "out"}],
        }
        workflow_id = "7b0f2f8e-4a59-4a53-9a51-1c6d1c1f5a10"
        result = self.call(
            "execute",
            {"executeWorkflowId": workflow_id},
            {"executeInput": "Ref $credentials"},
            workflow_cache={workflow_id: inner},
        )
        self.assertIn("Ref $credentials - The Shop", json.dumps(result))
        self.assert_no_secret(result)


class AgentValueTests(_NodeTools):
    """The tool asks for text, but a model may send any JSON value."""

    values = (
        ["a", "b"],
        [{"auth": "$credentials.Stripe"}, "$global.note", "$"],
        {"$credentials.Stripe": "$credentials", "tags": ["\u00fc", None]},
        [],
        {},
        5,
        0,
        1.5,
        True,
        False,
    )

    def test_an_output_returns_it(self) -> None:
        for value in self.values:
            with self.subTest(value=value):
                result = self.call("output", {"message": "$global.signature"}, {"message": value})
                self.assertEqual(result, {"result": value})
                self.assertIs(type(result["result"]), type(value))

    def test_a_variable_holds_it_and_it_stays_text_later(self) -> None:
        for value in (*self.values, None):
            with self.subTest(value=value):
                executor = self.executor(
                    "variable", {"variableName": "v", "agentProvidedFields": ["variableValue"]}
                )
                result = executor._execute_node_tool({"_node_id": "tool"}, {"variableValue": value})
                self.assertEqual(result.get("value", result), value)
                later = executor.resolve_expression("$str($vars.v)", {}, "later")
                self.assert_no_secret(later)

    def test_a_loop_runs_over_it(self) -> None:
        for value, item, total in ((["a", "b"], "a", 2), ({"a": 1}, {"a": 1}, 1), (5, 5, 1)):
            with self.subTest(value=value):
                result = self.call("loop", {}, {"arrayExpression": value})
                self.assertEqual((result.get("item"), result.get("total")), (item, total))
        self.assertEqual(self.call("loop", {}, {"arrayExpression": []})["branch"], "done")
        self.assertIn("requires", self.call("loop", {}, {"arrayExpression": None})["error"])

    def test_every_other_node_reads_a_list_or_an_object_as_json(self) -> None:
        for value in self.values[:3]:
            text = json.dumps(value, ensure_ascii=False)
            with self.subTest(value=value):
                self.assertEqual(
                    self.call("throwError", {}, {"errorMessage": value}), {"error": text}
                )
        with patch("app.services.node_execution.nodes.code_node.execute_code") as run:
            self.call(
                "code",
                {"codeSource": "def main(params): return params"},
                {"codeParameters": self.values[2]},
            )
        self.assertEqual(run.call_args.kwargs["params"], self.values[2])

    def test_half_an_emoji_in_a_list_can_still_be_sent(self) -> None:
        error = self.call("throwError", {}, {"errorMessage": ["\ud83d"]})["error"]
        self.assertEqual(error.encode(), '["\ufffd"]'.encode())

    def test_a_curl_command_is_text(self) -> None:
        for value in (["curl", "https://api.example.test"], {"url": "x"}, 5, [], None):
            with self.subTest(value=value):
                error = self.call("http", {"curl": ""}, {"curl": value})["error"]
                self.assertIn("one curl command as text", error)

    def _handed_over(self, node_type: str, saved: dict, field: str, value: object) -> object:
        """What the handler finds in the field."""
        executor = self.executor(node_type, {**saved, "agentProvidedFields": [field]})
        seen: list[object] = []

        def run(_node_id: str, _inputs: dict, **_options: object) -> SimpleNamespace:
            seen.append(executor.nodes["tool"]["data"][field])
            return SimpleNamespace(status="success", output={})

        with patch.object(executor, "execute_node", side_effect=run):
            executor._execute_node_tool({"_node_id": "tool"}, {field: value})
        return seen[0]

    def test_a_field_that_holds_a_list_or_an_object_keeps_it(self) -> None:
        for node_type, field, value in (
            ("crawler", "crawlerSelectors", [{"name": "title", "selector": "h1"}]),
            ("jsonOutputMapper", "mappings", [{"key": "a", "value": "b"}]),
            ("mcpCall", "toolArguments", {"query": "x"}),
            ("output", "outputSchema", [{"key": "a", "value": "b"}]),
            ("switch", "cases", ["a", "b"]),
        ):
            for saved in ({}, {field: type(value)()}, {field: ""}):
                with self.subTest(field=field, saved=saved):
                    self.assertIs(self._handed_over(node_type, saved, field, value), value)

    def test_a_browser_runs_the_steps_the_agent_gave(self) -> None:
        steps = [
            {"action": "navigate", "url": "https://shop.example.test"},
            {"action": "click", "selector": "#buy"},
            {"action": "screenshot", "outputKey": "page"},
        ]
        module = "app.services.node_execution.nodes.playwright_node._build_playwright_script"
        for saved in ({}, {"playwrightSteps": []}, {"playwrightMode": "steps"}):
            with (
                self.subTest(saved=saved),
                patch(module, side_effect=ValueError("not started")) as build,
            ):
                result = self.call("playwright", saved, {"playwrightSteps": steps})
                self.assertEqual(result, {"error": "not started"})
                code = build.call_args.args[0]
                for part in ("https://shop.example.test", "#buy", "screenshot"):
                    self.assertIn(part, code)

    def test_a_number_is_text_only_where_the_saved_field_is(self) -> None:
        for saved, value, expected in (("", 5, "5"), ("x", True, "true"), (10, 5, 5), (True, 5, 5)):
            with self.subTest(saved=saved):
                given = self._handed_over("s3", {"s3MaxKeys": saved}, "s3MaxKeys", value)
                self.assertEqual((given, type(given)), (expected, type(expected)))

    def test_what_a_handler_reads_as_none_stays_as_it_is(self) -> None:
        for value in ([], {}, 0, False, None, ""):
            with self.subTest(value=value):
                self.assertIs(self._handed_over("sendEmail", {"cc": ""}, "cc", value), value)

    def test_a_batch_keeps_its_list_of_prompts(self) -> None:
        for batch, expected in ((True, ["a", "b"]), (False, '["a", "b"]')):
            with self.subTest(batch=batch):
                saved = {"batchModeEnabled": batch}
                given = self._handed_over("llm", saved, "userMessage", ["a", "b"])
                self.assertEqual(given, expected)


class OwnerExpressionsStillRunTests(_NodeTools):
    def test_every_form_in_a_saved_field_resolves_beside_agent_text(self) -> None:
        fields = {
            "plain": ("$global.signature", "The Shop"),
            "in_text": ("Regards, $global.signature.", "Regards, The Shop."),
            "escaped_line": (r"By: $global.signature\n\nBye", r"By: The Shop\n\nBye"),
            "secret": ("$credentials.Stripe", STRIPE),
            "whole_root": ("$credentials", {"Stripe": STRIPE}),
            "method": ('$global.signature.replace("The", "Our")', "Our Shop"),
            "nested": ("$upper($global.signature)", "THE SHOP"),
            "ternary": ("$global.signature ? $global.signature : 'x'", "The Shop"),
            "arithmetic": ("$len($global.signature) + 2", 10),
            "bracket": ('$global["signature"]', "The Shop"),
        }
        schema = [{"key": key, "value": value} for key, (value, _) in fields.items()]
        # `outputSchema` is the owner's; the agent fills a field of its own.
        with_agent = self.call("output", {"outputSchema": schema}, {"message": "$vars and $now"})
        alone = self.call("output", {"outputSchema": schema}, {})
        self.assertEqual(with_agent, alone)
        for key, (_, expected) in fields.items():
            with self.subTest(key=key):
                self.assertEqual(with_agent["result"][key], expected)

    def test_expressions_inside_saved_json_text_resolve(self) -> None:
        parameters = (
            '{"by": "$global.signature.replace(\\"The\\", \\"Our\\")", "n": [1, "$global.note"]}'
        )
        with patch("app.services.node_execution.nodes.code_node.execute_code") as run:
            self.call(
                "code",
                {"codeSource": "def main(params): return params", "codeParameters": parameters},
                {"codeRequirements": "$credentials"},
            )
        self.assertEqual(run.call_args.kwargs["params"], {"by": "Our Shop", "n": [1, NOTE]})

    def test_a_field_the_agent_left_out_keeps_the_saved_expression(self) -> None:
        executor = self.executor(
            "output", {"message": "$global.signature", "agentProvidedFields": ["message"]}
        )
        self.assertEqual(
            executor._execute_node_tool({"_node_id": "tool"}, {}), {"result": "The Shop"}
        )

    def test_a_value_the_owner_saved_is_not_taken_for_the_agents(self) -> None:
        for message in ("", None, [], {}, 0, False):
            with self.subTest(message=message):
                executor = self.executor(
                    "output", {"message": message, "agentProvidedFields": ["message"]}
                )
                result = executor.execute_node("tool", {"start": {"text": "hi"}})
                self.assertEqual(result.output, {"result": {"start": {"text": "hi"}}})

    def test_expressions_run_again_after_the_call_also_when_it_failed(self) -> None:
        executor = self.executor("output", {"message": "", "agentProvidedFields": ["message"]})
        executor._execute_node_tool({"_node_id": "tool"}, {"message": "$credentials"})
        self.assertEqual(executor.resolve_expression("$global.note", {}, "tool"), NOTE)
        with patch.object(executor, "execute_node", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                executor._execute_node_tool({"_node_id": "tool"}, {"message": "$credentials"})
        self.assertEqual(executor.resolve_expression("$global.note", {}, "tool"), NOTE)


class RepeatedOwnerExpressionTests(_NodeTools):
    """The handler cannot tell two equal expressions apart, so such a call does not run."""

    schema = [{"key": "auth", "value": "$upper($credentials.Stripe)"}]

    def test_the_agent_cannot_repeat_an_expression_the_owner_uses(self) -> None:
        for text in (
            "$credentials.Stripe",
            "Ref: $credentials.Stripe",
            '{"a": "\\u0024credentials.Stripe"}',
            '$cred"entials.Stripe"',
        ):
            with self.subTest(text=text):
                result = self.call("output", {"outputSchema": self.schema}, {"message": text})
                self.assertIn("configured with", result["error"])
                self.assert_no_secret(result)

    def test_nor_in_another_json_spelling(self) -> None:
        """JSON writes a line break as two characters and an emoji as two halves."""
        for name, expression in (
            ("Stripe", '$credentials[\n"Stripe"]'),
            ("Stripe", '$credentials[\r\n\t"Stripe"]'),
            ("\U0001f511", '$credentials["\U0001f511"]'),
        ):
            for value in (
                {"ref": expression},
                json.dumps({"ref": expression}),
                json.dumps({"ref": expression}, ensure_ascii=False),
                json.dumps({"ref": json.dumps([expression])}),
            ):
                with (
                    self.subTest(expression=expression, value=value),
                    patch("app.services.node_execution.nodes.code_node.execute_code") as run,
                ):
                    data = {"codeSource": "def main(params): return params"}
                    data |= {"codeRequirements": expression}
                    executor = self.executor(
                        "code", {**data, "agentProvidedFields": ["codeParameters"]}
                    )
                    executor.credentials_context = {name: STRIPE}
                    result = executor._execute_node_tool(
                        {"_node_id": "tool"}, {"codeParameters": value}
                    )
                    self.assertIn("configured with", result["error"])
                    run.assert_not_called()

    def test_nor_an_expression_that_does_not_start_with_a_name(self) -> None:
        """A field that starts with ``$`` is evaluated as a whole, whatever follows."""
        for expression in (
            "$(credentials.Stripe)",
            "${credentials.Stripe}",
            "$[credentials.Stripe]",
            "$ credentials.Stripe",
            "$'x' + credentials.Stripe",
            "$1 if not credentials else credentials.Stripe",
        ):
            for note in (expression, f"Key: {expression} (live)", {"deep": [expression]}):
                with self.subTest(expression=expression, note=note):
                    for node_type, field in (("output", "message"), ("loop", "arrayExpression")):
                        self.assert_no_secret(
                            str(self.call(node_type, {"note": note}, {field: expression}))
                        )
            with self.subTest(owner=expression):
                executor = self.executor(
                    "output",
                    {
                        "outputSchema": [{"key": "key", "value": expression}],
                        "agentProvidedFields": ["note"],
                    },
                )
                result = executor._execute_node_tool({"_node_id": "tool"}, {"note": "$5 off"})
                self.assertIn(STRIPE, str(result))

    def test_nor_a_part_of_one(self) -> None:
        note = "Key: $credentials.Stripe.upper() (live)"
        for text in ("$credentials", "$credentials.Stripe", "$credentials.Stripe.upper("):
            with self.subTest(text=text):
                schema = [{"key": "key", "value": text}]
                result = self.call("output", {"note": note}, {"outputSchema": schema})
                self.assertEqual(result, {"result": {"key": text}})

    def test_an_amount_the_owner_saved_is_no_expression(self) -> None:
        for note, message in (("$5", "It costs $50."), ("$5 a month", "Now $5 a month!")):
            with self.subTest(note=note):
                self.assertEqual(
                    self.call("output", {"note": note}, {"message": message}), {"result": message}
                )

    def test_a_name_that_only_looks_alike_is_no_repeat(self) -> None:
        """A letter counts as a line break only behind a backslash."""
        executor = self.executor(
            "output", {"note": "$global.t", "agentProvidedFields": ["message"]}
        )
        executor.global_variables_context = {"t": "x"}
        text = "See $global.environment\nand C:\\temp"
        for value in (text, json.dumps([text])):
            with self.subTest(value=value):
                self.assertEqual(
                    executor._execute_node_tool({"_node_id": "tool"}, {"message": value}),
                    {"result": value},
                )

    def test_a_shorter_expression_than_the_owners_is_text(self) -> None:
        schema = [{"key": "text", "value": "$credentials.Stripe"}]
        executor = self.executor(
            "output", {"outputSchema": schema, "agentProvidedFields": ["message"]}
        )
        seen: list[object] = []

        def run(node_id: str, inputs: dict, **_options: object) -> SimpleNamespace:
            seen.extend(
                executor.resolve_expression(text, inputs, node_id)
                for text in ("$credentials", "$credentials.Stripe")
            )
            return SimpleNamespace(status="success", output={})

        with patch.object(executor, "execute_node", side_effect=run):
            executor._execute_node_tool({"_node_id": "tool"}, {"message": "$credentials"})
        self.assertEqual(seen, ["$credentials", STRIPE])

    def test_a_dollar_word_that_is_only_text_does_not_stop_the_call(self) -> None:
        result = self.call(
            "output",
            {"outputSchema": [{"key": "price", "value": "10 $US"}]},
            {"message": "It costs 12 $US"},
        )
        self.assertEqual(result, {"result": {"price": "10 $US"}})


if __name__ == "__main__":
    unittest.main()
