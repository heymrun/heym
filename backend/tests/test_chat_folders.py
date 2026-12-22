"""Chat tools for workflow folders: list, create, rename, move, and file workflows."""

import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import ai_assistant
from app.api.chat_cleanup import CLEANUP_TOOL_SCHEMAS
from app.api.chat_folders import (
    FOLDER_NOT_FOUND,
    FOLDER_TOOL_NAMES,
    FOLDER_TOOL_SCHEMAS,
    NOTHING_TO_CHANGE,
    WIDGET_WORKFLOW,
    WORKFLOW_NOT_FOUND,
    folder_tool_label,
    summarize_folder_tool,
)
from app.api.folders import get_folder_tree
from app.db.models import Folder, WorkflowShare
from app.services import mcp_chat_service
from app.services.chat_cleanup import cleanup_instructions
from app.services.chat_reply_versions import is_action_tool
from tests.folder_chat_support import FolderChatTestCase


class FolderToolsRegisteredTests(unittest.TestCase):
    def test_every_chat_surface_has_the_folder_tools_and_only_build_turns_delete(self) -> None:
        names = {tool["function"]["name"] for tool in ai_assistant.DASHBOARD_CHAT_TOOLS}
        self.assertLessEqual(FOLDER_TOOL_NAMES, names)
        self.assertNotIn("delete_workflow_folders", names)
        self.assertIn(
            "delete_workflow_folders", {tool["function"]["name"] for tool in CLEANUP_TOOL_SCHEMAS}
        )

    def test_ids_are_plain_strings_and_moving_needs_a_folder_or_null(self) -> None:
        tools = {tool["function"]["name"]: tool["function"] for tool in FOLDER_TOOL_SCHEMAS}
        self.assertNotIn('"format"', json.dumps(FOLDER_TOOL_SCHEMAS))
        move = tools["move_workflows_to_folder"]["parameters"]
        self.assertEqual(set(move["required"]), {"workflow_ids", "folder_id"})
        self.assertEqual(tools["create_workflow_folder"]["parameters"]["required"], ["name"])
        self.assertEqual(tools["update_workflow_folder"]["parameters"]["required"], ["folder_id"])

    def test_only_listing_is_repeated_by_a_regenerated_reply(self) -> None:
        self.assertEqual(
            {name for name in FOLDER_TOOL_NAMES if not is_action_tool(name)},
            {"list_workflow_folders"},
        )

    def test_prompt_and_mcp_description_name_folders(self) -> None:
        prompt = ai_assistant.DASHBOARD_CHAT_SYSTEM_PROMPT
        for name in FOLDER_TOOL_NAMES | {"delete_workflow_folders", "work_drive_folders"}:
            self.assertIn(name, prompt)
        self.assertIn("workflow folders", mcp_chat_service.MCP_CHAT_TOOL_DESCRIPTION)
        self.assertIn("move_workflows_to_folder first", cleanup_instructions(offers=False))

    def test_summaries_and_labels(self) -> None:
        folder = {"name": "Reports", "path": "Finance / Reports"}
        moved = {"moved": [{}, {}], "refused": [], "folder": folder}
        cases = (
            ("list_workflow_folders", {"count": 2}, "2 folder(s) listed"),
            ("create_workflow_folder", {"folder": folder}, "Created folder 'Finance / Reports'"),
            ("update_workflow_folder", {"folder": folder}, "Updated folder 'Finance / Reports'"),
            ("move_workflows_to_folder", moved, "Moved 2 workflow(s) to 'Finance / Reports'"),
            (
                "move_workflows_to_folder",
                {**moved, "folder": None, "refused": [{}]},
                "Moved 2 workflow(s) out of their folders · 1 not moved",
            ),
            ("create_workflow_folder", {"error": "No"}, "Error: No"),
        )
        for name, data, expected in cases:
            with self.subTest(name=name, expected=expected):
                self.assertEqual(summarize_folder_tool(name, data), expected)
                self.assertTrue(folder_tool_label(name).endswith("..."))


class FolderToolTests(FolderChatTestCase):
    async def test_the_list_matches_the_workflows_tab(self) -> None:
        finance = await self.folder("Finance")
        reports = await self.folder("Reports", parent=finance)
        await self.folder("Their folder", owner=self.other)
        weekly = await self.workflow("Weekly", folder=reports)
        digest = await self.shared("Their digest", folder=reports)

        listed = await self.call("list_workflow_folders")

        self.assertEqual(listed["count"], 2)
        self.assertEqual(
            [(f["path"], f["parent_id"], f["workflow_count"]) for f in listed["folders"]],
            [("Finance", None, 0), ("Finance / Reports", str(finance.id), 2)],
        )
        self.assertEqual(
            listed["folders"][1]["workflows"],
            [
                {"id": str(weekly.id), "name": "Weekly"},
                {"id": str(digest.id), "name": "Their digest", "shared_with_user": True},
            ],
        )
        async with AsyncSession(self.engine) as db:
            tab = await get_folder_tree(db=db, current_user=self.owner)
        self.assertEqual(
            {str(item.id) for item in tab[0].children[0].workflows},
            {item["id"] for item in listed["folders"][1]["workflows"]},
        )

    async def test_a_share_that_ended_leaves_the_list(self) -> None:
        reports = await self.folder("Reports")
        digest = await self.shared("Their digest", folder=reports)
        share = (
            await self.db.execute(
                select(WorkflowShare).where(WorkflowShare.workflow_id == digest.id)
            )
        ).scalar_one()
        share.is_explicit_share = False
        await self.db.commit()
        listed = await self.call("list_workflow_folders")
        self.assertEqual(listed["folders"][0]["workflows"], [])

    async def test_create_at_the_top_and_inside(self) -> None:
        top = await self.call("create_workflow_folder", {"name": "  Finance ", "description": "Q4"})
        self.assertTrue(top["created"])
        self.assertEqual(
            (top["folder"]["name"], top["folder"]["path"], top["folder"]["description"]),
            ("Finance", "Finance", "Q4"),
        )
        inner = await self.call(
            "create_workflow_folder", {"name": "Reports", "parent_folder_id": top["folder"]["id"]}
        )
        self.assertEqual(inner["folder"]["path"], "Finance / Reports")
        self.assertEqual([a["action"] for a in self.audits], ["folder.create", "folder.create"])

    async def test_create_answers_an_existing_folder_instead_of_a_second_one(self) -> None:
        finance = await self.folder("Finance")
        again = await self.call("create_workflow_folder", {"name": "finance"})
        self.assertIn("already there", again["error"])
        self.assertEqual(again["existing_folder"]["id"], str(finance.id))
        # The same name in another place is another folder.
        inner = await self.call(
            "create_workflow_folder", {"name": "Finance", "parent_folder_id": str(finance.id)}
        )
        self.assertTrue(inner["created"])

    async def test_rename_keeps_the_place_and_the_workflows(self) -> None:
        finance = await self.folder("Finance")
        reports = await self.folder("Reports", parent=finance)
        weekly = await self.workflow("Weekly", folder=reports)

        renamed = await self.call(
            "update_workflow_folder", {"folder_id": str(reports.id), "name": "Statements"}
        )

        self.assertEqual(renamed["folder"]["path"], "Finance / Statements")
        self.assertEqual(await self.folder_of(weekly), reports.id)

    async def test_move_a_folder_and_back_to_the_top(self) -> None:
        finance, reports = await self.folder("Finance"), await self.folder("Reports")
        args = {"folder_id": str(reports.id)}
        moved = await self.call(
            "update_workflow_folder", {**args, "parent_folder_id": str(finance.id)}
        )
        self.assertEqual(moved["folder"]["path"], "Finance / Reports")

        inside_itself = await self.call(
            "update_workflow_folder",
            {"folder_id": str(finance.id), "parent_folder_id": str(reports.id)},
        )
        self.assertIn("descendant", inside_itself["error"])

        top = await self.call("update_workflow_folder", {**args, "parent_folder_id": None})
        self.assertEqual(top["folder"]["path"], "Reports")

    async def test_a_rename_or_move_never_makes_two_equal_siblings(self) -> None:
        finance, reports = await self.folder("Finance"), await self.folder("Reports")
        await self.folder("Reports", parent=finance)
        for args in ({"name": " FINANCE"}, {"parent_folder_id": str(finance.id)}):
            result = await self.call(
                "update_workflow_folder", {"folder_id": str(reports.id)} | args
            )
            self.assertIn("already there", result["error"])
        same = await self.call(
            "update_workflow_folder", {"folder_id": str(reports.id), "name": "REPORTS"}
        )
        self.assertEqual(same["folder"]["name"], "REPORTS")

    async def test_workflows_move_in_and_out(self) -> None:
        reports = await self.folder("Reports")
        weekly, monthly = await self.workflow("Weekly"), await self.workflow("Monthly")
        ids = [str(weekly.id), str(monthly.id), str(weekly.id)]

        into = await self.call(
            "move_workflows_to_folder", {"workflow_ids": ids, "folder_id": str(reports.id)}
        )

        self.assertEqual([item["name"] for item in into["moved"]], ["Weekly", "Monthly"])
        self.assertEqual(await self.folder_of(weekly), reports.id)
        self.assertEqual(
            (await self.call("list_workflow_folders"))["folders"][0]["workflow_count"], 2
        )

        out = await self.call(
            "move_workflows_to_folder", {"workflow_ids": [str(weekly.id)], "folder_id": None}
        )
        self.assertIsNone(out["folder"])
        self.assertIsNone(await self.folder_of(weekly))
        self.assertEqual(await self.folder_of(monthly), reports.id)

    async def test_filing_a_shared_workflow_changes_nothing_for_its_owner(self) -> None:
        reports, theirs = await self.folder("Reports"), await self.folder("X", owner=self.other)
        digest = await self.shared("Their digest")
        digest.folder_id = theirs.id
        await self.db.commit()

        await self.call(
            "move_workflows_to_folder",
            {"workflow_ids": [str(digest.id)], "folder_id": str(reports.id)},
        )

        self.assertEqual(await self.folder_of(digest), theirs.id)
        listed = await self.call("list_workflow_folders")
        self.assertEqual(listed["folders"][0]["workflows"][0]["name"], "Their digest")

    async def test_what_cannot_move_is_named_and_the_rest_moves(self) -> None:
        reports = await self.folder("Reports")
        weekly = await self.workflow("Weekly")
        widget = await self.workflow("Open cases", kind="dashboard_widget")
        foreign = await self.workflow("Their secret", owner=self.other)
        ids = [str(row.id) for row in (weekly, widget, foreign)]
        args = {"workflow_ids": ids, "folder_id": str(reports.id)}

        result = await self.call("move_workflows_to_folder", args)

        self.assertEqual([item["name"] for item in result["moved"]], ["Weekly"])
        self.assertEqual(
            [item["reason"] for item in result["refused"]], [WIDGET_WORKFLOW, WORKFLOW_NOT_FOUND]
        )
        self.assertNotIn("secret", json.dumps(result))
        nothing = await self.call("move_workflows_to_folder", {**args, "workflow_ids": ids[1:]})
        self.assertIn("No workflow was moved", nothing["error"])

    async def test_other_peoples_folders_are_not_found(self) -> None:
        theirs = await self.folder("Their folder", owner=self.other)
        weekly = await self.workflow("Weekly")
        mine = await self.folder("Mine")
        calls = (
            ("create_workflow_folder", {"name": "A", "parent_folder_id": str(theirs.id)}),
            ("update_workflow_folder", {"folder_id": str(theirs.id), "name": "Taken"}),
            (
                "update_workflow_folder",
                {"folder_id": str(mine.id), "parent_folder_id": str(theirs.id)},
            ),
            (
                "move_workflows_to_folder",
                {"workflow_ids": [str(weekly.id)], "folder_id": str(theirs.id)},
            ),
        )
        for name, args in calls:
            with self.subTest(name=name, args=args):
                self.assertEqual(await self.call(name, args), {"error": FOLDER_NOT_FOUND})
        self.assertEqual(await self.names(Folder), {"Their folder", "Mine"})
        self.assertEqual(self.audits, [])

    async def test_bad_arguments_are_errors_the_model_can_read(self) -> None:
        reports = await self.folder("Reports")
        self.assertEqual(
            await self.call("update_workflow_folder", {"folder_id": str(reports.id)}),
            {"error": NOTHING_TO_CHANGE},
        )
        for name, args, part in (
            ("create_workflow_folder", {"name": "   "}, "name"),
            ("create_workflow_folder", {"name": "x" * 256}, "name"),
            ("update_workflow_folder", {"folder_id": "Reports", "name": "A"}, "folder_id"),
            ("move_workflows_to_folder", {"workflow_ids": [str(uuid.uuid4())]}, "folder_id"),
            ("move_workflows_to_folder", {"workflow_ids": [], "folder_id": None}, "workflow_ids"),
        ):
            with self.subTest(name=name, args=args):
                self.assertTrue((await self.call(name, args))["error"].startswith(part))


class FolderToolDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_stream_runs_a_folder_tool_and_shows_its_step(self) -> None:
        user = SimpleNamespace(id=uuid.uuid4())
        tool_call = MagicMock()
        tool_call.id = "folder-call"
        tool_call.function.name = "create_workflow_folder"
        tool_call.function.arguments = '{"name": "Finance"}'
        usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            MagicMock(
                choices=[MagicMock(message=MagicMock(content=None, tool_calls=[tool_call]))],
                usage=usage,
            ),
            MagicMock(
                choices=[MagicMock(message=MagicMock(content="Created.", tool_calls=None))],
                usage=usage,
            ),
        ]
        db = AsyncMock()
        with (
            patch.object(ai_assistant, "record_run_history"),
            patch.object(
                ai_assistant,
                "call_folder_tool",
                AsyncMock(return_value={"created": True, "folder": {"path": "Finance"}}),
            ) as call_tool,
        ):
            chunks = [
                chunk
                async for chunk in ai_assistant.stream_dashboard_chat(
                    client,
                    "gpt-4o-mini",
                    "system",
                    [{"role": "user", "content": "make a Finance folder"}],
                    db,
                    user,
                    "OpenAI",
                    "https://heym.example",
                )
            ]
        call_tool.assert_awaited_once_with(db, user, "create_workflow_folder", {"name": "Finance"})
        joined = "".join(chunks)
        self.assertIn("Creating folder...", joined)
        self.assertIn("Created folder 'Finance'", joined)


if __name__ == "__main__":
    unittest.main()
