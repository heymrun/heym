"""Every surface that takes a Google credential reaches Agent Platform when it names a project."""

import json
import unittest
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from app.api import ai_assistant, alerts, expressions, skill_builder
from app.models.alert_schemas import AlertDraftRequest
from app.services import (
    agent_memory_service,
    agent_suite_inputs,
    board_mapper_service,
    chat_instructions_draft,
    chat_next_prompt,
    chat_progress_summary,
    chat_title,
    dashboard_widget_plan,
    eval_service,
    model_router,
)
from app.services.context_compressor import get_context_limit
from app.services.google_endpoint import AGENT_PLATFORM_CONTEXT_WINDOW, GOOGLE_OPENAI_BASE_URL
from app.services.guardrails_service import (
    GuardrailCategory,
    GuardrailConfig,
    GuardrailViolationError,
    check_guardrails,
)
from app.services.llm_service import LLMService, execute_llm
from app.services.llm_trace import LLMTraceContext
from app.services.model_router import RouterConfig, RouterOption
from app.services.openai_client import create_google_client
from app.services.workflow_executor import WorkflowExecutor
from tests.agent_platform_fake import (
    AI_STUDIO_CHAT_URL,
    BASE,
    CONFIG,
    KEY,
    MODEL,
    FakeGoogleCase,
    answer,
    chat_answer,
    google_credential,
    signed_text,
)

EU_CONFIG = {**CONFIG, "location": "eu"}
EU_URL = (
    "https://aiplatform.eu.rep.googleapis.com/v1/projects/demo-project/locations/eu"
    "/publishers/google/models/gemini-4-hydrogen:generateContent"
)


def _trace_context() -> LLMTraceContext:
    return LLMTraceContext(user_id=uuid.uuid4(), credential_id=uuid.uuid4(), session_id="c-1")


class CallPathCase(FakeGoogleCase):
    def setUp(self) -> None:
        super().setUp()
        self.credential = google_credential()
        self.user = SimpleNamespace(id=uuid.uuid4(), user_rules=None)
        self.patch("app.services.llm_service.record_llm_trace")

    def use_credential(self, module: Any) -> None:
        """`module` finds `self.credential` and reads its config as it is."""
        self.patch(f"{module.__name__}.decrypt_config", side_effect=dict)
        if hasattr(module, "get_accessible_credential"):
            self.patch(
                f"{module.__name__}.get_accessible_credential",
                AsyncMock(return_value=self.credential),
            )

    def assert_reached_agent_platform(self, count: int = 1) -> None:
        self.assertEqual(len(self.google.requests), count)
        for request in self.google.requests:
            self.assert_agent_platform_request(request)


class TestChat(CallPathCase):
    async def _drain(self, client: Any, model: str, messages: list[dict]) -> list[dict]:
        self.patch("app.api.ai_assistant.record_llm_trace")
        self.patch("app.api.ai_assistant.record_run_history")
        self.patch(
            "app.api.ai_assistant.get_workflows_for_user_with_inputs", AsyncMock(return_value=[])
        )
        events = []
        async for line in ai_assistant.stream_dashboard_chat(
            client,
            model,
            "system",
            messages,
            AsyncMock(),
            self.user,
            "Google",
            "http://localhost",
            _trace_context(),
            None,
        ):
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: ") :]))
        return events

    def _binding(self) -> tuple[Any, str]:
        client, provider, model, _trace = ai_assistant.resolve_model_binding(
            self.credential, CONFIG, MODEL, session_id="conversation-1"
        )
        self.assertEqual(provider, "Google")
        return client, model

    async def test_a_conversation_keeps_the_signature_of_its_answers(self) -> None:
        self.google.will_answer(answer(signed_text("Hi! How can I help?")))
        history = [{"role": "user", "content": "Say hi"}]

        events = await self._drain(*self._binding(), history)
        self.assertIn({"type": "content", "text": "Hi! How can I help?"}, events)
        self.assertFalse([event for event in events if event.get("type") == "error"])

        history += [
            {"role": "assistant", "content": "Hi! How can I help?"},
            {"role": "user", "content": "Again"},
        ]
        await self._drain(*self._binding(), history)

        self.assert_reached_agent_platform(2)
        self.assertEqual(
            self.google.body()["contents"][1]["parts"], [signed_text("Hi! How can I help?")]
        )

    async def test_the_user_reads_googles_message(self) -> None:
        message = "The provided API key has an IP address restriction."
        self.google.will_answer({"error": {"code": 403, "message": message}}, status=403)

        events = await self._drain(*self._binding(), [{"role": "user", "content": "hi"}])

        errors = [event for event in events if event.get("type") == "error"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(len(self.google.requests), 1)
        self.assertIn(message, json.dumps(errors[0]))
        self.assertNotIn(KEY, json.dumps(events))

    def test_the_context_window_needs_no_lookup(self) -> None:
        self.google.will_answer({}, status=404)
        client = create_google_client(api_key=KEY, base_url=BASE)

        self.assertEqual(get_context_limit(MODEL, client), AGENT_PLATFORM_CONTEXT_WINDOW)
        self.assertEqual(self.google.requests, [])


class TestChatHelpers(CallPathCase):
    """The small calls around a chat. Each sends Heym's `disable_reasoning` hint."""

    def assert_plain_body(self) -> None:
        self.assert_reached_agent_platform()
        self.assertNotIn("disable_reasoning", self.google.body())

    async def test_title(self) -> None:
        self.use_credential(chat_title)
        self.google.will_answer(answer(signed_text("Invoice report")))

        title = await chat_title.generate_intent_title(
            credential=self.credential,
            user_id=self.user.id,
            model=MODEL,
            text="Please make me a report about last month's invoices",
            session_id="c-1",
        )

        self.assertEqual(title, "Invoice report")
        self.assert_plain_body()

    async def test_next_prompt(self) -> None:
        self.use_credential(chat_next_prompt)
        self.google.will_answer(answer(signed_text("Show the totals")))

        await chat_next_prompt.generate_next_prompt(
            credential=self.credential,
            user_id=self.user.id,
            model=MODEL,
            context="User: hi",
            session_id="c-1",
        )

        self.assert_plain_body()

    async def test_progress_summary(self) -> None:
        self.use_credential(chat_progress_summary)
        self.google.will_answer(answer(signed_text("Read two files.")))

        await chat_progress_summary.write_progress_summary(
            credential=self.credential,
            user_id=self.user.id,
            model=MODEL,
            prompt="Summarise",
            session_id="c-1",
        )

        self.assert_plain_body()

    async def test_instructions_draft(self) -> None:
        self.use_credential(chat_instructions_draft)
        self.google.will_answer(answer(signed_text("Be brief.")))

        await chat_instructions_draft.draft_instructions(
            credential=self.credential,
            user_id=self.user.id,
            model=MODEL,
            prompt="Short answers",
            max_chars=500,
            session_id="c-1",
        )

        self.assert_plain_body()


class TestServices(CallPathCase):
    def _guard(self, base_url: str) -> None:
        check_guardrails(
            "hello",
            GuardrailConfig(enabled=True, categories=[GuardrailCategory.VIOLENCE]),
            "google",
            KEY,
            base_url=base_url,
            model=MODEL,
        )

    def test_guardrails(self) -> None:
        self.google.will_answer(answer(signed_text('{"violated": false, "categories": []}')))

        self._guard(BASE)

        self.assert_reached_agent_platform()
        # Thinking counts against a cap, so the verdict must not have one.
        self.assertNotIn("maxOutputTokens", self.google.body().get("generationConfig", {}))
        self.assertEqual(
            self.google.body()["generationConfig"]["thinkingConfig"], {"thinkingLevel": "LOW"}
        )

    def test_guardrails_fail_closed_with_googles_message(self) -> None:
        self.google.will_answer(
            {"error": {"code": 429, "message": "Resource exhausted."}}, status=429
        )

        with self.assertRaises(GuardrailViolationError) as raised:
            self._guard(BASE)

        self.assertIn("Resource exhausted.", str(raised.exception))
        self.assertNotIn(KEY, str(raised.exception))

    async def test_memory(self) -> None:
        self.google.will_answer(answer(signed_text("{}")))
        api_key, base_url = agent_memory_service.memory_llm_endpoint("google", CONFIG)

        await execute_llm("google", api_key, base_url, MODEL, "Extract", "Ada works at Acme")

        self.assert_reached_agent_platform()

    async def test_evals(self) -> None:
        self.use_credential(eval_service)
        self.google.will_answer(answer(signed_text("A better prompt")))

        improved = await eval_service.optimize_prompt(
            AsyncMock(), self.credential.id, MODEL, "A prompt", self.user
        )
        judge = await eval_service.load_eval_judge(
            AsyncMock(), credential_id=self.credential.id, model=MODEL, user_id=self.user.id
        )

        self.assertEqual(improved, "A better prompt")
        self.assertEqual(judge.base_url, BASE)
        self.assert_reached_agent_platform()

    async def test_eval_test_data(self) -> None:
        self.use_credential(eval_service)
        self.google.will_answer(answer(signed_text('[{"input": "a", "expected_output": "b"}]')))

        await eval_service.generate_test_data(
            AsyncMock(), self.credential.id, MODEL, "A prompt", 1, self.user
        )

        self.assert_reached_agent_platform()

    async def test_agent_suite_inputs(self) -> None:
        self.use_credential(agent_suite_inputs)
        self.google.will_answer(answer(signed_text('{"inputs": [{"text": "a"}]}')))

        await agent_suite_inputs.generate_run_inputs(
            AsyncMock(),
            user_id=self.user.id,
            credential_id=self.credential.id,
            model=MODEL,
            workflow_name="Report",
            fields=["text"],
            example={"text": "x"},
            count=1,
            session_id="c-1",
        )

        self.assert_reached_agent_platform()

    async def test_board_mapper(self) -> None:
        self.use_credential(board_mapper_service)
        board = SimpleNamespace(mapper_credential_id=self.credential.id, owner_id=self.user.id)

        _, api_key, base_url, _ = await board_mapper_service._resolve_mapper_credential(
            AsyncMock(), board
        )

        self.assertEqual((api_key, base_url), (KEY, BASE))

    async def test_expression_builder(self) -> None:
        self.use_credential(expressions)
        self.patch(
            "app.api.expressions.get_workflow_by_id",
            AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4(), nodes=[], edges=[])),
        )
        self.patch("app.api.expressions.get_global_variables_context", AsyncMock(return_value={}))
        self.patch("app.api.expressions.get_credentials_context", AsyncMock(return_value={}))
        execute = self.patch(
            "app.api.expressions.execute_llm", AsyncMock(return_value={"text": "$input.text"})
        )
        request = MagicMock(credential_id=self.credential.id, model=MODEL)

        await expressions._generate_expression(AsyncMock(), request, self.user)

        self.assertEqual(execute.call_args.kwargs["base_url"], BASE)

    async def test_dashboard_widget_plan(self) -> None:
        self.use_credential(dashboard_widget_plan)
        execute = self.patch(
            "app.services.dashboard_widget_plan.execute_llm",
            AsyncMock(side_effect=RuntimeError("stop here")),
        )

        with self.assertRaises(Exception):
            await dashboard_widget_plan.plan_dashboard_widgets(
                credential=self.credential, user=self.user, model=MODEL, description="Sales"
            )

        self.assertEqual(execute.call_args.kwargs["base_url"], BASE)

    async def test_skill_builder(self) -> None:
        self.google.will_answer(answer(signed_text("Here is your skill.")))
        self.patch("app.api.skill_builder.record_llm_trace")
        client, provider = ai_assistant.get_openai_client(self.credential.type, CONFIG)
        request = skill_builder.SkillBuilderRequest(
            credential_id=self.credential.id, model=MODEL, message="Make a skill"
        )

        lines = [
            line
            async for line in skill_builder.run_skill_builder(
                client, request, _trace_context(), provider
            )
        ]

        self.assertIn("Here is your skill.", "".join(lines))
        self.assert_reached_agent_platform()

    async def test_alert_draft(self) -> None:
        self.google.will_answer(answer(signed_text('{"alert_type": "execution_count"}')))
        self.patch(
            "app.services.credential_access.get_accessible_credential",
            AsyncMock(return_value=self.credential),
        )
        self.patch("app.services.encryption.decrypt_config", side_effect=dict)
        self.patch("app.api.alerts.get_accessible_workflow_ids", AsyncMock(return_value=[]))
        self.patch("app.api.alerts._workflow_names", AsyncMock(return_value={}))
        self.patch("app.api.alerts.record_llm_trace")

        await alerts._draft_alert(
            AlertDraftRequest(
                prompt="warn me when a run fails", credential_id=self.credential.id, model=MODEL
            ),
            AsyncMock(),
            self.user,
        )

        self.assert_reached_agent_platform()


class TestModelRouter(CallPathCase):
    """A router binds a Google option to the location of that option's own credential."""

    def setUp(self) -> None:
        super().setUp()
        self.option_credential = google_credential(EU_CONFIG)
        session = MagicMock()
        session.get.return_value = self.option_credential
        factory = self.patch("app.services.model_router.SessionLocal")
        factory.return_value.__enter__.return_value = session
        self.patch("app.services.model_router.decrypt_config", side_effect=dict)
        self.option = RouterOption(
            id="opt_1",
            label="Gemini",
            credential_id=str(self.option_credential.id),
            model="gemini-4-hydrogen",
            criteria="Everything",
            is_default=True,
        )

    def test_the_option_carries_the_agent_platform_url(self) -> None:
        bound = model_router.load_option_credential(self.option)
        self.assertTrue(
            bound.base_url and bound.base_url.endswith("/locations/eu/publishers/google")
        )

        self.option_credential.encrypted_config = {"api_key": KEY}
        bound = model_router.load_option_credential(self.option)
        self.assertEqual(bound.base_url, GOOGLE_OPENAI_BASE_URL)

    def _router(self) -> MagicMock:
        router = MagicMock()
        router.label = "Auto Model"
        router.credential_id = str(uuid.uuid4())
        router.config = RouterConfig(
            decision_credential_id=str(uuid.uuid4()),
            decision_model="jev-latest",
            routing_instructions="Pick one",
            options=(self.option,),
            timeout_seconds=5.0,
        )
        router.route.return_value = model_router.RouteDecision(option=self.option)
        return router

    def test_chat_through_a_router(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))
        self.patch("app.api.ai_assistant.build_router_for_credential", return_value=self._router())
        credential = SimpleNamespace(
            id=uuid.uuid4(), name="Auto Model", type=model_router.CredentialType.model_router
        )

        client, provider, model, _trace = ai_assistant.resolve_model_binding(
            credential, {}, "auto", session_id="conversation-1", message="hi"
        )
        ai_assistant.completion_caller(client, model)(
            model=model, messages=[{"role": "user", "content": "hi"}]
        )

        self.assertEqual(provider, "Google")
        self.assert_agent_platform_request(self.google.requests[0], EU_URL)

    async def test_a_node_through_a_router(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))
        service = LLMService(model_router.CredentialType.model_router, "", router=self._router())

        result = await service.execute("auto", None, "hi")

        self.assertEqual(result["text"], "Hi!")
        self.assert_agent_platform_request(self.google.requests[0], EU_URL)


class TestWorkflowNodes(CallPathCase):
    def _executor(self) -> WorkflowExecutor:
        executor = WorkflowExecutor(nodes=[], edges=[])
        executor._get_accessible_credential = MagicMock(return_value=self.credential)
        self.patch("app.services.encryption.decrypt_config", side_effect=dict)
        self.patch("app.db.session.SessionLocal")
        return executor

    def _llm_node(self, model: str, **kwargs: Any) -> dict[str, Any]:
        return self._executor()._execute_llm_node(
            credential_id=str(self.credential.id),
            node_id="node-1",
            model=model,
            system_instruction=None,
            user_message="Say hi",
            temperature=0.7,
            reasoning_effort=None,
            max_tokens=None,
            json_output_enabled=False,
            json_output_schema=None,
            image_input=None,
            output_type="text",
            **kwargs,
        )

    def test_the_llm_node_and_its_guardrail(self) -> None:
        self.google.will_answer(
            answer(signed_text('{"violated": []}')),
            answer(signed_text("Hi!")),
            answer(signed_text('{"violated": []}')),
        )

        out = self._llm_node(
            MODEL,
            guardrails_config={
                "enabled": True,
                "categories": ["violence"],
                "credential_id": str(self.credential.id),
                "model": MODEL,
            },
        )

        self.assertEqual(out["text"], "Hi!")
        self.assert_reached_agent_platform(3)

    def test_a_node_on_ai_studio_is_unchanged(self) -> None:
        self.credential.encrypted_config = {"api_key": KEY}
        self.google.will_answer(chat_answer("Hi!"))

        out = self._llm_node("gemini-2.5-flash")

        self.assertEqual(out["text"], "Hi!")
        self.assertEqual(self.google.urls, [AI_STUDIO_CHAT_URL])
        self.assertEqual(self.google.requests[0].headers["authorization"], f"Bearer {KEY}")

    def test_the_review_policy_classifier_has_no_output_cap(self) -> None:
        self.google.will_answer(answer(signed_text('{"default_mcp_tool_mode": "always"}')))

        policy = WorkflowExecutor(nodes=[], edges=[])._classify_hitl_mcp_policy_with_model(
            credential_type="google",
            api_key=KEY,
            base_url=BASE,
            model=MODEL,
            policy_text="Ask before every call",
            available_mcp_tools=["search"],
            trace_context=None,
        )

        self.assertEqual(policy["default_mcp_tool_mode"], "always")
        self.assert_reached_agent_platform()
        self.assertNotIn("maxOutputTokens", self.google.body()["generationConfig"])


if __name__ == "__main__":
    unittest.main()
