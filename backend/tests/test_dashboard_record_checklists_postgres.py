"""Detail page checklists end to end on a real PostgreSQL: real widget runs and row locks."""

import asyncio
import unittest
import uuid
from typing import Any
from unittest.mock import AsyncMock, patch

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api import dashboards as dash_api
from app.api import workflows as workflows_api
from app.config import settings
from app.db.models import Dashboard, DashboardWidget, User, Workflow, WorkflowVersion
from app.models.dashboard_schemas import (
    MarkdownTaskToggleRequest,
    MarkdownTaskUpdateRequest,
    WidgetDataResponse,
)
from app.models.schemas import RevertVersionRequest, WorkflowUpdate

CHECKLIST = "- [ ] Call\n- [ ] Invoice"


def _nodes(text_value: str = CHECKLIST, title: str = "Notes") -> list[dict]:
    return [
        {
            "id": "chart",
            "type": "chartOutput",
            "position": {"x": 0, "y": 0},
            "data": {"label": "notes", "chartType": "text", "title": title, "text": text_value},
        }
    ]


class DetailPageChecklistPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            await self.engine.dispose()
            self.skipTest("PostgreSQL database is not reachable")
        self.owner = User(
            email=f"owner-{uuid.uuid4()}@example.com", hashed_password="x", name="Owner"
        )
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            db.add(self.owner)
            await db.flush()
            self.dashboard = Dashboard(owner_id=self.owner.id, name="Customer")
            self.workflow = Workflow(
                name="Notes",
                owner_id=self.owner.id,
                kind="dashboard_widget",
                nodes=_nodes(),
                edges=[],
            )
            db.add_all([self.dashboard, self.workflow])
            await db.flush()
            self.widget = DashboardWidget(
                dashboard_id=self.dashboard.id,
                workflow_id=self.workflow.id,
                title="Notes",
                chart_type="text",
            )
            db.add(self.widget)
            await db.commit()
        self.patches = [
            patch.object(workflows_api, "announce_workflow_saved", AsyncMock()),
            patch.object(workflows_api, "audit"),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self) -> None:
        for p in self.patches:
            p.stop()
        async with AsyncSession(self.engine) as db:
            await db.execute(delete(Dashboard).where(Dashboard.id == self.dashboard.id))
            await db.execute(
                delete(WorkflowVersion).where(WorkflowVersion.workflow_id == self.workflow.id)
            )
            await db.execute(delete(Workflow).where(Workflow.id == self.workflow.id))
            await db.execute(delete(User).where(User.id == self.owner.id))
            await db.commit()
        await self.engine.dispose()

    async def _toggle(self, line_index: int, record: str | None) -> None:
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            await dash_api.toggle_markdown_task(
                widget_id=self.widget.id,
                body=MarkdownTaskToggleRequest(line_index=line_index, record=record),
                current_user=self.owner,
                db=db,
            )

    async def _shown(self, record: str | None) -> str:
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            response = await dash_api.get_widget_data(
                widget_id=self.widget.id,
                force=False,
                record=record,
                current_user=self.owner,
                db=db,
            )
        self.assertIsNone(response.error)
        return response.payload["text"]

    async def _chart_data(self) -> dict:
        async with AsyncSession(self.engine) as db:
            workflow = await db.get(Workflow, self.workflow.id)
            return workflow.nodes[0]["data"]

    async def test_a_tick_on_a_record_page_stays_with_that_record(self) -> None:
        # The record pages cache their charts before the tick, as an open page would.
        self.assertEqual(await self._shown("GLOBEX-2"), CHECKLIST)

        await self._toggle(1, "ACME-1")

        self.assertEqual(await self._shown("ACME-1"), "- [ ] Call\n- [x] Invoice")
        self.assertEqual(await self._shown("GLOBEX-2"), CHECKLIST)
        self.assertEqual(await self._shown(None), CHECKLIST)
        data = await self._chart_data()
        self.assertEqual(data["text"], CHECKLIST)
        self.assertEqual(data["recordData"], {"ACME-1": {"text": "- [ ] Call\n- [x] Invoice"}})

        # The dashboard's own tick edits `text`; the record keeps its checklist.
        await self._toggle(0, None)

        self.assertEqual(await self._shown(None), "- [x] Call\n- [ ] Invoice")
        self.assertEqual(await self._shown("ACME-1"), "- [ ] Call\n- [x] Invoice")
        # A record with no entry starts from what it shows, ticks saved in `text` included.
        await self._toggle(1, "GLOBEX-2")
        self.assertEqual(await self._shown("GLOBEX-2"), "- [x] Call\n- [x] Invoice")

    async def test_an_edit_on_a_record_page_stays_with_that_record(self) -> None:
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            await dash_api.update_markdown_task(
                widget_id=self.widget.id,
                body=MarkdownTaskUpdateRequest(line_index=0, text="Call back", record="ACME-1"),
                current_user=self.owner,
                db=db,
            )

        self.assertEqual(await self._shown("ACME-1"), "- [ ] Call back\n- [ ] Invoice")
        self.assertEqual(await self._shown(None), CHECKLIST)

    async def _ticks_waiting(self, holder_xid: str, ticks: list[asyncio.Task]) -> int:
        """How many sessions wait on the held workflow row, once two do or a tick has finished.

        The first tick waits for the holder's transaction, the second for the row's tuple lock.
        pg_locks is read live; pg_stat_activity would stay one snapshot per transaction.
        """
        waiting = 0
        async with self.engine.connect() as probe:
            for _ in range(400):
                waiting = (
                    await probe.execute(
                        text(
                            "SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted AND "
                            "(transactionid::text = :xid OR "
                            "(locktype = 'tuple' AND relation = 'workflows'::regclass))"
                        ),
                        {"xid": holder_xid},
                    )
                ).scalar()
                await probe.rollback()
                if waiting >= 2 or any(tick.done() for tick in ticks):
                    break
                await asyncio.sleep(0.05)
        return waiting

    async def test_two_quick_ticks_both_stay(self) -> None:
        # Hold the row so both ticks reach the lock before either one writes.
        async with AsyncSession(self.engine) as holder:
            await holder.execute(
                select(Workflow.id)
                .where(Workflow.id == self.workflow.id)
                .with_for_update(key_share=True)
            )
            holder_xid = (
                await holder.execute(text("SELECT pg_current_xact_id()::xid::text"))
            ).scalar()
            ticks = [
                asyncio.create_task(self._toggle(0, "ACME-1")),
                asyncio.create_task(self._toggle(1, "ACME-1")),
            ]
            waiting = await self._ticks_waiting(holder_xid, ticks)
            self.assertFalse(any(tick.done() for tick in ticks), "a tick did not wait")
            self.assertEqual(waiting, 2)
            await holder.commit()
        await asyncio.gather(*ticks)

        self.assertEqual(await self._shown("ACME-1"), "- [x] Call\n- [x] Invoice")

    async def test_a_tick_saved_while_another_draws_its_chart_is_shown(self) -> None:
        # The second tick commits after the first one's write, before the first one's chart.
        compute = dash_api.compute_widget_data
        interleaved = False

        async def second_tick_lands_first(*args: Any, **kwargs: Any) -> WidgetDataResponse:
            nonlocal interleaved
            if kwargs.get("force") and not interleaved:
                interleaved = True
                await self._toggle(1, "ACME-1")
            return await compute(*args, **kwargs)

        with patch.object(dash_api, "compute_widget_data", second_tick_lands_first):
            await self._toggle(0, "ACME-1")

        self.assertTrue(interleaved)
        both = "- [x] Call\n- [x] Invoice"
        self.assertEqual((await self._chart_data())["recordData"], {"ACME-1": {"text": both}})
        self.assertEqual(await self._shown("ACME-1"), both)

    async def test_other_saves_keep_the_records_checklists(self) -> None:
        await self._toggle(0, "ACME-1")
        saved = {"ACME-1": {"text": "- [x] Call\n- [ ] Invoice"}}
        user = self.owner

        # A canvas opened before the tick saves its graph, then Edit History restores it.
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            await workflows_api.update_workflow(
                self.workflow.id, WorkflowUpdate(nodes=_nodes(title="Calls")), user, db
            )
        self.assertEqual((await self._chart_data())["title"], "Calls")
        self.assertEqual((await self._chart_data())["recordData"], saved)

        await self._toggle(1, "ACME-1")
        async with AsyncSession(self.engine) as db:
            version = (
                (
                    await db.execute(
                        select(WorkflowVersion)
                        .where(WorkflowVersion.workflow_id == self.workflow.id)
                        .order_by(WorkflowVersion.version_number.desc())
                    )
                )
                .scalars()
                .first()
            )
        async with AsyncSession(self.engine, expire_on_commit=False) as db:
            await workflows_api.revert_workflow_to_version(
                self.workflow.id, version.id, RevertVersionRequest(confirm=True), user, db
            )

        data = await self._chart_data()
        self.assertEqual(data["title"], "Notes")
        self.assertEqual(data["recordData"], {"ACME-1": {"text": "- [x] Call\n- [x] Invoice"}})
        self.assertEqual(await self._shown("ACME-1"), "- [x] Call\n- [x] Invoice")


if __name__ == "__main__":
    unittest.main()
