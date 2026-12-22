"""A cost alert measures workflow spend only, never Chat spend (real Postgres)."""

import unittest
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete

from app.api.alerts import observe_config
from app.db.models import Alert, LLMTrace, User, Workflow
from app.db.session import async_session_maker, engine
from app.services.alerts import evaluator
from app.services.alerts.context import AlertObservation

CONFIG: dict[str, Any] = {"window_minutes": 60, "metric": "total_tokens", "threshold": 1}


def _user(user_id: uuid.UUID) -> User:
    return User(
        id=user_id,
        email=f"alert_cost_{user_id.hex[:8]}@example.com",
        hashed_password="hashed_pw",
        name="Alert Cost Test User",
    )


def _trace(user_id: uuid.UUID, tokens: int, workflow_id: uuid.UUID | None = None) -> LLMTrace:
    return LLMTrace(
        user_id=user_id,
        workflow_id=workflow_id,
        source="workflow" if workflow_id else "dashboard_chat",
        request_type="chat.completions",
        model="gpt-5",
        prompt_tokens=tokens,
        completion_tokens=0,
        total_tokens=tokens,
        created_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )


class RealPostgresTokenCostScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await engine.dispose()
        self.owner_id = uuid.uuid4()
        self.chat_only_id = uuid.uuid4()
        self.user_ids = [self.owner_id, self.chat_only_id]
        self.first_id = uuid.uuid4()
        self.second_id = uuid.uuid4()
        try:
            async with async_session_maker() as session:
                session.add_all([_user(user_id) for user_id in self.user_ids])
                await session.flush()
                session.add_all(
                    [
                        Workflow(id=workflow_id, name="Cost", owner_id=self.owner_id)
                        for workflow_id in (self.first_id, self.second_id)
                    ]
                )
                await session.flush()
                session.add_all(
                    [
                        _trace(self.owner_id, 100, self.first_id),
                        _trace(self.owner_id, 20, self.second_id),
                        _trace(self.owner_id, 5000),
                        _trace(self.chat_only_id, 7000),
                    ]
                )
                await session.commit()
        except Exception as exc:
            raise unittest.SkipTest(f"PostgreSQL setup failed: {exc}") from exc

    async def asyncTearDown(self) -> None:
        async with async_session_maker() as session:
            await session.execute(delete(Workflow).where(Workflow.owner_id.in_(self.user_ids)))
            await session.execute(delete(User).where(User.id.in_(self.user_ids)))
            await session.commit()
        await engine.dispose()

    async def _observe(
        self, owner_id: uuid.UUID, scope: str, workflow_id: uuid.UUID | None = None
    ) -> AlertObservation:
        """The live reading, after checking that the wizard's backtest reads the same."""
        now = datetime.now(timezone.utc)
        alert = Alert(
            owner_id=owner_id,
            name="cost",
            alert_type="token_cost",
            scope=scope,
            workflow_id=workflow_id,
            config=CONFIG,
        )
        async with async_session_maker() as session:
            live, _, _ = await evaluator.observe(session, alert, now=now)
            backtest = await observe_config(
                session,
                owner_id=owner_id,
                alert_type="token_cost",
                scope=scope,
                workflow_id=workflow_id,
                config=CONFIG,
                window_end=now,
            )
        self.assertEqual(live, backtest)
        return live

    async def test_all_workflows_sums_every_workflow_and_leaves_chat_out(self) -> None:
        observation = await self._observe(self.owner_id, "system")
        self.assertEqual(observation.observed_value, 120.0)
        self.assertEqual(
            observation.contributing_workflows, {self.first_id: 100.0, self.second_id: 20.0}
        )

    async def test_one_workflow_counts_only_that_workflow(self) -> None:
        observation = await self._observe(self.owner_id, "workflow", self.second_id)
        self.assertEqual(observation.observed_value, 20.0)

    async def test_owner_without_workflows_reads_zero_despite_chat_spend(self) -> None:
        observation = await self._observe(self.chat_only_id, "system")
        self.assertEqual(observation.observed_value, 0.0)
        self.assertFalse(observation.breached)


if __name__ == "__main__":
    unittest.main()
