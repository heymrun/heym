"""Files a chat-started run saves carry the chat's session, so a shared conversation finds them."""

import unittest
import uuid
from unittest.mock import patch

from app.db.models import GeneratedFile
from app.services import file_origin
from app.services.workflow_executor import WorkflowExecutor, run_async


def _file(metadata: dict | None = None) -> GeneratedFile:
    return GeneratedFile(
        id=uuid.uuid4(),
        owner_id=uuid.uuid4(),
        filename="report.csv",
        storage_path="x/y/report.csv",
        mime_type="text/csv",
        size_bytes=3,
        metadata_json=metadata if metadata is not None else {},
    )


class StampTests(unittest.TestCase):
    def test_a_file_saved_during_a_session_carries_it(self) -> None:
        target = _file()
        with file_origin.files_from_session("conv-1"):
            file_origin.stamp_session(None, None, target)
        self.assertEqual(target.metadata_json, {"session_id": "conv-1"})

    def test_a_file_saved_outside_a_session_is_left_alone(self) -> None:
        target = _file({"kind": "csv"})
        file_origin.stamp_session(None, None, target)
        self.assertEqual(target.metadata_json, {"kind": "csv"})

    def test_a_session_already_on_the_file_is_kept(self) -> None:
        target = _file({"session_id": "earlier"})
        with file_origin.files_from_session("conv-2"):
            file_origin.stamp_session(None, None, target)
        self.assertEqual(target.metadata_json, {"session_id": "earlier"})


class ExecutorSessionTests(unittest.TestCase):
    def _session_seen_by_node(self, executor: WorkflowExecutor) -> str | None:
        seen: list[str | None] = []

        def inner(*_args: object, **_kwargs: object) -> None:
            seen.append(file_origin.current_session())

        with patch.object(executor, "_execute_node_inner", side_effect=inner):
            executor.execute_node("node-1", {})
        return seen[0]

    def test_a_node_of_a_chat_started_run_saves_files_under_the_chat(self) -> None:
        executor = WorkflowExecutor(nodes=[], edges=[], llm_session_id="conv-3")
        self.assertEqual(self._session_seen_by_node(executor), "conv-3")
        self.assertIsNone(file_origin.current_session())

    def test_a_run_without_a_chat_session_stamps_nothing(self) -> None:
        executor = WorkflowExecutor(nodes=[], edges=[], execution_id="run-1")
        self.assertIsNone(self._session_seen_by_node(executor))


class AsyncHopTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_session_follows_a_coroutine_run_on_a_worker_thread(self) -> None:
        async def read() -> str | None:
            return file_origin.current_session()

        with file_origin.files_from_session("conv-4"):
            self.assertEqual(run_async(read()), "conv-4")
