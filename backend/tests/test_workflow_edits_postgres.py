"""Edit History names who saved each version, keeps comments and never loses count."""

import json
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import ai_assistant
from app.api import workflow_edits as edits_api
from app.api import workflows as workflows_api
from app.config import settings
from app.db.models import User, Workflow, WorkflowEdit, WorkflowShare, WorkflowVersion
from app.models.schemas import (
    WorkflowEditCommentUpdate,
    WorkflowEditHistoryResponse,
    WorkflowEditResponse,
    WorkflowUpdate,
)
from app.services.workflow_edit_history_tool import get_workflow_edit_history
from app.services.workflow_edits import delete_expired_versions


def _graph(label: str) -> list[dict]:
    return [
        {"id": "n1", "type": "textInput", "position": {"x": 0, "y": 0}, "data": {"label": label}}
    ]


class WorkflowEditsPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        people = {
            name: User(
                email=f"{name.lower()}-{uuid.uuid4()}@example.com", hashed_password="x", name=name
            )
            for name in ("Owner", "Writer", "Reader", "Stranger")
        }
        async with self._session() as db:
            db.add_all(people.values())
            await db.flush()
            self.workflow = Workflow(
                name="Invoices", owner_id=people["Owner"].id, nodes=_graph("v1"), edges=[]
            )
            db.add(self.workflow)
            await db.flush()
            for name, permission in (("Writer", "write"), ("Reader", "read")):
                db.add(
                    WorkflowShare(
                        workflow_id=self.workflow.id,
                        user_id=people[name].id,
                        permission=permission,
                        is_explicit_share=True,
                    )
                )
            await db.commit()
        self.people = {
            name: SimpleNamespace(id=user.id, email=user.email, name=name)
            for name, user in people.items()
        }
        self.patches = [
            patch.object(workflows_api, "announce_workflow_saved", AsyncMock()),
            patch.object(workflows_api, "audit"),
            patch.object(edits_api, "audit"),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self) -> None:
        for p in self.patches:
            p.stop()
        async with self._session() as db:
            await db.execute(delete(Workflow).where(Workflow.id == self.workflow.id))
            await db.execute(
                delete(User).where(User.id.in_([person.id for person in self.people.values()]))
            )
            await db.commit()
        await self.engine.dispose()

    def _session(self) -> AsyncSession:
        return AsyncSession(self.engine, expire_on_commit=False)

    async def _save(self, label: str, by: str = "Owner") -> None:
        async with self._session() as db:
            await workflows_api.update_workflow(
                self.workflow.id, WorkflowUpdate(nodes=_graph(label)), self.people[by], db
            )

    async def _history(self, by: str = "Owner", **page: int) -> WorkflowEditHistoryResponse:
        async with self._session() as db:
            return await edits_api.list_workflow_edits(
                self.workflow.id, self.people[by], db, **{"limit": 50, "offset": 0, **page}
            )

    async def _comment(
        self, version: int, comment: str | None, by: str = "Owner"
    ) -> WorkflowEditResponse:
        async with self._session() as db:
            return await edits_api.save_workflow_edit_comment(
                self.workflow.id,
                version,
                WorkflowEditCommentUpdate(comment=comment),
                self.people[by],
                db,
            )

    async def _ask(self, by: str = "Owner", **args: object) -> dict:
        async with self._session() as db:
            result = await get_workflow_edit_history(
                db, self.people[by].id, {"workflow_id": str(self.workflow.id), **args}
            )
        return json.loads(json.dumps(result))

    async def _expire_versions(self) -> None:
        """What the nightly cleanup does once the stored graphs are older than a week."""
        now = datetime.now(timezone.utc)
        async with self._session() as db:
            await db.execute(
                update(WorkflowVersion)
                .where(WorkflowVersion.workflow_id == self.workflow.id)
                .values(created_at=now - timedelta(days=8))
            )
            await delete_expired_versions(db, now - timedelta(days=7))
            await db.commit()

    async def test_names_the_person_who_produced_each_version(self) -> None:
        await self._save("v2", by="Writer")
        await self._save("v3")

        history = await self._history()

        self.assertEqual(
            [(item.version_number, item.edited_by.name) for item in history.items],
            [(3, "Owner"), (2, "Writer"), (1, "Owner")],
        )
        self.assertEqual(history.total_edits, 2)
        self.assertFalse(history.has_unrecorded_edits)
        self.assertTrue(history.items[0].is_current)
        self.assertIsNone(history.items[0].version_id)
        # Version 2 is restored from the graph the writer saved, not from the one they replaced.
        async with self._session() as db:
            stored = await db.get(WorkflowVersion, history.items[1].version_id)
        self.assertEqual(stored.nodes[0]["data"]["label"], "v2")

    async def test_a_workflow_nobody_edited_shows_its_creation(self) -> None:
        history = await self._history()

        self.assertEqual(history.total_edits, 0)
        self.assertEqual([item.edited_by.name for item in history.items], ["Owner"])
        self.assertEqual(history.items[0].edited_at, self.workflow.created_at)

    async def test_the_comment_on_the_current_version_stays_with_it(self) -> None:
        await self._save("v2", by="Writer")
        await self._comment(2, "  Added the approval step  ", by="Writer")

        await self._save("v3")

        history = await self._history()
        self.assertEqual(
            [item.comment for item in history.items], [None, "Added the approval step", None]
        )
        self.assertEqual(history.items[1].comment_by.name, "Writer")

    async def test_the_first_version_takes_a_comment_before_any_edit(self) -> None:
        saved = await self._comment(1, "First draft")
        self.assertEqual((saved.comment, saved.edited_by.name), ("First draft", "Owner"))

        await self._save("v2")

        history = await self._history()
        self.assertEqual([item.comment for item in history.items], [None, "First draft"])
        self.assertEqual(history.total_edits, 1)

    async def test_a_comment_can_be_changed_and_removed(self) -> None:
        await self._comment(1, "Draft")
        changed = await self._comment(1, "Final", by="Writer")
        self.assertEqual((changed.comment, changed.comment_by.name), ("Final", "Writer"))

        removed = await self._comment(1, "   ")

        self.assertEqual((removed.comment, removed.comment_by, removed.comment_at), (None,) * 3)

    async def test_a_comment_does_not_change_the_workflow(self) -> None:
        async with self._session() as db:
            before = (await db.get(Workflow, self.workflow.id)).updated_at

        await self._comment(1, "Draft")

        async with self._session() as db:
            self.assertEqual((await db.get(Workflow, self.workflow.id)).updated_at, before)

    async def test_expired_graphs_leave_the_edits_the_comments_and_the_count(self) -> None:
        await self._save("v2", by="Writer")
        await self._save("v3")
        await self._comment(2, "Keep this one")

        await self._expire_versions()

        history = await self._history()
        self.assertEqual(history.total_edits, 2)
        self.assertEqual(
            [(item.version_number, item.version_id is not None) for item in history.items],
            [(3, False), (2, True), (1, False)],
        )
        self.assertEqual(history.items[1].comment, "Keep this one")

    async def test_the_count_goes_on_after_every_graph_expired(self) -> None:
        await self._save("v2")
        await self._save("v3")
        await self._expire_versions()

        await self._save("v4", by="Writer")

        history = await self._history()
        self.assertEqual((history.total_edits, history.current_version), (3, 4))
        self.assertEqual(history.items[0].edited_by.name, "Writer")

    async def test_clearing_removes_past_versions_and_keeps_the_count(self) -> None:
        await self._save("v2")
        await self._comment(1, "Old")
        await self._save("v3", by="Writer")
        await self._comment(3, "Now")

        async with self._session() as db:
            await workflows_api.clear_workflow_versions(self.workflow.id, self.people["Owner"], db)

        history = await self._history()
        self.assertEqual([(i.version_number, i.comment) for i in history.items], [(3, "Now")])
        self.assertEqual(history.total_edits, 2)
        self.assertTrue(history.has_unrecorded_edits)
        await self._save("v4")
        self.assertEqual((await self._history()).total_edits, 3)

    async def test_pages_through_the_versions(self) -> None:
        await self._save("v2")
        await self._save("v3")

        first = await self._history(limit=2)
        second = await self._history(limit=2, offset=2)

        self.assertEqual([i.version_number for i in first.items], [3, 2])
        self.assertTrue(first.has_more)
        self.assertEqual([i.version_number for i in second.items], [1])
        self.assertFalse(second.has_more)

    async def test_readers_see_the_history_and_cannot_comment(self) -> None:
        await self._comment(1, "Draft")

        self.assertEqual((await self._history(by="Reader")).items[0].comment, "Draft")
        with self.assertRaises(HTTPException) as denied:
            await self._comment(1, "Mine now", by="Reader")

        self.assertEqual(denied.exception.status_code, 403)
        self.assertEqual((await self._history()).items[0].comment, "Draft")

    async def test_strangers_and_unknown_versions_are_not_found(self) -> None:
        with self.assertRaises(HTTPException) as stranger:
            await self._history(by="Stranger")
        with self.assertRaises(HTTPException) as unknown:
            await self._comment(7, "Which one?")

        self.assertEqual(stranger.exception.status_code, 404)
        self.assertEqual(unknown.exception.status_code, 404)

    async def test_a_chat_edit_is_recorded_without_a_comment(self) -> None:
        async with self._session() as db:
            workflow = await db.get(Workflow, self.workflow.id)
            old_nodes = workflow.nodes
            workflow.nodes = _graph("from chat")
            await ai_assistant._record_chat_workflow_edit_version(
                db=db,
                workflow=workflow,
                user_id=self.people["Writer"].id,
                old_nodes=old_nodes,
                old_edges=[],
            )
            await db.commit()

        newest = (await self._history()).items[0]
        self.assertEqual((newest.version_number, newest.edited_by.name), (2, "Writer"))
        self.assertIsNone(newest.comment)

    async def test_chat_answers_who_when_why_and_how_often(self) -> None:
        await self._save("v2")
        await self._save("v3", by="Writer")
        await self._save("v4", by="Writer")
        await self._comment(4, "Added the approval step", by="Writer")

        answer = await self._ask(by="Reader")

        self.assertEqual(answer["total_edits"], 3)
        self.assertEqual(answer["last_edit"]["by"], "Writer")
        self.assertEqual(answer["last_edit"]["comment"], "Added the approval step")
        self.assertIsNotNone(answer["last_edit"]["at"])
        self.assertEqual(
            [(row["name"], row["edits"]) for row in answer["editors"]],
            [("Writer", 2), ("Owner", 1)],
        )
        self.assertEqual(
            [(row["version"], row["action"]) for row in answer["versions"]],
            [(4, "edited"), (3, "edited"), (2, "edited"), (1, "created")],
        )
        self.assertNotIn("note", answer)
        self.assertNotIn("@example.com", json.dumps(answer))

    async def test_a_chat_turn_runs_the_tool_and_hands_the_model_the_answer(self) -> None:
        await self._save("v2", by="Writer")
        await self._comment(2, "Added the approval step", by="Writer")
        usage = MagicMock(prompt_tokens=1, completion_tokens=1, total_tokens=2)
        call = MagicMock(id="call-1")
        call.function.name = "get_workflow_edit_history"
        call.function.arguments = json.dumps({"workflow_id": str(self.workflow.id)})
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            MagicMock(
                choices=[MagicMock(message=MagicMock(content="", tool_calls=[call]))], usage=usage
            ),
            MagicMock(
                choices=[MagicMock(message=MagicMock(content="Writer did.", tool_calls=None))],
                usage=usage,
            ),
        ]

        async with self._session() as db:
            with (
                patch.object(ai_assistant, "record_llm_trace"),
                patch.object(ai_assistant, "record_run_history"),
            ):
                events = [
                    json.loads(chunk.removeprefix("data: ").strip())
                    async for chunk in ai_assistant.stream_dashboard_chat(
                        client,
                        "gpt-4o-mini",
                        "system",
                        [{"role": "user", "content": "Who changed Invoices last?"}],
                        db,
                        self.people["Reader"],
                        "OpenAI",
                        "http://localhost",
                    )
                    if chunk.startswith("data: {")
                ]

        end = next(event for event in events if event.get("type") == "tool_end")
        self.assertEqual(
            (end["status"], end["response_summary"]), ("success", "1 edit(s), 2 listed")
        )
        sent = client.chat.completions.create.call_args_list[1].kwargs["messages"]
        answer = next(m for m in sent if isinstance(m, dict) and m.get("role") == "tool")
        self.assertIn("Added the approval step", answer["content"])

    async def test_chat_keeps_the_last_edit_on_later_pages(self) -> None:
        await self._save("v2")
        await self._save("v3", by="Writer")

        page = await self._ask(limit=1, offset=1)

        self.assertEqual(page["last_edit"]["version"], 3)
        self.assertEqual([row["version"] for row in page["versions"]], [2])
        self.assertTrue(page["has_more"])

    async def test_chat_says_when_the_history_is_incomplete(self) -> None:
        # What the migration writes for a workflow whose older versions are gone.
        async with self._session() as db:
            db.add(WorkflowEdit(workflow_id=self.workflow.id, version_number=11))
            await db.commit()
        await self._save("v12", by="Writer")

        answer = await self._ask()

        self.assertEqual(answer["total_edits"], 11)
        self.assertEqual(answer["last_edit"]["by"], "Writer")
        self.assertIsNone(answer["versions"][-1]["by"])
        self.assertIn("note", answer)

    async def test_chat_tells_a_stranger_nothing(self) -> None:
        answer = await self._ask(by="Stranger")

        self.assertEqual(answer, {"error": "Workflow not found or no access"})

    async def test_deleting_the_workflow_deletes_its_edits(self) -> None:
        await self._save("v2")
        async with self._session() as db:
            await db.execute(delete(Workflow).where(Workflow.id == self.workflow.id))
            await db.commit()
            left = await db.execute(
                select(WorkflowEdit.id).where(WorkflowEdit.workflow_id == self.workflow.id)
            )
        self.assertEqual(left.all(), [])


if __name__ == "__main__":
    unittest.main()
