"""Decision node handler: expression resolution, credential loading, output."""

import io
import unittest
import unittest.mock as mock
import uuid

from PIL import Image

from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.nodes import decision_node


class _FakeExecutor:
    """Minimal stand-in for WorkflowExecutor's expression and trace surface."""

    def __init__(self, trace_context=None) -> None:
        self._trace_context = trace_context

    def _visible_inputs(self, inputs: dict) -> dict:
        return inputs

    def _is_single_dollar_expression(self, template: str) -> bool:
        stripped = str(template).strip()
        return stripped.startswith("$") and " " not in stripped

    def resolve_expression(self, template, inputs, node_id, preserve_type=False):
        return {"ticket": "structured"} if preserve_type else "resolved"

    def _resolve_template(self, template, inputs, node_id):
        return str(template).replace("$input.text", "payouts failing")

    def evaluate_message_template(self, template, inputs, node_id):
        return self._resolve_template(template, inputs, node_id)

    def _build_llm_trace_context(self, credential_id, node_id):
        return self._trace_context

    def _get_accessible_credential(self, db, credential_id):
        return None


def _base_node(**overrides) -> dict:
    node_data = {
        "label": "decision",
        "credentialId": str(uuid.uuid4()),
        "model": "jev-latest",
        "state": "$input.text",
        "questions": [{"id": "q", "type": "noul", "instructions": "Urgent?"}],
        "customBodyEnabled": False,
        "customBody": "",
        "requestTimeoutSeconds": 60,
    }
    node_data.update(overrides)
    return node_data


def _ctx(node_data: dict, trace_context=None) -> NodeExecutionContext:
    return NodeExecutionContext(
        executor=_FakeExecutor(trace_context),
        node_id="n1",
        inputs={},
        allow_branch_skip=False,
        start_time=0.0,
        node={"id": "n1", "type": "decision", "data": node_data},
        node_type="decision",
        node_data=node_data,
        node_label="decision",
    )


_CREDENTIAL = {"base_url": "https://api.typesafe.ai", "api_key": "sk-test"}


class DecisionNodeTests(unittest.TestCase):
    def _run(self, node_data: dict, response: dict | None = None):
        response = response or {"answers": {"q": {"type": "noul", "noul": 0.9}}}
        with (
            mock.patch.object(decision_node, "load_decision_credential", return_value=_CREDENTIAL),
            mock.patch.object(decision_node, "call_decision_model", return_value=response) as call,
        ):
            self.call = call
            return decision_node.execute(_ctx(node_data))

    def test_response_is_passed_through_untouched(self) -> None:
        payload = {
            "model": "jev-1.13.0",
            "answers": {"department": {"type": "choice", "choice": "billing"}},
            "usage": {"input_tokens": 10, "output_tokens": 2},
        }
        self.assertEqual(self._run(_base_node(), payload), payload)

    def test_a_template_state_is_resolved_as_text(self) -> None:
        self._run(_base_node(state="Ticket: $input.text"))
        self.assertEqual(self.call.call_args.kwargs["body"]["state"], "Ticket: payouts failing")

    def test_a_single_expression_state_preserves_its_type(self) -> None:
        self._run(_base_node(state="$input"))
        self.assertEqual(self.call.call_args.kwargs["body"]["state"], {"ticket": "structured"})

    def test_an_unset_state_reads_the_input_text(self) -> None:
        # Documented default `$input.text`; a node built without the field sent null.
        node = _base_node()
        del node["state"]
        with mock.patch.object(
            _FakeExecutor, "_resolve_template", side_effect=lambda t, *_a: f"resolved:{t}"
        ):
            with mock.patch.object(
                _FakeExecutor, "_is_single_dollar_expression", return_value=False
            ):
                self._run(node)

        self.assertEqual(self.call.call_args.kwargs["body"]["state"], "resolved:$input.text")

    def test_a_literal_state_is_left_alone(self) -> None:
        self._run(_base_node(state="A plain sentence."))
        self.assertEqual(self.call.call_args.kwargs["body"]["state"], "A plain sentence.")

    def test_instructions_and_criteria_are_resolved(self) -> None:
        self._run(
            _base_node(
                questions=[
                    {
                        "id": "q",
                        "type": "noul",
                        "instructions": "About $input.text?",
                        "criteriaTrue": "Yes for $input.text",
                        "criteriaFalse": "No",
                    }
                ]
            )
        )
        question = self.call.call_args.kwargs["body"]["questions"]["q"]
        self.assertEqual(question["instructions"], "About payouts failing?")
        self.assertEqual(question["criteria"]["true"], "Yes for payouts failing")

    def test_choice_option_descriptions_are_resolved(self) -> None:
        self._run(
            _base_node(
                questions=[
                    {
                        "id": "d",
                        "type": "choice",
                        "instructions": "Which?",
                        "options": [
                            {"key": "a", "description": "About $input.text"},
                            {"key": "b", "description": "Other"},
                        ],
                    }
                ]
            )
        )
        criteria = self.call.call_args.kwargs["body"]["questions"]["d"]["criteria"]
        self.assertEqual(criteria["a"], "About payouts failing")

    def test_score_levels_are_resolved(self) -> None:
        self._run(
            _base_node(
                questions=[
                    {
                        "id": "s",
                        "type": "score",
                        "instructions": "How bad?",
                        "levels": ["Fine", "About $input.text"],
                    }
                ]
            )
        )
        criteria = self.call.call_args.kwargs["body"]["questions"]["s"]["criteria"]
        self.assertEqual(criteria[1], "About payouts failing")

    def test_custom_body_replaces_the_form(self) -> None:
        self._run(
            _base_node(
                customBodyEnabled=True,
                customBody='{"model": "other-1", "state": "$input.text", "questions": {}}',
            )
        )
        body = self.call.call_args.kwargs["body"]
        self.assertEqual(body["model"], "other-1")
        self.assertEqual(body["state"], "payouts failing")

    def test_malformed_custom_body_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(_base_node(customBodyEnabled=True, customBody="{not json"))
        self.assertIn("JSON", str(ctx.exception))

    def test_empty_custom_body_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(_base_node(customBodyEnabled=True, customBody="   "))
        self.assertIn("empty", str(ctx.exception).lower())

    def test_a_custom_body_that_is_not_an_object_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(_base_node(customBodyEnabled=True, customBody="[1, 2]"))
        self.assertIn("JSON object", str(ctx.exception))

    def test_missing_credential_id_raises(self) -> None:
        node_data = _base_node()
        node_data["credentialId"] = ""
        with self.assertRaises(ValueError) as ctx:
            decision_node.execute(_ctx(node_data))
        self.assertIn("credential", str(ctx.exception).lower())

    def test_a_build_error_surfaces_as_a_node_error(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(_base_node(questions=[]))
        self.assertIn("question", str(ctx.exception).lower())

    def test_a_provider_error_surfaces_as_a_node_error(self) -> None:
        from app.services.decision_models import DecisionProviderError

        with (
            mock.patch.object(decision_node, "load_decision_credential", return_value=_CREDENTIAL),
            mock.patch.object(
                decision_node,
                "call_decision_model",
                side_effect=DecisionProviderError("Decision model is rate limited (429)"),
            ),
        ):
            with self.assertRaises(ValueError) as ctx:
                decision_node.execute(_ctx(_base_node()))
        self.assertIn("rate limited", str(ctx.exception))

    def test_timeout_is_taken_from_node_data(self) -> None:
        self._run(_base_node(requestTimeoutSeconds=12))
        self.assertEqual(self.call.call_args.kwargs["timeout"], 12.0)

    def test_the_credential_supplies_the_base_url_and_key(self) -> None:
        self._run(_base_node())
        kwargs = self.call.call_args.kwargs
        self.assertEqual(kwargs["base_url"], "https://api.typesafe.ai")
        self.assertEqual(kwargs["api_key"], "sk-test")


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (400, 300), "red").save(buffer, format="PNG")
    return buffer.getvalue()


class DecisionNodeImageTests(unittest.TestCase):
    """Image rows are resolved, fetched, prepared and placed in the state."""

    def _run(self, node_data: dict, loader: object = None):
        loader = loader or mock.Mock(return_value=(_png_bytes(), "image/png"))
        with (
            mock.patch.object(decision_node, "load_decision_credential", return_value=_CREDENTIAL),
            mock.patch.object(decision_node, "load_image_bytes", loader),
            mock.patch.object(
                decision_node, "call_decision_model", return_value={"answers": {}}
            ) as call,
        ):
            self.call = call
            self.loader = loader
            return decision_node.execute(_ctx(node_data))

    def _image_node(self, **overrides) -> dict:
        data = {
            "state": "Found near the park",
            "imagesEnabled": True,
            "images": [{"name": "photo", "source": "https://img.example/dog.jpg"}],
            "questions": [
                {"id": "is_dog", "type": "noul", "instructions": "Is there a dog in `photo`?"}
            ],
        }
        data.update(overrides)
        return _base_node(**data)

    def test_rows_are_ignored_while_images_are_off(self) -> None:
        self._run(self._image_node(imagesEnabled=False))
        body = self.call.call_args.kwargs["body"]
        self.assertNotIn("assets", body)
        self.assertEqual(body["state"], "Found near the park")
        self.loader.assert_not_called()

    def test_an_image_row_is_fetched_prepared_and_sent(self) -> None:
        self._run(self._image_node())
        self.loader.assert_called_once_with(
            "https://img.example/dog.jpg", subject="Decision image URL"
        )
        body = self.call.call_args.kwargs["body"]
        reference = body["state"]["photo"]
        self.assertEqual(body["state"]["context"], "Found near the park")
        asset = body["assets"][reference]
        self.assertEqual(asset["type"], "image")
        self.assertEqual(asset["format"], "jpg")
        self.assertTrue(asset["data_base64"])

    def test_a_box_question_rides_along_with_an_image(self) -> None:
        self._run(
            self._image_node(
                questions=[{"id": "dog", "type": "box", "instructions": "the dog in `photo`"}]
            )
        )
        question = self.call.call_args.kwargs["body"]["questions"]["dog"]
        self.assertEqual(question, {"type": "box", "instructions": "the dog in `photo`"})

    def test_a_box_question_without_images_fails_before_sending(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(
                self._image_node(
                    imagesEnabled=False,
                    questions=[{"id": "dog", "type": "box", "instructions": "the dog"}],
                )
            )
        self.assertIn("needs an image", str(ctx.exception))
        self.call.assert_not_called()

    def test_an_empty_source_names_the_row(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(self._image_node(images=[{"name": "photo", "source": "  "}]))
        self.assertIn("Image 'photo' resolved to nothing", str(ctx.exception))

    def test_a_source_that_resolves_to_an_object_is_rejected(self) -> None:
        # The fake executor resolves a lone expression to a dict.
        with self.assertRaises(ValueError) as ctx:
            self._run(self._image_node(images=[{"name": "photo", "source": "$input.body"}]))
        self.assertIn("must resolve to a URL", str(ctx.exception))

    def test_a_row_without_a_name_is_rejected(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(self._image_node(images=[{"name": "", "source": "https://x.test/a.png"}]))
        self.assertIn("needs a name", str(ctx.exception))

    def test_a_fetch_failure_names_the_row(self) -> None:
        loader = mock.Mock(side_effect=RuntimeError("404 Not Found"))
        with self.assertRaises(ValueError) as ctx:
            self._run(self._image_node(), loader=loader)
        self.assertIn("Image 'photo': 404 Not Found", str(ctx.exception))
        self.call.assert_not_called()

    def test_an_ssrf_refusal_keeps_its_own_message(self) -> None:
        from app.services.ssrf_guard import SsrfBlockedError

        loader = mock.Mock(side_effect=SsrfBlockedError("Decision image URL is not allowed"))
        with self.assertRaises(SsrfBlockedError) as ctx:
            self._run(self._image_node(), loader=loader)
        self.assertIn("Decision image URL", str(ctx.exception))

    def test_unreadable_image_bytes_name_the_row(self) -> None:
        loader = mock.Mock(return_value=(b"not an image", "image/png"))
        with self.assertRaises(ValueError) as ctx:
            self._run(self._image_node(), loader=loader)
        self.assertIn("'photo'", str(ctx.exception))

    def test_images_are_ignored_in_custom_body_mode(self) -> None:
        self._run(
            self._image_node(
                customBodyEnabled=True,
                customBody='{"model": "m", "state": "x", "questions": {}}',
            )
        )
        self.loader.assert_not_called()
        self.assertNotIn("assets", self.call.call_args.kwargs["body"])


class DecisionNodeTraceLinkTests(unittest.TestCase):
    """The execution log links to Traces through `_trace_id` on the node output."""

    def _context(self):
        from app.services.llm_trace import LLMTraceContext

        return LLMTraceContext(user_id=uuid.uuid4(), credential_id=uuid.uuid4())

    def test_a_recorded_trace_id_reaches_the_node_output(self) -> None:
        context = self._context()
        trace_id = uuid.uuid4()

        def _record(**kwargs):
            context.trace_ids.append(trace_id)
            return {"answers": {}}

        with (
            mock.patch.object(decision_node, "load_decision_credential", return_value=_CREDENTIAL),
            mock.patch.object(decision_node, "call_decision_model", side_effect=_record),
        ):
            output = decision_node.execute(_ctx(_base_node(), context))
        self.assertEqual(output["_trace_id"], str(trace_id))

    def test_no_trace_context_means_no_trace_key(self) -> None:
        with (
            mock.patch.object(decision_node, "load_decision_credential", return_value=_CREDENTIAL),
            mock.patch.object(decision_node, "call_decision_model", return_value={"answers": {}}),
        ):
            output = decision_node.execute(_ctx(_base_node(), None))
        self.assertNotIn("_trace_id", output)

    def test_a_failed_call_still_carries_its_trace_id(self) -> None:
        from app.services.decision_models import DecisionProviderError
        from app.services.workflow_executor import NodeTraceableExecutionError

        context = self._context()
        trace_id = uuid.uuid4()

        def _record(**kwargs):
            context.trace_ids.append(trace_id)
            raise DecisionProviderError("Decision model rejected the API key")

        with (
            mock.patch.object(decision_node, "load_decision_credential", return_value=_CREDENTIAL),
            mock.patch.object(decision_node, "call_decision_model", side_effect=_record),
        ):
            with self.assertRaises(NodeTraceableExecutionError) as ctx:
                decision_node.execute(_ctx(_base_node(), context))
        self.assertEqual(ctx.exception.trace_id, str(trace_id))

    def test_the_provider_payload_is_not_mutated(self) -> None:
        context = self._context()
        payload = {"answers": {"q": {"type": "noul", "noul": 0.9}}}

        def _record(**kwargs):
            context.trace_ids.append(uuid.uuid4())
            return payload

        with (
            mock.patch.object(decision_node, "load_decision_credential", return_value=_CREDENTIAL),
            mock.patch.object(decision_node, "call_decision_model", side_effect=_record),
        ):
            decision_node.execute(_ctx(_base_node(), context))
        self.assertNotIn("_trace_id", payload)


class DecisionNodeRegistrationTests(unittest.TestCase):
    def test_the_handler_is_registered(self) -> None:
        from app.services.node_execution.registry import get_node_handler

        self.assertIsNotNone(get_node_handler("decision"))


if __name__ == "__main__":
    unittest.main()
