"""Node labels longer than 255 characters are cut on write, not rejected (#1220)."""

from __future__ import annotations

import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest import IsolatedAsyncioTestCase

from sqlalchemy import select

from app.db.models import (
    AgentSuite,
    CodexFollowupRequest,
    FileUploadSlot,
    GeneratedFile,
    HITLRequest,
    LLMTrace,
    TruncatedString,
    User,
    Workflow,
)
from tests.isolated_postgres import create_isolated_database

_LABEL_COLUMNS = (
    (LLMTrace, "node_label"),
    (AgentSuite, "node_label"),
    (HITLRequest, "agent_label"),
    (CodexFollowupRequest, "codex_label"),
    (GeneratedFile, "source_node_label"),
    (FileUploadSlot, "trigger_node_label"),
)


class TruncatedStringTests(unittest.TestCase):
    def test_a_value_that_fits_is_untouched(self) -> None:
        column_type = TruncatedString(255)
        self.assertEqual(column_type.process_bind_param("short", None), "short")
        self.assertEqual(column_type.process_bind_param("x" * 255, None), "x" * 255)

    def test_a_longer_value_is_cut_to_exactly_255(self) -> None:
        cut = TruncatedString(255).process_bind_param("x" * 300, None)
        self.assertEqual(cut, "x" * 255)
        self.assertEqual(len(cut), 255)

    def test_none_is_kept(self) -> None:
        self.assertIsNone(TruncatedString(255).process_bind_param(None, None))

    def test_the_limit_comes_from_the_length(self) -> None:
        self.assertEqual(TruncatedString(10).process_bind_param("x" * 20, None), "x" * 10)

    def test_the_database_type_stays_varchar(self) -> None:
        # No migration: the column still renders as varchar(255).
        self.assertEqual(str(TruncatedString(255).impl), "VARCHAR(255)")


class LabelColumnTests(unittest.TestCase):
    def test_each_label_column_uses_the_truncating_type(self) -> None:
        # A later model change cannot drop the cut without failing this test.
        for model, name in _LABEL_COLUMNS:
            with self.subTest(model=model.__name__, column=name):
                column_type = model.__table__.c[name].type
                self.assertIsInstance(column_type, TruncatedString)
                self.assertEqual(column_type.impl.length, 255)


class LabelTruncationPostgresTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = await create_isolated_database(self)
        self.owner_id = uuid.uuid4()
        self.workflow_id = uuid.uuid4()
        async with self.database.sessions() as db:
            db.add(
                User(
                    id=self.owner_id,
                    email="o@example.com",
                    hashed_password="x",  # noqa: S106 - throwaway test row
                    name="o",
                )
            )
            db.add(
                Workflow(
                    id=self.workflow_id,
                    name="w",
                    owner_id=self.owner_id,
                    nodes=[],
                    edges=[],
                )
            )
            await db.commit()

    async def asyncTearDown(self) -> None:
        await self.database.drop()

    async def test_long_labels_are_stored_cut_to_255(self) -> None:
        label = "agentLabel" + "X" * 290  # 300 characters, like the issue's repro
        async with self.database.sessions() as db:
            db.add(
                LLMTrace(
                    user_id=self.owner_id,
                    source="agent",
                    request_type="chat.completions",
                    node_label=label,
                )
            )
            db.add(
                FileUploadSlot(
                    workflow_id=self.workflow_id,
                    token_hash=uuid.uuid4().hex,
                    max_size_bytes=1024,
                    trigger_node_id="upload",
                    trigger_node_label=label,
                    expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                    created_by_user_id=self.owner_id,
                )
            )
            await db.commit()
        async with self.database.sessions() as db:
            trace = (await db.execute(select(LLMTrace))).scalars().one()
            slot = (await db.execute(select(FileUploadSlot))).scalars().one()
        self.assertEqual(trace.node_label, label[:255])
        self.assertEqual(slot.trigger_node_label, label[:255])
