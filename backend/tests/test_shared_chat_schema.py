"""The columns shared conversations, message authors and trace sessions need."""

import unittest

from app.db.models import DashboardChatQueueItem, DashboardConversation, DashboardMessage, LLMTrace


class SharedChatSchemaTests(unittest.TestCase):
    def test_conversation_has_team_and_instructions(self) -> None:
        columns = DashboardConversation.__table__.c
        self.assertTrue(columns.team_id.nullable)
        self.assertEqual(next(iter(columns.team_id.foreign_keys)).ondelete, "SET NULL")
        self.assertTrue(columns.instructions.nullable)

    def test_messages_and_queue_items_have_authors(self) -> None:
        message_fk = next(iter(DashboardMessage.__table__.c.author_user_id.foreign_keys))
        queue_fk = next(iter(DashboardChatQueueItem.__table__.c.author_user_id.foreign_keys))
        self.assertEqual(message_fk.ondelete, "SET NULL")
        self.assertEqual(queue_fk.ondelete, "CASCADE")

    def test_traces_keep_their_session(self) -> None:
        column = LLMTrace.__table__.c.session_id
        self.assertTrue(column.nullable)
        self.assertEqual(column.type.length, 64)
        indexed = {tuple(c.name for c in index.columns) for index in LLMTrace.__table__.indexes}
        self.assertIn(("session_id", "created_at"), indexed)
