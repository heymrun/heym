"""Chat renames a dashboard, a page in Heym Work, through the Dashboard tab's own route."""

import unittest
import uuid
from typing import Any
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import ai_assistant, chat_dashboards
from app.api import dashboards as dashboards_api
from app.db.models import Dashboard, DashboardShare
from app.services import mcp_chat_service
from app.services.chat_reply_versions import is_action_tool
from tests.folder_chat_support import FolderChatTestCase

BASE_URL = "https://heym.example"


class RenameDashboardTests(FolderChatTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.audit = patch.object(dashboards_api, "audit").start()
        self.addCleanup(patch.stopall)

    async def _dashboard(self, owner_id: uuid.UUID, share: str | None = None) -> Dashboard:
        row = Dashboard(owner_id=owner_id, name="Vendor overview")
        self.db.add(row)
        await self.db.flush()
        if share:
            self.db.add(
                DashboardShare(dashboard_id=row.id, user_id=self.owner.id, permission=share)
            )
        await self.db.commit()
        return row

    async def _rename(self, dashboard_id: object, name: Any) -> dict[str, Any]:
        # `can_build` is off: a rename needs ownership, not a build turn.
        return await chat_dashboards.call_dashboard_tool(
            self.db,
            self.owner,
            "rename_dashboard",
            {"dashboard_id": str(dashboard_id), "name": name},
            BASE_URL,
            can_build=False,
        )

    async def _name(self, dashboard_id: uuid.UUID) -> str | None:
        async with AsyncSession(self.engine) as db:
            return await db.scalar(select(Dashboard.name).where(Dashboard.id == dashboard_id))

    async def test_the_owner_renames_a_page_and_screens_are_told(self) -> None:
        dashboard = await self._dashboard(self.owner.id)

        result = await self._rename(dashboard.id, "  Suppliers ")

        self.assertEqual(await self._name(dashboard.id), "Suppliers")
        self.assertEqual(result["previous_name"], "Vendor overview")
        self.assertEqual(
            result["dashboard"]["url"], f"{BASE_URL}/?tab=dashboard&dashboard={dashboard.id}"
        )
        self.assertEqual(self.audit.call_args.kwargs["action"], "dashboard.update")
        self.assertEqual(
            chat_dashboards.dashboard_change_events("rename_dashboard", result),
            [
                {
                    "type": "dashboard",
                    "action": "renamed",
                    "dashboard_id": str(dashboard.id),
                    "title": "Suppliers",
                }
            ],
        )
        self.assertEqual(
            chat_dashboards.summarize_dashboard_tool("rename_dashboard", result),
            "Renamed dashboard 'Vendor overview' to 'Suppliers'",
        )

    async def test_someone_it_is_shared_with_cannot_rename_it(self) -> None:
        for permission in ("read", "write"):
            dashboard = await self._dashboard(self.other.id, share=permission)
            result = await self._rename(dashboard.id, "Mine now")
            self.assertEqual(result, {"error": chat_dashboards.RENAME_NEEDS_OWNER_ERROR})
            self.assertEqual(await self._name(dashboard.id), "Vendor overview")
            self.assertEqual(
                chat_dashboards.dashboard_change_events("rename_dashboard", result), []
            )

    async def test_a_dashboard_the_user_cannot_open_is_not_found(self) -> None:
        dashboard = await self._dashboard(self.other.id)
        self.assertEqual(
            await self._rename(dashboard.id, "Mine now"), {"error": "Dashboard not found"}
        )
        self.assertEqual(await self._name(dashboard.id), "Vendor overview")

    async def test_bad_arguments_change_nothing(self) -> None:
        dashboard = await self._dashboard(self.owner.id)
        for name in ("", "   ", None, "x" * 256):
            with self.subTest(name=name):
                self.assertEqual(
                    await self._rename(dashboard.id, name),
                    {"error": chat_dashboards.DASHBOARD_NAME_ERROR},
                )
        self.assertEqual(
            await self._rename("Vendor overview", "A"),
            {"error": chat_dashboards.DASHBOARD_ID_ERROR},
        )
        self.assertEqual(await self._name(dashboard.id), "Vendor overview")


class RenameDashboardRegisteredTests(unittest.TestCase):
    def test_every_chat_surface_has_it_and_the_prompt_names_it(self) -> None:
        tools = {tool["function"]["name"]: tool for tool in ai_assistant.DASHBOARD_CHAT_TOOLS}
        self.assertEqual(
            tools["rename_dashboard"]["function"]["parameters"]["required"],
            ["dashboard_id", "name"],
        )
        self.assertIn("call rename_dashboard ", ai_assistant.DASHBOARD_CHAT_SYSTEM_PROMPT)
        self.assertIn("rename a dashboard", mcp_chat_service.MCP_CHAT_TOOL_DESCRIPTION)
        self.assertTrue(is_action_tool("rename_dashboard"))
        self.assertEqual(
            chat_dashboards.dashboard_tool_label("rename_dashboard"), "Renaming dashboard..."
        )


if __name__ == "__main__":
    unittest.main()
