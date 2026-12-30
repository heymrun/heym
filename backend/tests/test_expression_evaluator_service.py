import hashlib
import json
import os
import tempfile
import unittest
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app.services.expression_evaluator import (
    EXPRESSION_MAX_LENGTH,
    ExpressionEvaluateResponse,
    ExpressionEvaluatorService,
    ExpressionTooLongError,
    _code_nesting_depths_at,
    build_eval_context,
    build_vars_context,
    classify_type,
    coerce_unprefixed_node_path_expression,
    is_single_dollar_expression,
    is_top_level_ternary_expression,
    should_evaluate_as_multi_ref_condition,
    should_evaluate_as_multi_span_comparison_condition,
    should_evaluate_as_single_span_condition_tail,
    should_resolve_embedded_dollar_refs_arithmetically,
)
from app.services.expression_syntax import alias_reserved_context_names
from app.services.workflow_executor import (
    DotBool,
    WorkflowExecutor,
    _normalize_js_logical_ops_for_eval,
    execute_workflow,
)


def _reference_nesting_depth_before_index(text: str, end_index: int) -> int:
    """The per-index scan `_code_nesting_depths_at` replaced, kept to prove they agree."""
    paren = square = curly = 0
    index = 0
    in_string: str | None = None
    while index < end_index:
        char = text[index]
        if in_string is not None:
            if char == "\\" and index + 1 < end_index:
                index += 2
                continue
            if char == in_string:
                in_string = None
            index += 1
            continue
        if char in ('"', "'"):
            in_string = char
            index += 1
            continue
        if char == "(":
            paren += 1
        elif char == ")":
            paren = max(0, paren - 1)
        elif char == "[":
            square += 1
        elif char == "]":
            square = max(0, square - 1)
        elif char == "{":
            curly += 1
        elif char == "}":
            curly = max(0, curly - 1)
        index += 1
    return paren + square + curly


class TestCodeNestingDepthsAt(unittest.TestCase):
    def test_single_pass_matches_a_fresh_scan_at_every_dollar(self) -> None:
        import random

        rng = random.Random(1016)
        alphabet = "()[]{}\"'\\$ab "
        for _ in range(400):
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 80)))
            starts = [i for i, c in enumerate(text) if c == "$"]
            expected = [_reference_nesting_depth_before_index(text, i) for i in starts]
            self.assertEqual(_code_nesting_depths_at(text, starts), expected, text)

    def test_index_past_the_end_and_no_indices(self) -> None:
        self.assertEqual(_code_nesting_depths_at("(a)[", [0, 1, 3, 4]), [0, 1, 0, 1])
        self.assertEqual(_code_nesting_depths_at("(a", []), [])


class TestShouldEvaluateAsMultiRefCondition(unittest.TestCase):
    def _executor(self) -> WorkflowExecutor:
        return WorkflowExecutor(nodes=[], edges=[])

    def test_true_for_two_ref_inequality(self) -> None:
        ex = self._executor()
        expr = "$scrapeWebsite.href!=$getRedisValue.value"
        self.assertTrue(should_evaluate_as_multi_ref_condition(expr, ex))

    def test_true_for_compound_with_trailing_literal(self) -> None:
        ex = self._executor()
        expr = "$a.ok == true and $b.ok == true"
        self.assertTrue(should_evaluate_as_multi_ref_condition(expr, ex))

    def test_false_when_single_dollar_expression(self) -> None:
        ex = self._executor()
        self.assertFalse(should_evaluate_as_multi_ref_condition("$data.count + 1", ex))

    def test_false_without_comparison_operator(self) -> None:
        ex = self._executor()
        self.assertFalse(should_evaluate_as_multi_ref_condition("$a.x $b.y", ex))

    def test_false_for_text_template_prefix(self) -> None:
        ex = self._executor()
        self.assertFalse(
            should_evaluate_as_multi_ref_condition("x $a.href!=$b.value", ex),
        )

    def test_true_for_js_double_ampersand_between_refs(self) -> None:
        ex = self._executor()
        self.assertTrue(
            should_evaluate_as_multi_ref_condition("$a.x == 1 && $b.y == 2", ex),
        )

    def test_true_for_js_double_pipe_between_refs(self) -> None:
        ex = self._executor()
        self.assertTrue(
            should_evaluate_as_multi_ref_condition("$a.x == 0 || $b.y == 0", ex),
        )


class TestCoerceUnprefixedNodePathExpression(unittest.TestCase):
    def test_prefixes_bare_dot_path(self) -> None:
        self.assertEqual(
            coerce_unprefixed_node_path_expression("execute.outputs.output.result.today"),
            "$execute.outputs.output.result.today",
        )

    def test_unchanged_when_already_dollar(self) -> None:
        self.assertEqual(
            coerce_unprefixed_node_path_expression("$execute.outputs"),
            "$execute.outputs",
        )

    def test_unchanged_single_identifier(self) -> None:
        self.assertEqual(coerce_unprefixed_node_path_expression("execute"), "execute")

    def test_unchanged_with_spaces(self) -> None:
        self.assertEqual(
            coerce_unprefixed_node_path_expression("execute .out"),
            "execute .out",
        )

    def test_empty(self) -> None:
        self.assertEqual(coerce_unprefixed_node_path_expression(""), "")


class TestShouldResolveEmbeddedDollarRefsArithmetically(unittest.TestCase):
    def _executor(self) -> WorkflowExecutor:
        return WorkflowExecutor(nodes=[], edges=[])

    def test_true_for_int_wrapped_ref(self) -> None:
        ex = self._executor()
        self.assertTrue(
            should_resolve_embedded_dollar_refs_arithmetically("int($userInput.body.text)", ex),
        )

    def test_true_for_subscripted_ref(self) -> None:
        ex = self._executor()
        self.assertTrue(
            should_resolve_embedded_dollar_refs_arithmetically("items[$idx]", ex),
        )

    def test_false_for_leading_dollar_and_natural_language_glue(self) -> None:
        ex = self._executor()
        self.assertFalse(
            should_resolve_embedded_dollar_refs_arithmetically("$a.x and $b.y", ex),
        )

    def test_true_for_numeric_prefix_expression(self) -> None:
        ex = self._executor()
        self.assertTrue(should_resolve_embedded_dollar_refs_arithmetically("1 + $n", ex))

    def test_true_for_multi_ref_subtraction(self) -> None:
        ex = self._executor()
        self.assertTrue(
            should_resolve_embedded_dollar_refs_arithmetically(
                "$generateUuid.uuid.length - $generateUuid.uuid.replace('1', '').length",
                ex,
            ),
        )

    def test_false_for_multi_ref_comparison(self) -> None:
        ex = self._executor()
        self.assertFalse(
            should_resolve_embedded_dollar_refs_arithmetically("$a.score > $b.score", ex),
        )


class TestShouldEvaluateAsSingleSpanConditionTail(unittest.TestCase):
    def _executor(self) -> WorkflowExecutor:
        return WorkflowExecutor(nodes=[], edges=[])

    def test_true_for_get_with_nested_dollar_and_null_check(self) -> None:
        ex = self._executor()
        expr = "$execute.outputs.output.result.birthdays.get($execute.outputs.output.result.today) != null"
        self.assertTrue(should_evaluate_as_single_span_condition_tail(expr, ex))

    def test_false_when_two_top_level_spans(self) -> None:
        ex = self._executor()
        self.assertFalse(
            should_evaluate_as_single_span_condition_tail("$a.x != $b.y", ex),
        )

    def test_false_when_single_dollar_expression_covers_all(self) -> None:
        ex = self._executor()
        self.assertFalse(should_evaluate_as_single_span_condition_tail("$execute.x != null", ex))

    def test_false_for_arithmetic_after_global_ref_like_any_other_root(self) -> None:
        # `global` used to break the `ast.parse` probe, so these needed the tail workaround.
        # With the keyword aliased they parse as one span, exactly like `$a.btcBalance - 10`.
        ex = self._executor()
        for expression in ("$global.btcBalance - 10", "$global.btcBalance * 3"):
            with self.subTest(expression=expression):
                self.assertFalse(should_evaluate_as_single_span_condition_tail(expression, ex))
                self.assertFalse(
                    should_evaluate_as_single_span_condition_tail(
                        expression.replace("global", "a"), ex
                    )
                )


class TestShouldEvaluateAsMultiSpanComparisonCondition(unittest.TestCase):
    def _executor(self) -> WorkflowExecutor:
        return WorkflowExecutor(nodes=[], edges=[])

    def test_true_for_repeated_ref_with_string_literal_or(self) -> None:
        ex = self._executor()
        self.assertTrue(
            should_evaluate_as_multi_span_comparison_condition(
                '$tradingAgent.action == "buy" || $tradingAgent.action == "sell"',
                ex,
            )
        )

    def test_false_for_natural_language_two_ref_template(self) -> None:
        ex = self._executor()
        self.assertFalse(
            should_evaluate_as_multi_span_comparison_condition(
                "$a.x and $b.y",
                ex,
            )
        )


class TestIsTopLevelTernaryExpression(unittest.TestCase):
    def _executor(self) -> WorkflowExecutor:
        return WorkflowExecutor(nodes=[], edges=[])

    def test_true_for_unprefixed_branches(self) -> None:
        ex = self._executor()
        self.assertTrue(
            is_top_level_ternary_expression("$a.n > 0 ? a.text : b.text", ex),
        )

    def test_true_for_dollar_prefixed_branches(self) -> None:
        ex = self._executor()
        self.assertTrue(
            is_top_level_ternary_expression("$a.n > 0 ? $a.text : $b.text", ex),
        )

    def test_true_for_surrounding_whitespace(self) -> None:
        ex = self._executor()
        self.assertTrue(
            is_top_level_ternary_expression("  $a.flag ? $b.x : $c.y  ", ex),
        )

    def test_false_for_text_template_with_parentheses(self) -> None:
        ex = self._executor()
        self.assertFalse(is_top_level_ternary_expression("$a.name (admin)", ex))

    def test_false_for_plain_sentence_template(self) -> None:
        ex = self._executor()
        self.assertFalse(is_top_level_ternary_expression("$a.name is here", ex))

    def test_false_when_question_mark_lives_inside_span(self) -> None:
        ex = self._executor()
        self.assertFalse(is_top_level_ternary_expression("$a.get('a?b:c')", ex))

    def test_false_for_url_query_string(self) -> None:
        ex = self._executor()
        self.assertFalse(is_top_level_ternary_expression("$a.url?token=1", ex))

    def test_false_when_not_starting_with_dollar(self) -> None:
        ex = self._executor()
        self.assertFalse(is_top_level_ternary_expression("Result: $a.n > 0 ? x : y", ex))

    def test_false_for_multiline_value(self) -> None:
        ex = self._executor()
        self.assertFalse(is_top_level_ternary_expression("$a.text\n$b.n > 0 ? x : y", ex))

    def test_false_for_multi_span_comparison_condition(self) -> None:
        ex = self._executor()
        self.assertFalse(is_top_level_ternary_expression("$a.x == 1 && $b.y == 2", ex))

    def test_false_when_branches_are_not_parsable(self) -> None:
        ex = self._executor()
        self.assertFalse(is_top_level_ternary_expression("$a.n > 0 ? or : maybe", ex))


class TestTernaryDialogExecutorParity(unittest.TestCase):
    """The evaluate dialog and the executor must return the same value for `$cond ? a : b`.

    Regression: the LLM/agent `userMessage` path rendered `$a.n.length > 0 ? a.x : b.y`
    as the literal text `1113 > 0 ? a.x : b.y` while the dialog resolved the branch value,
    and the `$`-prefixed variant errored with "Invalid condition expression".
    """

    CONTEXT = {
        "plannerAgent": {"taskPrompt": "planned work"},
        "userInput": {"text": "raw user input"},
        "emptyAgent": {"taskPrompt": ""},
    }

    UNPREFIXED = (
        "$plannerAgent.taskPrompt.orEmpty().length > 0 ? plannerAgent.taskPrompt : userInput.text"
    )
    PREFIXED = (
        "$plannerAgent.taskPrompt.orEmpty().length > 0 ? $plannerAgent.taskPrompt : $userInput.text"
    )
    PREFIXED_FALSY = (
        "$emptyAgent.taskPrompt.orEmpty().length > 0 ? $emptyAgent.taskPrompt : $userInput.text"
    )

    def _executor(self) -> WorkflowExecutor:
        return WorkflowExecutor(nodes=[], edges=[])

    def test_dialog_returns_truthy_branch_for_unprefixed_form(self) -> None:
        response = ExpressionEvaluatorService().evaluate(self.UNPREFIXED, self.CONTEXT)
        self.assertIsNone(response.error)
        self.assertEqual(response.result, "planned work")
        self.assertEqual(response.result_type, "string")

    def test_dialog_returns_truthy_branch_for_prefixed_form(self) -> None:
        response = ExpressionEvaluatorService().evaluate(self.PREFIXED, self.CONTEXT)
        self.assertIsNone(response.error)
        self.assertEqual(response.result, "planned work")
        self.assertEqual(response.result_type, "string")

    def test_dialog_returns_falsy_branch_for_prefixed_form(self) -> None:
        response = ExpressionEvaluatorService().evaluate(self.PREFIXED_FALSY, self.CONTEXT)
        self.assertIsNone(response.error)
        self.assertEqual(response.result, "raw user input")

    def test_executor_template_matches_dialog_for_unprefixed_form(self) -> None:
        self.assertEqual(
            self._executor()._resolve_template(self.UNPREFIXED, self.CONTEXT, "n1"),
            "planned work",
        )

    def test_executor_template_matches_dialog_for_prefixed_form(self) -> None:
        self.assertEqual(
            self._executor()._resolve_template(self.PREFIXED, self.CONTEXT, "n1"),
            "planned work",
        )

    def test_executor_template_selects_falsy_branch(self) -> None:
        self.assertEqual(
            self._executor()._resolve_template(self.PREFIXED_FALSY, self.CONTEXT, "n1"),
            "raw user input",
        )

    def test_message_template_matches_dialog_for_prefixed_form(self) -> None:
        self.assertEqual(
            self._executor().evaluate_message_template(self.PREFIXED, self.CONTEXT, "n1"),
            "planned work",
        )

    def test_text_templates_are_not_captured_by_the_ternary_path(self) -> None:
        ex = self._executor()
        context = {"a": {"name": "Ali", "text": "hello"}, "b": {"text": "bye"}}
        self.assertEqual(ex._resolve_template("$a.name (admin)", context, "n1"), "Ali (admin)")
        self.assertEqual(ex._resolve_template("$a.name is here", context, "n1"), "Ali is here")
        self.assertEqual(
            ex._resolve_template("$a.text and $b.text", context, "n1"), "hello and bye"
        )


class TestIsSingleDollarExpression(unittest.TestCase):
    def test_plain_dollar_ref(self) -> None:
        self.assertTrue(is_single_dollar_expression("$input.text"))

    def test_dollar_ref_with_method(self) -> None:
        self.assertTrue(is_single_dollar_expression("$llm.text.upper()"))

    def test_dollar_ref_with_bracket(self) -> None:
        self.assertTrue(is_single_dollar_expression("$node.headers['x-api-key']"))

    def test_template_with_prefix_text(self) -> None:
        self.assertFalse(is_single_dollar_expression("Hello $input.name"))

    def test_template_with_suffix_text(self) -> None:
        self.assertFalse(is_single_dollar_expression("$input.name suffix"))

    def test_template_with_two_refs(self) -> None:
        self.assertFalse(is_single_dollar_expression("$a.x and $b.y"))

    def test_literal_no_dollar(self) -> None:
        self.assertFalse(is_single_dollar_expression("just text"))

    def test_empty_string(self) -> None:
        self.assertFalse(is_single_dollar_expression(""))

    def test_currency_style_value(self) -> None:
        self.assertFalse(is_single_dollar_expression("$100"))

    def test_arithmetic_is_single(self) -> None:
        self.assertTrue(is_single_dollar_expression("$input.count + 1"))

    def test_ternary_is_single(self) -> None:
        self.assertTrue(is_single_dollar_expression("$x > 0 ? 'pos' : 'neg'"))


class TestClassifyType(unittest.TestCase):
    def test_string(self) -> None:
        self.assertEqual(classify_type("hello"), "string")

    def test_integer(self) -> None:
        self.assertEqual(classify_type(42), "number")

    def test_float(self) -> None:
        self.assertEqual(classify_type(3.14), "number")

    def test_boolean_true(self) -> None:
        self.assertEqual(classify_type(True), "boolean")

    def test_boolean_false(self) -> None:
        self.assertEqual(classify_type(False), "boolean")

    def test_list(self) -> None:
        self.assertEqual(classify_type([1, 2, 3]), "array")

    def test_dict(self) -> None:
        self.assertEqual(classify_type({"a": 1}), "object")

    def test_none(self) -> None:
        self.assertEqual(classify_type(None), "null")


class TestBuildEvalContext(unittest.TestCase):
    def _node(
        self, node_id: str, label: str, *, node_type: str = "llm", pinned: object = None
    ) -> dict:
        return {
            "id": node_id,
            "type": node_type,
            "data": {"label": label, "pinnedData": pinned},
        }

    def test_pinned_data_injected(self) -> None:
        nodes = [self._node("n1", "myLlm", pinned={"text": "hello"})]
        result = build_eval_context(nodes, [])
        self.assertEqual(result["myLlm"]["text"], "hello")

    def test_canvas_output_fills_when_no_pinned(self) -> None:
        nodes = [self._node("n1", "myLlm")]
        canvas = [{"label": "myLlm", "output": {"text": "world"}}]
        result = build_eval_context(nodes, canvas)
        self.assertEqual(result["myLlm"]["text"], "world")

    def test_pinned_wins_over_canvas(self) -> None:
        nodes = [self._node("n1", "myLlm", pinned={"text": "pinned"})]
        canvas = [{"label": "myLlm", "output": {"text": "canvas"}}]
        result = build_eval_context(nodes, canvas)
        self.assertEqual(result["myLlm"]["text"], "pinned")

    def test_missing_node_not_in_context(self) -> None:
        nodes = [self._node("n1", "myLlm")]
        result = build_eval_context(nodes, [])
        self.assertNotIn("myLlm", result)

    def test_text_input_uses_initial_inputs_without_run(self) -> None:
        nodes = [self._node("input-1", "input", node_type="textInput")]
        result = build_eval_context(
            nodes,
            [],
            initial_inputs={"body": {"items": ["a", "b"]}, "text": "hello"},
        )
        self.assertEqual(result["input"]["items"], ["a", "b"])
        self.assertEqual(result["input"]["text"], "hello")

    def test_text_input_last_run_wins_over_empty_form_preview(self) -> None:
        """Alert runs land on a textInput node; the editor form stays empty and must not hide that output."""
        nodes = [
            self._node("alert-1", "alert", node_type="textInput"),
            self._node("slack-1", "slack", node_type="slack"),
        ]
        edges = [{"id": "e1", "source": "alert-1", "target": "slack-1"}]
        canvas = [
            {
                "node_id": "alert-1",
                "label": "alert",
                "output": {
                    "body": {"condition": "100+ executions in 60m"},
                    "condition": "100+ executions in 60m",
                },
            }
        ]
        result = build_eval_context(
            nodes,
            canvas,
            workflow_edges=edges,
            current_node_id="slack-1",
            initial_inputs={"text": ""},
        )
        self.assertEqual(result["alert"]["body"]["condition"], "100+ executions in 60m")

        evaluated = ExpressionEvaluatorService(
            workflow_nodes=nodes,
            workflow_edges=edges,
        ).evaluate(
            ":rotating_light: *Heym Alert*\n$alert.body.condition",
            result,
            current_node_id="slack-1",
        )
        self.assertIsNone(evaluated.error)
        self.assertEqual(
            evaluated.result,
            ":rotating_light: *Heym Alert*\n100+ executions in 60m",
        )

    def test_upstream_filtering_ignores_unrelated_nodes(self) -> None:
        nodes = [
            self._node("in1", "userInput", pinned={"text": "hello"}),
            self._node("set1", "transform"),
            self._node("other1", "otherNode", pinned={"text": "ignored"}),
        ]
        edges = [
            {"id": "e1", "source": "in1", "target": "set1"},
        ]
        result = build_eval_context(
            nodes,
            [],
            workflow_edges=edges,
            current_node_id="set1",
        )
        self.assertIn("userInput", result)
        self.assertNotIn("otherNode", result)

    def test_loop_body_gets_preview_item_not_null_when_canvas_has_done_branch(
        self,
    ) -> None:
        """Canvas stores the loop's last output (often ``done`` without ``item``); preview still resolves ``$loop.item``."""
        nodes = [
            {
                "id": "n_set",
                "type": "set",
                "data": {
                    "label": "set",
                    "pinnedData": {"texts": ["hello", "world"]},
                },
            },
            {
                "id": "n_loop",
                "type": "loop",
                "data": {"label": "loop", "arrayExpression": "$set.texts"},
            },
            {
                "id": "n_body",
                "type": "set",
                "data": {"label": "set1"},
            },
        ]
        edges = [
            {
                "id": "e1",
                "source": "n_set",
                "target": "n_loop",
                "sourceHandle": "output",
                "targetHandle": "input",
            },
            {
                "id": "e2",
                "source": "n_loop",
                "target": "n_body",
                "sourceHandle": "loop",
                "targetHandle": "input",
            },
            {
                "id": "e3",
                "source": "n_body",
                "target": "n_loop",
                "sourceHandle": "output",
                "targetHandle": "loop",
            },
        ]
        canvas = [
            {
                "node_id": "n_loop",
                "label": "loop",
                "output": {"branch": "done", "total": 2, "results": []},
            }
        ]
        result = build_eval_context(
            nodes,
            canvas,
            workflow_edges=edges,
            current_node_id="n_body",
        )
        self.assertEqual(result["loop"]["item"], "hello")
        self.assertEqual(result["loop"]["index"], 0)
        self.assertEqual(result["loop"]["total"], 2)
        self.assertTrue(result["loop"]["isFirst"])
        self.assertFalse(result["loop"]["isLast"])

    def test_nested_loop_preview_outer_before_inner(self) -> None:
        """Inner loop ``arrayExpression`` may reference ``$outer.item``; outer preview must exist first."""
        nodes = [
            {
                "id": "n_root",
                "type": "set",
                "data": {"label": "root", "pinnedData": {"rows": [[1, 2], [3]]}},
            },
            {
                "id": "n_outer",
                "type": "loop",
                "data": {"label": "outer", "arrayExpression": "$root.rows"},
            },
            {
                "id": "n_inner",
                "type": "loop",
                "data": {"label": "inner", "arrayExpression": "$outer.item"},
            },
            {
                "id": "n_leaf",
                "type": "set",
                "data": {"label": "leaf"},
            },
        ]
        edges = [
            {
                "id": "e0",
                "source": "n_root",
                "target": "n_outer",
                "sourceHandle": "output",
                "targetHandle": "input",
            },
            {
                "id": "e1",
                "source": "n_outer",
                "target": "n_inner",
                "sourceHandle": "loop",
                "targetHandle": "input",
            },
            {
                "id": "e2",
                "source": "n_inner",
                "target": "n_leaf",
                "sourceHandle": "loop",
                "targetHandle": "input",
            },
            {
                "id": "e3",
                "source": "n_leaf",
                "target": "n_inner",
                "sourceHandle": "output",
                "targetHandle": "loop",
            },
            {
                "id": "e4",
                "source": "n_inner",
                "target": "n_outer",
                "sourceHandle": "output",
                "targetHandle": "loop",
            },
        ]
        canvas = [
            {
                "node_id": "n_outer",
                "label": "outer",
                "output": {"branch": "done", "total": 2, "results": []},
            },
            {
                "node_id": "n_inner",
                "label": "inner",
                "output": {"branch": "done", "total": 0, "results": []},
            },
        ]
        ctx = build_eval_context(
            nodes,
            canvas,
            workflow_edges=edges,
            current_node_id="n_leaf",
        )
        self.assertEqual(ctx["inner"]["item"], 1)
        self.assertEqual(ctx["inner"]["index"], 0)

    def test_loop_preview_can_select_non_first_iteration_without_run(self) -> None:
        nodes = [
            {
                "id": "n_input",
                "type": "textInput",
                "data": {"label": "input", "pinnedData": None},
            },
            {
                "id": "n_loop",
                "type": "loop",
                "data": {"label": "loop", "arrayExpression": "$input.items"},
            },
            {
                "id": "n_body_source",
                "type": "set",
                "data": {"label": "bodySource"},
            },
            {
                "id": "n_body_target",
                "type": "set",
                "data": {"label": "bodyTarget"},
            },
        ]
        edges = [
            {
                "id": "e1",
                "source": "n_input",
                "target": "n_loop",
                "sourceHandle": "output",
                "targetHandle": "input",
            },
            {
                "id": "e2",
                "source": "n_loop",
                "target": "n_body_source",
                "sourceHandle": "loop",
                "targetHandle": "input",
            },
            {
                "id": "e3",
                "source": "n_body_source",
                "target": "n_body_target",
                "sourceHandle": "output",
                "targetHandle": "input",
            },
            {
                "id": "e4",
                "source": "n_body_target",
                "target": "n_loop",
                "sourceHandle": "output",
                "targetHandle": "loop",
            },
        ]
        canvas = [
            {
                "node_id": "n_loop",
                "label": "loop",
                "output": {"branch": "loop", "index": 0, "total": 2, "item": "first"},
            },
            {
                "node_id": "n_body_source",
                "label": "bodySource",
                "output": {"text": "first-result"},
            },
            {
                "node_id": "n_loop",
                "label": "loop",
                "output": {"branch": "loop", "index": 1, "total": 2, "item": "second"},
            },
            {
                "node_id": "n_body_source",
                "label": "bodySource",
                "output": {"text": "second-result"},
            },
            {
                "node_id": "n_loop",
                "label": "loop",
                "output": {"branch": "done", "total": 2, "results": []},
            },
        ]
        ctx = build_eval_context(
            nodes,
            canvas,
            workflow_edges=edges,
            current_node_id="n_body_target",
            initial_inputs={"body": {"items": ["first", "second"]}},
            selected_loop_iteration_index=1,
        )
        self.assertEqual(ctx["loop"]["item"], "second")
        self.assertEqual(ctx["loop"]["index"], 1)
        self.assertEqual(ctx["loop"]["total"], 2)
        self.assertEqual(ctx["bodySource"]["text"], "second-result")

    def test_loop_body_set_preview_is_synthesized_for_dependent_child_without_run(self) -> None:
        nodes = [
            {
                "id": "n_llm",
                "type": "set",
                "data": {
                    "label": "llm",
                    "pinnedData": {
                        "results": [
                            {"text": "Hello"},
                            {"text": "World"},
                        ]
                    },
                },
            },
            {
                "id": "n_loop",
                "type": "loop",
                "data": {"label": "loop", "arrayExpression": "$llm.results"},
            },
            {
                "id": "n_set",
                "type": "set",
                "data": {
                    "label": "set",
                    "mappings": [{"key": "text", "value": "$loop.item.text"}],
                },
            },
            {
                "id": "n_log",
                "type": "consoleLog",
                "data": {"label": "consoleLog"},
            },
        ]
        edges = [
            {"id": "e1", "source": "n_llm", "target": "n_loop"},
            {"id": "e2", "source": "n_loop", "target": "n_set", "sourceHandle": "loop"},
            {"id": "e3", "source": "n_set", "target": "n_log"},
            {"id": "e4", "source": "n_log", "target": "n_loop", "targetHandle": "loop"},
        ]

        ctx = build_eval_context(
            nodes,
            [],
            workflow_edges=edges,
            current_node_id="n_log",
        )

        self.assertEqual(ctx["loop"]["item"], {"text": "Hello"})
        self.assertEqual(ctx["set"]["text"], "Hello")


class TestBuildVarsContext(unittest.TestCase):
    def test_uses_variable_value_field(self) -> None:
        nodes = [
            {
                "id": "var1",
                "type": "variable",
                "data": {
                    "label": "saveName",
                    "variableName": "savedName",
                    "pinnedData": {"value": "Ada"},
                },
            }
        ]
        self.assertEqual(build_vars_context(nodes, []), {"savedName": "Ada"})


class TestMultiRefArithmeticEvaluation(unittest.TestCase):
    """Regression tests for multi-$ref arithmetic expressions that should return numbers."""

    def _service(self) -> ExpressionEvaluatorService:
        return ExpressionEvaluatorService()

    def test_multi_ref_subtraction_returns_number_not_boolean(self) -> None:
        """$a.uuid.length - $a.uuid.replace('1','').length must be a number, not a boolean."""
        # "abc1def1gh" has 2 occurrences of '1', so 10 - 8 = 2.
        context = {"generateUuid": {"uuid": "abc1def1gh"}}
        result = self._service().evaluate(
            "$generateUuid.uuid.length - $generateUuid.uuid.replace('1', '').length",
            context,
        )
        self.assertIsNone(result.error)
        self.assertEqual(result.result_type, "number")
        self.assertEqual(result.result, 2)
        self.assertTrue(result.preserved_type)

    def test_multi_ref_subtraction_zero_ones_returns_zero_not_false(self) -> None:
        """When the UUID has no '1' chars the result must be 0 (number), not False (boolean)."""
        context = {"generateUuid": {"uuid": "abc-def-gh"}}
        result = self._service().evaluate(
            "$generateUuid.uuid.length - $generateUuid.uuid.replace('1', '').length",
            context,
        )
        self.assertIsNone(result.error)
        self.assertEqual(result.result_type, "number")
        self.assertEqual(result.result, 0)

    def test_condition_expressions_still_return_boolean(self) -> None:
        """Changing multi-ref arithmetic must not break genuine boolean conditions."""
        context = {"a": {"x": 5}, "b": {"y": 3}}
        result_ne = self._service().evaluate("$a.x != $b.y", context)
        self.assertEqual(result_ne.result_type, "boolean")
        self.assertTrue(result_ne.result)

        result_gt = self._service().evaluate("$a.x > $b.y", context)
        self.assertEqual(result_gt.result_type, "boolean")
        self.assertTrue(result_gt.result)


class TestNormalizeJsLogicalOpsForEval(unittest.TestCase):
    def test_replaces_double_ampersand(self) -> None:
        self.assertEqual(_normalize_js_logical_ops_for_eval("1&&2"), "1 and 2")

    def test_replaces_double_pipe(self) -> None:
        self.assertEqual(_normalize_js_logical_ops_for_eval("0||1"), "0 or 1")

    def test_preserves_ampersand_inside_single_quoted_literal(self) -> None:
        self.assertEqual(
            _normalize_js_logical_ops_for_eval("'a&&b'&&True"),
            "'a&&b' and True",
        )

    def test_preserves_pipe_inside_double_quoted_literal(self) -> None:
        self.assertEqual(
            _normalize_js_logical_ops_for_eval('"x||y"||False'),
            '"x||y" or False',
        )

    def test_chained_operators(self) -> None:
        self.assertEqual(
            _normalize_js_logical_ops_for_eval("1&&2||0"),
            "1 and 2 or 0",
        )


class TestWorkflowExecutorConditionStrict(unittest.TestCase):
    def test_double_ampersand_after_substitution(self) -> None:
        ex = WorkflowExecutor(nodes=[], edges=[])
        self.assertTrue(
            ex.evaluate_condition_strict(
                "$a.x == 1 && $b.y < 14",
                {"a": {"x": 1}, "b": {"y": 3}},
            ),
        )

    def test_double_pipe_after_substitution(self) -> None:
        ex = WorkflowExecutor(nodes=[], edges=[])
        self.assertTrue(
            ex.evaluate_condition_strict(
                "$a.x == 0 || $b.y > 0",
                {"a": {"x": 0}, "b": {"y": 2}},
            ),
        )

    def test_double_ampersand_evaluates_false(self) -> None:
        ex = WorkflowExecutor(nodes=[], edges=[])
        self.assertFalse(
            ex.evaluate_condition_strict(
                "$a.x == 1 && $b.y == 0",
                {"a": {"x": 1}, "b": {"y": 5}},
            ),
        )

    def test_expression_tail_strict_arithmetic_subtraction(self) -> None:
        ex = WorkflowExecutor(nodes=[], edges=[])
        self.assertEqual(
            ex.evaluate_expression_tail_strict(
                "$a.n - 7",
                {"a": {"n": 17}},
            ),
            10,
        )

    def test_expression_tail_strict_modulo(self) -> None:
        ex = WorkflowExecutor(nodes=[], edges=[])
        self.assertEqual(
            ex.evaluate_expression_tail_strict(
                "$a.n % 5",
                {"a": {"n": 12}},
            ),
            2,
        )


class TestExpressionEvaluatorServiceEvaluate(unittest.TestCase):
    def _service(self, **kwargs) -> ExpressionEvaluatorService:
        return ExpressionEvaluatorService(**kwargs)

    def test_single_expr_string_result(self) -> None:
        response = self._service().evaluate("$user.name", {"user": {"name": "Ali"}})
        self.assertEqual(response.result, "Ali")
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_unprefixed_dot_path_resolves_like_dollar_prefixed(self) -> None:
        response = self._service().evaluate(
            "user.profile.name", {"user": {"profile": {"name": "Ada"}}}
        )
        self.assertEqual(response.result, "Ada")
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)

    def test_multiline_value_skips_bare_path_coercion(self) -> None:
        response = self._service().evaluate(
            "execute.outputs\nmore",
            {"execute": {"outputs": {"x": 1}}},
        )
        self.assertEqual(response.result, "execute.outputs\nmore")
        self.assertEqual(response.result_type, "string")
        self.assertFalse(response.preserved_type)

    def test_trailing_punctuation_after_reference_is_kept(self) -> None:
        context = {"Order": {"name": "Bob", "total": 42, "items": ["x"]}}
        cases = [
            ("Your total is $Order.total.", "Your total is 42."),
            ("Hello $Order.name, ok. Bye $Order.name.", "Hello Bob, ok. Bye Bob."),
            ("Total ($Order.total).", "Total (42)."),
            ("Total $Order.total, thanks", "Total 42, thanks"),
            ("Got $Order.items[0].", "Got x."),
            ("Done $Order.name.upper().", "Done BOB."),
            ("Wait $Order.name...", "Wait Bob..."),
            ("Bare $Order.", 'Bare {"name": "Bob", "total": 42, "items": ["x"]}.'),
        ]
        executor = WorkflowExecutor(nodes=[], edges=[])
        for template, expected in cases:
            with self.subTest(template=template):
                self.assertEqual(self._service().evaluate(template, context).result, expected)
                self.assertEqual(
                    executor.evaluate_message_template(template, context, "n"), expected
                )

    def test_whole_field_reference_with_trailing_dots_keeps_type(self) -> None:
        context = {"Order": {"name": "Bob", "total": 42}}
        executor = WorkflowExecutor(nodes=[], edges=[])
        for template, expected in [("$Order.total.", 42), ("$Order.", context["Order"])]:
            with self.subTest(template=template):
                self.assertEqual(self._service().evaluate(template, context).result, expected)
                self.assertEqual(
                    executor.resolve_expression(template, context, "n", preserve_type=True),
                    expected,
                )

    def test_trailing_dot_after_last_reference_keeps_condition_and_arithmetic(self) -> None:
        ctx = {
            "Order": {"status": "ok", "total": 50, "fee": 10, "name": "Bob", "tag": "VIP"},
            "Expected": {"status": "ok"},
        }
        ex = WorkflowExecutor(nodes=[], edges=[])
        self.assertIs(ex.evaluate_condition("$Order.status == $Expected.status.", ctx, "n"), True)
        self.assertEqual(ex.resolve_expression("$Order.total - $Order.fee.", ctx, "n"), 40)
        self.assertEqual(ex.resolve_expression("$Order.name + $Order.tag.", ctx, "n"), "BobVIP")

    def test_single_expr_array_preserved(self) -> None:
        response = self._service().evaluate("$data.items", {"data": {"items": [1, 2, 3]}})
        self.assertEqual(response.result, [1, 2, 3])
        self.assertEqual(response.result_type, "array")
        self.assertTrue(response.preserved_type)

    def test_single_expr_object_preserved(self) -> None:
        response = self._service().evaluate("$data.meta", {"data": {"meta": {"key": "val"}}})
        self.assertEqual(response.result, {"key": "val"})
        self.assertEqual(response.result_type, "object")

    def test_single_expr_boolean_preserved(self) -> None:
        response = self._service().evaluate("$data.active", {"data": {"active": True}})
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")

    def test_single_expr_number_preserved(self) -> None:
        response = self._service().evaluate("$data.count", {"data": {"count": 42}})
        self.assertEqual(response.result, 42)
        self.assertEqual(response.result_type, "number")

    def test_int_cast_of_string_node_field_returns_number(self) -> None:
        response = self._service().evaluate(
            "int($userInput.body.text)",
            {"userInput": {"body": {"text": "5"}}},
        )
        self.assertEqual(response.result, 5)
        self.assertEqual(response.result_type, "number")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_range_with_nested_int_cast_in_arguments(self) -> None:
        response = self._service().evaluate(
            "$range(1, int($userInput.body.text) + 1)",
            {"userInput": {"body": {"text": "5"}}},
        )
        self.assertEqual(response.result, [1, 2, 3, 4, 5])
        self.assertEqual(response.result_type, "array")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_range_map_filter_chain_arithmetic_path_matches_evaluator(self) -> None:
        """Set/output nodes use ``resolve_arithmetic_expression`` when ``_has_arithmetic`` is true."""
        expr = "$range(1, int($userInput.body.text) + 1).map('item * 3').filter('item % 2 == 0')"
        ctx = {"userInput": {"body": {"text": "5"}}}
        ex = WorkflowExecutor(nodes=[], edges=[])
        self.assertTrue(
            ex._has_arithmetic(expr),
            "precondition: set node must choose resolve_arithmetic_expression for this template",
        )
        arith_result = ex.resolve_arithmetic_expression(expr, ctx, None, preserve_type=True)
        self.assertEqual(list(arith_result), [6, 12])

        response = self._service().evaluate(expr, ctx)
        self.assertEqual(list(response.result), [6, 12])
        self.assertEqual(response.result_type, "array")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_arithmetic_string_concatenation_with_quotes_and_newlines(self) -> None:
        """resolve_arithmetic_expression must safely handle runtime strings with quotes and newlines."""
        expr = '$userInput.body.text + "!"'
        ex = WorkflowExecutor(nodes=[], edges=[])
        self.assertTrue(
            ex._has_arithmetic(expr),
            "precondition: set node must choose resolve_arithmetic_expression for this template",
        )

        cases = [
            ("Hello world", "Hello world!"),
            ('He said "hello"', 'He said "hello"!'),
            ("Line 1\nLine 2", "Line 1\nLine 2!"),
            ("C:\\next", "C:\\next!"),
            ('" + upper("pwn") + "', '" + upper("pwn") + "!'),
        ]

        for input_text, expected in cases:
            with self.subTest(input_text=input_text):
                ctx = {"userInput": {"body": {"text": input_text}}}
                arith_result = ex.resolve_arithmetic_expression(expr, ctx, None, preserve_type=True)
                self.assertEqual(arith_result, expected)

                response = self._service().evaluate(expr, ctx)
                self.assertEqual(response.result, expected)
                self.assertEqual(response.result_type, "string")
                self.assertIsNone(response.error)

    def test_nested_map_filter_resolves_outer_item_in_executor_and_preview(self) -> None:
        expr = (
            '$distinctTypes.types.map("dict(issue_type=item, '
            "count=$dataTable.rows.filter('item.data.issue_type == $item').length)\")"
        )
        context = {
            "distinctTypes": {"types": ["Quality Issue", "Sizing Issue", "Product Confusion"]},
            "dataTable": {
                "rows": [
                    {"data": {"issue_type": "Quality Issue"}},
                    {"data": {"issue_type": "Quality Issue"}},
                    {"data": {"issue_type": "Sizing Issue"}},
                ]
            },
        }
        expected = [
            {"issue_type": "Quality Issue", "count": 2},
            {"issue_type": "Sizing Issue", "count": 1},
            {"issue_type": "Product Confusion", "count": 0},
        ]

        executor_result = WorkflowExecutor(nodes=[], edges=[]).resolve_expression(
            expr,
            context,
            preserve_type=True,
        )
        self.assertEqual(executor_result, expected)

        response = self._service().evaluate(expr, context)
        self.assertEqual(response.result, expected)
        self.assertEqual(response.result_type, "array")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_array_map_string_method_call_matches_executor(self) -> None:
        expr = '$set.dates.map("item.substring(0, 5)")'
        ctx = {"set": {"dates": ["2026-06-13 00:20:33.463147+00:00"]}}

        executor_result = WorkflowExecutor(nodes=[], edges=[]).resolve_expression(
            expr,
            ctx,
            preserve_type=True,
        )
        self.assertEqual(list(executor_result), ["2026-"])

        response = self._service().evaluate(expr, ctx)
        self.assertEqual(response.result, ["2026-"])
        self.assertEqual(response.result_type, "array")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_array_map_template_item_refs_still_match_executor(self) -> None:
        expr = '$items.map("- item.source (Page: item.page): item.snippet")'
        ctx = {"items": [{"source": "docs", "page": 2, "snippet": "hello"}]}

        executor_result = WorkflowExecutor(nodes=[], edges=[]).resolve_expression(
            expr,
            ctx,
            preserve_type=True,
        )
        self.assertEqual(list(executor_result), ["- docs (Page: 2): hello"])

        response = self._service().evaluate(expr, ctx)
        self.assertEqual(response.result, ["- docs (Page: 2): hello"])
        self.assertEqual(response.result_type, "array")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_array_map_template_resolves_nested_item_paths(self) -> None:
        expr = '$items.map("- item.author.name: item.title (item.title.pdf)")'
        ctx = {"items": [{"author": {"name": "Ann"}, "title": "T"}]}

        executor_result = WorkflowExecutor(nodes=[], edges=[]).resolve_expression(
            expr,
            ctx,
            preserve_type=True,
        )
        self.assertEqual(list(executor_result), ["- Ann: T (T.pdf)"])

        response = self._service().evaluate(expr, ctx)
        self.assertEqual(response.result, ["- Ann: T (T.pdf)"])
        self.assertIsNone(response.error)

    def test_template_string_concatenation(self) -> None:
        response = self._service().evaluate("Hello $user.name", {"user": {"name": "John"}})
        self.assertEqual(response.result, "Hello John")
        self.assertEqual(response.result_type, "string")
        self.assertFalse(response.preserved_type)

    def test_template_two_refs(self) -> None:
        response = self._service().evaluate(
            "$a.x and $b.y",
            {"a": {"x": "foo"}, "b": {"y": "bar"}},
        )
        self.assertEqual(response.result, "foo and bar")

    def test_two_dollar_ref_inequality_evaluates_boolean(self) -> None:
        response = self._service().evaluate(
            "$scrapeWebsite.href!=$getRedisValue.value",
            {
                "scrapeWebsite": {"href": "/engineering/noise"},
                "getRedisValue": {"value": "/aengineering/noise"},
            },
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_two_dollar_ref_equality_evaluates_boolean_false(self) -> None:
        response = self._service().evaluate(
            "$scrapeWebsite.href==$getRedisValue.value",
            {
                "scrapeWebsite": {"href": "/same"},
                "getRedisValue": {"value": "/same"},
            },
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")

    def test_two_dollar_ref_method_chain_inequality(self) -> None:
        response = self._service().evaluate(
            "$scrapeWebsite.extracted.item.first().href!=$getRedisValue.value",
            {
                "scrapeWebsite": {"extracted": {"item": [{"href": "/p/one"}]}},
                "getRedisValue": {"value": "/p/two"},
            },
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")

    def test_two_dollar_ref_logical_and(self) -> None:
        response = self._service().evaluate(
            "$a.ok == true and $b.ok == true",
            {"a": {"ok": True}, "b": {"ok": True}},
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")

    def test_two_dollar_ref_logical_and_js_double_ampersand(self) -> None:
        response = self._service().evaluate(
            "$a.ok == true && $b.ok == true",
            {"a": {"ok": True}, "b": {"ok": True}},
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")
        self.assertIsNone(response.error)

    def test_two_dollar_ref_logical_or_js_double_pipe(self) -> None:
        response = self._service().evaluate(
            "$a.ok == false || $b.ok == true",
            {"a": {"ok": False}, "b": {"ok": False}},
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")
        self.assertIsNone(response.error)

    def test_repeated_ref_string_literal_or_evaluates_false_boolean(self) -> None:
        response = self._service().evaluate(
            '$tradingAgent.action == "buy" || $tradingAgent.action == "sell"',
            {"tradingAgent": {"action": "hold"}},
        )
        self.assertIs(response.result, False)
        self.assertEqual(response.result_type, "boolean")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_repeated_ref_string_literal_or_evaluates_true_boolean(self) -> None:
        response = self._service().evaluate(
            '$tradingAgent.action == "buy" || $tradingAgent.action == "sell"',
            {"tradingAgent": {"action": "buy"}},
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_single_span_numeric_subtraction_after_global_ref(self) -> None:
        service = self._service(global_variables_context={"btcBalance": 50})
        response = service.evaluate("$global.btcBalance - 50", {})
        self.assertEqual(response.result, 0)
        self.assertEqual(response.result_type, "number")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_single_span_multiplication_after_node_ref(self) -> None:
        response = self._service().evaluate(
            "$row.qty * 4",
            {"row": {"qty": 3}},
        )
        self.assertEqual(response.result, 12)
        self.assertEqual(response.result_type, "number")
        self.assertTrue(response.preserved_type)

    def test_single_span_division_after_node_ref(self) -> None:
        response = self._service().evaluate(
            "$row.total / 2",
            {"row": {"total": 9}},
        )
        self.assertEqual(response.result, 4.5)
        self.assertEqual(response.result_type, "number")

    def test_single_span_subtraction_comparison_yields_boolean(self) -> None:
        service = self._service(global_variables_context={"btcBalance": 50})
        response = service.evaluate("$global.btcBalance - 50 == 0", {})
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")

    def test_single_span_subtraction_comparison_yields_false(self) -> None:
        service = self._service(global_variables_context={"btcBalance": 49})
        response = service.evaluate("$global.btcBalance - 50 == 0", {})
        self.assertIs(response.result, False)
        self.assertEqual(response.result_type, "boolean")

    def test_two_dollar_double_ampersand_evaluates_false(self) -> None:
        response = self._service().evaluate(
            "$a.ok == true && $b.ok == true",
            {"a": {"ok": True}, "b": {"ok": False}},
        )
        self.assertIs(response.result, False)
        self.assertEqual(response.result_type, "boolean")

    def test_two_dollar_double_ampersand_three_clauses(self) -> None:
        response = self._service().evaluate(
            "$a.x > 0 && $b.y > 0 && $c.z == 3",
            {"a": {"x": 1}, "b": {"y": 2}, "c": {"z": 3}},
        )
        self.assertIs(response.result, True)

    def test_two_dollar_mixed_and_or_precedence(self) -> None:
        response = self._service().evaluate(
            "$a.x == 0 || $b.y == 2 && $c.z == 1",
            {"a": {"x": 0}, "b": {"y": 2}, "c": {"z": 9}},
        )
        self.assertIs(response.result, True)

    def test_nested_dollar_in_get_with_null_check_is_boolean(self) -> None:
        context = {
            "execute": {
                "outputs": {
                    "output": {
                        "result": {
                            "today": "Jan1",
                            "birthdays": {"Jan1": {"name": "Ada"}},
                        }
                    }
                }
            }
        }
        response = self._service().evaluate(
            "$execute.outputs.output.result.birthdays.get($execute.outputs.output.result.today) != null",
            context,
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_nested_dollar_in_get_missing_key_null_check_is_boolean(self) -> None:
        context = {
            "execute": {
                "outputs": {
                    "output": {
                        "result": {
                            "today": "Feb1",
                            "birthdays": {"Jan1": {"name": "Ada"}},
                        }
                    }
                }
            }
        }
        response = self._service().evaluate(
            "$execute.outputs.output.result.birthdays.get($execute.outputs.output.result.today) != null",
            context,
        )
        self.assertIs(response.result, False)
        self.assertEqual(response.result_type, "boolean")

    def test_arithmetic_expression(self) -> None:
        response = self._service().evaluate("$data.count + 1", {"data": {"count": 5}})
        self.assertEqual(response.result, 6)

    def test_ternary_expression(self) -> None:
        response = self._service().evaluate("$data.x > 0 ? 'pos' : 'neg'", {"data": {"x": 10}})
        self.assertEqual(response.result, "pos")

    def test_multiline_template_evaluates_standalone_expression_lines(self) -> None:
        response = self._service().evaluate(
            'gün\n\n$Date().day < 32 ? "yes" : "no"\n\n$fetchBtcPrice.status',
            {"fetchBtcPrice": {"status": 200}},
        )
        self.assertEqual(response.result, "gün\n\nyes\n\n200")
        self.assertEqual(response.result_type, "string")
        self.assertFalse(response.preserved_type)

    def test_string_method_upper(self) -> None:
        response = self._service().evaluate("$data.text.upper()", {"data": {"text": "hello"}})
        self.assertEqual(response.result, "HELLO")

    def test_base64_functions_encode_and_decode_ascii(self) -> None:
        encoded = self._service().evaluate('$base64Encode("hello")', {})
        decoded = self._service().evaluate('$base64Decode("aGVsbG8=")', {})

        self.assertEqual(encoded.result, "aGVsbG8=")
        self.assertEqual(decoded.result, "hello")
        self.assertIsNone(encoded.error)
        self.assertIsNone(decoded.error)

    def test_base64_functions_support_utf8(self) -> None:
        context = {
            "data": {
                "text": "Héym 🌍",
                "encoded": "SMOpeW0g8J+MjQ==",
            }
        }

        encoded = self._service().evaluate("$base64Encode($data.text)", context)
        decoded = self._service().evaluate("$base64Decode($data.encoded)", context)

        self.assertEqual(encoded.result, "SMOpeW0g8J+MjQ==")
        self.assertEqual(decoded.result, "Héym 🌍")
        self.assertIsNone(encoded.error)
        self.assertIsNone(decoded.error)

    def test_base64_functions_handle_empty_strings(self) -> None:
        encoded = self._service().evaluate('$base64Encode("")', {})
        decoded = self._service().evaluate('$base64Decode("")', {})

        self.assertEqual(encoded.result, "")
        self.assertEqual(decoded.result, "")
        self.assertIsNone(encoded.error)
        self.assertIsNone(decoded.error)

    def test_base64_string_methods_round_trip_embedded_null(self) -> None:
        response = self._service().evaluate(
            "$data.text.base64Encode().base64Decode()",
            {"data": {"text": "\x00binaryÿ"}},
        )

        self.assertEqual(response.result, "\x00binaryÿ")
        self.assertIsNone(response.error)

    def test_base64_decode_rejects_invalid_input(self) -> None:
        response = self._service().evaluate('$base64Decode("not-base64!")', {})

        self.assertIsNone(response.result)
        self.assertIn("valid Base64-encoded UTF-8 text", response.error or "")

    def test_base64_functions_require_string_input(self) -> None:
        encoded = self._service().evaluate("$base64Encode(123)", {})
        decoded = self._service().evaluate("$base64Decode(123)", {})

        self.assertIn("requires a string", encoded.error or "")
        self.assertIn("requires a string", decoded.error or "")

    def test_string_method_to_json_parses_object(self) -> None:
        payload = json.dumps({"repoUrl": "https://github.com/heymrun/heym", "isCodex": False})
        response = self._service().evaluate("$data.text.toJson()", {"data": {"text": payload}})
        self.assertEqual(
            response.result,
            {"repoUrl": "https://github.com/heymrun/heym", "isCodex": False},
        )
        self.assertEqual(response.result_type, "object")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_string_method_to_json_chains_object_field(self) -> None:
        payload = json.dumps({"repoUrl": "https://github.com/heymrun/heym"})
        response = self._service().evaluate(
            "$data.text.toJson().repoUrl",
            {"data": {"text": payload}},
        )
        self.assertEqual(response.result, "https://github.com/heymrun/heym")
        self.assertEqual(response.result_type, "string")
        self.assertIsNone(response.error)

    def test_to_json_parses_multiline_json_with_nested_quotes(self) -> None:
        payload = {
            "repoUrl": "https://github.com/heymrun/heym",
            "taskPrompt": 'Use the "Fill the form" button. Ctrl+Enter sends.',
            "branchName": "opencode/alerts-dialog-improvements",
            "isCodex": False,
        }
        text = json.dumps(payload, indent=2)
        response = self._service().evaluate("$data.text.toJson()", {"data": {"text": text}})
        self.assertEqual(response.result["repoUrl"], "https://github.com/heymrun/heym")
        self.assertEqual(response.result["branchName"], "opencode/alerts-dialog-improvements")
        self.assertFalse(response.result["isCodex"])
        self.assertIn("Fill the form", response.result["taskPrompt"])
        self.assertEqual(response.result_type, "object")
        self.assertIsNone(response.error)

    def test_to_json_function_form(self) -> None:
        response = self._service().evaluate("$toJson($data.text)", {"data": {"text": '{"a": 1}'}})
        self.assertEqual(response.result, {"a": 1})
        self.assertEqual(response.result_type, "object")
        self.assertIsNone(response.error)

    def test_to_json_parses_array(self) -> None:
        response = self._service().evaluate("$data.text.toJson()", {"data": {"text": "[1, 2, 3]"}})
        self.assertEqual(response.result, [1, 2, 3])
        self.assertEqual(response.result_type, "array")
        self.assertIsNone(response.error)

    def test_to_json_round_trip_with_to_string(self) -> None:
        response = self._service().evaluate(
            "$data.meta.toString().toJson()",
            {"data": {"meta": {"key": "val"}}},
        )
        self.assertEqual(response.result, {"key": "val"})
        self.assertEqual(response.result_type, "object")
        self.assertIsNone(response.error)

    def test_to_json_rejects_invalid_json(self) -> None:
        response = self._service().evaluate("$data.text.toJson()", {"data": {"text": "{not json"}})
        self.assertIsNone(response.result)
        self.assertIn("valid JSON", response.error or "")

    def test_to_json_requires_string(self) -> None:
        response = self._service().evaluate("$toJson(123)", {})
        self.assertIn("requires a string", response.error or "")

    def test_string_method_or_empty_preserves_string(self) -> None:
        response = self._service().evaluate("$data.text.orEmpty()", {"data": {"text": "hello"}})
        self.assertEqual(response.result, "hello")
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_string_method_or_empty_converts_null_to_empty_string(self) -> None:
        response = self._service().evaluate("$data.text.orEmpty()", {"data": {"text": None}})
        self.assertEqual(response.result, "")
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_string_method_or_empty_converts_missing_field_to_empty_string(self) -> None:
        response = self._service().evaluate("$data.missing.orEmpty()", {"data": {}})
        self.assertEqual(response.result, "")
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_string_method_or_empty_can_chain_after_null(self) -> None:
        response = self._service().evaluate(
            "$data.text.orEmpty().upper()", {"data": {"text": None}}
        )
        self.assertEqual(response.result, "")
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_date_number_chain_to_string(self) -> None:
        response = self._service().evaluate("$Date().year.toString()", {})
        self.assertEqual(response.result, str(datetime.now(timezone.utc).year))
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)

    def test_date_hour_uses_configured_timezone(self) -> None:
        berlin_tz = ZoneInfo("Europe/Berlin")
        fixed_now = datetime(2024, 1, 15, 14, 30, 0, tzinfo=berlin_tz)

        with (
            patch(
                "app.services.workflow_executor.get_configured_timezone",
                return_value=berlin_tz,
            ),
            patch.object(WorkflowExecutor, "_current_datetime", return_value=fixed_now),
        ):
            response = self._service().evaluate("$Date().hour", {})

        self.assertEqual(response.result, 14)
        self.assertEqual(response.result_type, "number")
        self.assertTrue(response.preserved_type)

    def test_add_hours_and_minutes_count_real_time_across_dst(self) -> None:
        berlin_tz = ZoneInfo("Europe/Berlin")
        cases = [
            # Autumn: 24 h from noon is 11:00 the next day, not 12:00 (25 h).
            ('$Date("2026-10-24T12:00:00").addHours(24).toISO()', "2026-10-25T11:00:00+01:00"),
            ('$Date("2026-10-25T01:30:00").addHours(2).toISO()', "2026-10-25T02:30:00+01:00"),
            # Spring: 02:00-03:00 does not exist in Berlin.
            ('$Date("2026-03-29T01:30:00").addHours(1).format("HH:mm")', "03:30"),
            ('$Date("2026-03-29T01:30:00").addMinutes(90).format("HH:mm")', "04:00"),
            # Days stay calendar days, and nothing changes away from a DST change.
            ('$Date("2026-10-24T12:00:00").addDays(1).toISO()', "2026-10-25T12:00:00+01:00"),
            ('$Date("2026-06-10T12:00:00").addHours(24).toISO()', "2026-06-11T12:00:00+02:00"),
        ]
        executor = WorkflowExecutor(nodes=[], edges=[])
        executor.configured_timezone = berlin_tz
        with patch(
            "app.services.workflow_executor.get_configured_timezone", return_value=berlin_tz
        ):
            for expression, expected in cases:
                with self.subTest(expression=expression):
                    self.assertEqual(
                        executor.resolve_expression(expression, {}, preserve_type=True), expected
                    )
                    self.assertEqual(self._service().evaluate(expression, {}).result, expected)

    def test_date_format_callable_uses_default_pattern(self) -> None:
        response = self._service().evaluate('$Date("2024-01-15T08:09:10+00:00").format', {})
        self.assertEqual(response.result, "2024-01-15 08:09:10")
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)

    def test_date_format_with_pattern_returns_string(self) -> None:
        response = self._service().evaluate(
            '$Date("2024-01-15T08:09:10+00:00").format("YYYY-MM-DD")',
            {},
        )
        self.assertEqual(response.result, "2024-01-15")
        self.assertEqual(response.result_type, "string")
        self.assertTrue(response.preserved_type)

    def test_nested_dollar_inside_method_parameter(self) -> None:
        response = self._service().evaluate(
            "$text.contains($other.value)",
            {"text": "hello", "other": {"value": "ell"}},
        )
        self.assertIs(response.result, True)
        self.assertEqual(response.result_type, "boolean")
        self.assertTrue(response.preserved_type)

    def test_array_function(self) -> None:
        response = self._service().evaluate("$array(1, 2, 3)", {})
        self.assertEqual(response.result, [1, 2, 3])

    def test_range_function(self) -> None:
        response = self._service().evaluate("$range(1, 5)", {})
        self.assertEqual(response.result, [1, 2, 3, 4])

    def test_vars_and_global_context(self) -> None:
        service = self._service(
            vars_context={"savedName": "Ada"},
            global_variables_context={"apiBase": "https://api.example.com"},
        )
        vars_response = service.evaluate("$vars.savedName", {})
        global_response = service.evaluate("$global.apiBase", {})
        self.assertEqual(vars_response.result, "Ada")
        self.assertEqual(global_response.result, "https://api.example.com")

    def test_page_context_on_a_dashboard_page(self) -> None:
        service = self._service(page_params={"record": "ACME-1"})

        self.assertEqual(service.evaluate("$page.record", {}).result, "ACME-1")
        self.assertEqual(service.evaluate("Customer $page.record", {}).result, "Customer ACME-1")
        # A node labelled `page` keeps its name, as in a run.
        node_wins = service.evaluate("$page.record", {"page": {"record": "from the node"}})
        self.assertEqual(node_wins.result, "from the node")

    def test_add_object_with_items_key_to_array_variable(self) -> None:
        service = self._service(vars_context={"evaluationResults": []})
        response = service.evaluate(
            "$vars.evaluationResults.add(evaluateSite)",
            {
                "evaluateSite": {
                    "url": "https://heym.run/",
                    "items": [
                        {"question": "Q1", "score": -3},
                        {"question": "Q2", "score": 0},
                    ],
                }
            },
        )
        self.assertEqual(
            response.result,
            [
                {
                    "url": "https://heym.run/",
                    "items": [
                        {"question": "Q1", "score": -3},
                        {"question": "Q2", "score": 0},
                    ],
                }
            ],
        )
        self.assertEqual(response.result_type, "array")
        self.assertTrue(response.preserved_type)
        self.assertIsNone(response.error)

    def test_supabase_node_config_refs_match_executor(self) -> None:
        """Supabase node table/schema/filter fields use evaluate_message_template at runtime."""
        ctx = {
            "config": {
                "table": "orders",
                "schema": "app",
                "columns": "id,status",
                "filter": '{"status": "active"}',
            }
        }
        cases = [
            ("$config.table", "orders"),
            ("$config.schema", "app"),
            ("$config.columns", "id,status"),
            ("$config.filter", '{"status": "active"}'),
        ]
        ex = WorkflowExecutor(nodes=[], edges=[])
        service = self._service()
        for expr, expected in cases:
            executor_result = ex.evaluate_message_template(expr, ctx, None)
            response = service.evaluate(expr, ctx)
            self.assertEqual(executor_result, expected, msg=expr)
            self.assertEqual(response.result, expected, msg=expr)
            self.assertIsNone(response.error, msg=expr)

    def test_credentials_context(self) -> None:
        response = self._service(credentials_context={"MyToken": "Bearer abc"}).evaluate(
            "$credentials.MyToken",
            {},
        )
        self.assertEqual(response.result, "Bearer abc")

    def test_bracket_access_matches_executor_for_non_identifier_names(self) -> None:
        """`-` is subtraction, so these names are only reachable as `$root["name"]`.

        The Credentials panel, the Variable node hint and expression autocomplete emit this form
        for `$credentials`, `$vars` and `$global`; the dialog and a run must resolve it the same
        way, alone and inside a template.
        """
        names = ["heym-codex-support", "my api key", "2fa", "token.v2", "Müşteri", "global"]
        values = {name: f"value<{name}>" for name in names}
        for root in ("credentials", "vars", "global"):
            kwargs = {
                "credentials": {"credentials_context": values},
                "vars": {},
                "global": {"global_variables_context": values},
            }[root]
            executor = WorkflowExecutor(nodes=[], edges=[], **kwargs)
            if root == "vars":
                executor.vars = dict(values)
            service = self._service(
                **kwargs, **({"vars_context": values} if root == "vars" else {})
            )
            for name in names:
                reference = f"${root}[{json.dumps(name, ensure_ascii=False)}]"
                for template, expected in (
                    (reference, f"value<{name}>"),
                    (f"Bearer {reference} end", f"Bearer value<{name}> end"),
                ):
                    with self.subTest(template=template):
                        self.assertEqual(
                            executor.evaluate_message_template(template, {}, None), expected
                        )
                        response = service.evaluate(template, {})
                        self.assertEqual(response.result, expected)
                        self.assertIsNone(response.error)

    def test_invalid_expression_returns_error_field(self) -> None:
        response = self._service().evaluate("$@@invalid@@", {})
        self.assertIsNone(response.result)
        self.assertEqual(response.result_type, "null")
        self.assertIsNotNone(response.error)

    def test_undefined_label_resolves_to_none(self) -> None:
        response = self._service().evaluate("$unknown.field", {})
        self.assertIsNone(response.result)
        self.assertEqual(response.result_type, "null")
        self.assertIsNone(response.error)

    def test_literal_no_dollar_returned_as_is(self) -> None:
        response = self._service().evaluate("just text", {})
        self.assertEqual(response.result, "just text")
        self.assertEqual(response.result_type, "string")

    def test_empty_expression_returns_empty_string(self) -> None:
        response = self._service().evaluate("", {})
        self.assertEqual(response.result, "")
        self.assertEqual(response.result_type, "string")

    def test_expression_over_length_limit_raises(self) -> None:
        with self.assertRaises(ExpressionTooLongError):
            self._service().evaluate("$" + ("x" * EXPRESSION_MAX_LENGTH), {})

    def test_long_system_prompt_template_resolves_like_a_run(self) -> None:
        """An agent prompt of ~18.5k characters reached the dialog as a 422 while the run used it.

        The executor puts no cap on a template, so the evaluate dialog must accept one this long.
        """
        paragraph = "You are a legal assistant for privacy and AI regulation questions. " * 270
        template = f"{paragraph}\nClient: $input.client\n{paragraph}"
        self.assertGreater(len(template), 18_500)

        response = self._service().evaluate(template, {"input": {"client": "Acme"}})

        self.assertIsNone(response.error)
        self.assertIn("Client: Acme", str(response.result))
        self.assertEqual(len(str(response.result)), len(template) - len("$input.client") + 4)

    def test_response_model_type(self) -> None:
        response = self._service().evaluate("$array(1, 2)", {})
        self.assertIsInstance(response, ExpressionEvaluateResponse)


class TestDotDictDataKeyPrecedence(unittest.TestCase):
    def test_data_keys_match_in_preview_execution_and_templates(self) -> None:
        payload = {
            name: f"data-{name}"
            for name in (
                "items",
                "keys",
                "values",
                "entries",
                "map",
                "filter",
                "clear",
                "copy",
                "fromkeys",
                "pop",
                "popitem",
                "setdefault",
                "update",
            )
        }
        payload["length"] = 120
        executor = WorkflowExecutor(nodes=[], edges=[])
        service = ExpressionEvaluatorService()
        for name, expected in payload.items():
            with self.subTest(key=name):
                context = {"n": {name: expected}}
                unchanged = json.loads(json.dumps(context))
                expression = f"$n.{name}"
                self.assertEqual(
                    executor.resolve_expression(expression, context, preserve_type=True), expected
                )
                response = service.evaluate(expression, context)
                self.assertIsNone(response.error)
                self.assertEqual(response.result, expected)
                self.assertEqual(
                    executor.evaluate_message_template(expression, context), str(expected)
                )
                self.assertEqual(context, unchanged)

    def test_missing_length_and_get_keep_their_existing_behavior(self) -> None:
        context = {"n": {"get": "data-get", "value": 5}}
        executor = WorkflowExecutor(nodes=[], edges=[])
        service = ExpressionEvaluatorService()
        for expression, expected in (
            ("$n.length", 2),
            ("$n.get('value')", 5),
            ("$n.get('get')", "data-get"),
            ("$n.get('missing', 'fallback')", "fallback"),
            ('$n["get"]', "data-get"),
        ):
            with self.subTest(expression=expression):
                self.assertEqual(
                    executor.resolve_expression(expression, context, preserve_type=True), expected
                )
                response = service.evaluate(expression, context)
                self.assertIsNone(response.error)
                self.assertEqual(response.result, expected)
                self.assertEqual(
                    executor.evaluate_message_template(expression, context), str(expected)
                )

    def test_collision_values_keep_nested_wrapping(self) -> None:
        context = {"n": {"update": {"copy": [{"length": False}]}}}
        unchanged = json.loads(json.dumps(context))
        executor = WorkflowExecutor(nodes=[], edges=[])
        service = ExpressionEvaluatorService()
        for expression, expected in (
            ("$n.update.copy[0].length", False),
            ("$n.update.copy.length", 1),
        ):
            with self.subTest(expression=expression):
                self.assertEqual(
                    executor.resolve_expression(expression, context, preserve_type=True), expected
                )
                response = service.evaluate(expression, context)
                self.assertIsNone(response.error)
                self.assertEqual(response.result, expected)
        self.assertEqual(context, unchanged)


class TestConditionEvalRejectsDunderTraversalService(unittest.TestCase):
    """Service-path coverage for GHSA-pm6h-x3h5-j38h finding C1.

    Per AGENTS.md, executor-vs-dialog drift is a hard constraint: the canvas
    expression evaluate dialog (ExpressionEvaluatorService) and workflow execution
    (WorkflowExecutor) must agree on the same semantics. The executor raises on
    dunder-traversal payloads; the service catches that exception and returns
    a safe response (result is None or the literal string, no code execution).

    This test exercises the service API directly (ExpressionEvaluatorService().evaluate(...))
    and asserts the safety property: the payload is NOT executed. The service may
    return the payload as a literal string (for payloads without $) or return
    result=None (for payloads with $ that route through HeymExpressionEval, which
    blocks dunder access). Either way, no Python attribute traversal occurs.
    """

    DUNDER_PAYLOADS = [
        "str.__class__.__bases__[0].__subclasses__()",
        '"".__class__.__bases__[0].__subclasses__()',
        "[].__class__.__mro__",
        "$input.x == 999 or (str.__class__.__bases__[0].__subclasses__())",
        '"{0.__class__.__bases__[0].__subclasses__}".format("")',
    ]

    def _service(self) -> ExpressionEvaluatorService:
        return ExpressionEvaluatorService()

    def test_payloads_do_not_execute(self) -> None:
        """Dunder payloads must not execute through the service path.

        The service routes $-prefixed payloads through resolve_expression (which
        uses HeymExpressionEval, a simpleeval subclass that blocks dunder access).
        Non-$ payloads are returned as literal strings via evaluate_message_template.

        For each payload, we assert the result is NOT a list/type/object that would
        indicate the dunder traversal actually executed. Acceptable safe outcomes:
        - result is None (eval was attempted and blocked)
        - result is a string (the literal payload, possibly with $ substituted)
        - error is populated (eval raised and the service surfaced it)
        """
        service = self._service()
        for payload in self.DUNDER_PAYLOADS:
            with self.subTest(payload=payload):
                response = service.evaluate(payload, {"input": {"x": 1}})
                # The result must not be a list, type, or class instance that would
                # indicate the dunder traversal executed. str.__subclasses__() returns
                # a list; __mro__ returns a tuple of types; __class__ returns a type.
                self.assertNotIsInstance(
                    response.result,
                    (list, tuple, type),
                    f"Payload executed and returned a dangerous type: {payload} -> {response.result!r}",
                )
                # If the result is a string, it should be the literal payload (or a
                # substituted version), not the output of executing the traversal.
                if isinstance(response.result, str):
                    # The string should still contain the dunder pattern (unevaluated).
                    # If the traversal had executed, the string would be a repr of the
                    # result (e.g. "[<class 'type'>, ...]"), not the original payload.
                    self.assertIn(
                        "__class__",
                        response.result,
                        f"Payload string does not contain the original dunder pattern — may have been executed: {payload} -> {response.result!r}",
                    )

    def test_js_style_literal_aliases_via_service(self) -> None:
        """JS-style aliases (true/false/null/undefined) must work through the service.

        The service delegates to the executor which passes these via `names` to
        HeymExpressionEval. Valid boolean conditions should return result_type="boolean"
        with no error.
        """
        service = self._service()

        response_true = service.evaluate("$node.active == true", {"node": {"active": True}})
        self.assertIsNone(response_true.error)
        self.assertEqual(response_true.result_type, "boolean")
        self.assertTrue(response_true.result)

        response_false = service.evaluate("$node.active == false", {"node": {"active": True}})
        self.assertIsNone(response_false.error)
        self.assertEqual(response_false.result_type, "boolean")
        self.assertFalse(response_false.result)

        response_null = service.evaluate("$node.value == null", {"node": {"value": None}})
        self.assertIsNone(response_null.error)
        self.assertEqual(response_null.result_type, "boolean")
        self.assertTrue(response_null.result)

        response_undefined = service.evaluate("$node.value == undefined", {"node": {"value": None}})
        self.assertIsNone(response_undefined.error)
        self.assertEqual(response_undefined.result_type, "boolean")
        self.assertTrue(response_undefined.result)


class TestExpressionEvalRejectsDotListAndFallbackSandboxEscapeService(unittest.TestCase):
    """Service-path coverage for GHSA-87x2-9jwx-7gh4."""

    def _service(self) -> ExpressionEvaluatorService:
        return ExpressionEvaluatorService()

    def test_map_dunder_path_does_not_execute(self) -> None:
        response = self._service().evaluate(
            '$arr.map("item.__class__.__base__.__subclasses__")',
            {"arr": ["x"]},
        )
        result = response.result
        self.assertNotIsInstance(result, type)
        if isinstance(result, list):
            for item in result:
                self.assertFalse(callable(item))
                self.assertNotIsInstance(item, type)
        elif isinstance(result, str):
            self.assertIn("__class__", result)

    def test_calling_mapped_dunder_method_does_not_list_subclasses(self) -> None:
        service = self._service()
        mapped = service.evaluate(
            '$arr.map("item.__class__.__base__.__subclasses__")[0]',
            {"arr": ["x"]},
        ).result
        response = service.evaluate("$m()", {"m": mapped})
        result = response.result
        if isinstance(result, (list, tuple)) and result:
            self.assertFalse(
                all(isinstance(item, type) for item in result),
                f"Bound-method call returned loaded classes: {result!r}",
            )

    def test_init_globals_os_system_does_not_execute(self) -> None:
        class _Probe:
            def __init__(self) -> None:
                pass

        fd, marker = tempfile.mkstemp(prefix="heym_expr_rce_svc_")
        os.close(fd)
        os.unlink(marker)
        try:
            payload = f'$p.__init__.__globals__["os"].system("touch {marker}")'
            response = self._service().evaluate(payload, {"p": _Probe})
            self.assertFalse(
                os.path.exists(marker),
                f"PoC executed; marker created, result={response.result!r}",
            )
            self.assertNotEqual(response.result, 0)
        finally:
            if os.path.exists(marker):
                os.unlink(marker)

    def test_underscore_prefixed_dict_keys_still_resolve(self) -> None:
        service = self._service()
        response = service.evaluate("$item._id", {"item": {"_id": "abc-123"}})
        self.assertIsNone(response.error)
        self.assertEqual(response.result, "abc-123")
        mapped = service.evaluate(
            '$arr.map("item._id")',
            {"arr": [{"_id": "a"}, {"_id": "b"}]},
        )
        self.assertIsNone(mapped.error)
        self.assertEqual(mapped.result, ["a", "b"])


class TestPreviewCallableAllowlist(unittest.TestCase):
    """Paren-less previews may only invoke Dot wrapper methods and registered `$` functions."""

    def _service(self) -> ExpressionEvaluatorService:
        return ExpressionEvaluatorService()

    def test_supported_paren_less_expressions_still_invoke(self) -> None:
        service = self._service()
        cases: list[tuple[str, dict]] = [
            ("$Date", {}),
            ("$Date().format", {}),
            ("$now.toISO", {}),
            ("$now.year", {}),
            ("$s.upper", {"s": "ab"}),
            ("$arr.first", {"arr": [1, 2]}),
        ]
        for expression, context in cases:
            with self.subTest(expression=expression):
                response = service.evaluate(expression, context)
                self.assertIsNone(response.error)
                self.assertIsNotNone(response.result, f"{expression} should still resolve")
                self.assertFalse(callable(response.result))

    def test_upper_and_first_return_the_invoked_value(self) -> None:
        service = self._service()
        self.assertEqual(service.evaluate("$s.upper", {"s": "ab"}).result, "AB")
        self.assertEqual(service.evaluate("$arr.first", {"arr": [1, 2]}).result, 1)

    def test_inherited_builtin_methods_are_not_invoked(self) -> None:
        service = self._service()
        cases: list[tuple[str, str, dict, object]] = [
            ("$arr.pop", "arr", {"arr": [1, 2, 3]}, [1, 2, 3]),
            ("$arr.clear", "arr", {"arr": [1, 2]}, [1, 2]),
            ("$d.popitem", "d", {"d": {"a": 1, "b": 2}}, {"a": 1, "b": 2}),
            ("$d.pop", "d", {"d": {"a": 1, "b": 2}}, {"a": 1, "b": 2}),
            ("$d.clear", "d", {"d": {"a": 1, "b": 2}}, {"a": 1, "b": 2}),
        ]
        for expression, key, context, unchanged in cases:
            with self.subTest(expression=expression):
                response = service.evaluate(expression, context)
                self.assertIsNone(response.result, f"{expression} must not be invoked")
                self.assertEqual(response.result_type, "null")
                self.assertEqual(context[key], unchanged, "preview must not mutate the input")

    def test_blocked_callable_never_leaks_its_repr(self) -> None:
        response = self._service().evaluate("$arr.pop", {"arr": [1, 2, 3]})
        self.assertNotIsInstance(response.result, str)
        self.assertIsNone(response.result)

    def test_registered_function_needing_arguments_serializes(self) -> None:
        # `$len` is allowlisted but cannot be invoked without arguments. Returning it
        # raw used to break response serialization.
        response = self._service().evaluate("$len", {})
        self.assertIsNone(response.result)
        self.assertEqual(response.result_type, "null")
        self.assertIn('"result":null', response.model_dump_json())

    def test_allowlist_rejects_non_wrapper_classes(self) -> None:
        from app.services.workflow_executor import WorkflowExecutor, is_expression_callable

        executor = WorkflowExecutor(nodes=[], edges=[])
        self.assertFalse(is_expression_callable(executor.execute))
        self.assertFalse(is_expression_callable(executor.resolve_expression))


class TestGlobalScopeReservedKeyword(unittest.TestCase):
    """`global` is a Python keyword, so `$global.x.method()` used to fail `ast.parse`.

    The parse failure dropped the whole expression into the string-only fallback resolver,
    where every method taking arguments (and every DotStr-only method) silently returned
    null. Preview and run must now behave like any other context root.
    """

    GLOBALS = {"link": "https://x.com/heym/status/1", "count": 10, "tags": ["a", "b"]}

    def _service(self) -> ExpressionEvaluatorService:
        return ExpressionEvaluatorService(global_variables_context=dict(self.GLOBALS))

    def _executor(self) -> WorkflowExecutor:
        return WorkflowExecutor(nodes=[], edges=[], global_variables_context=dict(self.GLOBALS))

    def test_alias_helper_leaves_string_literals_and_attributes_alone(self) -> None:
        self.assertEqual(
            alias_reserved_context_names("global.link"),
            "heymGlobalContext.link",
        )
        self.assertEqual(
            alias_reserved_context_names("a.link.replace('global', 'x')"),
            "a.link.replace('global', 'x')",
        )
        self.assertEqual(alias_reserved_context_names("a.global"), "a.__heymKeyword_global")
        self.assertEqual(alias_reserved_context_names("a.b.upper()"), "a.b.upper()")

    def test_dotstr_methods_resolve_on_global_scope(self) -> None:
        executor = self._executor()
        service = self._service()
        link = self.GLOBALS["link"]
        cases = {
            "$global.link.hash()": hashlib.md5(link.encode("utf-8")).hexdigest(),
            "$global.link.substring(0, 5)": "https",
            "$global.link.substr(0, 5)": "https",
            "$global.link.indexOf('x')": link.index("x"),
            "$global.link.reverse()": link[::-1],
            "$global.link.split('/').length": len(link.split("/")),
            "$global.count + 5": 15,
            "$global.tags.join('-')": "a-b",
        }
        for expression, expected in cases.items():
            with self.subTest(expression=expression):
                self.assertEqual(
                    executor.resolve_expression(expression, {}, preserve_type=True), expected
                )
                self.assertEqual(service.evaluate(expression, {}).result, expected)

    def test_global_scope_matches_a_plain_context_root(self) -> None:
        executor = self._executor()
        plain = WorkflowExecutor(nodes=[], edges=[])
        inputs = {"src": dict(self.GLOBALS)}
        for tail in ("link.hash()", "link.substring(0, 5)", "link.split('/').length", "count + 5"):
            with self.subTest(tail=tail):
                self.assertEqual(
                    executor.resolve_expression(f"$global.{tail}", {}, preserve_type=True),
                    plain.resolve_expression(f"$src.{tail}", inputs, preserve_type=True),
                )

    def test_global_scope_in_templates_and_conditions(self) -> None:
        executor = self._executor()
        self.assertEqual(
            executor.evaluate_message_template("id=$global.link.substring(0, 5)!", {}),
            "id=https!",
        )
        self.assertTrue(executor.evaluate_condition("$global.link.contains('x.com')", {}))
        self.assertEqual(
            executor.resolve_arithmetic_expression(
                "$global.link.length + 1", {}, preserve_type=True
            ),
            len(self.GLOBALS["link"]) + 1,
        )

    def test_string_literal_named_global_is_not_rewritten(self) -> None:
        executor = self._executor()
        self.assertEqual(
            executor.resolve_expression(
                "$global.link.replace('https', 'global')", {}, preserve_type=True
            ),
            self.GLOBALS["link"].replace("https", "global"),
        )


class TestWorkflowMetadataVariables(unittest.TestCase):
    def test_workflow_metadata_variables_resolve_in_preview(self) -> None:
        wid = uuid.uuid4()
        service = ExpressionEvaluatorService(
            workflow_nodes=[],
            workflow_edges=[],
            workflow_id=wid,
            workflow_name="Daily Report",
            workflow_description="Sends a report",
            public_base_url="https://app.test",
        )
        self.assertEqual(service.evaluate("$workflowName", {}).result, "Daily Report")
        self.assertEqual(service.evaluate("$workflowPath", {}).result, f"/workflows/{wid}")
        self.assertEqual(
            service.evaluate("$workflowUrl", {}).result,
            f"https://app.test/workflows/{wid}",
        )

    def test_execution_id_is_empty_in_preview(self) -> None:
        service = ExpressionEvaluatorService(
            workflow_nodes=[], workflow_edges=[], workflow_id=uuid.uuid4()
        )
        self.assertEqual(service.evaluate("$executionId", {}).result, "")


class TestDotBoolComparisonsAndPreview(unittest.TestCase):
    """Regression coverage for DotBool rich comparisons across execution and preview."""

    def _service(self) -> ExpressionEvaluatorService:
        return ExpressionEvaluatorService()

    def test_dotbool_rich_comparisons_direct(self) -> None:
        t = DotBool(True)
        f = DotBool(False)

        # Ordering semantics
        self.assertTrue(f < t)
        self.assertFalse(t < f)
        self.assertTrue(f <= t)
        self.assertTrue(t <= t)
        self.assertTrue(t > f)
        self.assertFalse(f > t)
        self.assertTrue(t >= f)
        self.assertTrue(f >= f)

        # DotBool vs native bool
        self.assertTrue(f < True)
        self.assertFalse(t < False)
        self.assertTrue(f <= True)
        self.assertTrue(t >= False)

        # native bool vs DotBool (reflected operations)
        self.assertTrue(False < t)
        self.assertFalse(True < f)
        self.assertTrue(False <= t)
        self.assertTrue(True >= f)

        # Incompatible type raises TypeError
        with self.assertRaises(TypeError):
            _ = t < "incompatible"

    def test_expression_preview_boolean_comparisons(self) -> None:
        service = self._service()
        context = {"node": {"flag": True, "other": False}}

        res_gt = service.evaluate("$node.flag > false", context)
        self.assertIsNone(res_gt.error)
        self.assertEqual(res_gt.result_type, "boolean")
        self.assertTrue(res_gt.result)

        res_gte = service.evaluate("$node.flag >= true", context)
        self.assertIsNone(res_gte.error)
        self.assertEqual(res_gte.result_type, "boolean")
        self.assertTrue(res_gte.result)

        res_lt = service.evaluate("$node.flag < true", context)
        self.assertIsNone(res_lt.error)
        self.assertEqual(res_lt.result_type, "boolean")
        self.assertFalse(res_lt.result)

        res_lte = service.evaluate("$node.flag <= false", context)
        self.assertIsNone(res_lte.error)
        self.assertEqual(res_lte.result_type, "boolean")
        self.assertFalse(res_lte.result)

        res_two_nodes = service.evaluate("$node.flag > $node.other", context)
        self.assertIsNone(res_two_nodes.error)
        self.assertEqual(res_two_nodes.result_type, "boolean")
        self.assertTrue(res_two_nodes.result)

    def test_expression_preview_boolean_sorting(self) -> None:
        service = self._service()
        context = {
            "node": {
                "flags": [True, False, True],
                "users": [
                    {"name": "alice", "active": True},
                    {"name": "bob", "active": False},
                ],
            }
        }

        res_sort = service.evaluate("$node.flags.sort()", context)
        self.assertIsNone(res_sort.error)
        self.assertEqual(res_sort.result, [False, True, True])

        res_sort_by = service.evaluate("$node.users.sort('item.active').map('item.name')", context)
        self.assertIsNone(res_sort_by.error)
        self.assertEqual(res_sort_by.result, ["bob", "alice"])

    def test_expression_preview_boolean_filtering(self) -> None:
        service = self._service()
        context = {
            "node": {
                "users": [
                    {"name": "alice", "active": True},
                    {"name": "bob", "active": False},
                ],
            }
        }

        res_filter = service.evaluate(
            "$node.users.filter('item.active > false').map('item.name')", context
        )
        self.assertIsNone(res_filter.error)
        self.assertEqual(res_filter.result, ["alice"])

    def test_sort_keeps_items_without_a_key_last_in_both_orders(self) -> None:
        players = [
            {"name": "Ann", "score": 42},
            {"name": "Bob", "score": None},
            {"name": "Cy", "score": 97},
            {"name": "Dee"},
        ]
        service = self._service()
        context = {"node": {"players": players}}

        desc = service.evaluate(
            "$node.players.sort('item.score', 'desc').map('item.name')", context
        )
        asc = service.evaluate("$node.players.sort('item.score').map('item.name')", context)

        self.assertEqual(desc.result, ["Cy", "Ann", "Bob", "Dee"])
        self.assertEqual(asc.result, ["Ann", "Cy", "Bob", "Dee"])

        result = execute_workflow(
            workflow_id=uuid.uuid4(),
            nodes=[
                {
                    "id": "start",
                    "type": "textInput",
                    "data": {"label": "start", "inputFields": [{"key": "players"}]},
                },
                {
                    "id": "rank",
                    "type": "set",
                    "data": {
                        "label": "rank",
                        "mappings": [
                            {
                                "key": "top2",
                                "value": "$start.players.sort('item.score', 'desc')"
                                ".take(2).map('item.name')",
                            }
                        ],
                    },
                },
            ],
            edges=[{"id": "e1", "source": "start", "target": "rank"}],
            inputs={"players": players},
            test_run=True,
        )
        rank = next(row for row in result.node_results if row["node_label"] == "rank")
        self.assertEqual(rank["output"], {"top2": ["Cy", "Ann"]})

    def test_maintainer_two_node_workflow_execution(self) -> None:
        nodes = [
            {
                "id": "sample_node",
                "type": "set",
                "data": {
                    "label": "sample",
                    "mappings": [
                        {"key": "flag", "value": "$bool(1)"},
                        {"key": "flags", "value": "$array(true, false, true)"},
                        {
                            "key": "users",
                            "value": (
                                "$array(dict(name='alice', active=true), "
                                "dict(name='bob', active=false))"
                            ),
                        },
                    ],
                },
            },
            {
                "id": "check_node",
                "type": "set",
                "data": {
                    "label": "check",
                    "mappings": [
                        {"key": "compare", "value": "$sample.flag > false"},
                        {"key": "sortFlags", "value": "$sample.flags.sort()"},
                        {
                            "key": "sortUsers",
                            "value": "$sample.users.sort('item.active').map('item.name')",
                        },
                        {
                            "key": "filterUsers",
                            "value": "$sample.users.filter('item.active > false').map('item.name')",
                        },
                    ],
                },
            },
        ]
        edges = [{"id": "e1", "source": "sample_node", "target": "check_node"}]

        result = execute_workflow(
            workflow_id=uuid.uuid4(),
            nodes=nodes,
            edges=edges,
            inputs={},
            test_run=True,
        )
        self.assertEqual(result.status, "success")

        check_output = {}
        for nr in result.node_results:
            label = nr["node_label"] if isinstance(nr, dict) else nr.node_label
            if label == "check":
                check_output = nr["output"] if isinstance(nr, dict) else nr.output

        self.assertEqual(
            check_output,
            {
                "compare": True,
                "sortFlags": [False, True, True],
                "sortUsers": ["bob", "alice"],
                "filterUsers": ["alice"],
            },
        )


if __name__ == "__main__":
    unittest.main()


class TestReservedAttributeNames(unittest.TestCase):
    """Email's `from` and other keyword keys retain normal dotted-field behavior."""

    SENDER = "Leandoo Benachrichtigungen <HELLO@leandoo.com>"
    CONTEXT = {"imapTrigger": {"email": {"from": SENDER}}}

    def test_sender_contains_agrees_in_preview_execution_and_conditions(self) -> None:
        executor = WorkflowExecutor(nodes=[], edges=[])
        service = ExpressionEvaluatorService()
        for address, expected in [("hello@leandoo.com", True), ("other@example.com", False)]:
            expression = f'$imapTrigger.email.from.lower().contains("{address}")'
            with self.subTest(expression=expression):
                response = service.evaluate(expression, self.CONTEXT)
                self.assertIs(response.result, expected)
                self.assertEqual(response.result_type, "boolean")
                self.assertTrue(response.preserved_type)
                self.assertIsNone(response.error)
                self.assertIs(
                    executor.resolve_expression(expression, self.CONTEXT, preserve_type=True),
                    expected,
                )
                self.assertIs(
                    executor.resolve_arithmetic_expression(
                        expression, self.CONTEXT, preserve_type=True
                    ),
                    expected,
                )
                self.assertIs(executor.evaluate_condition(expression, self.CONTEXT), expected)

    def test_selected_sender_and_message_template_preserve_strings(self) -> None:
        executor = WorkflowExecutor(nodes=[], edges=[])
        expression = "$imapTrigger.email.from.lower()"
        response = ExpressionEvaluatorService().evaluate(expression, self.CONTEXT)
        self.assertEqual(response.result, self.SENDER.lower())
        self.assertEqual(response.result_type, "string")
        self.assertEqual(
            executor.evaluate_message_template(f"Sender: {expression}", self.CONTEXT),
            f"Sender: {self.SENDER.lower()}",
        )

    def test_all_python_keyword_fields_are_supported(self) -> None:
        import keyword

        for name in keyword.kwlist:
            expression = f"$data.{name}.lower().contains('sender')"
            with self.subTest(name=name):
                response = ExpressionEvaluatorService().evaluate(
                    expression, {"data": {name: "SENDER"}}
                )
                self.assertIs(response.result, True)

    def test_reserved_fields_keep_missing_value_and_nested_item_behavior(self) -> None:
        service = ExpressionEvaluatorService()
        cases = [
            ("$data.from.orEmpty()", {"data": {}}, ""),
            ("$data.from.class.lower()", {"data": {"from": {"class": "SENDER"}}}, "sender"),
            ("$data.from.replace('from', 'class')", {"data": {"from": "from"}}, "class"),
            ("$data.map('item.from.lower()')", {"data": [{"from": "SENDER"}]}, ["sender"]),
            ("$data.from == $data.class", {"data": {"from": "sender", "class": "sender"}}, True),
        ]
        for expression, context, expected in cases:
            with self.subTest(expression=expression):
                self.assertEqual(service.evaluate(expression, context).result, expected)

    def test_literals_and_existing_alias_shaped_keys_are_not_reinterpreted(self) -> None:
        service = ExpressionEvaluatorService()
        expression = '$data.from.contains("__heymKeyword_from")'
        self.assertIs(
            service.evaluate(expression, {"data": {"from": "__heymKeyword_from"}}).result,
            True,
        )
        self.assertIsNone(
            service.evaluate("$data.__heymKeyword_from", {"data": {"from": "sender"}}).result
        )
        self.assertEqual(
            alias_reserved_context_names('data.from.replace("data.class", "from")'),
            'data.__heymKeyword_from.replace("data.class", "from")',
        )


class TestTextTemplatesWithOperatorCharacters(unittest.TestCase):
    """A text template with "-", "*" or "/" after a $ref renders the same in a run and
    in the dialog, without Python quotes around string values."""

    BODY = {"name": "Alice", "email": "alice@example.com", "role": "admin", "count": 5}
    CASES = {
        "dash": (
            "New signup: $userInput.body.name - $userInput.body.email",
            "New signup: Alice - alice@example.com",
        ),
        "bullets": (
            "Summary:\n- $userInput.body.name\n- $userInput.body.role",
            "Summary:\n- Alice\n- admin",
        ),
        "separator": ("$userInput.body.name\n---\nSent by Heym", "Alice\n---\nSent by Heym"),
        "refs": ("$userInput.body.name - $userInput.body.email", "Alice - alice@example.com"),
        "numbers": ("Order $userInput.body.count - shipped", "Order 5 - shipped"),
    }

    def test_run_and_dialog_render_plain_text(self) -> None:
        nodes = [
            {"id": "in", "type": "textInput", "data": {"label": "userInput"}},
            {
                "id": "set1",
                "type": "set",
                "data": {
                    "label": "compose",
                    "mappings": [
                        {"key": key, "value": template} for key, (template, _) in self.CASES.items()
                    ],
                },
            },
        ]
        edges = [{"id": "e1", "source": "in", "target": "set1"}]
        result = execute_workflow(
            workflow_id=uuid.uuid4(),
            nodes=nodes,
            edges=edges,
            inputs={"body": self.BODY},
            test_run=True,
        )
        canvas = [
            {"node_id": r["node_id"], "label": r["node_label"], "output": r["output"]}
            for r in result.node_results
        ]
        run_output = next(r["output"] for r in result.node_results if r["node_id"] == "set1")
        context = build_eval_context(
            nodes,
            canvas,
            workflow_edges=edges,
            current_node_id="set1",
            initial_inputs={"body": self.BODY},
        )
        service = ExpressionEvaluatorService(
            workflow_nodes=nodes,
            workflow_edges=edges,
            vars_context=build_vars_context(
                nodes, canvas, workflow_edges=edges, current_node_id="set1"
            ),
            workflow_id=uuid.uuid4(),
        )

        for key, (template, expected) in self.CASES.items():
            with self.subTest(key=key):
                self.assertEqual(run_output[key], expected)
                dialog = service.evaluate(template, context, current_node_id="set1").result
                self.assertEqual(dialog, expected)


class TestLeadingDollarTextTemplates(unittest.TestCase):
    """Text that starts with a $ref, in an Execute input mapping or a Console Log message,
    renders like the dialog shows it instead of resolving to None."""

    BODY = {"name": "Alice", "plan": "pro", "count": 5, "other": 2}
    TEXT = ("$userInput.body.name signed up for $userInput.body.plan", "Alice signed up for pro")

    def _run(self, mappings: list[dict], log_message: str) -> tuple[dict, object]:
        child_id = str(uuid.uuid4())
        child_nodes = [
            {"id": "c1", "type": "textInput", "data": {"label": "childInput"}},
            {
                "id": "c2",
                "type": "output",
                "data": {
                    "label": "childOutput",
                    "outputSchema": [
                        {"key": m["key"], "value": f"$childInput.body.{m['key']}"} for m in mappings
                    ],
                },
            },
        ]
        nodes = [
            {"id": "in", "type": "textInput", "data": {"label": "userInput"}},
            {
                "id": "call",
                "type": "execute",
                "data": {
                    "label": "notify",
                    "executeWorkflowId": child_id,
                    "executeInputMappings": mappings,
                },
            },
            {
                "id": "log",
                "type": "consoleLog",
                "data": {"label": "audit", "logMessage": log_message},
            },
        ]
        edges = [
            {"id": "e1", "source": "in", "target": "call"},
            {"id": "e2", "source": "in", "target": "log"},
        ]
        workflow_id = uuid.uuid4()
        executor = WorkflowExecutor(
            nodes=nodes,
            edges=edges,
            workflow_cache={
                child_id: {
                    "nodes": child_nodes,
                    "edges": [{"id": "ce1", "source": "c1", "target": "c2"}],
                    "name": "Child",
                }
            },
            workflow_id=workflow_id,
        )
        result = executor.execute(workflow_id, {"body": self.BODY})
        outputs = {r["node_label"]: r["output"] for r in result.node_results}
        child = outputs["notify"]["outputs"]["childOutput"]["result"]
        return child, outputs["audit"]["logMessage"]

    def test_text_starting_with_a_ref_renders_as_text(self) -> None:
        child, logged = self._run([{"key": "subject", "value": self.TEXT[0]}], self.TEXT[0])

        self.assertEqual(child["subject"], self.TEXT[1])
        self.assertEqual(logged, self.TEXT[1])

    def test_expressions_keep_their_type(self) -> None:
        child, logged = self._run(
            [
                {"key": "count", "value": "$userInput.body.count"},
                {"key": "difference", "value": "$userInput.body.count - $userInput.body.other"},
                {"key": "pro", "value": "$userInput.body.plan == 'pro' and $userInput.body.count"},
            ],
            "$userInput.body.count",
        )

        self.assertEqual(child["count"], 5)
        self.assertEqual(child["difference"], 3)
        self.assertEqual(child["pro"], 5)
        self.assertEqual(logged, 5)

    def test_a_ternary_whose_branch_is_null_stays_null(self) -> None:
        child, logged = self._run(
            [{"key": "lang", "value": "$userInput.body.lang ? $userInput.body.lang : null"}],
            "$userInput.body.lang ? $userInput.body.lang : null",
        )

        self.assertIsNone(child["lang"])
        self.assertIsNone(logged)

    def test_a_condition_is_not_turned_into_text(self) -> None:
        from app.services.node_execution.leading_dollar import resolve_leading_dollar_value

        condition = "$userInput.body.count > 3 && $userInput.body.other < 3"
        executor = WorkflowExecutor(nodes=[], edges=[], workflow_id=uuid.uuid4())
        inputs = {"userInput": {"body": self.BODY}}

        self.assertEqual(
            resolve_leading_dollar_value(executor, condition, inputs, "n1"),
            executor.resolve_expression(condition, inputs, "n1", preserve_type=True),
        )


class TestOutputNodeTemplatesRenderJson(unittest.TestCase):
    """A list or object inside an Output node's text reads as JSON, as in a Set node and in
    the dialog, not as a Python repr."""

    BODY = {"name": "Alice", "tags": ["vip", "beta"], "meta": {"plan": "pro"}}
    TAGS = ("Tags: $userInput.body.tags", 'Tags: ["vip", "beta"]')
    META = (
        "Customer $userInput.body.name meta=$userInput.body.meta",
        'Customer Alice meta={"plan": "pro"}',
    )

    def test_output_fields_and_message_match_the_set_node_and_the_dialog(self) -> None:
        nodes = [
            {"id": "in", "type": "textInput", "data": {"label": "userInput"}},
            {
                "id": "set1",
                "type": "set",
                "data": {
                    "label": "compose",
                    "mappings": [
                        {"key": "tags", "value": self.TAGS[0]},
                        {"key": "meta", "value": self.META[0]},
                    ],
                },
            },
            {
                "id": "out1",
                "type": "output",
                "data": {
                    "label": "reply",
                    "outputSchema": [
                        {"key": "tags", "value": self.TAGS[0]},
                        {"key": "meta", "value": self.META[0]},
                    ],
                },
            },
            {"id": "out2", "type": "output", "data": {"label": "note", "message": self.TAGS[0]}},
        ]
        edges = [
            {"id": "e1", "source": "in", "target": "set1"},
            {"id": "e2", "source": "in", "target": "out1"},
            {"id": "e3", "source": "in", "target": "out2"},
        ]
        result = execute_workflow(
            workflow_id=uuid.uuid4(),
            nodes=nodes,
            edges=edges,
            inputs={"body": self.BODY},
            test_run=True,
        )
        outputs = {r["node_id"]: r["output"] for r in result.node_results}
        canvas = [
            {"node_id": r["node_id"], "label": r["node_label"], "output": r["output"]}
            for r in result.node_results
        ]
        context = build_eval_context(
            nodes,
            canvas,
            workflow_edges=edges,
            current_node_id="out1",
            initial_inputs={"body": self.BODY},
        )
        service = ExpressionEvaluatorService(
            workflow_nodes=nodes,
            workflow_edges=edges,
            vars_context=build_vars_context(
                nodes, canvas, workflow_edges=edges, current_node_id="out1"
            ),
            workflow_id=uuid.uuid4(),
        )

        for key, (template, expected) in (("tags", self.TAGS), ("meta", self.META)):
            with self.subTest(key=key):
                self.assertEqual(outputs["set1"][key], expected)
                self.assertEqual(outputs["out1"]["result"][key], expected)
                dialog = service.evaluate(template, context, current_node_id="out1").result
                self.assertEqual(dialog, expected)
        self.assertEqual(outputs["out2"]["result"], self.TAGS[1])

    def test_a_value_json_cannot_hold_keeps_the_old_text(self) -> None:
        meta = {"plan": "pro", "at": datetime(2026, 11, 15, 9, 30)}
        nodes = [
            {"id": "in", "type": "textInput", "data": {"label": "userInput"}},
            {
                "id": "o",
                "type": "output",
                "data": {"label": "note", "message": "At $userInput.body.meta"},
            },
        ]
        result = execute_workflow(
            workflow_id=uuid.uuid4(),
            nodes=nodes,
            edges=[{"id": "e", "source": "in", "target": "o"}],
            inputs={"body": {"meta": meta}},
            test_run=True,
        )
        out = next(r for r in result.node_results if r["node_id"] == "o")

        self.assertEqual(out["status"], "success")
        self.assertEqual(out["output"]["result"], f"At {meta}")


class TestArithmeticFirstNodesDialogRunParity(unittest.TestCase):
    """At a Set, JSON Output Mapper, Variable or Output node the dialog returns what a run
    stores, also when Python cannot evaluate the arithmetic and the run keeps it as text."""

    BODY = {"s": "7", "n": 7, "t": "abc", "lst": [1, 2]}
    CASES = {
        "string_plus_int": ("$u.body.s + 1", "7 + 1"),
        "missing_plus_int": ("$u.body.missing + 1", "$u.body.missing + 1"),
        "division_by_zero": ("$u.body.n / 0", "7 / 0"),
        "method_then_arithmetic": ("$u.body.t.length() + 1", 4),
        "number_plus_int": ("$u.body.n + 1", 8),
    }
    TARGETS = ("set", "jsonOutputMapper", "output_schema", "output_message", "variable")

    def _run_and_dialog(self, target: str, expression: str) -> tuple[object, object]:
        """The value a run stores for the expression at the target node, and the dialog's."""
        row = [{"key": "v", "value": expression}]
        node_type, data, read = {
            "set": ("set", {"mappings": row}, lambda out: out["v"]),
            "jsonOutputMapper": ("jsonOutputMapper", {"mappings": row}, lambda out: out["v"]),
            "output_schema": ("output", {"outputSchema": row}, lambda out: out["result"]["v"]),
            "output_message": ("output", {"message": expression}, lambda out: out["result"]),
            "variable": (
                "variable",
                {"variableName": "v", "variableValue": expression},
                lambda out: out["value"],
            ),
        }[target]
        nodes = [
            {"id": "in", "type": "textInput", "data": {"label": "u"}},
            {"id": "t", "type": node_type, "data": {"label": "t", **data}},
        ]
        edges = [{"id": "e1", "source": "in", "target": "t"}]
        result = execute_workflow(
            workflow_id=uuid.uuid4(),
            nodes=nodes,
            edges=edges,
            inputs={"body": self.BODY},
            test_run=True,
        )
        canvas = [
            {"node_id": r["node_id"], "label": r["node_label"], "output": r["output"]}
            for r in result.node_results
        ]
        context = build_eval_context(nodes, canvas, workflow_edges=edges, current_node_id="t")
        service = ExpressionEvaluatorService(
            workflow_nodes=nodes,
            workflow_edges=edges,
            vars_context=build_vars_context(
                nodes, canvas, workflow_edges=edges, current_node_id="t"
            ),
        )
        response = service.evaluate(expression, context, current_node_id="t")
        self.assertIsNone(response.error)
        run_output = next(r["output"] for r in result.node_results if r["node_id"] == "t")
        return read(run_output), response.result

    def test_dialog_matches_the_run_at_every_arithmetic_first_node(self) -> None:
        for target in self.TARGETS:
            for key, (expression, expected) in self.CASES.items():
                with self.subTest(target=target, case=key):
                    run_value, dialog_value = self._run_and_dialog(target, expression)
                    self.assertEqual(run_value, expected)
                    self.assertEqual(dialog_value, expected)

    def test_output_message_keeps_a_list_result_as_text_like_the_run(self) -> None:
        expected = {"output_message": "[1, 2, 3]", "output_schema": [1, 2, 3]}
        for target, value in expected.items():
            with self.subTest(target=target):
                run_value, dialog_value = self._run_and_dialog(target, "$u.body.lst + [3]")
                self.assertEqual(run_value, value)
                self.assertEqual(dialog_value, value)

    def test_a_response_that_already_matches_the_run_is_returned_as_is(self) -> None:
        context = {"u": {"body": self.BODY}}
        service = ExpressionEvaluatorService(
            workflow_nodes=[{"id": "t", "type": "set", "data": {"label": "t"}}]
        )
        for expression in (
            "Order $u.body.n - shipped",
            "$u.body.n + 1",
            "$u.body.s * 2",
            "$u.body.n > 5 ? $u.body.n - 1 : 0",
        ):
            with self.subTest(expression=expression):
                self.assertEqual(
                    service.evaluate(expression, context, current_node_id="t").model_dump(),
                    service._evaluate_general(
                        expression, context, current_node_id="t"
                    ).model_dump(),
                )

    def test_other_nodes_and_no_node_keep_the_dialog_result(self) -> None:
        context = {"u": {"body": self.BODY}}
        service = ExpressionEvaluatorService(
            workflow_nodes=[{"id": "log", "type": "consoleLog", "data": {"label": "log"}}]
        )
        for current_node_id in ("log", None, "unknown"):
            with self.subTest(current_node_id=current_node_id):
                failing = service.evaluate(
                    "$u.body.s + 1", context, current_node_id=current_node_id
                )
                working = service.evaluate(
                    "$u.body.n + 1", context, current_node_id=current_node_id
                )
                self.assertIsNone(failing.result)
                self.assertEqual(working.result, 8)


class TestSubstitutedValuesStayText(unittest.TestCase):
    """A value put into an expression is data: a ``$`` inside it is never evaluated."""

    GLOBALS = {"note": "GLOBAL-VALUE", "suffix": "!"}
    CREDENTIALS = {"Stripe": "CREDENTIAL-VALUE"}
    TEXTS = ("Hi $global", "Hi $global.note", "$credentials", "$credentials.Stripe", "10 $US", "$x")

    def _run(self, value: str, text: str) -> object:
        """The value a Set node stores when the node before it holds the text."""
        fields = [{"key": "text"}, {"key": "n"}]
        result = execute_workflow(
            uuid.uuid4(),
            [
                {"id": "in", "type": "textInput", "data": {"label": "mail", "inputFields": fields}},
                {
                    "id": "set",
                    "type": "set",
                    "data": {"label": "set", "mappings": [{"key": "v", "value": value}]},
                },
            ],
            [{"id": "e", "source": "in", "target": "set"}],
            {"headers": {}, "query": {}, "body": {"text": text, "n": 2}},
            credentials_context=self.CREDENTIALS,
            global_variables_context=self.GLOBALS,
        )
        self.assertEqual(result.status, "success", result.node_results)
        return next(r for r in result.node_results if r["node_id"] == "set")["output"]["v"]

    def _dialog(self, value: str, text: str) -> object:
        service = ExpressionEvaluatorService(
            credentials_context=self.CREDENTIALS, global_variables_context=self.GLOBALS
        )
        return service.evaluate(value, {"mail": {"text": text, "n": 2}}).result

    def test_functions_and_ternaries_use_the_value_as_it_is(self) -> None:
        expressions: dict[str, Callable[[str], object]] = {
            "$upper($mail.text)": str.upper,
            "$lower($mail.text)": str.lower,
            "$str($mail.text)": str,
            "$len($mail.text)": len,
            '$concat("<", $mail.text, $global.suffix)': lambda text: f"<{text}!",
            '$replace($mail.text, "Hi", "Bye")': lambda text: text.replace("Hi", "Bye"),
            "$upper($str($mail.text))": str.upper,
            '$mail.n > 1 ? $mail.text : ""': str,
            '$mail.n > 1 ? $upper($mail.text) : ""': str.upper,
            "$array($mail.text, $mail.n)": lambda text: [text, 2],
        }
        for expression, expected in expressions.items():
            for text in self.TEXTS:
                with self.subTest(expression=expression, text=text):
                    self.assertEqual(self._run(expression, text), expected(text))
                    self.assertEqual(self._dialog(expression, text), expected(text))

    def test_a_value_inside_a_list_or_an_object_stays_as_it_is(self) -> None:
        executor = WorkflowExecutor([], [], global_variables_context=self.GLOBALS)
        inputs = {"mail": {"rows": [{"text": "$global.note"}], "row": {"text": "$global"}}}
        for expression, expected in (
            ("$array($mail.rows, 1)", [[{"text": "$global.note"}], 1]),
            ("$str($mail.row)", str({"text": "$global"})),
        ):
            with self.subTest(expression=expression):
                self.assertEqual(
                    executor.resolve_expression(expression, inputs, preserve_type=True), expected
                )
