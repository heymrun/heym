"""The approval step in whole runs: it asks, somebody answers, and the flow takes the right way."""

import asyncio
import json
import uuid
from unittest.mock import patch

from app.api.ai_assistant import resolve_hitl_review_tool
from app.api.hitl import list_hitl_review_sources
from app.db.models import GeneratedFile, Workflow
from app.db.session import async_session_maker
from app.services.approval_step import (
    AFTER_THE_RESPONSE,
    IN_ERROR_FLOW,
    IN_NOTIFY_BRANCH,
    IN_SUB_WORKFLOW,
)
from app.services.hitl_service import resume_hitl_request_in_background
from app.services.workflow_executor import execute_workflow, execute_workflow_streaming
from tests.approval_fixtures import START, PausingFlowCase, link, step


def approval(node_id: str = "ask", **data: object) -> dict:
    return step(node_id, "approval", **{"message": "Send it back?", **data})


# Every way out of the step leads to a step of its own.
WAYS_OUT = [
    link("start", "ask"),
    link("ask:hitl", "tell"),
    link("ask:output", "send"),
    link("ask:rejected", "sorry"),
]


def ways_out(**data: object) -> list[dict]:
    return [
        START,
        approval(**data),
        step("tell", mappings=[{"key": "to", "value": "$Ask.deciders"}]),
        step("send", mappings=[{"key": "text", "value": "$Ask.text"}]),
        step("sorry", mappings=[{"key": "why", "value": "$Ask.comment"}]),
    ]


class RunCase(PausingFlowCase):
    async def run_to_end(
        self, nodes: list[dict], edges: list[dict], text: str = "x", **run: object
    ) -> dict[str, dict]:
        """Run a flow that must not wait; returns its last result by step."""
        result = await asyncio.to_thread(
            execute_workflow,
            workflow_id=self.workflow_id,
            nodes=nodes,
            edges=edges,
            inputs={"headers": {}, "query": {}, "body": {"text": text}},
            actor_user_id=self.user_id,
            **run,
        )
        self.assertNotEqual(result.status, "pending")
        if result.allow_downstream_pending:
            result.join_allow_downstream()
        return {row["node_id"]: row for row in result.node_results}


class AnsweredInChatTest(RunCase):
    """Chat knows who answers by id only. One database session carries its whole turn."""

    async def answer_in_chat(self, token: str, **answer: object) -> dict:
        """Answer by review link, as a new conversation does that only has the link to go by."""
        with patch("app.api.ai_assistant.spawn_background_task", side_effect=lambda c: c.close()):
            async with async_session_maker() as db:
                result = json.loads(
                    await resolve_hitl_review_tool(
                        db,
                        self.colleague_id,
                        review_url=f"http://localhost:4017/review/{token}",
                        conversation_id=str(uuid.uuid4()),
                        **answer,
                    )
                )
                # The turn saves its reply with this session afterwards.
                self.assertIsNotNone(await db.get(Workflow, self.workflow_id))
                await db.commit()
        return result

    async def test_the_flow_goes_the_way_the_answer_says(self) -> None:
        for answer, behind in (
            ({"action": "accept"}, {"send"}),
            ({"action": "refuse", "refusal_reason": "Too expensive"}, {"sorry"}),
        ):
            with self.subTest(**answer):
                request = await self.run_flow(ways_out(), WAYS_OUT)

                result = await self.answer_in_chat(request.public_token, **answer)
                await resume_hitl_request_in_background(request.id)

                self.assertEqual(result["status"], "resolved")
                history = await self.history_of(request)
                self.assertEqual(history.status, "success")
                self.assertEqual(self.ran_in(history), {"start", "tell", "ask"} | behind)
                row = await self.request(request.id)
                self.assertEqual(
                    (row.decided_by_user_id, row.decided_by_name, row.decided_in),
                    (self.colleague_id, "Alex Morgan", "chat"),
                )
                self.assertEqual(
                    row.resolved_output["answeredBy"], {"id": "", "name": "Alex Morgan"}
                )

    async def test_a_choice_keeps_what_was_picked_and_by_whom(self) -> None:
        options = [{"label": "Berlin", "value": "berlin"}, {"label": "Munich", "value": "munich"}]
        request = await self.run_flow(
            ways_out(approvalKind="choice", approvalOptions=options), WAYS_OUT
        )

        await self.answer_in_chat(request.public_token, action="answer", choice="munich")

        output = (await self.request(request.id)).resolved_output
        self.assertEqual(output["choice"], {"label": "Munich", "value": "munich"})
        self.assertEqual(output["answeredBy"], {"id": "", "name": "Alex Morgan"})


class WaysOutTest(RunCase):
    async def test_an_approval_goes_on_and_nothing_else_runs(self) -> None:
        request = await self.run_flow(ways_out(), WAYS_OUT)
        self.assertEqual((request.kind, request.summary), ("approval", "Send it back?"))
        self.assertEqual(await self.ran(), {"start", "tell"})

        await self.answer(request, action="accept")

        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(await self.ran(), {"start", "tell", "ask", "send"})
        self.assertEqual(len(await self.outputs_of("tell")), 1)
        answered = (await self.outputs_of("ask"))[-1]
        self.assertEqual(
            (answered["decision"], answered["approval"], answered["answeredIn"]),
            ("accepted", "approved", "heym"),
        )
        owner = await self.user(self.user_id)
        self.assertEqual(answered["answeredBy"], {"id": "", "name": owner.name})
        self.assertFalse([key for key in answered if key.startswith("_")])

    async def test_a_rejection_stops_everything_behind_the_approval(self) -> None:
        request = await self.run_flow(ways_out(), WAYS_OUT)
        await self.answer(request, action="refuse", refusal_reason="Too expensive")

        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(await self.ran(), {"start", "tell", "ask", "sorry"})
        self.assertEqual((await self.outputs_of("sorry"))[-1], {"why": "Too expensive"})
        self.assertEqual((await self.outputs_of("ask"))[-1]["approval"], "rejected")

    async def test_a_rejection_with_nothing_connected_ends_the_run(self) -> None:
        nodes, edges = (
            [START, approval(), step("send")],
            [link("start", "ask"), link("ask", "send")],
        )
        request = await self.run_flow(nodes, edges)
        await self.answer(request, action="refuse")
        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(await self.ran(), {"start", "ask"})

    async def test_a_step_that_also_waits_for_something_else_still_needs_the_approval(self) -> None:
        nodes = [START, approval(), step("other"), step("both", "merge"), step("send")]
        edges = [
            link("start", "ask"),
            link("start", "other"),
            link("ask:output", "both"),
            link("other", "both"),
            link("both", "send"),
        ]
        for action, behind in (("refuse", set()), ("accept", {"both", "send"})):
            with self.subTest(action=action):
                request = await self.run_flow(nodes, edges)
                await self.answer(request, action=action)
                history = await self.history_of(request)
                self.assertEqual(history.status, "success")
                self.assertEqual(self.ran_in(history), {"start", "other", "ask"} | behind)

    async def test_a_step_behind_both_answers_runs_with_either(self) -> None:
        nodes = [START, approval(), step("send"), step("log")]
        edges = [
            link("start", "ask"),
            link("ask:output", "send"),
            link("send", "log"),
            link("ask:rejected", "log"),
        ]
        for action, ran in (("refuse", {"log"}), ("accept", {"send", "log"})):
            with self.subTest(action=action):
                request = await self.run_flow(nodes, edges)
                await self.answer(request, action=action)
                self.assertEqual(
                    self.ran_in(await self.history_of(request)), {"start", "ask"} | ran
                )

    async def test_the_text_that_was_approved_goes_on(self) -> None:
        nodes = ways_out(approvalDraft="Dear buyer, $Start.text")
        request = await self.run_flow(nodes, WAYS_OUT, text="we agree.")
        self.assertEqual(request.original_draft_text, "Dear buyer, we agree.")
        self.assertTrue(request.question["can_edit"])

        await self.answer(request, action="edit", edited_text="Dear Kim, we agree.")

        self.assertEqual((await self.outputs_of("send"))[-1], {"text": "Dear Kim, we agree."})
        answered = (await self.outputs_of("ask"))[-1]
        self.assertEqual((answered["decision"], answered["approval"]), ("edited", "approved"))

    async def test_a_question_without_a_text_cannot_be_edited(self) -> None:
        request = await self.run_flow(ways_out(), WAYS_OUT)
        detail = await self.refused(
            422, self.decide(request.id, self.user_id, action="edit", edited_text="Something else")
        )
        self.assertIn("no text to change", detail)
        self.assertEqual((await self.request(request.id)).status, "pending")


class QuestionTest(RunCase):
    async def test_a_choice_gives_the_flow_the_picked_answer(self) -> None:
        nodes = ways_out(
            approvalKind="choice",
            message="Which court?",
            approvalOptions=[
                {"label": "Berlin", "value": "berlin"},
                {"label": "Munich", "value": "munich"},
                {"label": " "},
            ],
            # Left over from the time the step asked for an approval; the editor hides it.
            approvalDraft="$Start.text",
        )
        nodes[3] = step("send", mappings=[{"key": "court", "value": "$Ask.choice.value"}])
        request = await self.run_flow(nodes, WAYS_OUT)
        self.assertEqual(request.original_draft_text, "Which court?")
        self.assertEqual([o["label"] for o in request.question["options"]], ["Berlin", "Munich"])
        self.assertFalse(request.question["can_request_changes"] or request.question["can_edit"])

        await self.answer(request, action="answer", choice="munich")

        self.assertEqual((await self.outputs_of("send"))[-1], {"court": "munich"})
        answered = (await self.outputs_of("ask"))[-1]
        self.assertEqual(answered["choice"], {"label": "Munich", "value": "munich"})
        self.assertNotIn("approval", answered)

    async def test_a_form_gives_the_flow_its_values(self) -> None:
        nodes = ways_out(
            approvalKind="form",
            message="Something is missing",
            approvalFields=[
                {"label": "People affected", "type": "number"},
                {"label": "Remark", "required": False},
            ],
        )
        nodes[3] = step("send", mappings=[{"key": "n", "value": "$Ask.values.people_affected"}])
        request = await self.run_flow(nodes, WAYS_OUT)
        await self.answer(request, action="answer", values={"people_affected": "12"})

        self.assertEqual((await self.outputs_of("send"))[-1], {"n": "12"})
        self.assertEqual(
            (await self.outputs_of("ask"))[-1]["values"], {"people_affected": "12", "remark": None}
        )

    async def test_somebody_who_does_not_know_leaves_through_the_other_way(self) -> None:
        nodes = ways_out(approvalKind="choice", approvalOptions=[{"label": "Berlin"}])
        request = await self.run_flow(nodes, WAYS_OUT)
        await self.answer(request, action="refuse")
        self.assertEqual(await self.ran(), {"start", "tell", "ask", "sorry"})
        self.assertIsNone((await self.outputs_of("ask"))[-1]["choice"])

    async def test_only_the_named_person_may_answer_and_the_notify_branch_knows_them(self) -> None:
        colleague = await self.user(self.colleague_id)
        request = await self.run_flow(ways_out(approvalDeciders=colleague.email), WAYS_OUT)
        self.assertTrue(request.deciders_only)
        self.assertEqual(await self.outputs_of("tell"), [{"to": colleague.email}])
        await self.refused(403, self.decide(request.id, self.user_id, action="accept"))

        await self.answer(request, user_id=self.colleague_id, action="accept")
        self.assertEqual((await self.outputs_of("ask"))[-1]["answeredBy"]["name"], "Alex Morgan")

    async def test_when_it_reminds_and_ends(self) -> None:
        for data, remind, close in (
            ({}, 48, 168),
            ({"approvalRemindHours": 0}, None, 168),
            ({"approvalRemindHours": "6", "approvalCloseHours": 24}, 6, 24),
            ({"approvalCloseHours": 24}, None, 24),
        ):
            with self.subTest(**data):
                request = await self.run_flow(ways_out(**data), WAYS_OUT)
                hours = (request.expires_at - request.asked_at).total_seconds() / 3600
                self.assertAlmostEqual(hours, close, places=2)
                if remind is None:
                    self.assertIsNone(request.remind_at)
                else:
                    waited = (request.remind_at - request.asked_at).total_seconds() / 3600
                    self.assertAlmostEqual(waited, remind, places=2)

    async def test_a_question_that_cannot_be_asked_is_an_error_of_the_step(self) -> None:
        for wanted, data in (
            ("What Heym asks is empty", {"message": "  "}),
            (
                "The text to approve came out empty",
                {"approvalDraft": "$Start.text.replace('x', '')"},
            ),
            ("at least one answer", {"approvalKind": "choice"}),
            ("at most 5 answers", {"approvalKind": "choice", "approvalOptions": _labels(6)}),
            ("same value", {"approvalKind": "choice", "approvalOptions": _labels(1) * 2}),
            ("at least one field", {"approvalKind": "form"}),
            ("at most 10 things", {"approvalKind": "form", "approvalFields": _labels(11)}),
            (
                "options people can pick for 1",
                {"approvalKind": "form", "approvalFields": [{"label": "1", "type": "select"}]},
            ),
            ("Unknown kind", {"approvalKind": "vote"}),
            ("no active Heym account", {"approvalDeciders": "nobody@example.com"}),
            ("came out empty", {"approvalDeciders": "$Start.nobody"}),
            ("between 0 and 2160", {"approvalCloseHours": 5000}),
            ("at least one hour", {"approvalCloseHours": 0}),
            ("number of hours", {"approvalRemindHours": "soon"}),
        ):
            with self.subTest(wanted):
                rows = await self.run_to_end(ways_out(**data), WAYS_OUT)
                self.assertEqual(rows["ask"]["status"], "error")
                self.assertIn(wanted, rows["ask"]["error"])
                self.assertEqual(set(rows), {"start", "ask"})


def _labels(count: int) -> list[dict]:
    return [{"label": str(number)} for number in range(count)]


class FilesTest(RunCase):
    async def file(self, name: str, owner_id: uuid.UUID, workflow_id: uuid.UUID | None) -> str:
        file_id = uuid.uuid4()
        async with async_session_maker() as db:
            db.add(
                GeneratedFile(
                    id=file_id,
                    owner_id=owner_id,
                    workflow_id=workflow_id,
                    filename=name,
                    storage_path=f"x/{file_id}",
                    mime_type="application/pdf",
                    size_bytes=12,
                )
            )
            await db.commit()
        return str(file_id)

    async def test_it_shows_the_files_of_the_run_and_gives_them_to_the_flow(self) -> None:
        mine = await self.file("contract.pdf", self.user_id, self.workflow_id)
        # An id in the input opens neither a file of another flow nor somebody else's.
        elsewhere = await self.file("salaries.pdf", self.user_id, None)
        theirs = await self.file("private.pdf", self.stranger_id, None)
        nodes = ways_out()
        nodes[3] = step("send", mappings=[{"key": "id", "value": "$Ask.files[0].id"}])
        request = await self.run_flow(nodes, WAYS_OUT, text=f"{elsewhere} {theirs} {mine}")
        await self.answer(request, action="accept")

        shown = {"id": mine, "filename": "contract.pdf", "mime_type": "application/pdf"}
        self.assertEqual((await self.outputs_of("ask"))[-1]["files"], [{**shown, "size_bytes": 12}])
        self.assertEqual((await self.outputs_of("send"))[-1], {"id": mine})


class SourceTest(RunCase):
    async def test_a_widget_can_show_only_its_requests(self) -> None:
        await self.run_flow(ways_out(), WAYS_OUT)
        async with async_session_maker() as db:
            listed = await list_hitl_review_sources(await self.user(self.colleague_id), db)
        (flow,) = [row for row in listed.sources if row.workflow_id == self.workflow_id]
        self.assertEqual([(row.label, row.kind) for row in flow.steps], [("Ask", "approval")])


class OtherBranchesTest(RunCase):
    async def test_a_branch_beside_the_question_finishes_first(self) -> None:
        nodes = [
            START,
            approval(),
            step("send"),
            step("slow", "wait", duration=150),
            step("late"),
        ]
        edges = [
            link("start", "ask"),
            link("ask", "send"),
            link("start", "slow"),
            link("slow", "late"),
        ]
        request = await self.run_flow(nodes, edges)
        self.assertEqual(await self.ran(), {"start", "slow", "late"})
        await self.answer(request, action="accept")
        self.assertEqual(await self.ran(), {"start", "slow", "late", "ask", "send"})

    async def test_two_questions_are_asked_one_after_the_other(self) -> None:
        nodes = [START, approval("first"), approval("second"), step("one"), step("two")]
        edges = [
            link("start", "first"),
            link("start", "second"),
            link("first", "one"),
            link("second", "two"),
        ]
        first = await self.run_flow(nodes, edges)
        await self.answer(first, action="accept")
        second = await self.waiting()
        self.assertEqual(
            {first.agent_node_id, second.agent_node_id},
            {"first", "second"},
        )
        self.assertEqual((await self.history()).status, "pending")
        await self.answer(second, action="refuse")

        self.assertEqual((await self.history()).status, "success")
        accepted = {"first": "one", "second": "two"}[first.agent_node_id]
        self.assertEqual(await self.ran(), {"start", "first", "second", accepted})

    async def test_the_live_view_waits_the_same_way(self) -> None:
        nodes = [START, approval(), step("slow", "wait", duration=100), step("late")]
        edges = [link("start", "ask"), link("start", "slow"), link("slow", "late")]
        events = await asyncio.to_thread(
            lambda: list(
                execute_workflow_streaming(
                    workflow_id=self.workflow_id, nodes=nodes, edges=edges, inputs={"text": "x"}
                )
            )
        )
        last = events[-1]
        self.assertEqual((last["type"], last["status"]), ("execution_complete", "pending"))
        self.assertEqual(
            [event["node_id"] for event in events if event["type"] == "node_complete"],
            ["start", "slow", "late", "ask"],
        )

    async def test_every_item_of_a_loop_asks_for_itself(self) -> None:
        nodes = [
            START,
            step("each", "loop", arrayExpression="$Start.text.split(',')"),
            approval(message="Write to $Each.item?"),
            step("send", mappings=[{"key": "to", "value": "$Each.item"}]),
            step("leave", mappings=[{"key": "out", "value": "$Each.item"}]),
            step("done"),
        ]
        edges = [
            link("start", "each:input"),
            link("each:loop", "ask"),
            link("ask:output", "send"),
            link("ask:rejected", "leave"),
            link("send", "each:loop"),
            link("leave", "each:loop"),
            link("each:done", "done"),
        ]
        request = await self.run_flow(nodes, edges, text="Kim,Ada,Bo")
        for person, action in (("Kim", "accept"), ("Ada", "refuse"), ("Bo", "accept")):
            self.assertEqual(request.summary, f"Write to {person}?")
            await self.answer(request, action=action)
            if person != "Bo":
                request = await self.waiting()

        self.assertEqual((await self.history()).status, "success")
        self.assertEqual(await self.outputs_of("send"), [{"to": "Kim"}, {"to": "Bo"}])
        self.assertEqual(await self.outputs_of("leave"), [{"out": "Ada"}])
        self.assertEqual(len(await self.outputs_of("done")), 1)


class SwitchedOffTest(RunCase):
    async def test_a_step_that_is_off_lets_the_flow_pass_without_an_answer(self) -> None:
        rows = await self.run_to_end(ways_out(active=False), WAYS_OUT)
        self.assertEqual(
            {node_id: row["status"] for node_id, row in rows.items()},
            {
                "start": "success",
                "ask": "skipped",
                "send": "success",
                "tell": "skipped",
                "sorry": "skipped",
            },
        )

    async def test_what_also_follows_something_else_still_runs(self) -> None:
        nodes = [*ways_out(active=False), step("log")]
        edges = [*WAYS_OUT, link("sorry", "log"), link("send", "log")]
        rows = await self.run_to_end(nodes, edges)
        self.assertEqual((rows["sorry"]["status"], rows["log"]["status"]), ("skipped", "success"))

    async def test_another_step_switches_it_off_before_it_asks(self) -> None:
        nodes = [
            *ways_out(),
            step("off", "disableNode", targetNodeLabel="Ask"),
        ]
        edges = [link("start", "off"), *WAYS_OUT]
        with patch("app.services.node_execution.nodes.disable_node_node.persist_node_active_flag"):
            rows = await self.run_to_end(nodes, edges)
        self.assertEqual(
            (rows["ask"]["status"], rows["send"]["status"], rows["sorry"]["status"]),
            ("skipped", "success", "skipped"),
        )

    async def test_a_pinned_answer_takes_its_way(self) -> None:
        for decision, taken in (("accepted", "send"), ("refused", "sorry"), (None, "send")):
            with self.subTest(decision=decision):
                nodes = ways_out(pinnedData={"decision": decision, "text": "Pinned"})
                rows = await self.run_to_end(nodes, WAYS_OUT, test_run=True)
                ran = {node_id for node_id, row in rows.items() if row["status"] == "success"}
                self.assertEqual(ran, {"start", "ask", taken})


class CannotAskTest(RunCase):
    """Where nobody could give the flow an answer, the step says so and asks nobody."""

    def failed(self, row: dict, reason: str) -> None:
        self.assertEqual((row["status"], row["error"]), ("error", reason))

    async def test_after_the_response_was_sent(self) -> None:
        nodes = [
            START,
            step("answer", "output", message="Thanks", allowDownstream=True),
            approval(),
            step("send"),
        ]
        edges = [link("start", "answer"), link("answer", "ask"), link("ask", "send")]
        rows = await self.run_to_end(nodes, edges)
        self.failed(rows["ask"], AFTER_THE_RESPONSE)
        self.assertNotIn("send", rows)

        beside = [link("start", "answer"), link("start", "ask"), link("ask", "send")]
        rows = await self.run_to_end(nodes, beside)
        self.failed(rows["ask"], AFTER_THE_RESPONSE)

        events = await asyncio.to_thread(
            lambda: list(
                execute_workflow_streaming(
                    workflow_id=self.workflow_id, nodes=nodes, edges=edges, inputs={"text": "x"}
                )
            )
        )
        self.assertEqual(events[-1]["status"], "error")

    async def test_in_the_error_flow(self) -> None:
        nodes = [
            START,
            step("bad", "throwError", errorMessage="No", httpStatusCode=400),
            step("caught", "errorHandler"),
            approval(),
        ]
        rows = await self.run_to_end(nodes, [link("start", "bad"), link("caught", "ask")])
        self.failed(rows["ask"], IN_ERROR_FLOW)

    async def test_in_the_branch_that_tells_people(self) -> None:
        nodes = [START, approval(), approval("again"), step("send")]
        edges = [link("start", "ask"), link("ask:hitl", "again"), link("ask", "send")]
        await self.run_flow(nodes, edges)
        rows = {row["node_id"]: row for row in (await self.history()).node_results}
        self.failed(rows["again"], IN_NOTIFY_BRANCH)
        self.assertEqual((await self.waiting()).agent_node_id, "ask")

    async def test_in_a_workflow_another_one_runs(self) -> None:
        inner_id = str(uuid.uuid4())
        inner = {
            "id": inner_id,
            "name": "Inner",
            "nodes": [START, approval()],
            "edges": [link("start", "ask")],
            "input_fields": [{"key": "text"}],
        }
        nodes = [START, step("call", "execute", executeWorkflowId=inner_id, executeInput="$Start")]
        rows = await self.run_to_end(
            nodes, [link("start", "call")], workflow_cache={inner_id: inner}
        )
        self.assertEqual(rows["call"]["status"], "error")
        self.assertIn(IN_SUB_WORKFLOW, str(rows["call"]))

    async def test_its_own_error_branch_runs_and_nothing_else(self) -> None:
        nodes = [*ways_out(message=" ", onErrorEnabled=True), step("broken")]
        rows = await self.run_to_end(nodes, [*WAYS_OUT, link("ask:error", "broken")])
        ran = {node_id for node_id, row in rows.items() if row["status"] == "success"}
        self.assertEqual(ran, {"start", "ask", "broken"})

    async def test_its_error_branch_stays_closed_after_an_answer(self) -> None:
        nodes = [*ways_out(onErrorEnabled=True), step("broken")]
        edges = [*WAYS_OUT, link("ask:error", "broken")]
        for action, taken in (("accept", "send"), ("refuse", "sorry")):
            with self.subTest(action=action):
                request = await self.run_flow(nodes, edges)
                await self.answer(request, action=action)
                self.assertEqual(
                    self.ran_in(await self.history_of(request)), {"start", "tell", "ask", taken}
                )
