"""Which models the Traces tab lists as "without pricing", against a real database."""

import unittest
import uuid
from decimal import Decimal

from app.db.models import Credential, CredentialType, LLMPricing, LLMTrace, User
from app.services.trace_metrics import TOP_MODELS, TraceStats, compute_trace_stats, trace_filters
from tests.isolated_postgres import create_isolated_database


class UnpricedModelsPostgresTests(unittest.IsolatedAsyncioTestCase):
    """A Model Router is no model: only what it picked, or decided with, needs a price."""

    async def asyncSetUp(self) -> None:
        self.database = await create_isolated_database(self)
        self.addAsyncCleanup(self.database.drop)
        self.user_id = uuid.uuid4()
        async with self.database.sessions() as db:
            db.add(User(id=self.user_id, email="traces@example.com", hashed_password="x", name="T"))
            db.add(
                LLMPricing(
                    provider="OPENAI",
                    model="priced-model",
                    operator="equals",
                    input_per_1m_usd=Decimal("1"),
                    output_per_1m_usd=Decimal("1"),
                )
            )
            await db.flush()
            self.router = self._credential("Router", CredentialType.model_router)
            self.gateway = self._credential("Gateway", CredentialType.custom)
            self.decision = self._credential("Decision", CredentialType.decision)
            db.add_all([self.router, self.gateway, self.decision])
            await db.commit()

    def _credential(self, name: str, kind: CredentialType) -> Credential:
        return Credential(
            id=uuid.uuid4(), owner_id=self.user_id, name=name, type=kind, encrypted_config="x"
        )

    def _stopped_before_the_pick(self, model: str, provider: str | None) -> LLMTrace:
        """The run stopped first, so the trace still names the router itself."""
        return LLMTrace(
            user_id=self.user_id,
            credential_id=self.router.id,
            source="dashboard_chat",
            request_type="chat.completions",
            provider=provider,
            model=model,
            response={"cancelled": True},
        )

    def _served(
        self, credential: Credential, model: str, provider: str, *, routed: bool = False
    ) -> LLMTrace:
        return LLMTrace(
            user_id=self.user_id,
            credential_id=credential.id,
            router_credential_id=self.router.id if routed else None,
            router_label=self.router.name if routed else None,
            source="workflow",
            request_type="chat.completions",
            provider=provider,
            model=model,
            prompt_tokens=1_000_000,
            completion_tokens=0,
            total_tokens=1_000_000,
            elapsed_ms=10.0,
        )

    async def _stats(self, traces: list[LLMTrace], search: str | None = None) -> TraceStats:
        async with self.database.sessions() as db:
            db.add_all(traces)
            await db.commit()
            return await compute_trace_stats(
                db,
                user_id=self.user_id,
                filters=trace_filters(self.user_id),
                search=search,
                bucket_seconds=3600,
            )

    async def test_a_router_is_left_out_whatever_its_placeholder_is_called(self) -> None:
        stats = await self._stats(
            [
                self._stopped_before_the_pick("auto", None),
                self._stopped_before_the_pick("auto", ""),
                self._stopped_before_the_pick("smart-pick", ""),
                self._served(self.gateway, "priced-model", "Custom", routed=True),
            ]
        )
        self.assertEqual(stats.kpis.unpriced_models, [])
        # Only the notice changes: the calls and the spend stay what they were.
        self.assertEqual(stats.kpis.total_calls, 4)
        self.assertEqual(stats.kpis.total_cost_usd, Decimal("1"))

    async def test_the_picked_model_and_the_decision_model_are_still_listed(self) -> None:
        stats = await self._stats(
            [
                self._stopped_before_the_pick("auto", None),
                self._served(self.gateway, "picked-model", "Custom", routed=True),
                self._served(self.decision, "decision-model", "decision", routed=True),
            ]
        )
        self.assertEqual(
            sorted(stats.kpis.unpriced_models),
            ["decision-model", "picked-model"],
        )
        self.assertEqual(
            {row.model for row in stats.by_model}, {"auto", "picked-model", "decision-model"}
        )

    async def test_a_real_model_that_shares_the_placeholder_name_is_still_listed(self) -> None:
        stats = await self._stats(
            [
                self._stopped_before_the_pick("auto", None),
                self._served(self.gateway, "auto", "Custom"),
            ]
        )
        self.assertEqual(stats.kpis.unpriced_models, ["auto"])

    async def test_a_router_folded_into_other_is_left_out(self) -> None:
        stats = await self._stats(
            [
                *(
                    self._served(self.gateway, f"model-{index}", "Custom")
                    for index in range(TOP_MODELS)
                ),
                self._stopped_before_the_pick("auto", None),
            ]
        )
        self.assertTrue(stats.by_model[-1].is_other)
        self.assertTrue(stats.by_model[-1].is_priced)
        self.assertEqual(
            sorted(stats.kpis.unpriced_models), [f"model-{index}" for index in range(TOP_MODELS)]
        )

    async def test_the_search_that_joins_credentials_gives_the_same_answer(self) -> None:
        stats = await self._stats(
            [
                self._stopped_before_the_pick("auto", None),
                self._served(self.gateway, "auto-picked", "Custom", routed=True),
            ],
            search="auto",
        )
        self.assertEqual(stats.kpis.total_calls, 2)
        self.assertEqual(stats.kpis.unpriced_models, ["auto-picked"])


if __name__ == "__main__":
    unittest.main()
