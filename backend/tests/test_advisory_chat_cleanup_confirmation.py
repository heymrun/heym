"""Chat deletes a workflow or Drive file only after its owner was asked, on a real PostgreSQL.

The negative cases are the point: a turn can never ask and delete, a confirmation never covers an
item the user did not see, and nobody deletes what they do not own, administrators included.
"""

import json
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import chat_build
from app.api import files as files_api
from app.api import workflows as workflows_api
from app.api.chat_cleanup import NOT_ASKED, NOT_FOUND, TURN_TARGET, WIDGET_WORKFLOW
from app.config import settings
from app.db.models import (
    ActiveWorkflowExecution,
    GeneratedFile,
    User,
    Workflow,
)
from app.services.chat_build_mode import BuildRequest
from app.services.chat_cleanup import AskedReply
from app.services.credential_catalog import CredentialPromptMode
from app.services.file_origin import CHAT_CONVERSATION_KEY, SESSION_KEY

NODES = [
    {"id": "start", "type": "textInput", "position": {"x": 0, "y": 0}, "data": {"label": "start"}}
]


class ChatCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.storage = tempfile.TemporaryDirectory()
        self.conversation_id = uuid.uuid4()
        self.db = AsyncSession(self.engine, expire_on_commit=False)
        self.owner = User(email=f"o-{uuid.uuid4()}@example.com", hashed_password="x", name="Owner")
        self.other = User(email=f"p-{uuid.uuid4()}@example.com", hashed_password="x", name="Other")
        self.db.add_all([self.owner, self.other])
        await self.db.flush()
        self.keep = self._workflow("Weekly report")
        self.copy = self._workflow("Weekly report (test)")
        self.foreign = self._workflow("Their report", owner=self.other)
        await self.db.commit()
        self.owner_ids = [self.owner.id, self.other.id]
        self.audits: list[dict[str, Any]] = []
        self.patches = [
            patch.object(settings, "file_storage_dir", self.storage.name),
            patch.object(workflows_api, "publish_event"),
            patch.object(workflows_api, "audit", lambda **kw: self.audits.append(kw)),
            patch.object(files_api, "audit", lambda **kw: self.audits.append(kw)),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self) -> None:
        for p in self.patches:
            p.stop()
        await self.db.rollback()
        owners = self.owner_ids
        await self.db.execute(delete(GeneratedFile).where(GeneratedFile.owner_id.in_(owners)))
        await self.db.execute(
            delete(ActiveWorkflowExecution).where(
                ActiveWorkflowExecution.workflow_id.in_(
                    select(Workflow.id).where(Workflow.owner_id.in_(owners))
                )
            )
        )
        await self.db.execute(delete(Workflow).where(Workflow.owner_id.in_(owners)))
        await self.db.execute(delete(User).where(User.id.in_(owners)))
        await self.db.commit()
        await self.db.close()
        await self.engine.dispose()
        self.storage.cleanup()

    def _workflow(self, name: str, *, owner: User | None = None, **values: Any) -> Workflow:
        workflow = Workflow(
            id=uuid.uuid4(),
            name=name,
            owner_id=(owner or self.owner).id,
            nodes=values.pop("nodes", NODES),
            edges=[],
            **values,
        )
        self.db.add(workflow)
        return workflow

    async def _file(
        self, name: str, *, owner: User | None = None, **metadata: str
    ) -> GeneratedFile:
        file_id, owner_id = uuid.uuid4(), (owner or self.owner).id
        path = Path(self.storage.name) / str(owner_id) / str(file_id) / name
        path.parent.mkdir(parents=True)
        path.write_text("x")
        row = GeneratedFile(
            id=file_id,
            owner_id=owner_id,
            filename=name,
            storage_path=f"{owner_id}/{file_id}/{name}",
            mime_type="text/plain",
            size_bytes=1,
            metadata_json=metadata,
        )
        self.db.add(row)
        await self.db.commit()
        return row

    def _turn(
        self,
        *,
        user: User | None = None,
        asked: AskedReply | None = None,
        request: BuildRequest | None = None,
        saved: list[str] | None = None,
        offer: bool = True,
    ) -> chat_build.ChatBuildSession:
        user = user or self.owner
        return chat_build.ChatBuildSession(
            db=self.db,
            user=user,
            request=request or BuildRequest(),
            selected_credential=SimpleNamespace(id=uuid.uuid4(), owner_id=user.id, type="openai"),
            model="gpt-5.5",
            credential_mode=CredentialPromptMode.ASK_AND_CREATE,
            public_base_url="http://localhost",
            cancel_event=None,
            llm_session_id=str(self.conversation_id),
            conversation_id=self.conversation_id,
            asked=asked,
            saved_workflow_ids=saved or [],
            offer_cleanup=offer,
        )

    async def _ask(
        self, name: str, args: dict[str, Any], turn: chat_build.ChatBuildSession | None = None
    ) -> tuple[AskedReply, dict[str, Any]]:
        """One turn that asks, read back the way the next turn reads the stored reply."""
        turn = turn or self._turn()
        outcome = await turn.call(name, args)
        reply = "Done." + await turn.closing_question("Done.")
        call = {"name": name, "args": turn.display_args(name, args), "status": outcome.status}
        return AskedReply.of(reply, [call]), json.loads(outcome.result)

    async def _names(self) -> set[str]:
        rows = await self.db.execute(
            select(Workflow.name).where(Workflow.owner_id.in_(self.owner_ids))
        )
        return set(rows.scalars())

    async def test_ask_first_then_delete_only_what_the_user_chose(self) -> None:
        second = self._workflow("Weekly report (old)")
        await self.db.commit()
        asked, first = await self._ask(
            "delete_workflows", {"workflow_ids": [str(self.copy.id), str(second.id)]}
        )
        self.assertEqual(first["status"], "pending")
        self.assertIn("Weekly report (test)", await self._names())

        outcome = await self._turn(asked=asked).call(
            "delete_workflows", {"workflow_ids": [str(self.copy.id)], "confirmed": True}
        )

        self.assertEqual(outcome.status, "success")
        self.assertEqual(outcome.summary, 'Deleted "Weekly report (test)"')
        self.assertEqual(
            await self._names(), {"Weekly report", "Weekly report (old)", "Their report"}
        )
        self.assertEqual(
            [(a["action"], a["target_name"]) for a in self.audits],
            [("workflow.delete", "Weekly report (test)")],
        )

    async def test_a_turn_cannot_ask_and_delete(self) -> None:
        args = {"workflow_ids": [str(self.copy.id)]}
        turn = self._turn()
        for call in (args, {**args, "confirmed": True}, {**args, "confirmed": True}):
            outcome = await turn.call("delete_workflows", call)
            self.assertEqual(outcome.status, "pending")
        self.assertIn("Weekly report (test)", await self._names())

    async def test_confirmed_first_only_asks(self) -> None:
        for args in (
            {"workflow_ids": [str(self.copy.id)], "confirmed": True},
            {"workflow_ids": [str(self.copy.id)], "confirmed": True, "suggested": True},
        ):
            turn = self._turn()
            self.assertEqual(
                turn.step_label("delete_workflows", args), "Checking workflows to delete..."
            )
            outcome = await turn.call("delete_workflows", args)
            self.assertEqual(outcome.status, "pending")
        self.assertIn("Weekly report (test)", await self._names())

    async def test_an_item_the_user_did_not_see_stays(self) -> None:
        asked, _ = await self._ask("delete_workflows", {"workflow_ids": [str(self.copy.id)]})

        outcome = await self._turn(asked=asked).call(
            "delete_workflows",
            {"workflow_ids": [str(self.copy.id), str(self.keep.id)], "confirmed": True},
        )

        result = json.loads(outcome.result)
        self.assertEqual([item["name"] for item in result["deleted"]], ["Weekly report (test)"])
        self.assertEqual([item["reason"] for item in result["refused"]], [NOT_ASKED])
        self.assertIn("Weekly report", await self._names())

    async def test_a_workflow_renamed_after_the_question_is_asked_about_again(self) -> None:
        asked, _ = await self._ask("delete_workflows", {"workflow_ids": [str(self.copy.id)]})
        self.copy.name = "Invoices"
        await self.db.commit()

        outcome = await self._turn(asked=asked).call(
            "delete_workflows", {"workflow_ids": [str(self.copy.id)], "confirmed": True}
        )

        self.assertEqual(outcome.status, "pending")
        self.assertIn("Invoices", await self._names())

    async def test_only_the_owner_deletes(self) -> None:
        asked, _ = await self._ask("delete_workflows", {"workflow_ids": [str(self.copy.id)]})
        args = {"workflow_ids": [str(self.copy.id)], "confirmed": True}
        # Another member of a shared conversation answers the question.
        outcome = await self._turn(user=self.other, asked=asked).call("delete_workflows", args)
        self.assertEqual(json.loads(outcome.result)["refused"][0]["reason"], NOT_FOUND)
        # An administrator can open every workflow, and still deletes none of them here.
        with patch.object(settings, "admin_emails", self.owner.email):
            outcome = await self._turn().call(
                "delete_workflows", {"workflow_ids": [str(self.foreign.id)]}
            )
        self.assertEqual(json.loads(outcome.result)["refused"][0]["reason"], NOT_FOUND)
        self.assertNotIn("Their report", outcome.result)
        self.assertEqual(len(await self._names()), 3)

    async def test_widget_workflows_and_the_turns_target_are_refused(self) -> None:
        widget = self._workflow("Open cases", kind="dashboard_widget")
        await self.db.commit()
        turn = self._turn(request=BuildRequest(target_workflow_id=self.keep.id))

        outcome = await turn.call(
            "delete_workflows", {"workflow_ids": [str(widget.id), str(self.keep.id)]}
        )

        self.assertEqual(outcome.status, "error")
        self.assertEqual(
            {item["reason"] for item in json.loads(outcome.result)["refused"]},
            {WIDGET_WORKFLOW, TURN_TARGET},
        )

    async def test_an_unfinished_run_keeps_its_workflow_and_the_rest_is_deleted(self) -> None:
        self.db.add(
            ActiveWorkflowExecution(
                execution_id=uuid.uuid4(),
                workflow_id=self.keep.id,
                worker_id="test",
                started_at=datetime.now(timezone.utc),
                heartbeat_at=datetime.now(timezone.utc),
            )
        )
        await self.db.commit()
        ids = [str(self.keep.id), str(self.copy.id)]
        asked, first = await self._ask("delete_workflows", {"workflow_ids": ids})
        self.assertIn("a run is not finished", first["items"][0]["details"])

        outcome = await self._turn(asked=asked).call(
            "delete_workflows", {"workflow_ids": ids, "confirmed": True}
        )

        result = json.loads(outcome.result)
        self.assertEqual([item["name"] for item in result["deleted"]], ["Weekly report (test)"])
        self.assertIn("unfinished runs", result["refused"][0]["reason"])

    async def test_the_question_says_where_a_workflow_is_used(self) -> None:
        call = {"id": "x", "type": "execute", "data": {"executeWorkflowId": str(self.copy.id)}}
        self._workflow("Daily digest", nodes=[call])
        self._workflow("Their secret digest", owner=self.other, nodes=[call])
        self._workflow("Alarm", error_workflow_id=self.copy.id)
        await self.db.commit()

        _, first = await self._ask("delete_workflows", {"workflow_ids": [str(self.copy.id)]})

        self.assertIn("used by Daily digest, Alarm", first["items"][0]["details"])
        self.assertNotIn("secret", json.dumps(first))

    async def test_drive_files_follow_the_same_rules(self) -> None:
        mine = await self._file("draft.txt")
        theirs = await self._file("theirs.txt", owner=self.other)
        ids = [str(mine.id), str(theirs.id)]
        asked, first = await self._ask("delete_drive_files", {"file_ids": ids})
        self.assertEqual([item["name"] for item in first["items"]], ["draft.txt"])
        self.assertEqual(first["refused"], [{"id": str(theirs.id), "reason": NOT_FOUND}])
        path = Path(self.storage.name) / mine.storage_path
        self.assertTrue(path.exists())

        outcome = await self._turn(asked=asked).call(
            "delete_drive_files", {"file_ids": ids, "confirmed": True}
        )

        self.assertEqual(outcome.summary, 'Deleted "draft.txt" · 1 not deleted')
        self.assertFalse(path.exists())
        self.assertEqual([a["action"] for a in self.audits], ["drive.delete"])

    async def test_the_question_gives_way_to_another_one_and_to_waiting_messages(self) -> None:
        args = {"workflow_ids": [str(self.copy.id)], "suggested": True}
        turn = self._turn()
        await turn.call("delete_workflows", args)
        self.assertEqual(await turn.closing_question("Hm.\n```heym-clarify\n{}\n```"), "")
        self.assertIn("heym-clarify", await turn.closing_question("Done."))
        with patch.object(turn.cleanup, "_messages_wait", return_value=True):
            self.assertEqual(await turn.closing_question("Done."), "")
            # A deletion the user asked for is still confirmed.
            await turn.call("delete_workflows", {**args, "suggested": False})
            self.assertIn("heym-clarify", await turn.closing_question("Done."))
        self.assertFalse(await turn.cleanup._messages_wait())

    async def test_a2a_and_node_turns_never_offer_but_still_delete_on_request(self) -> None:
        turn = self._turn(offer=False)
        args = {"workflow_ids": [str(self.copy.id)]}
        refused = await turn.call("delete_workflows", {**args, "suggested": True})
        self.assertEqual(refused.status, "error")
        self.assertEqual(await turn.closing_question("Done."), "")
        self.assertEqual((await turn.call("delete_workflows", args)).status, "pending")

    async def test_the_prompt_lists_what_the_conversation_made_and_asked(self) -> None:
        conversation = str(self.conversation_id)
        await self._file("report.pdf", **{CHAT_CONVERSATION_KEY: conversation})
        await self._file("run-output.csv", **{SESSION_KEY: conversation})
        await self._file("unrelated.csv", **{SESSION_KEY: str(uuid.uuid4())})
        asked, _ = await self._ask("delete_workflows", {"workflow_ids": [str(self.copy.id)]})
        saved = [str(self.copy.id), str(self.foreign.id), str(uuid.uuid4())]

        block = await self._turn(asked=asked, saved=saved).context_block()

        made, waiting = block.split("## Waiting for the user's answer")
        for shown in ("Weekly report (test)", "report.pdf", "run-output.csv"):
            self.assertIn(shown, made)
        self.assertNotIn("unrelated.csv", made)
        self.assertNotIn("Their report", made)
        self.assertIn(f"(id {self.copy.id})", waiting)

    async def test_deleting_the_workflow_being_built_resets_the_build(self) -> None:
        asked, _ = await self._ask("delete_workflows", {"workflow_ids": [str(self.copy.id)]})
        turn = self._turn(asked=asked)
        turn.progress.record_save(self.copy.id)

        await turn.call(
            "delete_workflows", {"workflow_ids": [str(self.copy.id)], "confirmed": True}
        )

        self.assertIsNone(turn.progress.workflow_id)
        self.assertIn("no workflow to finish", (await turn.call("finish", {})).result)

    async def test_names_survive_the_round_trip_through_the_stored_reply(self) -> None:
        self.copy.name = 'Rapor "İstanbul" ``` · v2\\'
        await self.db.commit()
        asked, _ = await self._ask("delete_workflows", {"workflow_ids": [str(self.copy.id)]})
        outcome = await self._turn(asked=asked).call(
            "delete_workflows", {"workflow_ids": [str(self.copy.id)], "confirmed": True}
        )
        self.assertEqual(outcome.status, "success")


if __name__ == "__main__":
    unittest.main()
