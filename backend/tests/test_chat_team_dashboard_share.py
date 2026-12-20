"""A dashboard made in a team's conversation starts shared with that team, to view only."""

import unittest
import uuid

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.chat_dashboards import CREATE_DASHBOARD_TOOL, call_dashboard_tool
from app.config import settings
from app.db.models import Dashboard, DashboardTeamShare, Team, TeamMember, User
from app.services.dashboard_access import shared_dashboard_permissions

BASE_URL = "https://heym.example"


class TeamDashboardShareTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.db = AsyncSession(self.engine, expire_on_commit=False)
        self.maker, self.teammate, self.outsider = (
            User(email=f"{name}-{uuid.uuid4()}@example.com", hashed_password="x", name=name)
            for name in ("Maker", "Teammate", "Outsider")
        )
        self.users = (self.maker, self.teammate, self.outsider)
        self.db.add_all(self.users)
        await self.db.flush()
        self.team = Team(name="Sales", creator_id=self.teammate.id)
        self.db.add(self.team)
        await self.db.flush()
        self.db.add_all(
            TeamMember(team_id=self.team.id, user_id=user.id)
            for user in (self.maker, self.teammate)
        )
        await self.db.commit()

    async def asyncTearDown(self) -> None:
        ids = [user.id for user in self.users]
        await self.db.execute(delete(Dashboard).where(Dashboard.owner_id.in_(ids)))
        await self.db.delete(self.team)
        for user in self.users:
            await self.db.delete(user)
        await self.db.commit()
        await self.db.close()
        await self.engine.dispose()

    async def _create(self, user: User, team_id: uuid.UUID | None) -> dict:
        return await call_dashboard_tool(
            self.db,
            user,
            CREATE_DASHBOARD_TOOL,
            {"name": "Pipeline"},
            BASE_URL,
            can_build=True,
            team_id=team_id,
        )

    async def _shares(self, result: dict) -> list[tuple[uuid.UUID, str]]:
        rows = await self.db.execute(
            select(DashboardTeamShare.team_id, DashboardTeamShare.permission).where(
                DashboardTeamShare.dashboard_id == uuid.UUID(result["dashboard"]["id"])
            )
        )
        return [(row.team_id, row.permission) for row in rows]

    async def test_the_conversations_team_can_view_it(self) -> None:
        result = await self._create(self.maker, self.team.id)
        self.assertEqual(await self._shares(result), [(self.team.id, "read")])
        self.assertEqual(result["shared_with_team"], {"name": "Sales", "permission": "read"})
        self.assertIn("their team can view it", result["next_step"])
        dashboard_id = uuid.UUID(result["dashboard"]["id"])
        self.assertEqual(
            (await shared_dashboard_permissions(self.db, self.teammate.id)).get(dashboard_id),
            "read",
        )
        self.assertNotIn(
            dashboard_id, await shared_dashboard_permissions(self.db, self.outsider.id)
        )

    async def test_a_personal_chat_shares_nothing(self) -> None:
        result = await self._create(self.maker, None)
        self.assertEqual(await self._shares(result), [])
        self.assertNotIn("shared_with_team", result)

    async def test_someone_not_on_the_team_shares_nothing_with_it(self) -> None:
        result = await self._create(self.outsider, self.team.id)
        self.assertTrue(result["created"])
        self.assertEqual(await self._shares(result), [])
