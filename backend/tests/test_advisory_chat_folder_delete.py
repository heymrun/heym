"""Chat deletes a folder with workflows only after its owner agreed to exactly those workflows.

A folder takes its workflows with it, so the negative cases are the point: a turn never asks and
deletes, contents that changed after the question are asked about again, and nothing that belongs
to someone else, or that was moved out first, goes with the folder.
"""

import json
import unittest
import uuid
from datetime import datetime, timezone
from typing import Any
from unittest.mock import patch

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import chat_build, chat_cleanup
from app.api.chat_cleanup import (
    FOLDER_CHANGED,
    FOLDER_FOREIGN_WORKFLOW,
    FOLDER_NOT_FOUND,
    FOLDER_TURN_TARGET,
    FOLDER_WIDGET_WORKFLOW,
    NOT_ASKED,
    OFFERS_OFF,
)
from app.config import settings
from app.db.models import (
    ActiveWorkflowExecution,
    Dashboard,
    DashboardWidget,
    Folder,
    Workflow,
    WorkflowShare,
)
from app.services.chat_build_mode import BuildRequest
from app.services.chat_cleanup import AskedReply
from app.services.chat_reply_versions import taken_actions
from tests.folder_chat_support import FolderChatTestCase

TOOL = "delete_workflow_folders"


class ChatFolderDeleteTests(FolderChatTestCase):
    async def _ask(
        self, *folders: Folder, turn: chat_build.ChatBuildSession | None = None, **args: Any
    ) -> tuple[AskedReply, dict[str, Any]]:
        """One turn that asks, read back the way the next turn reads the stored reply."""
        turn = turn or self.turn()
        call_args = {"folder_ids": [str(folder.id) for folder in folders], **args}
        outcome = await turn.call(TOOL, call_args)
        reply = "Done." + await turn.closing_question("Done.")
        call = {"name": TOOL, "args": turn.display_args(TOOL, call_args), "status": outcome.status}
        return AskedReply.of(reply, [call]), json.loads(outcome.result)

    async def _confirm(
        self, asked: AskedReply, *folders: Folder, **turn: Any
    ) -> chat_cleanup.BuildToolOutcome:
        return await self.turn(asked=asked, **turn).call(
            TOOL, {"folder_ids": [str(folder.id) for folder in folders], "confirmed": True}
        )

    async def test_a_folder_with_workflows_is_asked_about_and_then_deleted_with_them(self) -> None:
        reports = await self.folder("Reports")
        old = await self.folder("Old", parent=reports)
        await self.workflow("Weekly", folder=reports)
        await self.workflow("Monthly", folder=old)
        await self.workflow("Unfiled")

        asked, first = await self._ask(reports)

        self.assertEqual(first["status"], "pending")
        self.assertEqual(
            asked.options[TOOL][0],
            "Reports · deletes 2 workflows: Weekly, Monthly · 1 folder inside",
        )
        self.assertEqual(await self.names(Workflow), {"Weekly", "Monthly", "Unfiled"})
        self.assertEqual(self.audits, [])

        outcome = await self._confirm(asked, reports)

        self.assertEqual(outcome.status, "success")
        self.assertEqual(outcome.summary, 'Deleted "Reports"')
        self.assertEqual(
            json.loads(outcome.result)["deleted"][0]["workflows_deleted"], ["Weekly", "Monthly"]
        )
        self.assertEqual(await self.names(Workflow), {"Unfiled"})
        self.assertEqual(await self.names(Folder), set())
        self.assertEqual(
            [(a["action"], a["target_name"]) for a in self.audits],
            [
                ("workflow.delete", "Weekly"),
                ("workflow.delete", "Monthly"),
                ("folder.delete", "Reports"),
            ],
        )

    async def test_an_empty_folder_the_user_asked_to_delete_goes_right_away(self) -> None:
        empty = await self.folder("Empty")
        await self.folder("Also empty", parent=empty)
        turn = self.turn()

        outcome = await turn.call(TOOL, {"folder_ids": [str(empty.id)]})

        self.assertEqual(outcome.status, "success")
        self.assertEqual(await turn.closing_question("Done."), "")
        self.assertEqual(await self.names(Folder), set())

    async def test_an_empty_folder_the_model_suggests_is_asked_about(self) -> None:
        empty = await self.folder("Empty")
        for args in ({"suggested": True}, {"suggested": True, "confirmed": True}):
            _, result = await self._ask(empty, **args)
            self.assertEqual(result["status"], "pending")
        self.assertEqual(await self.names(Folder), {"Empty"})

        refused = await self.turn(offer=False).call(
            TOOL, {"folder_ids": [str(empty.id)], "suggested": True}
        )
        self.assertIn(OFFERS_OFF, refused.result)

        asked, _ = await self._ask(empty, suggested=True)
        self.assertEqual((await self._confirm(asked, empty)).status, "success")

    async def test_a_turn_cannot_ask_and_delete(self) -> None:
        reports = await self.folder("Reports")
        await self.workflow("Weekly", folder=reports)
        args = {"folder_ids": [str(reports.id)]}
        turn = self.turn()
        for call in ({**args, "confirmed": True}, args, {**args, "confirmed": True}):
            self.assertEqual(turn.step_label(TOOL, call), "Folder deletion...")
            self.assertEqual((await turn.call(TOOL, call)).status, "pending")
        self.assertEqual(await self.names(Workflow), {"Weekly"})

    async def test_a_call_with_one_full_folder_deletes_none_of_them_yet(self) -> None:
        full, empty = await self.folder("Full"), await self.folder("Empty")
        await self.workflow("Weekly", folder=full)

        asked, first = await self._ask(full, empty)

        self.assertEqual([item["name"] for item in first["items"]], ["Full", "Empty"])
        self.assertEqual(await self.names(Folder), {"Full", "Empty"})
        self.assertEqual((await self._confirm(asked, empty)).status, "success")
        self.assertEqual(await self.names(Folder), {"Full"})

    async def test_changed_contents_are_asked_about_again(self) -> None:
        reports = await self.folder("Reports")
        weekly = await self.workflow("Weekly", folder=reports)

        async def add() -> None:
            await self.workflow("Added later", folder=reports)

        async def rename_workflow() -> None:
            weekly.name = "Payroll"
            await self.db.commit()

        async def rename_folder() -> None:
            reports.name = "Finance"
            await self.db.commit()

        async def add_folder() -> None:
            await self.folder("New", parent=reports)

        async def file_shared() -> None:
            await self.shared("Their digest", folder=reports)

        for change in (add, rename_workflow, rename_folder, add_folder, file_shared):
            with self.subTest(change=change.__name__):
                asked, _ = await self._ask(reports)
                await change()
                self.assertEqual((await self._confirm(asked, reports)).status, "pending")
        self.assertEqual(await self.names(Workflow), {"Payroll", "Added later", "Their digest"})

    async def test_a_folder_the_user_did_not_choose_stays(self) -> None:
        reports, finance = await self.folder("Reports"), await self.folder("Finance")
        await self.workflow("Weekly", folder=reports)
        await self.workflow("Invoices", folder=finance)
        asked, _ = await self._ask(reports)

        outcome = await self._confirm(asked, reports, finance)

        result = json.loads(outcome.result)
        self.assertEqual([item["name"] for item in result["deleted"]], ["Reports"])
        self.assertEqual([item["reason"] for item in result["refused"]], [NOT_ASKED])
        self.assertEqual(await self.names(Workflow), {"Invoices"})

    async def test_other_peoples_folders_are_not_found_not_even_for_administrators(self) -> None:
        theirs = await self.folder("Their folder", owner=self.other)
        await self.workflow("Their report", owner=self.other, folder=theirs)
        with patch.object(settings, "admin_emails", self.owner.email):
            outcome = await self.turn().call(TOOL, {"folder_ids": [str(theirs.id), "nonsense"]})
        self.assertEqual(outcome.status, "error")
        self.assertEqual(
            {item["reason"] for item in json.loads(outcome.result)["refused"]}, {FOLDER_NOT_FOUND}
        )
        self.assertNotIn("Their", outcome.result)

        # Another member of a shared conversation answers the owner's question.
        mine = await self.folder("Mine")
        await self.workflow("Weekly", folder=mine)
        asked, _ = await self._ask(mine)
        self.assertEqual((await self._confirm(asked, mine, user=self.other)).status, "error")
        self.assertEqual(await self.names(Workflow), {"Their report", "Weekly"})

    async def test_shared_workflows_stay_and_are_named_in_the_question(self) -> None:
        reports = await self.folder("Reports")
        digest = await self.shared("Their digest", folder=reports)

        asked, _ = await self._ask(reports)

        self.assertEqual(
            asked.options[TOOL][0],
            "Reports · deletes no workflow · shared workflows stay: Their digest",
        )
        self.assertEqual((await self._confirm(asked, reports)).status, "success")
        self.assertEqual(await self.names(Workflow), {"Their digest"})
        async with AsyncSession(self.engine) as db:
            share = (
                await db.execute(
                    select(WorkflowShare).where(WorkflowShare.workflow_id == digest.id)
                )
            ).scalar_one()
        self.assertIsNone(share.folder_id)

    async def test_a_workflow_moved_out_in_the_same_turn_survives(self) -> None:
        """The turn's session has the folder's old list loaded, and a delete cascades over it."""
        reports = await self.folder("Reports")
        weekly = await self.workflow("Weekly", folder=reports)
        await self.db.refresh(reports, ["workflows", "children"])
        self.assertEqual([workflow.name for workflow in reports.workflows], ["Weekly"])

        moved = await self.call(
            "move_workflows_to_folder", {"workflow_ids": [str(weekly.id)], "folder_id": None}
        )
        self.assertEqual([item["name"] for item in moved["moved"]], ["Weekly"])
        outcome = await self.turn().call(TOOL, {"folder_ids": [str(reports.id)]})

        self.assertEqual(outcome.status, "success")
        self.assertEqual(await self.names(Workflow), {"Weekly"})
        self.assertEqual(await self.names(Folder), set())

    async def test_a_workflow_filed_during_the_deletion_keeps_the_folder(self) -> None:
        reports = await self.folder("Reports")
        await self.workflow("Weekly", folder=reports)
        late = await self.workflow("Late")
        asked, _ = await self._ask(reports)
        delete_workflow = chat_cleanup.delete_workflow

        async def delete_while_another_window_files_one(*args: Any, **kwargs: Any) -> None:
            await delete_workflow(*args, **kwargs)
            async with AsyncSession(self.engine) as db:
                await db.execute(
                    update(Workflow).where(Workflow.id == late.id).values(folder_id=reports.id)
                )
                await db.commit()

        with patch.object(chat_cleanup, "delete_workflow", delete_while_another_window_files_one):
            outcome = await self._confirm(asked, reports)

        self.assertEqual(outcome.status, "error")
        reason = json.loads(outcome.result)["refused"][0]["reason"]
        self.assertIn("Weekly were deleted", reason)
        self.assertIn(FOLDER_CHANGED, reason)
        self.assertEqual(await self.names(Workflow), {"Late"})
        self.assertEqual(await self.names(Folder), {"Reports"})
        # The turn goes on with the same session and user.
        self.assertEqual((await self.call("list_workflow_folders"))["count"], 1)

    async def test_an_unfinished_run_keeps_the_whole_folder(self) -> None:
        reports = await self.folder("Reports")
        await self.workflow("Daily", folder=reports)
        busy = await self.workflow("Weekly", folder=reports)
        self.db.add(
            ActiveWorkflowExecution(
                execution_id=uuid.uuid4(),
                workflow_id=busy.id,
                worker_id="test",
                started_at=datetime.now(timezone.utc),
                heartbeat_at=datetime.now(timezone.utc),
            )
        )
        await self.db.commit()
        asked, _ = await self._ask(reports)

        outcome = await self._confirm(asked, reports)

        self.assertIn("Nothing was deleted", outcome.result)
        self.assertEqual(await self.names(Workflow), {"Daily", "Weekly"})
        self.assertEqual(self.audits, [])

    async def test_folders_chat_must_not_delete_are_refused_before_any_question(self) -> None:
        widget, target = await self.folder("Widget"), await self.folder("Target")
        big, foreign = await self.folder("Big"), await self.folder("Foreign")
        await self.workflow("Open cases", folder=widget, kind="dashboard_widget")
        built = await self.workflow("Being built", folder=target)
        await self.workflow("Not theirs to lose", folder=foreign, owner=self.other)
        for index in range(chat_cleanup.MAX_FOLDER_WORKFLOWS + 1):
            await self.workflow(f"W{index}", folder=big)
        turn = self.turn(request=BuildRequest(target_workflow_id=built.id))

        outcome = await turn.call(
            TOOL, {"folder_ids": [str(row.id) for row in (widget, target, big, foreign)]}
        )

        self.assertEqual(outcome.status, "error")
        reasons = {i["name"]: i["reason"] for i in json.loads(outcome.result)["refused"]}
        self.assertEqual(reasons["Widget"], FOLDER_WIDGET_WORKFLOW)
        self.assertEqual(reasons["Target"], FOLDER_TURN_TARGET)
        self.assertEqual(reasons["Foreign"], FOLDER_FOREIGN_WORKFLOW)
        self.assertIn("holds 21 workflows", reasons["Big"])
        self.assertEqual(await turn.closing_question("Done."), "")
        self.assertEqual(len(await self.names(Folder)), 4)

    async def test_a_folder_inside_another_chosen_one_is_part_of_it(self) -> None:
        reports = await self.folder("Reports")
        old = await self.folder("Old", parent=reports)
        await self.workflow("Monthly", folder=old)

        asked, first = await self._ask(old, reports)
        self.assertEqual([item["name"] for item in first["items"]], ["Reports"])
        # Agreeing to the outer folder's text says nothing about deleting only the inner one.
        self.assertEqual((await self._confirm(asked, old)).status, "pending")

        self.assertEqual((await self._confirm(asked, old, reports)).status, "success")
        self.assertEqual(await self.names(Folder), set())

    async def test_the_question_says_where_the_workflows_are_used(self) -> None:
        reports = await self.folder("Reports")
        weekly = await self.workflow("Weekly", folder=reports)
        call = {"id": "x", "type": "execute", "data": {"executeWorkflowId": str(weekly.id)}}
        await self.workflow("Inside caller", folder=reports, nodes=[call])
        await self.workflow("Daily digest", nodes=[call])
        await self.workflow("Their secret digest", owner=self.other, nodes=[call])
        dashboard = Dashboard(owner_id=self.owner.id, name="Sales")
        self.db.add(dashboard)
        await self.db.flush()
        self.db.add(
            DashboardWidget(
                dashboard_id=dashboard.id, workflow_id=weekly.id, title="W", chart_type="fileRun"
            )
        )
        await self.db.commit()

        asked, _ = await self._ask(reports)

        self.assertEqual(
            asked.options[TOOL][0],
            "Reports · deletes 2 workflows: Inside caller, Weekly · "
            "used by Daily digest, dashboard Sales",
        )

    async def test_the_prompt_names_a_waiting_folder_only_while_it_is_unchanged(self) -> None:
        reports = await self.folder("Reports")
        await self.workflow("Weekly", folder=reports)
        asked, _ = await self._ask(reports)

        block = await self.turn(asked=asked).context_block()
        self.assertIn(f'- {TOOL}: "Reports" (id {reports.id})', block)

        await self.workflow("Added later", folder=reports)
        self.assertNotIn(TOOL, await self.turn(asked=asked).context_block())

    async def test_deleting_the_workflow_being_built_resets_the_build(self) -> None:
        reports = await self.folder("Reports")
        weekly = await self.workflow("Weekly", folder=reports)
        asked, _ = await self._ask(reports)
        turn = self.turn(asked=asked)
        turn.progress.record_save(weekly.id)

        await turn.call(TOOL, {"folder_ids": [str(reports.id)], "confirmed": True})

        self.assertIsNone(turn.progress.workflow_id)

    async def test_names_survive_the_round_trip_through_the_stored_reply(self) -> None:
        reports = await self.folder('Report "Zürich" ``` · v2\\')
        await self.workflow("a, b · c `x`", folder=reports)
        asked, _ = await self._ask(reports)
        self.assertEqual((await self._confirm(asked, reports)).status, "success")

    async def test_two_folders_that_read_the_same_show_their_ids(self) -> None:
        outer = await self.folder("Outer")
        first, second = await self.folder("Drafts"), await self.folder("Drafts", parent=outer)
        for folder in (first, second):
            await self.workflow("Weekly", folder=folder)
        asked, _ = await self._ask(first, second)
        self.assertIn(f"id {str(first.id)[:8]}", asked.options[TOOL][0])
        self.assertEqual((await self._confirm(asked, second)).status, "success")
        self.assertEqual(await self.names(Folder), {"Outer", "Drafts"})

    def test_a_question_is_not_an_action_and_a_deletion_is(self) -> None:
        asked = {"name": TOOL, "status": "pending", "label": "Folder deletion..."}
        done = {"name": TOOL, "status": "success", "label": "Folder deletion..."}
        self.assertEqual(taken_actions([[asked]]), [])
        self.assertEqual(taken_actions([[done]]), ["Folder deletion"])


if __name__ == "__main__":
    unittest.main()
