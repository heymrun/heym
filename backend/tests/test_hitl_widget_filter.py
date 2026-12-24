"""HITL widget source filter: which steps wait, and the filter on the widget's chart node."""

import uuid
from unittest import TestCase

from app.services import slack_operations
from app.services.hitl_widget_filter import (
    WAITING_SLACK_OPERATIONS,
    HitlWidgetFilter,
    ReviewStep,
    added_filters,
    filters_from_payload,
    filters_in_payload,
    hitl_widget_filters,
    hitl_widget_layout,
    pending_for_widgets,
    review_step_kind,
    review_steps,
    with_hitl_widget_filters,
    with_hitl_widget_layout,
)


def _agent(node_id: str, label: str, *, hitl: bool = True) -> dict:
    return {"id": node_id, "type": "agent", "data": {"label": label, "hitlEnabled": hitl}}


def _slack(node_id: str, label: str, operation: str | None) -> dict:
    data: dict = {"label": label}
    if operation is not None:
        data["slackOperation"] = operation
    return {"id": node_id, "type": "slack", "data": data}


def _chart(**data: object) -> dict:
    return {"id": "chart", "type": "chartOutput", "data": {"label": "reviews", **data}}


class ReviewStepTest(TestCase):
    def test_waiting_slack_operations_match_the_slack_node(self) -> None:
        self.assertEqual(WAITING_SLACK_OPERATIONS, slack_operations.WAITING_OPERATIONS)

    def test_agent_waits_only_with_hitl_enabled(self) -> None:
        self.assertEqual(review_step_kind(_agent("a1", "Approver")), "agent")
        self.assertIsNone(review_step_kind(_agent("a2", "Writer", hitl=False)))

    def test_slack_waits_only_on_approval_buttons_and_forms(self) -> None:
        for operation in ("requestApproval", "sendButtons", "sendForm"):
            self.assertEqual(review_step_kind(_slack("s1", "Ask", operation)), "slack")
        self.assertIsNone(review_step_kind(_slack("s2", "Post", "sendMessage")))
        self.assertIsNone(review_step_kind(_slack("s3", "Default", None)))

    def test_an_approval_step_is_one(self) -> None:
        self.assertEqual(review_step_kind({"id": "p1", "type": "approval", "data": {}}), "approval")

    def test_codex_and_other_nodes_are_not_review_steps(self) -> None:
        self.assertIsNone(review_step_kind({"id": "c1", "type": "codex", "data": {}}))
        self.assertIsNone(review_step_kind({"id": "x", "type": "set", "data": {}}))
        self.assertIsNone(review_step_kind("not a node"))

    def test_review_steps_lists_id_label_and_kind_in_graph_order(self) -> None:
        nodes = [
            _agent("a1", "Approver"),
            {"id": "x", "type": "set", "data": {"label": "data"}},
            _slack("s1", "Ask finance", "requestApproval"),
            {"id": "", "type": "agent", "data": {"hitlEnabled": True}},
        ]
        self.assertEqual(
            review_steps(nodes),
            [
                ReviewStep("a1", "Approver", "agent"),
                ReviewStep("s1", "Ask finance", "slack"),
            ],
        )

    def test_a_step_without_a_label_is_named_by_its_id(self) -> None:
        node = {"id": "a9", "type": "agent", "data": {"hitlEnabled": True}}
        self.assertEqual(review_steps([node]), [ReviewStep("a9", "a9", "agent")])

    def test_review_steps_tolerates_a_graph_that_is_not_a_list(self) -> None:
        self.assertEqual(review_steps(None), [])
        self.assertEqual(review_steps({"nodes": []}), [])


class WidgetFilterTest(TestCase):
    def test_reads_workflow_and_step_from_the_hitl_chart(self) -> None:
        workflow_id = uuid.uuid4()
        nodes = [
            _chart(chartType="hitl", hitlWorkflowId=str(workflow_id), hitlNodeId="a1"),
        ]
        self.assertEqual(hitl_widget_filters(nodes), (HitlWidgetFilter(workflow_id, "a1"),))

    def test_workflow_alone_means_every_step(self) -> None:
        workflow_id = uuid.uuid4()
        nodes = [_chart(chartType="hitl", hitlWorkflowId=str(workflow_id), hitlNodeId="  ")]
        self.assertEqual(hitl_widget_filters(nodes), (HitlWidgetFilter(workflow_id, None),))

    def test_no_filter_without_a_valid_workflow_id(self) -> None:
        for data in ({}, {"hitlNodeId": "a1"}, {"hitlWorkflowId": "not-a-uuid"}):
            with self.subTest(data):
                self.assertEqual(hitl_widget_filters([_chart(chartType="hitl", **data)]), ())

    def test_a_chart_that_is_not_hitl_has_no_filter(self) -> None:
        nodes = [_chart(chartType="bar", hitlWorkflowId=str(uuid.uuid4()))]
        self.assertEqual(hitl_widget_filters(nodes), ())
        self.assertEqual(hitl_widget_filters(None), ())

    def test_with_filter_sets_both_fields_on_a_copy(self) -> None:
        workflow_id = uuid.uuid4()
        other = {"id": "x", "type": "set", "data": {"label": "data"}}
        nodes = [other, _chart(chartType="hitl")]

        updated = with_hitl_widget_filters(nodes, [HitlWidgetFilter(workflow_id, "a1")])

        self.assertNotIn("hitlWorkflowId", nodes[1]["data"])
        self.assertEqual(updated[0], other)
        self.assertEqual(updated[1]["data"]["hitlWorkflowId"], str(workflow_id))
        self.assertEqual(updated[1]["data"]["hitlNodeId"], "a1")
        self.assertNotIn("hitlSources", updated[1]["data"])

    def test_with_filter_for_every_step_drops_the_step(self) -> None:
        workflow_id = uuid.uuid4()
        nodes = [_chart(chartType="hitl", hitlWorkflowId=str(uuid.uuid4()), hitlNodeId="a1")]

        updated = with_hitl_widget_filters(nodes, [HitlWidgetFilter(workflow_id)])

        self.assertEqual(updated[0]["data"]["hitlWorkflowId"], str(workflow_id))
        self.assertNotIn("hitlNodeId", updated[0]["data"])

    def test_with_no_filter_clears_both_fields(self) -> None:
        nodes = [_chart(chartType="hitl", hitlWorkflowId=str(uuid.uuid4()), hitlNodeId="a1")]

        updated = with_hitl_widget_filters(nodes, [])

        self.assertEqual(updated[0]["data"], {"label": "reviews", "chartType": "hitl"})

    def test_added_compares_the_sources_not_the_graphs(self) -> None:
        workflow_id = uuid.uuid4()
        before = [_chart(chartType="hitl", hitlWorkflowId=str(workflow_id))]
        moved = [{**before[0], "position": {"x": 40, "y": 0}}]
        retargeted = [_chart(chartType="hitl", hitlWorkflowId=str(workflow_id), hitlNodeId="a1")]

        self.assertEqual(added_filters(before, moved), [])
        self.assertEqual(added_filters(before, retargeted), [HitlWidgetFilter(workflow_id, "a1")])
        self.assertEqual(added_filters(before, [_chart(chartType="hitl")]), [])


class SeveralSourcesTest(TestCase):
    def setUp(self) -> None:
        self.contracts = HitlWidgetFilter(uuid.uuid4(), "approve")
        self.letters = HitlWidgetFilter(uuid.uuid4())
        self.nodes = with_hitl_widget_filters(
            [_chart(chartType="hitl")], [self.contracts, self.letters, self.contracts]
        )

    def _with(self, **data: object) -> list:
        return [{**self.nodes[0], "data": {**self.nodes[0]["data"], **data}}]

    def test_they_are_kept_once_and_in_order(self) -> None:
        self.assertEqual(hitl_widget_filters(self.nodes), (self.contracts, self.letters))

    def test_an_app_that_knows_one_source_shows_the_first(self) -> None:
        data = self.nodes[0]["data"]
        self.assertEqual(data["hitlWorkflowId"], str(self.contracts.workflow_id))
        self.assertEqual(data["hitlNodeId"], "approve")
        payload = filters_in_payload({"type": "hitl"}, hitl_widget_filters(self.nodes))
        self.assertEqual(payload["filter"]["workflow_id"], str(self.contracts.workflow_id))
        self.assertEqual(filters_from_payload(payload), (self.contracts, self.letters))

    def test_a_choice_made_by_such_an_app_replaces_the_list(self) -> None:
        other = uuid.uuid4()
        chosen = self._with(hitlWorkflowId=str(other), hitlNodeId=None)
        self.assertEqual(hitl_widget_filters(chosen), (HitlWidgetFilter(other),))

    def test_the_list_alone_is_enough(self) -> None:
        bare = self._with(hitlWorkflowId=None, hitlNodeId=None)
        self.assertEqual(hitl_widget_filters(bare), (self.contracts, self.letters))

    def test_a_single_choice_takes_the_list_away(self) -> None:
        updated = with_hitl_widget_filters(self.nodes, [self.letters])
        self.assertNotIn("hitlSources", updated[0]["data"])
        self.assertNotIn("hitlNodeId", updated[0]["data"])
        self.assertEqual(hitl_widget_filters(updated), (self.letters,))

    def test_what_is_no_source_is_left_out(self) -> None:
        broken = [_chart(chartType="hitl", hitlSources=["x", {"workflowId": "no"}, None])]
        self.assertEqual(hitl_widget_filters(broken), ())

    def test_only_a_new_source_is_added(self) -> None:
        third = HitlWidgetFilter(uuid.uuid4())
        grown = with_hitl_widget_filters(self.nodes, [self.contracts, self.letters, third])
        self.assertEqual(added_filters(self.nodes, grown), [third])
        self.assertEqual(added_filters(grown, self.nodes), [])

    def test_the_layout_is_one_of_three(self) -> None:
        self.assertEqual(hitl_widget_layout(self.nodes), "cards")
        self.assertEqual(hitl_widget_layout(with_hitl_widget_layout(self.nodes, "list")), "list")
        self.assertEqual(hitl_widget_layout(self._with(hitlLayout="spiral")), "cards")
        self.assertEqual(hitl_widget_layout(None), "cards")


class PendingForWidgetsTest(TestCase):
    def setUp(self) -> None:
        self.invoices = uuid.uuid4()
        self.hiring = uuid.uuid4()
        self.shared = uuid.uuid4()
        # The viewer's own queue, which an unfiltered widget shows.
        self.own = {
            (self.invoices, "approver"): 3,
            (self.invoices, "finance"): 2,
            (self.hiring, "screen"): 4,
        }
        # The filtered workflows the viewer can open, owned or shared with them.
        self.chosen = {
            (self.invoices, "approver"): 3,
            (self.invoices, "finance"): 2,
            (self.shared, "legal"): 6,
        }

    def test_an_unfiltered_widget_counts_the_own_queue(self) -> None:
        self.assertEqual(pending_for_widgets(self.own, {}, [()]), 9)

    def test_a_workflow_filter_counts_all_its_steps(self) -> None:
        filters = [(HitlWidgetFilter(self.invoices),)]
        self.assertEqual(pending_for_widgets(self.own, self.chosen, filters), 5)

    def test_a_step_filter_counts_that_step(self) -> None:
        filters = [(HitlWidgetFilter(self.invoices, "finance"),)]
        self.assertEqual(pending_for_widgets(self.own, self.chosen, filters), 2)

    def test_a_shared_workflow_counts_its_reviews_next_to_the_own_queue(self) -> None:
        filters = [(), (HitlWidgetFilter(self.shared),)]
        self.assertEqual(pending_for_widgets(self.own, self.chosen, filters), 15)

    def test_overlapping_widgets_count_a_review_once(self) -> None:
        filters = [
            (),
            (HitlWidgetFilter(self.invoices),),
            (HitlWidgetFilter(self.invoices, "approver"),),
        ]
        self.assertEqual(pending_for_widgets(self.own, self.chosen, filters), 9)

    def test_a_workflow_the_viewer_cannot_open_adds_nothing(self) -> None:
        filters = [(HitlWidgetFilter(uuid.uuid4()),), (HitlWidgetFilter(self.shared, "legal"),)]
        self.assertEqual(pending_for_widgets(self.own, self.chosen, filters), 6)

    def test_one_widget_counts_all_its_sources(self) -> None:
        filters = [(HitlWidgetFilter(self.invoices, "finance"), HitlWidgetFilter(self.shared))]
        self.assertEqual(pending_for_widgets(self.own, self.chosen, filters), 8)

    def test_no_widgets_count_nothing(self) -> None:
        self.assertEqual(pending_for_widgets(self.own, self.chosen, []), 0)
