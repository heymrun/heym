import unittest
import uuid
from unittest.mock import patch

from app.services.workflow_executor import NodeResult, WorkflowExecutor


class _CountingRetryingExecutor(WorkflowExecutor):
    def __init__(
        self,
        nodes: list[dict],
        edges: list[dict],
        fail_times: int = 0,
    ) -> None:
        super().__init__(nodes=nodes, edges=edges)
        self.fail_times = fail_times
        self.call_count = 0

    def _execute_node_logic(
        self,
        node_id: str,
        inputs: dict,
        allow_branch_skip: bool,
        start_time: float,
        node: dict,
        node_type: str,
        node_data: dict,
        node_label: str,
    ) -> NodeResult:
        del inputs, allow_branch_skip, start_time, node, node_data
        self.call_count += 1
        if self.call_count <= self.fail_times:
            raise RuntimeError(f"simulated failure attempt {self.call_count}")
        return NodeResult(
            node_id=node_id,
            node_label=node_label,
            node_type=node_type,
            status="success",
            output={"result": "ok", "call_count": self.call_count},
            execution_time_ms=10.0,
        )


class TestRetryExecutorFloors(unittest.TestCase):
    def test_retry_max_attempts_zero_still_executes_once(self) -> None:
        executor = _CountingRetryingExecutor(
            nodes=[
                {
                    "id": "node-zero",
                    "type": "custom",
                    "data": {
                        "label": "Zero Attempts",
                        "retryEnabled": True,
                        "retryMaxAttempts": 0,
                        "retryWaitSeconds": 0,
                    },
                }
            ],
            edges=[],
            fail_times=0,
        )
        result = executor.execute(uuid.uuid4(), {})
        self.assertEqual(executor.call_count, 1)
        self.assertEqual(result.status, "success")
        self.assertEqual(len(result.node_results), 1)
        self.assertEqual(result.node_results[0]["status"], "success")

    def test_retry_max_attempts_zero_on_failure_captures_error(self) -> None:
        executor = _CountingRetryingExecutor(
            nodes=[
                {
                    "id": "node-zero-fail",
                    "type": "custom",
                    "data": {
                        "label": "Zero Attempts Failing",
                        "retryEnabled": True,
                        "retryMaxAttempts": 0,
                        "retryWaitSeconds": 0,
                    },
                }
            ],
            edges=[],
            fail_times=5,
        )
        result = executor.execute(uuid.uuid4(), {})
        self.assertEqual(executor.call_count, 1)
        self.assertEqual(result.status, "error")
        self.assertEqual(len(result.node_results), 1)
        self.assertEqual(result.node_results[0]["status"], "error")
        self.assertIn("simulated failure attempt 1", str(result.node_results[0]["error"]))

    def test_negative_retry_max_attempts_still_executes_once(self) -> None:
        executor = _CountingRetryingExecutor(
            nodes=[
                {
                    "id": "node-neg-attempts",
                    "type": "custom",
                    "data": {
                        "label": "Negative Attempts",
                        "retryEnabled": True,
                        "retryMaxAttempts": -3,
                        "retryWaitSeconds": 0,
                    },
                }
            ],
            edges=[],
            fail_times=0,
        )
        result = executor.execute(uuid.uuid4(), {})
        self.assertEqual(executor.call_count, 1)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.node_results[0]["status"], "success")

    def test_retry_wait_seconds_zero_is_accepted(self) -> None:
        executor = _CountingRetryingExecutor(
            nodes=[
                {
                    "id": "node-zero-wait",
                    "type": "custom",
                    "data": {
                        "label": "Zero Wait",
                        "retryEnabled": True,
                        "retryMaxAttempts": 2,
                        "retryWaitSeconds": 0,
                    },
                }
            ],
            edges=[],
            fail_times=1,
        )
        with patch("app.services.workflow_executor.time.sleep") as mock_sleep:
            result = executor.execute(uuid.uuid4(), {})

        self.assertEqual(executor.call_count, 2)
        self.assertEqual(result.status, "success")
        mock_sleep.assert_called_once_with(0)

    def test_negative_retry_wait_seconds_floored_to_zero_and_does_not_raise(self) -> None:
        executor = _CountingRetryingExecutor(
            nodes=[
                {
                    "id": "node-neg-wait",
                    "type": "custom",
                    "data": {
                        "label": "Negative Wait",
                        "retryEnabled": True,
                        "retryMaxAttempts": 2,
                        "retryWaitSeconds": -10,
                    },
                }
            ],
            edges=[],
            fail_times=1,
        )
        with patch("app.services.workflow_executor.time.sleep") as mock_sleep:
            result = executor.execute(uuid.uuid4(), {})

        self.assertEqual(executor.call_count, 2)
        self.assertEqual(result.status, "success")
        mock_sleep.assert_called_once_with(0)

    def test_values_above_ui_limits_remain_unchanged(self) -> None:
        executor = _CountingRetryingExecutor(
            nodes=[
                {
                    "id": "node-above-limits",
                    "type": "custom",
                    "data": {
                        "label": "Above Limits",
                        "retryEnabled": True,
                        "retryMaxAttempts": 15,
                        "retryWaitSeconds": 90,
                    },
                }
            ],
            edges=[],
            fail_times=14,
        )
        with patch("app.services.workflow_executor.time.sleep") as mock_sleep:
            result = executor.execute(uuid.uuid4(), {})

        self.assertEqual(executor.call_count, 15)
        self.assertEqual(result.status, "success")
        self.assertEqual(mock_sleep.call_count, 14)
        mock_sleep.assert_called_with(90)
