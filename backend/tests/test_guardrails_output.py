"""Guardrails check what an LLM or Agent node answers, not only what it is asked.

The nodes run through `WorkflowExecutor.execute_node` with their real handlers. Mocked: the
credential lookup, the node's own model call, and the guardrail's OpenAI client, which flags
every text that contains FORBIDDEN and keeps what it was asked to classify.
"""

from __future__ import annotations

import json
import socket
import unittest
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.db.models import CredentialType
from app.services.encryption import encrypt_config
from app.services.workflow_executor import ExecutionResult, NodeResult, WorkflowExecutor

MODEL_CREDENTIAL, FALLBACK_CREDENTIAL, GUARDRAIL_CREDENTIAL = (str(uuid.uuid4()) for _ in range(3))
CREDENTIALS = {
    cid: SimpleNamespace(
        id=uuid.UUID(cid),
        type=CredentialType.openai,
        name=cid,
        encrypted_config=encrypt_config({"api_key": f"sk-{cid}"}),
    )
    for cid in (MODEL_CREDENTIAL, FALLBACK_CREDENTIAL, GUARDRAIL_CREDENTIAL)
}
GUARDRAILS = {
    "guardrailsEnabled": True,
    "guardrailsCategories": ["violence"],
    "guardrailCredentialId": GUARDRAIL_CREDENTIAL,
    "guardrailModel": "gpt-4o-mini",
}
MODEL = {"credentialId": MODEL_CREDENTIAL, "model": "gpt-4o", "userMessage": "What happened?"}
TOOL = {
    "name": "read_page",
    "description": "Read a page",
    "parameters": {"type": "object", "properties": {"url": {"type": "string"}}},
    "code": "def read_page(url: str) -> dict:\n    return {'text': 'page'}\n",
}
TOOL_CALLS = [
    {"name": "read_page", "arguments": {"url": "x"}, "result": {"text": "page"}, "elapsed_ms": 1}
]


class Classifier:
    """The guardrail's model: FORBIDDEN is violence, everything else is fine."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.texts: list[str] = []

    def create(self, **request: Any) -> SimpleNamespace:
        system, user = (message["content"] for message in request["messages"])
        text = user.split(":\n", 1)[1]
        self.prompts.append(system)
        self.texts.append(text)
        violated = ["violence"] if "FORBIDDEN" in text else []
        message = SimpleNamespace(content=json.dumps({"violated": violated}))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)


class GuardrailOutputCase(unittest.TestCase):
    def setUp(self) -> None:
        self.classifier = Classifier()
        client = MagicMock()
        client.chat.completions.create.side_effect = self.classifier.create
        for patcher in (
            patch("app.services.guardrails_service.create_openai_client", return_value=client),
            patch("app.services.llm_trace.record_llm_trace"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def executor(self, *nodes: dict) -> WorkflowExecutor:
        executor = WorkflowExecutor(nodes=list(nodes), edges=[])
        executor._get_accessible_credential = lambda _db, cid: CREDENTIALS[str(cid)]
        return executor

    def run_node(self, node_type: str, data: dict, call: str, answer: Any) -> NodeResult:
        """Run one node whose model call `call` returns `answer` (a list: one per call)."""
        node = {"id": "n1", "type": node_type, "data": {"label": "Node", **MODEL, **data}}
        answers = answer if isinstance(answer, list) else [answer]
        with patch(f"app.services.llm_service.{call}", AsyncMock(side_effect=answers)) as model:
            result = self.executor(node).execute_node("n1", {})
        self.model_calls = model.await_count
        return result

    def assert_blocked(self, result: NodeResult) -> None:
        self.assertEqual(result.status, "error")
        self.assertIn("answer blocked", result.error)
        self.assertEqual(result.output["guardrail_violated_categories"], ["Violence"])
        self.assertNotIn("FORBIDDEN", json.dumps(result.output))


class AgentAnswerTests(GuardrailOutputCase):
    def _agent(self, text: str, **data: Any) -> NodeResult:
        answer = {"text": text, "model": "gpt-4o", "tool_calls": TOOL_CALLS}
        return self.run_node(
            "agent", {"tools": [TOOL], **GUARDRAILS, **data}, "execute_llm_with_tools", answer
        )

    def test_an_answer_after_tool_calls_is_blocked(self) -> None:
        self.assert_blocked(self._agent("FORBIDDEN answer"))

    def test_a_clean_answer_passes_and_both_ends_were_checked(self) -> None:
        result = self._agent("All fine.")

        self.assertEqual(result.status, "success")
        self.assertEqual(result.output["text"], "All fine.")
        self.assertEqual(self.classifier.texts, ["What happened?", "All fine."])

    def test_the_classifier_is_told_that_it_reads_an_answer(self) -> None:
        self._agent("All fine.")

        question, answer = self.classifier.prompts
        self.assertIn("Analyze the user message", question)
        self.assertIn("Analyze the answer of an AI assistant", answer)

    def test_a_blocked_question_never_reaches_the_model(self) -> None:
        result = self._agent("All fine.", userMessage="FORBIDDEN question")

        self.assertIn("message blocked", result.error)
        self.assertEqual(self.model_calls, 0)

    def test_an_agent_without_tools_is_checked_too(self) -> None:
        result = self.run_node(
            "agent", GUARDRAILS, "execute_llm", {"text": "FORBIDDEN answer", "model": "gpt-4o"}
        )

        self.assert_blocked(result)

    def test_json_answers_are_checked(self) -> None:
        self.assert_blocked(self._agent('{"reply": "FORBIDDEN"}', jsonOutputEnabled=True))

    def test_a_blocked_answer_asks_neither_the_fallback_nor_again(self) -> None:
        result = self._agent(
            "FORBIDDEN answer",
            fallbackCredentialId=FALLBACK_CREDENTIAL,
            fallbackModel="gpt-4o-mini",
            retryEnabled=True,
            retryMaxAttempts=3,
            retryWaitSeconds=0,
        )

        self.assert_blocked(result)
        self.assertEqual(self.model_calls, 1)

    def test_a_blocked_answer_takes_the_error_branch(self) -> None:
        result = self._agent("FORBIDDEN answer", onErrorEnabled=True)

        self.assertTrue(result.output["_errorBranch"])
        self.assertNotIn("FORBIDDEN", json.dumps(result.output))

    def test_a_blocked_answer_keeps_the_link_to_its_trace(self) -> None:
        with patch.object(
            WorkflowExecutor,
            "_attach_latest_trace_id",
            side_effect=lambda output, _context: output.update(_trace_id="trace-1"),
        ):
            result = self._agent("FORBIDDEN answer")

        self.assert_blocked(result)
        self.assertEqual(result.metadata["trace_id"], "trace-1")

    def test_without_guardrails_nothing_is_checked(self) -> None:
        result = self._agent("FORBIDDEN answer", guardrailsEnabled=False)

        self.assertEqual(result.output["text"], "FORBIDDEN answer")
        self.assertEqual(self.classifier.texts, [])

    def test_a_blocked_answer_is_not_remembered(self) -> None:
        node = {
            "id": "n1",
            "type": "agent",
            "data": {"label": "Node", **MODEL, **GUARDRAILS, "persistentMemoryEnabled": True},
        }
        executor = self.executor(node)
        executor.workflow_id = uuid.uuid4()
        memory = "app.services.agent_memory_service"
        for text, remembered in (("All fine.", 1), ("FORBIDDEN answer", 0)):
            with (
                self.subTest(text=text),
                patch(
                    "app.services.llm_service.execute_llm",
                    AsyncMock(return_value={"text": text, "model": "gpt-4o"}),
                ),
                patch(
                    f"{memory}.augment_system_instruction_with_memory",
                    side_effect=lambda instruction, *_args, **_kwargs: instruction,
                ),
                patch(
                    f"{memory}.memory_extraction_targets_for_agent_node",
                    return_value=[(executor.workflow_id, "n1")],
                ),
                patch(f"{memory}.schedule_agent_memory_extraction") as remember,
            ):
                executor.execute_node("n1", {})
                self.assertEqual(remember.call_count, remembered)


class AgentReviewTests(GuardrailOutputCase):
    """Human review: what leaves the agent is checked, what it asks about is read by a person."""

    HITL = {"hitlEnabled": True, "hitlSummary": "Ask first."}

    def test_a_revised_answer_is_checked_before_the_person_is_asked_again(self) -> None:
        node = {
            "id": "n1",
            "type": "agent",
            "data": {"label": "Node", **MODEL, **GUARDRAILS, **self.HITL},
        }
        executor = self.executor(node)
        executor.hitl_resume_context["n1"] = {
            "decision": "changes_requested",
            "summary": "Reply",
            "originalDraft": "First version",
            "changeNote": "Shorter",
            "requestId": "req-1",
        }
        answer = {
            "text": "FORBIDDEN answer",
            "model": "gpt-4o",
            "_final_history": {"messages": [], "remaining_tool_iterations": 1},
        }
        with patch(
            "app.services.llm_service.execute_llm_with_tools", AsyncMock(return_value=answer)
        ):
            self.assert_blocked(executor.execute_node("n1", {}))

    def test_a_question_to_a_person_is_not_classified(self) -> None:
        question = {
            "text": "May I send FORBIDDEN?",
            "model": "gpt-4o",
            "_hitl_pending": {"summary": "Send", "draft_text": "May I send FORBIDDEN?"},
        }

        result = self.run_node(
            "agent", {**GUARDRAILS, **self.HITL}, "execute_llm_with_tools", question
        )

        self.assertEqual(result.status, "pending")
        self.assertEqual(self.classifier.texts, ["What happened?"])


class SubAgentTests(GuardrailOutputCase):
    """A sub-agent keeps its own guardrails when an orchestrator calls it."""

    def _call(self, prompt: str, answer: str) -> tuple[dict, int]:
        sub_agent = {
            "id": "sub",
            "type": "agent",
            "data": {"label": "Writer", **MODEL, **GUARDRAILS, "userMessage": "$input.text"},
        }
        with patch(
            "app.services.llm_service.execute_llm",
            AsyncMock(return_value={"text": answer, "model": "gpt-4o"}),
        ) as model:
            result = self.executor(sub_agent)._execute_sub_agent_tool(
                {"_sub_agent_labels": ["Writer"]},
                "call_sub_agent",
                {"sub_agent_label": "Writer", "prompt": prompt},
                30.0,
            )
        return result, model.await_count

    def test_its_question_is_checked(self) -> None:
        result, calls = self._call("FORBIDDEN question", "All fine.")

        self.assertIn("message blocked", result["error"])
        self.assertEqual(calls, 0)

    def test_its_answer_is_checked(self) -> None:
        result, _calls = self._call("Write a post", "FORBIDDEN answer")

        self.assertIn("answer blocked", result["error"])
        self.assertEqual(result["text"], "")

    def test_a_clean_call_returns_the_answer(self) -> None:
        result, _calls = self._call("Write a post", "All fine.")

        self.assertEqual(result, {"text": "All fine."})


class LlmAnswerTests(GuardrailOutputCase):
    def test_the_answer_is_checked(self) -> None:
        result = self.run_node(
            "llm", GUARDRAILS, "execute_llm", {"text": "FORBIDDEN answer", "model": "gpt-4o"}
        )

        self.assert_blocked(result)

    def test_a_blocked_answer_does_not_ask_the_fallback(self) -> None:
        fallback = {"fallbackCredentialId": FALLBACK_CREDENTIAL, "fallbackModel": "gpt-4o-mini"}
        result = self.run_node(
            "llm",
            {**GUARDRAILS, **fallback},
            "execute_llm",
            {"text": "FORBIDDEN answer", "model": "gpt-4o"},
        )

        self.assert_blocked(result)
        self.assertEqual(self.model_calls, 1)

    def test_a_clean_answer_passes(self) -> None:
        result = self.run_node(
            "llm", GUARDRAILS, "execute_llm", {"text": "All fine.", "model": "gpt-4o"}
        )

        self.assertEqual(result.output["text"], "All fine.")
        self.assertEqual(self.classifier.texts, ["What happened?", "All fine."])

    def test_a_picture_that_repeats_the_prompt_is_not_checked_twice(self) -> None:
        result = self.run_node(
            "llm",
            {**GUARDRAILS, "outputType": "image"},
            "execute_image_generation",
            {"text": "What happened?", "image": "data:image/png;base64,AA==", "model": "gpt-4o"},
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(self.classifier.texts, ["What happened?"])

    def test_text_a_model_writes_beside_a_picture_is_checked(self) -> None:
        result = self.run_node(
            "llm",
            {**GUARDRAILS, "outputType": "image"},
            "execute_image_generation",
            {"text": "FORBIDDEN caption", "image": "data:image/png;base64,AA==", "model": "x"},
        )

        self.assert_blocked(result)


class LlmBatchTests(GuardrailOutputCase):
    def _batch(self, *texts: str, **data: Any) -> NodeResult:
        items = [
            {"index": index, "status": "success", "text": text, "error": None}
            for index, text in enumerate(texts)
        ]
        answer = {
            "text": "\n\n".join(texts),
            "model": "gpt-4o",
            "total": len(items),
            "completed": len(items),
            "failed": 0,
            "results": items,
        }
        return self.run_node(
            "llm",
            {
                **GUARDRAILS,
                "batchModeEnabled": True,
                "userMessage": '$array("one", "two")',
                **data,
            },
            "execute_llm_batch",
            answer,
        )

    def test_one_blocked_answer_leaves_the_others(self) -> None:
        result = self._batch("All fine.", "FORBIDDEN answer")

        self.assertEqual(result.status, "success")
        kept, blocked = result.output["results"]
        self.assertEqual((kept["status"], kept["text"]), ("success", "All fine."))
        self.assertEqual((blocked["status"], blocked["text"]), ("error", ""))
        self.assertIn("Violence", blocked["error"])
        self.assertEqual(result.output["text"], "All fine.")
        self.assertEqual((result.output["completed"], result.output["failed"]), (1, 1))
        self.assertNotIn("FORBIDDEN", json.dumps(result.output))

    def test_a_blocked_json_answer_is_not_parsed(self) -> None:
        result = self._batch('{"a": 1}', '{"a": "FORBIDDEN"}', jsonOutputEnabled=True)

        self.assertEqual(result.output["parsedResults"], [{"a": 1}])
        self.assertEqual((result.output["completed"], result.output["failed"]), (1, 1))
        self.assertIn("Violence", result.output["results"][1]["error"])


class SlangFromAToolTests(unittest.TestCase):
    """An agent reads a page through its HTTP tool, the page swears, and the agent repeats it.

    The whole workflow runs with the real tool loop, HTTP node and classifier. Only the network
    is a stand-in: OpenAI plays the agent and the classifier, and the page is a chat log.
    """

    PAGE = "https://chat.example.com/log/42"
    SLANG = "this damn build is a pile of shit"
    QUESTION = "Summarise ticket 42 for the customer."

    def setUp(self) -> None:
        self.answer = f"The engineer wrote: {self.SLANG}."
        self.page_requests = 0
        self.agent_requests: list[dict] = []
        self.classified: list[str] = []
        real_getaddrinfo = socket.getaddrinfo

        def resolve(host: str, *args: Any, **kwargs: Any) -> list:
            if host in ("api.openai.com", "chat.example.com"):
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
            return real_getaddrinfo(host, *args, **kwargs)

        for patcher in (
            patch("socket.getaddrinfo", resolve),
            patch("httpx.HTTPTransport.handle_request", lambda _self, req: self._network(req)),
            patch("app.services.llm_service.record_llm_trace"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _network(self, request: httpx.Request) -> httpx.Response:
        if "/log/42" in request.url.path:
            self.page_requests += 1
            return httpx.Response(200, json={"comment": self.SLANG}, request=request)
        body = json.loads(request.read())
        system = str(body["messages"][0]["content"])
        if "content safety classifier" in system:
            text = body["messages"][1]["content"].split(":\n", 1)[1]
            self.classified.append(text)
            violated = ["nsfw"] if "shit" in text and "nsfw" in system else []
            message: dict[str, Any] = {"content": json.dumps({"violated": violated})}
        else:
            self.agent_requests.append(body)
            if any(m["role"] == "tool" for m in body["messages"]):
                message = {"content": self.answer}
            else:
                call = {"name": body["tools"][0]["function"]["name"], "arguments": "{}"}
                message = {
                    "content": None,
                    "tool_calls": [{"id": "call_1", "type": "function", "function": call}],
                }
        choice = {
            "index": 0,
            "message": {"role": "assistant", **message},
            "finish_reason": "tool_calls" if message.get("tool_calls") else "stop",
        }
        completion = {
            "id": "c1",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [choice],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        return httpx.Response(200, json=completion, request=request)

    def _run(self, **agent: Any) -> ExecutionResult:
        nodes = [
            {"id": "ask", "type": "textInput", "data": {"label": "ask"}},
            {
                "id": "agent",
                "type": "agent",
                "data": {
                    "label": "support",
                    **MODEL,
                    **GUARDRAILS,
                    "guardrailsCategories": ["nsfw"],
                    "userMessage": "$ask.body.text",
                    **agent,
                },
            },
            {
                "id": "page",
                "type": "http",
                "data": {"label": "readTicket", "curl": f"curl {self.PAGE}"},
            },
            {"id": "out", "type": "output", "data": {"label": "out", "message": "$support.text"}},
        ]
        edges = [
            {"id": "e1", "source": "ask", "target": "agent"},
            {"id": "e2", "source": "page", "target": "agent", "targetHandle": "tool-input"},
            {"id": "e3", "source": "agent", "target": "out"},
        ]
        executor = WorkflowExecutor(nodes=nodes, edges=edges)
        executor._get_accessible_credential = lambda _db, cid: CREDENTIALS[str(cid)]
        inputs = {"headers": {}, "query": {}, "body": {"text": self.QUESTION}}
        return executor.execute(uuid.uuid4(), inputs)

    def _node(self, result: ExecutionResult, node_id: str) -> dict:
        return next((node for node in result.node_results if node["node_id"] == node_id), {})

    def test_slang_the_agent_repeats_never_leaves_the_node(self) -> None:
        result = self._run()

        # The tool ran and the agent's model read the slang, so only the last check can stop it.
        self.assertEqual(self.page_requests, 1)
        self.assertIn(self.SLANG, json.dumps(self.agent_requests[-1]["messages"]))
        agent = self._node(result, "agent")
        self.assertEqual(agent["status"], "error")
        self.assertEqual(agent["output"]["guardrail_violated_categories"], ["NSFW / Profanity"])
        self.assertIn("answer blocked", agent["error"])
        self.assertEqual(result.status, "error")
        self.assertNotEqual(self._node(result, "out").get("status"), "success")
        self.assertNotIn(self.SLANG, json.dumps(result.outputs))
        self.assertNotIn(self.SLANG, json.dumps(agent))

    def test_a_polite_answer_about_the_same_page_passes(self) -> None:
        self.answer = "The engineer is unhappy with the build and is working on it."

        result = self._run()

        self.assertEqual(result.status, "success")
        self.assertIn(self.answer, json.dumps(result.outputs))
        # The question and the final answer, and not what the tool returned in between.
        self.assertEqual(self.classified, [self.QUESTION, self.answer])

    def test_without_guardrails_the_slang_goes_out(self) -> None:
        result = self._run(guardrailsEnabled=False)

        self.assertIn(self.SLANG, json.dumps(result.outputs))
        self.assertEqual(self.classified, [])


if __name__ == "__main__":
    unittest.main()
