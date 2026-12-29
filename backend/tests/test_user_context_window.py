"""The context window a user entered for a model decides their own limit, on a real database."""

import unittest
import uuid
from decimal import Decimal
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.db.models import LLMPricingOverride, User
from app.services import user_context_window as module
from app.services.context_compressor import get_context_limit, set_synced_context_windows
from tests.isolated_postgres import create_isolated_database


class UserContextWindowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.database = await create_isolated_database(self)
        self.addAsyncCleanup(self.database.drop)
        url = self.database.engine.url.set(drivername="postgresql+psycopg2")
        engine = create_engine(url, poolclass=NullPool)
        sessions = patch.object(module, "SessionLocal", sessionmaker(engine))
        sessions.start()
        self.addCleanup(sessions.stop)
        self.addCleanup(set_synced_context_windows, {})
        self.user_id, self.other_id = uuid.uuid4(), uuid.uuid4()
        async with self.database.sessions() as db:
            for user_id in (self.user_id, self.other_id):
                email = f"{user_id.hex}@example.com"
                db.add(User(id=user_id, email=email, hashed_password="x", name="P"))
            await db.commit()

    async def _enter(self, model: str, window: int | None, **values: object) -> None:
        fields = {"user_id": self.user_id, "context_window": window, **values}
        async with self.database.sessions() as db:
            db.add(
                LLMPricingOverride(
                    model=model,
                    input_per_1m_usd=Decimal("1"),
                    output_per_1m_usd=Decimal("1"),
                    **fields,
                )
            )
            await db.commit()

    async def test_it_comes_before_the_synced_window_the_table_and_the_provider(self) -> None:
        set_synced_context_windows({"glm-5": 202_752})
        for model in ("glm-5", "gpt-4o", "private-llm"):
            await self._enter(model, 48_000)
        client = MagicMock()
        for model in ("glm-5", "gpt-4o", "private-llm"):
            with self.subTest(model=model):
                self.assertEqual(get_context_limit(model, client, self.user_id), 48_000)
        client.models.retrieve.assert_not_called()

    async def test_only_the_user_who_entered_it_gets_it(self) -> None:
        set_synced_context_windows({"glm-5": 202_752})
        await self._enter("glm-5", 48_000)
        self.assertEqual(get_context_limit("glm-5", MagicMock(), self.other_id), 202_752)
        self.assertEqual(get_context_limit("glm-5", MagicMock()), 202_752)

    async def test_an_entry_with_only_prices_changes_no_limit(self) -> None:
        set_synced_context_windows({"glm-5": 202_752})
        await self._enter("glm-5", None)
        self.assertEqual(get_context_limit("glm-5", MagicMock(), self.user_id), 202_752)

    async def test_a_provider_prefix_is_matched_and_the_exact_name_wins(self) -> None:
        await self._enter("private-llm", 32_000, provider="my-org")
        self.assertEqual(module.user_context_window(self.user_id, "my-org/private-llm"), 32_000)
        self.assertEqual(module.user_context_window(self.user_id, "private-llm"), 32_000)
        self.assertIsNone(module.user_context_window(self.user_id, "other/private-llm"))
        await self._enter("my-org/private-llm", 64_000)
        self.assertEqual(module.user_context_window(self.user_id, "my-org/private-llm"), 64_000)


class UnreachableDatabaseTests(unittest.TestCase):
    def test_a_database_error_leaves_the_limit_heym_knows(self) -> None:
        with (
            patch.object(module, "SessionLocal", side_effect=RuntimeError("down")),
            self.assertLogs(module.logger, "WARNING"),
        ):
            self.assertEqual(get_context_limit("gpt-4o", MagicMock(), uuid.uuid4()), 128_000)
