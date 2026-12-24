"""A person sends an agent's draft back with a note: the agent revises it and asks again.

Every test runs the whole way: a run that pauses, the decision through the endpoint, the
background resume, and the next request in PostgreSQL. Only the model is scripted.
"""

from unittest.mock import patch

from app.db.models import ExecutionHistory, HITLRequest
from app.db.session import async_session_maker
from app.services.agent_review_resume import NO_NEW_VERSION
from app.services.hitl_service import (
    build_default_public_base_url,
    build_review_url,
)
from app.services.workflow_executor import WorkflowExecutor
from tests.approval_fixtures import PausingFlowCase
from tests.scripted_model import PROVIDERS, ScriptedModel

EDGES = [
    {"id": "e1", "source": "start", "target": "writer"},
    {"id": "e2", "source": "writer", "target": "tell", "sourceHandle": "hitl"},
    {"id": "e3", "source": "writer", "target": "done", "sourceHandle": "output"},
]


def ask(draft: str, summary: str = "Send the letter") -> tuple[str, dict]:
    return "request_human_review", {"summary": summary, "review_markdown": draft}


def flow(**writer: object) -> list[dict]:
    """Start, an agent that asks, what tells people about the question, and the result."""
    agent = {
        "label": "Writer",
        "systemInstruction": "You write letters to customers.",
        "userMessage": "$Start.text",
        "hitlEnabled": True,
        "hitlSummary": "Always ask before a letter leaves.",
        **PROVIDERS["chat"],
        **writer,
    }
    link = {"key": "link", "value": "$Writer.reviewUrl"}
    return [
        {
            "id": "start",
            "type": "textInput",
            "data": {"label": "Start", "inputFields": [{"key": "text"}]},
        },
        {"id": "writer", "type": "agent", "data": agent},
        {"id": "tell", "type": "set", "data": {"label": "Tell", "mappings": [link]}},
        {"id": "done", "type": "output", "data": {"label": "Done", "message": "$Writer.text"}},
    ]


class RequestChangesCase(PausingFlowCase):
    async def start(self, **writer: object) -> HITLRequest:
        return await self.run_flow(flow(**writer), EDGES)


class NewVersionTest(RequestChangesCase):
    async def test_the_agent_reads_the_note_and_asks_again(self) -> None:
        with ScriptedModel(ask("Dear Sir"), ask("Hello Kim"), "Sent.") as model:
            first = await self.start()
            await self.answer(first, action="changes", note="Use the first name")

            note = model.last_request()
            self.assertIn("Dear Sir", note)
            self.assertIn("Use the first name", note)
            self.assertNotIn("Human-approved", note)
            second = await self.waiting()
            self.assertNotEqual(second.id, first.id)
            self.assertNotEqual(second.public_token, first.public_token)
            self.assertEqual(second.execution_history_id, first.execution_history_id)
            self.assertEqual(second.original_draft_text, "Hello Kim")
            earlier = second.original_agent_output["hitlHistory"]
            self.assertEqual(
                [(entry["decision"], entry["changeNote"]) for entry in earlier],
                [("changes_requested", "Use the first name")],
            )
            self.assertEqual((await self.history()).status, "pending")

            await self.answer(second, action="accept")

        history = await self.history()
        self.assertEqual(history.status, "success")
        writer = (await self.outputs_of("writer"))[-1]
        self.assertEqual(
            (writer["decision"], writer["approvedMarkdown"]), ("accepted", "Hello Kim")
        )
        self.assertEqual(
            [entry["decision"] for entry in writer["hitlHistory"]],
            ["changes_requested", "accepted"],
        )
        self.assertNotIn("changeNote", writer)

    async def test_every_version_is_announced(self) -> None:
        with ScriptedModel(ask("One"), ask("Two"), ask("Three"), "Sent."):
            links = []
            request = await self.start()
            for note in ("Shorter", "Shorter still"):
                links.append(request.public_token)
                await self.answer(request, action="changes", note=note)
                request = await self.waiting()
            links.append(request.public_token)
            await self.answer(request, action="accept")

        told = [output["link"] for output in await self.outputs_of("tell")]
        self.assertEqual(
            told, [build_review_url(build_default_public_base_url(), token) for token in links]
        )

    async def test_one_review_only_still_gets_the_new_version_reviewed(self) -> None:
        policy = "Ask for approval only once, then never ask again."
        with ScriptedModel(ask("Dear Sir"), ask("Hello Kim"), "Sent."):
            first = await self.start(hitlSummary=policy)
            await self.answer(first, action="changes", note="Use the first name")
            self.assertEqual((await self.waiting()).original_draft_text, "Hello Kim")


class HeldAnswerTest(RequestChangesCase):
    """The model sends the new version as its final answer instead of asking."""

    async def test_it_waits_for_a_decision_with_every_provider(self) -> None:
        for name, provider in PROVIDERS.items():
            with self.subTest(provider=name):
                with ScriptedModel(ask("Dear Sir"), "Hello Kim", ask("Hi Kim"), "Sent.") as model:
                    first = await self.start(**provider)
                    await self.answer(first, action="changes", note="Use the first name")
                    held = await self.waiting()
                    self.assertEqual(held.original_draft_text, "Hello Kim")
                    self.assertEqual(held.summary, "Send the letter")

                    # Its own version is part of what the model remembers.
                    await self.answer(held, action="changes", note="Less formal")
                    self.assertGreaterEqual(model.last_request().count("Hello Kim"), 2)
                    self.assertIn("Use the first name", model.last_request())
                    last = await self.waiting()
                    await self.answer(last, action="accept")
                async with async_session_maker() as db:
                    history = await db.get(ExecutionHistory, first.execution_history_id)
                    self.assertEqual(history.status, "success", history.outputs)
                    await db.delete(history)
                    await db.commit()

    async def test_an_approved_answer_leaves_as_it_was_read(self) -> None:
        with ScriptedModel(ask("Dear Sir"), "Hello Kim\n") as model:
            await self.answer(await self.start(), action="changes", note="Use the first name")
            await self.answer(await self.waiting(), action="accept")
            self.assertEqual(len(model.sent), 2)

        history = await self.history()
        self.assertEqual(history.outputs["Done"], {"result": "Hello Kim\n"})
        writer = (await self.outputs_of("writer"))[-1]
        self.assertEqual(writer["approvedMarkdown"], "Hello Kim\n")
        self.assertEqual(writer["decision"], "accepted")

    async def test_an_edited_answer_leaves_as_it_was_edited(self) -> None:
        with ScriptedModel(ask("Dear Sir"), "Hello Kim"):
            await self.answer(await self.start(), action="changes", note="Use the first name")
            await self.answer(await self.waiting(), action="edit", edited_text="Hey Kim")
        self.assertEqual((await self.history()).outputs["Done"], {"result": "Hey Kim"})

    async def test_nothing_new_ends_the_run_with_an_error(self) -> None:
        with ScriptedModel(ask("Dear Sir"), "  "):
            await self.answer(await self.start(), action="changes", note="Use the first name")
        history = await self.history()
        self.assertEqual(history.status, "error")
        self.assertIn(NO_NEW_VERSION, str(history.outputs))

    async def test_running_out_of_tool_rounds_is_no_new_version(self) -> None:
        look_up = ("lookup_order", {"order": "42"})
        tool = {
            "name": "lookup_order",
            "description": "Look an order up",
            "parameters": {"type": "object", "properties": {"order": {"type": "string"}}},
            "code": "def lookup_order(order: str) -> dict:\n    return {'status': 'shipped'}\n",
        }
        with (
            patch("app.services.llm_service._unified_tool_executor", lambda *_a: {}),
            ScriptedModel(ask("Dear Sir"), look_up, look_up),
        ):
            first = await self.start(tools=[tool], maxToolIterations=1)
            await self.answer(first, action="changes", note="Use the first name")
        history = await self.history()
        self.assertEqual(history.status, "error")
        self.assertIn(NO_NEW_VERSION, str(history.outputs))


class GatedToolTest(RequestChangesCase):
    """A tool that Heym itself holds back until somebody approved the call."""

    SEND = ("send_letter", {"text": "Dear Sir"})

    def setUp(self) -> None:
        self.called: list[dict] = []
        tool = {"name": "send_letter", "description": "Send", "parameters": {}, "_source": "mcp"}
        for patcher in (
            patch.object(WorkflowExecutor, "_list_mcp_tools", lambda *_a, **_k: [tool]),
            patch.object(
                WorkflowExecutor, "_classify_hitl_mcp_policy_with_model", lambda *_a, **_k: None
            ),
            patch(
                "app.services.llm_service._unified_tool_executor",
                lambda _tool, _name, args, _timeout: self.called.append(args) or {"sent": True},
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def start_gated(self, policy: str) -> HITLRequest:
        connection = {"id": "m1", "label": "Post", "transport": "sse", "url": "http://mcp.test"}
        return await self.start(hitlSummary=policy, mcpConnections=[connection])

    async def test_a_call_that_was_sent_back_is_not_approved(self) -> None:
        with ScriptedModel(self.SEND, self.SEND, self.SEND, "Sent."):
            first = await self.start_gated("Always ask before send_letter.")
            await self.answer(first, action="changes", note="Use the first name")
            # The very same call: it runs only after somebody approved it.
            second = await self.waiting()
            self.assertEqual(self.called, [])
            await self.answer(second, action="accept")
        self.assertEqual(self.called, [self.SEND[1]])
        self.assertEqual((await self.history()).status, "success")

    async def test_the_only_review_does_not_let_the_new_version_through(self) -> None:
        policy = "Ask for approval of the plan only once. Always ask before send_letter."
        with ScriptedModel(ask("The plan"), self.SEND, ask("Hello Kim")):
            await self.answer(await self.start_gated(policy), action="accept")
            await self.answer(await self.waiting(), action="changes", note="Use the first name")
        self.assertEqual((await self.waiting()).original_draft_text, "Hello Kim")
        self.assertEqual(self.called, [])
