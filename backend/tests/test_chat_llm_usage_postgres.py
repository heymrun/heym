"""get_llm_usage answers with the numbers the Traces page shows, against a real database."""

import json
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.api import traces as traces_api
from app.api.ai_assistant import handle_list_alerts
from app.api.chat_llm_usage import MAX_TIME_BUCKETS, TRACE_SOURCES, call_llm_usage_tool
from app.db.models import (
    Alert,
    Credential,
    CredentialShare,
    CredentialType,
    LLMPricing,
    LLMTrace,
    User,
    Workflow,
)
from app.services.alerts.evaluator import observe
from app.services.trace_metrics import RANGE_TABLE, TOP_MODELS
from tests.isolated_postgres import create_isolated_database


class LlmUsagePostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = await create_isolated_database(self)
        self.addAsyncCleanup(self.database.drop)
        sync = patch.object(traces_api, "ensure_pricing_synced", AsyncMock(return_value=False))
        sync.start()
        self.addCleanup(sync.stop)
        self.user = SimpleNamespace(id=uuid.uuid4())
        self.other = SimpleNamespace(id=uuid.uuid4())
        self.workflow_id = uuid.uuid4()
        async with self.database.sessions() as db:
            for user, name in ((self.user, "me"), (self.other, "other")):
                db.add(
                    User(id=user.id, email=f"{name}@example.com", hashed_password="x", name=name)
                )
            for model, price in (("cheap", "1"), ("dear", "10")):
                db.add(
                    LLMPricing(
                        provider="OPENAI",
                        model=model,
                        operator="equals",
                        input_per_1m_usd=Decimal(price),
                        output_per_1m_usd=Decimal(price),
                    )
                )
            await db.flush()
            self.main = self._credential(self.user, "Main key")
            self.spare = self._credential(self.user, "Spare key")
            self.foreign = self._credential(self.other, "Foreign key")
            db.add_all([self.main, self.spare, self.foreign])
            db.add(
                Workflow(
                    id=self.workflow_id, owner_id=self.user.id, name="Invoices", nodes=[], edges=[]
                )
            )
            await db.flush()
            hours = timedelta(hours=1)
            db.add_all(
                [
                    # 34 USD of Chat today, 2 USD of a workflow today, 5 USD of Chat last week.
                    self._trace("dashboard_chat", "dear", 3_400_000, self.main, age=2 * hours),
                    self._trace(
                        "workflow", "cheap", 2_000_000, self.spare, age=3 * hours, workflow=True
                    ),
                    self._trace("dashboard_chat", "cheap", 5_000_000, self.main, age=80 * hours),
                    self._trace(
                        "assistant", "cheap", 1_000_000, self.main, age=2 * hours, workflow=True
                    ),
                    self._trace("workflow", "cheap", 0, self.spare, age=hours, error="boom"),
                    self._trace("dashboard_chat", "unknown-model", 10, self.main, age=hours),
                    self._trace(
                        "dashboard_chat", "dear", 9_000_000, self.foreign, age=hours, other=True
                    ),
                ]
            )
            await db.commit()

    def _credential(self, user: SimpleNamespace, name: str) -> Credential:
        return Credential(
            id=uuid.uuid4(),
            owner_id=user.id,
            name=name,
            type=CredentialType.openai,
            encrypted_config="x",
        )

    def _trace(
        self,
        source: str,
        model: str,
        tokens: int,
        credential: Credential,
        *,
        age: timedelta,
        workflow: bool = False,
        error: str | None = None,
        other: bool = False,
    ) -> LLMTrace:
        return LLMTrace(
            user_id=self.other.id if other else self.user.id,
            credential_id=credential.id,
            workflow_id=self.workflow_id if workflow else None,
            source=source,
            request_type="chat.completions",
            provider="OpenAI",
            model=model,
            prompt_tokens=tokens,
            completion_tokens=0,
            total_tokens=tokens,
            elapsed_ms=100.0,
            error=error,
            created_at=datetime.now(timezone.utc) - age,
        )

    async def _usage(self, **args: str) -> dict:
        async with self.database.sessions() as db:
            result = await call_llm_usage_tool(db, self.user, args)
        # The chat hands the result to the model as JSON.
        return json.loads(json.dumps(result))

    async def _page(self, **filters: object) -> object:
        """What the Traces page gets for the same selection."""
        params = {
            "range": "7d",
            "source": None,
            "credential_id": None,
            "workflow_id": None,
            "status_filter": None,
            "search": None,
            "model": None,
            **filters,
        }
        async with self.database.sessions() as db:
            return await traces_api.get_trace_stats(**params, current_user=self.user, db=db)

    def _assert_same(self, usage: dict, page: object) -> None:
        kpis = page.kpis
        self.assertEqual(usage["total_calls"], kpis.total_calls)
        self.assertEqual(usage["error_calls"], kpis.error_calls)
        self.assertEqual(usage["error_pct"], kpis.error_pct)
        self.assertEqual(usage["total_tokens"], kpis.total_tokens)
        self.assertAlmostEqual(usage["total_cost_usd"], float(kpis.total_cost_usd), places=4)
        self.assertAlmostEqual(usage["avg_latency_ms"], kpis.avg_latency_ms, places=1)
        self.assertEqual(usage["unpriced_models"], kpis.unpriced_models)
        self.assertEqual(
            [(row["model"], row["calls"]) for row in usage["by_model"]],
            [(row.model, row.calls) for row in page.by_model],
        )

    async def test_every_window_reads_like_the_page(self) -> None:
        for time_range in [*RANGE_TABLE, "all"]:
            with self.subTest(time_range=time_range):
                usage = await self._usage(time_range=time_range)
                self.assertEqual(usage["time_range"], time_range)
                self._assert_same(usage, await self._page(range=time_range))

    async def test_every_source_reads_like_the_page(self) -> None:
        for source in TRACE_SOURCES:
            with self.subTest(source=source):
                self._assert_same(
                    await self._usage(time_range="7d", source=source),
                    await self._page(source=source),
                )

    async def test_the_day_counts_chat_and_leaves_out_other_people(self) -> None:
        usage = await self._usage(time_range="24h")
        self.assertEqual(usage["total_cost_usd"], 37.0)
        self.assertEqual(usage["total_calls"], 5)
        self.assertEqual(usage["error_calls"], 1)
        self.assertEqual(usage["unpriced_models"], ["unknown-model"])

    async def test_sources_add_up_to_the_total(self) -> None:
        usage = await self._usage(time_range="24h")
        costs = {row["source"]: row["cost_usd"] for row in usage["by_source"]}
        self.assertEqual(costs, {"dashboard_chat": 34.0, "workflow": 2.0, "assistant": 1.0})
        self.assertEqual(usage["by_source"][0]["source"], "dashboard_chat")
        for field, total in (("cost_usd", "total_cost_usd"), ("calls", "total_calls")):
            self.assertEqual(sum(row[field] for row in usage["by_source"]), usage[total])

    async def test_a_credential_is_found_by_name_or_id(self) -> None:
        page = await self._page(range="24h", credential_id=self.main.id)
        for value in ("main KEY", str(self.main.id)):
            with self.subTest(value=value):
                usage = await self._usage(time_range="24h", credential=value)
                self._assert_same(usage, page)
                self.assertEqual(usage["filters"], {"credential": "Main key"})

    async def test_an_unknown_credential_names_the_users_own_only(self) -> None:
        for value in ("Foreign key", str(self.foreign.id)):
            with self.subTest(value=value):
                usage = await self._usage(time_range="24h", credential=value)
                self.assertNotIn("total_cost_usd", usage)
                self.assertIn("Main key", usage["error"])
                self.assertIn("Spare key", usage["error"])
                self.assertNotIn("Foreign key", usage["error"].replace(f'"{value}"', ""))

    async def test_two_credentials_of_one_name_are_told_apart_by_id(self) -> None:
        async with self.database.sessions() as db:
            # A colleague's credential of the same name, shared with the user.
            twin = self._credential(self.other, "Main key")
            db.add(twin)
            await db.flush()
            db.add(CredentialShare(credential_id=twin.id, user_id=self.user.id))
            await db.commit()
            twin_id = str(twin.id)
        usage = await self._usage(time_range="24h", credential="Main key")
        self.assertIn(twin_id, usage["error"])
        self.assertIn(str(self.main.id), usage["error"])

    async def test_a_workflow_filter_reads_like_the_page_with_its_workflow_source(self) -> None:
        # The page offers the workflow filter under the source "Workflow LLM" only.
        page = await self._page(range="24h", source="workflow", workflow_id=self.workflow_id)
        usage = await self._usage(time_range="24h", workflow_id=str(self.workflow_id))
        self._assert_same(usage, page)
        self.assertEqual(usage["total_cost_usd"], 2.0)
        self.assertEqual(
            usage["filters"], {"source": "workflow", "workflow_id": str(self.workflow_id)}
        )

    async def test_model_and_search_filters_read_like_the_page(self) -> None:
        self._assert_same(
            await self._usage(time_range="7d", model="cheap"), await self._page(model="cheap")
        )
        usage = await self._usage(time_range="7d", search="invoices")
        self._assert_same(usage, await self._page(search="invoices"))
        self.assertEqual(usage["total_calls"], 2)
        self.assertEqual(sum(row["calls"] for row in usage["by_source"]), 2)

    async def test_no_match_is_said_and_not_only_a_zero(self) -> None:
        usage = await self._usage(time_range="24h", model="Cheap")
        self.assertEqual(usage["total_calls"], 0)
        self.assertIn("exactly", usage["note"])
        self.assertNotIn("note", await self._usage(time_range="24h", model="cheap"))

    async def test_time_buckets_add_up_and_a_long_history_keeps_the_latest(self) -> None:
        usage = await self._usage(time_range="24h")
        self.assertEqual(sum(row["calls"] for row in usage["by_time"]), usage["total_calls"])
        self.assertAlmostEqual(sum(row["cost_usd"] for row in usage["by_time"]), 37.0, places=4)
        self.assertEqual(usage["bucket_minutes"], 60)

        async with self.database.sessions() as db:
            db.add_all(
                self._trace("dashboard_chat", "cheap", 1, self.main, age=timedelta(days=day))
                for day in range(5, 5 + MAX_TIME_BUCKETS)
            )
            await db.commit()
        usage = await self._usage(time_range="all")
        self.assertEqual(len(usage["by_time"]), MAX_TIME_BUCKETS)
        self.assertGreater(usage["by_time_older_buckets_left_out"], 0)
        starts = [row["bucket_start"] for row in usage["by_time"]]
        self.assertEqual(starts, sorted(starts))
        self.assertGreater(
            datetime.fromisoformat(starts[-1]), datetime.now(timezone.utc) - timedelta(days=2)
        )

    async def test_models_after_the_top_ones_are_one_row_like_on_the_page(self) -> None:
        async with self.database.sessions() as db:
            db.add_all(
                self._trace("workflow", f"m-{i}", 100 + i, self.main, age=timedelta(minutes=5))
                for i in range(TOP_MODELS)
            )
            await db.commit()
        usage = await self._usage(time_range="24h")
        self._assert_same(usage, await self._page(range="24h"))
        self.assertEqual(usage["by_model"][-1]["model"], "Other")

    async def test_a_cost_alert_says_that_it_is_not_the_total_spend(self) -> None:
        """The report behind this: Chat passed a 2 USD alert reading off as the day's spend."""
        async with self.database.sessions() as db:
            alert = Alert(
                owner_id=self.user.id,
                name="Daily LLM spend",
                alert_type="token_cost",
                scope="system",
                config={"window_minutes": 1440, "metric": "usd", "threshold": 10},
            )
            db.add(alert)
            await db.flush()
            observation, _start, _end = await observe(db, alert)
            alert.last_observed_value = observation.observed_value
            await db.commit()
            listed = (await handle_list_alerts(db, self.user, {}))["alerts"][0]

        # Both workflow calls, the canvas assistant's included, and none of Chat's 34 USD.
        self.assertEqual(listed["last_observed_value"], 3.0)
        self.assertIn("not the user's total", listed["measures"])
        self.assertIn("get_llm_usage", listed["measures"])


if __name__ == "__main__":
    unittest.main()
