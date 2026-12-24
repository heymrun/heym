"""A change request on an approval step: the AI step before it writes again, and it asks again."""

import json

from tests.approval_fixtures import START, PausingFlowCase, link, step
from tests.scripted_model import PROVIDERS, ScriptedModel
from tests.test_approval_step import approval


def writer(node_id: str = "writer", node_type: str = "llm", **data: object) -> dict:
    return step(
        node_id,
        node_type,
        **{
            "systemInstruction": "You write letters.",
            "userMessage": "Write to $Start.text",
            **PROVIDERS["chat"],
            **data,
        },
    )


def letter(node_id: str = "ask", **data: object) -> dict:
    """An approval of what the Writer wrote."""
    return approval(node_id, **{"approvalDraft": "$Writer.text", **data})


SEND = step("send", mappings=[{"key": "text", "value": "$Ask.text"}])
STRAIGHT = [link("start", "writer"), link("writer", "ask"), link("ask", "send")]


class NewVersionTest(PausingFlowCase):
    async def test_the_ai_step_writes_again_and_the_step_asks_again(self) -> None:
        with ScriptedModel("Dear Sir", "Hello Kim", "Hi Kim") as model:
            first = await self.run_flow([START, writer(), letter(), SEND], STRAIGHT, text="Kim")
            self.assertTrue(first.question["can_request_changes"])
            await self.answer(first, action="changes", note="Use the first name")

            asked = model.last_request()
            for told in ("Write to Kim", "Dear Sir", "Use the first name"):
                self.assertIn(told, asked)
            second = await self.waiting()
            self.assertEqual(second.original_draft_text, "Hello Kim")
            self.assertNotEqual(second.public_token, first.public_token)
            self.assertEqual((await self.history()).status, "pending")
            self.assertEqual(await self.outputs_of("send"), [])

            await self.answer(second, action="changes", note="Shorter")
            self.assertIn("Changes that were asked for before", model.last_request())
            self.assertIn("Use the first name", model.last_request())
            third = await self.waiting()
            await self.answer(third, action="accept")

        self.assertEqual(await self.outputs_of("send"), [{"text": "Hi Kim"}])
        answered = (await self.outputs_of("ask"))[-1]
        self.assertEqual(
            [(entry["decision"], entry.get("changeNote")) for entry in answered["hitlHistory"]],
            [
                ("changes_requested", "Use the first name"),
                ("changes_requested", "Shorter"),
                ("accepted", None),
            ],
        )
        self.assertEqual((answered["approval"], answered["comment"]), ("approved", ""))

    async def test_an_agent_writes_again_too(self) -> None:
        with ScriptedModel("Dear Sir", "Hello Kim") as model:
            nodes = [START, writer(node_type="agent"), letter(), SEND]
            first = await self.run_flow(nodes, STRAIGHT, text="Kim")
            await self.answer(first, action="changes", note="Use the first name")
            self.assertIn("Use the first name", model.last_request())
            await self.answer(await self.waiting(), action="accept")
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hello Kim"}])

    async def test_an_answer_in_fields_is_shown_to_the_model_as_it_was(self) -> None:
        ai = writer(jsonOutputEnabled=True, jsonOutputSchema='{"subject": "", "body": ""}')
        first_version, second_version = (
            json.dumps({"subject": subject, "body": "Hello"}) for subject in ("Offer", "Your offer")
        )
        with ScriptedModel(first_version, second_version) as model:
            nodes = [START, ai, letter(approvalDraft="$Writer.subject"), SEND]
            first = await self.run_flow(nodes, STRAIGHT, text="Kim")
            await self.answer(first, action="changes", note="Say your")
            sent = model.sent[-1]["messages"][-1]["content"]
            self.assertIn(first_version, sent)
            self.assertNotIn('"model"', sent)
            self.assertEqual((await self.waiting()).original_draft_text, "Your offer")

    async def test_the_steps_behind_the_ai_step_run_again(self) -> None:
        """So neither a step in between nor one beside the question keeps the old version."""
        nodes = [
            START,
            writer(),
            step("sign", mappings=[{"key": "text", "value": "$Writer.text + ', Dana'"}]),
            step("keep", mappings=[{"key": "text", "value": "$Writer.text"}]),
            letter(approvalDraft="$Sign.text"),
            SEND,
        ]
        edges = [
            link("start", "writer"),
            link("writer", "sign"),
            link("writer", "keep"),
            link("sign", "ask"),
            link("ask", "send"),
        ]
        with ScriptedModel("Dear Sir", "Hello Kim"):
            first = await self.run_flow(nodes, edges)
            await self.answer(first, action="changes", note="Warmer")
            second = await self.waiting()
            self.assertEqual(second.original_draft_text, "Hello Kim, Dana")
            await self.answer(second, action="accept")
        self.assertEqual(
            await self.outputs_of("keep"), [{"text": "Dear Sir"}, {"text": "Hello Kim"}]
        )
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hello Kim, Dana"}])
        self.assertEqual((await self.history()).status, "success")

    async def test_it_joins_what_came_from_elsewhere(self) -> None:
        nodes = [START, writer(), step("facts"), step("both", "merge"), letter(), SEND]
        edges = [
            link("start", "writer"),
            link("start", "facts"),
            link("writer", "both"),
            link("facts", "both"),
            link("both", "ask"),
            link("ask", "send"),
        ]
        with ScriptedModel("Dear Sir", "Hello Kim"):
            first = await self.run_flow(nodes, edges)
            await self.answer(first, action="changes", note="Warmer")
            await self.answer(await self.waiting(), action="accept")
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hello Kim"}])
        self.assertEqual(len(await self.outputs_of("facts")), 1)
        self.assertEqual(len(await self.outputs_of("both")), 2)

    async def test_everybody_is_told_about_the_new_version(self) -> None:
        nodes = [
            START,
            writer(),
            letter(),
            SEND,
            step("tell", mappings=[{"key": "draft", "value": "$Ask.draftText"}]),
        ]
        with ScriptedModel("Dear Sir", "Hello Kim"):
            first = await self.run_flow(nodes, [*STRAIGHT, link("ask:hitl", "tell")])
            await self.answer(first, action="changes", note="Warmer")
            await self.answer(await self.waiting(), action="accept")
        self.assertEqual(
            await self.outputs_of("tell"), [{"draft": "Dear Sir"}, {"draft": "Hello Kim"}]
        )


class OtherWaysTest(PausingFlowCase):
    async def test_a_new_version_may_take_another_way(self) -> None:
        nodes = [
            START,
            writer(),
            step("long", "condition", condition="$Writer.text.length > 10"),
            letter(),
            SEND,
            step("skip"),
        ]
        edges = [
            link("start", "writer"),
            link("writer", "long"),
            link("long:true", "ask"),
            link("long:false", "skip"),
            link("ask", "send"),
        ]
        with ScriptedModel("Dear Sir or Madam", "Hi", "x"):
            first = await self.run_flow(nodes, edges)
            await self.answer(first, action="changes", note="Two letters")
        history = await self.history()
        self.assertEqual(history.status, "success")
        self.assertEqual(await self.ran(), {"start", "writer", "long", "ask", "skip"})
        self.assertEqual(await self.outputs_of("send"), [])

    async def test_a_way_an_earlier_step_did_not_take_stays_closed(self) -> None:
        nodes = [
            START,
            step("known", "condition", condition="$Start.text == 'Kim'"),
            writer(),
            letter(),
            SEND,
            step("other"),
            step("log"),
        ]
        edges = [
            link("start", "known"),
            link("known:true", "writer"),
            link("known:false", "other"),
            link("writer", "ask"),
            link("ask", "send"),
            link("send", "log"),
            link("other", "log"),
        ]
        with ScriptedModel("Dear Sir", "Hello Kim"):
            first = await self.run_flow(nodes, edges, text="Kim")
            await self.answer(first, action="changes", note="Warmer")
            await self.answer(await self.waiting(), action="accept")
        self.assertEqual(await self.outputs_of("other"), [])
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hello Kim"}])
        self.assertEqual(len(await self.outputs_of("log")), 1)

    async def test_an_approval_before_it_is_asked_again_for_the_new_version(self) -> None:
        nodes = [START, writer(), letter("lawyer"), letter(), SEND]
        edges = [
            link("start", "writer"),
            link("writer", "lawyer"),
            link("lawyer", "ask"),
            link("ask", "send"),
        ]
        with ScriptedModel("Dear Sir", "Hello Kim"):
            await self.answer(await self.run_flow(nodes, edges), action="accept")
            second = await self.waiting()
            self.assertEqual(second.agent_node_id, "ask")
            await self.answer(second, action="changes", note="Warmer")

            again = await self.waiting()
            self.assertEqual(
                (again.agent_node_id, again.original_draft_text), ("lawyer", "Hello Kim")
            )
            await self.answer(again, action="accept")
            last = await self.waiting()
            self.assertEqual(last.agent_node_id, "ask")
            self.assertEqual(
                [entry["changeNote"] for entry in last.original_agent_output["hitlHistory"]],
                ["Warmer"],
            )
            await self.answer(last, action="accept")
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hello Kim"}])

    async def test_a_question_beside_it_waits_for_its_turn_and_is_asked_once(self) -> None:
        nodes = [START, writer(), letter(), approval("budget"), SEND, step("pay")]
        edges = [*STRAIGHT, link("start", "budget"), link("budget", "pay")]
        with ScriptedModel("Dear Sir", "Hello Kim"):
            first = await self.run_flow(nodes, edges)
            order = [first.agent_node_id]
            if first.agent_node_id == "budget":
                await self.answer(first, action="accept")
                first = await self.waiting()
                order.append(first.agent_node_id)
            await self.answer(first, action="changes", note="Warmer")
            while (await self.history()).status == "pending":
                waits = await self.waiting()
                order.append(waits.agent_node_id)
                await self.answer(waits, action="accept")
        self.assertEqual(sorted(order), ["ask", "ask", "budget"])
        self.assertEqual(len(await self.outputs_of("pay")), 1)
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hello Kim"}])


class LoopTest(PausingFlowCase):
    NODES = [
        START,
        step("each", "loop", arrayExpression="$Start.text.split(',')"),
        writer(userMessage="Write to $Each.item"),
        letter(),
        step("send", mappings=[{"key": "text", "value": "$Ask.text"}]),
        step("done"),
    ]
    EDGES = [
        link("start", "each:input"),
        link("each:loop", "writer"),
        link("writer", "ask"),
        link("ask:output", "send"),
        link("ask:rejected", "each:loop"),
        link("send", "each:loop"),
        link("each:done", "done"),
    ]

    async def test_one_item_is_written_again_and_the_next_starts_fresh(self) -> None:
        with ScriptedModel("Dear Kim", "Hi Kim", "Dear Ada", "Dear Bo") as model:
            first = await self.run_flow(self.NODES, self.EDGES, text="Kim,Ada,Bo")
            await self.answer(first, action="changes", note="Warmer")
            self.assertIn("Write to Kim", model.last_request())
            await self.answer(await self.waiting(), action="accept")

            ada = await self.waiting()
            self.assertEqual(ada.original_draft_text, "Dear Ada")
            self.assertNotIn("Warmer", model.last_request())
            self.assertNotIn("hitlHistory", ada.original_agent_output)
            await self.answer(ada, action="refuse")
            await self.answer(await self.waiting(), action="accept")

        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hi Kim"}, {"text": "Dear Bo"}])
        self.assertEqual(len(await self.outputs_of("done")), 1)

    async def test_a_loop_behind_the_ai_step_starts_over(self) -> None:
        nodes = [
            START,
            writer(),
            step("each", "loop", arrayExpression="$Writer.text.split(' ')"),
            step("word", mappings=[{"key": "word", "value": "$Each.item"}]),
            letter(),
            SEND,
        ]
        edges = [
            link("start", "writer"),
            link("writer", "each:input"),
            link("each:loop", "word"),
            link("word", "each:loop"),
            link("each:done", "ask"),
            link("ask", "send"),
        ]
        with ScriptedModel("Dear Sir", "Hello Kim"):
            first = await self.run_flow(nodes, edges)
            await self.answer(first, action="changes", note="Warmer")
            await self.answer(await self.waiting(), action="accept")
        self.assertEqual(
            [output["word"] for output in await self.outputs_of("word")],
            ["Dear", "Sir", "Hello", "Kim"],
        )
        self.assertEqual(await self.outputs_of("send"), [{"text": "Hello Kim"}])


class WhoWritesAgainTest(PausingFlowCase):
    """Which AI step the question goes back to, and when nobody can revise anything."""

    TWO = [
        START,
        writer("research", userMessage="Look up $Start.text"),
        writer(userMessage="Write to $Research.text"),
        letter(),
        SEND,
    ]
    EDGES = [
        link("start", "research"),
        link("research", "writer"),
        link("writer", "ask"),
        link("ask", "send"),
    ]

    async def reviser(self, nodes: list[dict], edges: list[dict], *turns: str) -> str | None:
        with ScriptedModel(*turns):
            request = await self.run_flow(nodes, edges, text="Kim,Ada")
        revises = request.original_agent_output["_approval"]["revises"]
        self.assertEqual(request.question["can_request_changes"], revises is not None)
        if revises is None:
            detail = await self.refused(
                422, self.decide(request.id, self.user_id, action="changes", note="Warmer")
            )
            self.assertIn("cannot be sent back", detail)
        return revises

    async def test_the_step_whose_text_is_asked_about(self) -> None:
        turns = ("Kim, a buyer", "Dear Kim")
        self.assertEqual(await self.reviser(self.TWO, self.EDGES, *turns), "writer")
        about_research = [*self.TWO[:3], letter(approvalDraft="$Research.text"), SEND]
        self.assertEqual(await self.reviser(about_research, self.EDGES, *turns), "research")

    async def test_the_author_picks_the_step_or_nobody(self) -> None:
        for wanted, found in (("Research", "research"), ("none", None), ("Gone", None)):
            with self.subTest(wanted=wanted):
                nodes = [*self.TWO[:3], letter(approvalRevisedBy=wanted), SEND]
                revises = await self.reviser(nodes, self.EDGES, "Kim, a buyer", "Dear Kim")
                self.assertEqual(revises, found)

    async def test_nobody_without_an_ai_step(self) -> None:
        edges = [link("start", "ask"), link("ask", "send")]
        self.assertIsNone(await self.reviser([START, approval(), SEND], edges))

    async def test_not_a_step_outside_the_loop(self) -> None:
        nodes = [
            START,
            writer(),
            step("each", "loop", arrayExpression="$Start.text.split(',')"),
            letter(),
            SEND,
        ]
        edges = [
            link("start", "writer"),
            link("writer", "each:input"),
            link("each:loop", "ask"),
            link("ask", "send"),
            link("send", "each:loop"),
        ]
        self.assertIsNone(await self.reviser(nodes, edges, "Dear all"))

    async def test_not_a_step_the_run_left_out(self) -> None:
        nodes = [
            START,
            step("known", "condition", condition="$Start.text == 'Nobody'"),
            writer(),
            step("fixed"),
            letter(approvalDraft=""),
            SEND,
        ]
        edges = [
            link("start", "known"),
            link("known:true", "writer"),
            link("known:false", "fixed"),
            link("writer", "ask"),
            link("fixed", "ask"),
            link("ask", "send"),
        ]
        self.assertIsNone(await self.reviser(nodes, edges))

    async def test_not_a_question_that_wants_an_answer(self) -> None:
        nodes = [
            START,
            writer(),
            letter(approvalKind="choice", approvalOptions=[{"label": "Berlin"}]),
            SEND,
        ]
        with ScriptedModel("Dear Kim"):
            request = await self.run_flow(nodes, STRAIGHT)
        self.assertFalse(request.question["can_request_changes"])
