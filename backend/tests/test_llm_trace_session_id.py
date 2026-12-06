"""A trace keeps its chat or run session, so a conversation's spend can be summed."""

import unittest
import uuid
from unittest.mock import MagicMock, patch

from app.services import llm_trace
from app.services.llm_trace import LLMTraceContext, record_llm_trace


class TraceSessionTests(unittest.TestCase):
    def _record(self, session_id: str | None) -> object:
        db = MagicMock()
        factory = MagicMock()
        factory.return_value.__enter__.return_value = db
        with patch.object(llm_trace, "SessionLocal", factory):
            record_llm_trace(
                LLMTraceContext(
                    user_id=uuid.uuid4(), credential_id=uuid.uuid4(), session_id=session_id
                ),
                "chat.completions",
                {},
                {},
            )
        return db.add.call_args.args[0]

    def test_session_is_stored(self) -> None:
        conversation_id = str(uuid.uuid4())
        self.assertEqual(self._record(conversation_id).session_id, conversation_id)

    def test_long_values_are_cut_to_the_column(self) -> None:
        self.assertEqual(len(self._record("s" * 100).session_id), 64)

    def test_blank_is_none(self) -> None:
        self.assertIsNone(self._record("").session_id)
