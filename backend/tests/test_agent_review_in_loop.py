"""A decision about one item of a loop is about that item: the next one asks for itself."""

from app.db.models import HITLRequest
from tests.approval_fixtures import PausingFlowCase
from tests.scripted_model import PROVIDERS, ScriptedModel

NODES = [
    {
        "id": "start",
        "type": "textInput",
        "data": {"label": "Start", "inputFields": [{"key": "text"}]},
    },
    {
        "id": "each",
        "type": "loop",
        "data": {"label": "Each", "arrayExpression": "$Start.text.split(',')"},
    },
    {
        "id": "writer",
        "type": "agent",
        "data": {
            "label": "Writer",
            "userMessage": "Write to $Each.item",
            "hitlEnabled": True,
            "hitlSummary": "Always ask before a letter leaves.",
            **PROVIDERS["chat"],
        },
    },
    {
        "id": "sent",
        "type": "set",
        "data": {"label": "Sent", "mappings": [{"key": "letter", "value": "$Writer.text"}]},
    },
]
EDGES = [
    {"id": "e1", "source": "start", "target": "each", "targetHandle": "input"},
    {"id": "e2", "source": "each", "target": "writer", "sourceHandle": "loop"},
    {"id": "e3", "source": "writer", "target": "sent", "sourceHandle": "output"},
    {"id": "e4", "source": "sent", "target": "each", "targetHandle": "loop"},
]


def ask(draft: str) -> tuple[str, dict]:
    return "request_human_review", {"summary": "Send the letter", "review_markdown": draft}


LOOKUP = {
    "id": "lookup",
    "type": "set",
    "data": {"label": "Lookup", "mappings": [{"key": "city", "value": "Berlin"}]},
}
ATTACHED = {"id": "t1", "source": "lookup", "target": "writer", "targetHandle": "tool-input"}


class ReviewInLoopTest(PausingFlowCase):
    async def start(self) -> HITLRequest:
        return await self.run_flow(NODES, EDGES, text="Kim,Ada")

    async def test_a_refusal_does_not_refuse_the_next_item(self) -> None:
        with ScriptedModel(ask("Dear Kim"), ask("Dear Ada"), "Ada has it.") as model:
            await self.answer(await self.start(), action="refuse")
            second = await self.waiting()
            self.assertEqual(second.original_draft_text, "Dear Ada")
            self.assertNotIn("Kim", model.last_request())
            await self.answer(second, action="accept")
        decided = [output.get("decision") for output in await self.outputs_of("writer")]
        self.assertEqual([decision for decision in decided if decision], ["refused", "accepted"])

    async def test_an_approved_new_version_does_not_go_to_the_next_item(self) -> None:
        with ScriptedModel(ask("Dear Kim"), "Hello Kim", ask("Dear Ada"), "Ada has it."):
            await self.answer(await self.start(), action="changes", note="Less formal")
            await self.answer(await self.waiting(), action="accept")
            second = await self.waiting()
            self.assertEqual(second.original_draft_text, "Dear Ada")
            await self.answer(second, action="accept")
        self.assertEqual(
            [output["letter"] for output in await self.outputs_of("sent")],
            ["Hello Kim", "Ada has it."],
        )

    async def test_an_agent_with_a_tool_writes_to_the_next_item_too(self) -> None:
        with ScriptedModel(ask("Dear Kim"), "Kim has it.", ask("Dear Ada"), "Ada has it."):
            first = await self.run_flow([*NODES, LOOKUP], [*EDGES, ATTACHED], text="Kim,Ada")
            await self.answer(first, action="accept")
            await self.answer(await self.waiting(), action="accept")
        self.assertEqual(
            [output["letter"] for output in await self.outputs_of("sent")],
            ["Kim has it.", "Ada has it."],
        )
