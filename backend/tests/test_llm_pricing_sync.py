"""Prices and context windows from models.dev: what is read, what it replaces, who syncs."""

import asyncio
import json
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from sqlalchemy import select

from app.db.models import LLMPricing, LLMPricingOverride, User
from app.services import llm_pricing_sync as sync
from app.services.context_compressor import (
    get_context_limit,
    known_context_limit,
    set_synced_context_windows,
)
from app.services.llm_pricing import load_pricing_rules, resolve_costs
from tests.isolated_postgres import create_isolated_database


def _model(input_price: object, output_price: object, **limit: int) -> dict:
    return {"cost": {"input": input_price, "output": output_price}, "limit": limit}


CATALOG = {
    # A reseller that is not on the list: never read, whatever it charges.
    "cheapllm": {"models": {"claude-opus-5-6": _model(1, 2, context=1000)}},
    "openrouter": {
        "models": {
            "claude-opus-5-6": _model(9, 9, context=5),
            "anthropic/claude-opus-5.6": _model(4, 20, context=1_000_000),
        }
    },
    "anthropic": {"models": {"claude-opus-5-6": _model(4, 20, context=1_000_000)}},
    "openai": {"models": {"gpt-5.6-luna": _model(0.2, 1.2, context=1_050_000, input=922_000)}},
}


def _answer(payload: object) -> MagicMock:
    response = MagicMock()
    response.content = json.dumps(payload).encode()
    return response


def _serve(payload: object = None, error: Exception | None = None):  # noqa: ANN202 - a patcher
    """Answer the catalog request without the network."""
    client = MagicMock()
    client.get = AsyncMock(return_value=_answer(payload), side_effect=error)
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=client)
    session.__aexit__ = AsyncMock(return_value=False)
    return patch.object(sync.httpx, "AsyncClient", return_value=session)


class ParseCatalogTests(unittest.TestCase):
    def _by_model(self, payload: object) -> dict[str, sync.CatalogModel]:
        return {item.model: item for item in sync.parse_catalog(payload)}

    def test_the_maker_of_a_model_beats_hosts_and_resellers(self) -> None:
        opus = self._by_model(CATALOG)["claude-opus-5-6"]
        self.assertEqual(
            (opus.provider, opus.input_per_1m_usd, opus.output_per_1m_usd, opus.context_window),
            ("ANTHROPIC", Decimal("4"), Decimal("20"), 1_000_000),
        )

    def test_a_host_supplies_what_no_maker_lists(self) -> None:
        self.assertEqual(
            self._by_model(CATALOG)["anthropic/claude-opus-5.6"].provider, "OPENROUTER"
        )

    def test_the_input_limit_is_the_window_when_there_is_one(self) -> None:
        self.assertEqual(self._by_model(CATALOG)["gpt-5.6-luna"].context_window, 922_000)

    def test_a_free_model_keeps_its_zero_price(self) -> None:
        free = self._by_model({"opencode": {"models": {"x-free": _model(0, 0, context=200_000)}}})
        self.assertEqual(free["x-free"].input_per_1m_usd, Decimal("0"))

    def test_an_unusable_price_leaves_the_model_out(self) -> None:
        bad = {
            "none": {"limit": {"context": 1}},
            "half": {"cost": {"input": 1}},
            "text": _model("1", 1),
            "negative": _model(-1, 1),
            "huge": _model(1_000_000, 1),
            "nan": _model(float("nan"), 1),
            "bool": _model(True, 1),
            "": _model(1, 1),
            "x" * 201: _model(1, 1),
            "odd": "not an object",
        }
        self.assertEqual(sync.parse_catalog({"openai": {"models": bad}}), [])

    def test_an_unusable_window_leaves_the_price(self) -> None:
        for limit in ({}, {"context": 0}, {"context": "1M"}, {"context": 2**31}, None):
            entry = {"cost": {"input": 1, "output": 1}, "limit": limit}
            with self.subTest(limit=limit):
                item = self._by_model({"openai": {"models": {"m": entry}}})["m"]
                self.assertIsNone(item.context_window)

    def test_another_shape_is_empty(self) -> None:
        for payload in (None, [], "x", {"openai": []}, {"openai": {"models": []}}, {"data": [1]}):
            with self.subTest(payload=payload):
                self.assertEqual(sync.parse_catalog(payload), [])


class SyncPostgresTests(unittest.IsolatedAsyncioTestCase):
    """The upsert and what it replaces, against a real database."""

    async def asyncSetUp(self) -> None:
        self.database = await create_isolated_database(self)
        self.addAsyncCleanup(self.database.drop)
        self.addCleanup(set_synced_context_windows, {})
        sessions = patch.object(sync, "async_session_maker", self.database.sessions)
        sessions.start()
        self.addCleanup(sessions.stop)
        enabled = patch.object(sync.settings, "llm_pricing_sync_enabled", True)
        enabled.start()
        self.addCleanup(enabled.stop)
        self.user_id = uuid.uuid4()
        async with self.database.sessions() as db:
            db.add(User(id=self.user_id, email="p@example.com", hashed_password="x", name="P"))
            await db.commit()

    async def _legacy(self, model: str, *, operator: str = "equals", provider: str = "AZURE"):  # noqa: ANN202
        row = LLMPricing(
            id=uuid.uuid4(),
            provider=provider,
            model=model,
            operator=operator,
            input_per_1m_usd=Decimal("30"),
            output_per_1m_usd=Decimal("60"),
            source="legacy",
            last_synced_at=datetime.now(timezone.utc),
        )
        async with self.database.sessions() as db:
            db.add(row)
            await db.commit()
        return row.id

    async def _edit(self, model: str, base_id: uuid.UUID) -> None:
        async with self.database.sessions() as db:
            db.add(
                LLMPricingOverride(
                    user_id=self.user_id,
                    model=model,
                    input_per_1m_usd=Decimal("1"),
                    output_per_1m_usd=Decimal("1"),
                    base_pricing_id=base_id,
                )
            )
            await db.commit()

    async def _sync(self, payload: object = CATALOG) -> int:
        async with self.database.sessions() as db:
            with _serve(payload):
                return await sync.sync_pricing_from_models_dev(db)

    async def _rows(self) -> list[LLMPricing]:
        async with self.database.sessions() as db:
            return list((await db.execute(select(LLMPricing))).scalars().all())

    async def _cost(self, model: str) -> tuple[Decimal | None, bool]:
        async with self.database.sessions() as db:
            rules = await load_pricing_rules(db, self.user_id)
        return resolve_costs(rules, [(model, 1_000_000, 0)])[0]

    async def test_writes_price_window_and_source(self) -> None:
        self.assertEqual(await self._sync(), 3)
        row = next(r for r in await self._rows() if r.model == "claude-opus-5-6")
        self.assertEqual((row.source, row.operator), ("models.dev", "equals"))
        self.assertEqual((row.input_per_1m_usd, row.context_window), (Decimal("4"), 1_000_000))

    async def test_a_second_sync_updates_in_place(self) -> None:
        await self._sync()
        before = {r.model: r.id for r in await self._rows()}
        await self._sync({"anthropic": {"models": {"claude-opus-5-6": _model(3, 9, context=7)}}})
        rows = {r.model: r for r in await self._rows()}
        self.assertEqual({m: r.id for m, r in rows.items()}, before)
        self.assertEqual(rows["claude-opus-5-6"].input_per_1m_usd, Decimal("3"))

    async def test_a_listed_model_replaces_its_legacy_row_and_keeps_the_users_edit(self) -> None:
        await self._edit("gpt-5.6-luna", await self._legacy("gpt-5.6-luna"))
        await self._sync()
        rows = [r for r in await self._rows() if r.model == "gpt-5.6-luna"]
        self.assertEqual([r.source for r in rows], ["models.dev"])
        async with self.database.sessions() as db:
            override = (await db.execute(select(LLMPricingOverride))).scalar_one()
        self.assertEqual(override.base_pricing_id, rows[0].id)
        self.assertEqual(await self._cost("gpt-5.6-luna"), (Decimal("1"), True))

    async def test_what_users_entered_survives_every_sync(self) -> None:
        """An edit of a row, an edit of a prefix rule and models users added themselves."""
        await self._edit("gpt-5.6-luna", await self._legacy("gpt-5.6-luna"))
        await self._edit("gpt-4", await self._legacy("gpt-4"))
        await self._edit("o4-mini", await self._legacy("o4-mini", operator="includes"))
        async with self.database.sessions() as db:
            for model, provider in (("claude-opus-5-6", None), ("private-llm", "my-org")):
                db.add(
                    LLMPricingOverride(
                        user_id=self.user_id,
                        provider=provider,
                        model=model,
                        input_per_1m_usd=Decimal("0.123456"),
                        output_per_1m_usd=Decimal("7"),
                        context_window=48_000,
                        note="our contract",
                    )
                )
            await db.commit()

        async def entries() -> dict[str, tuple]:
            async with self.database.sessions() as db:
                rows = (await db.execute(select(LLMPricingOverride))).scalars().all()
            return {
                r.model: (
                    r.id,
                    r.provider,
                    r.input_per_1m_usd,
                    r.output_per_1m_usd,
                    r.context_window,
                    r.note,
                    r.base_pricing_id is None,
                )
                for r in rows
            }

        before = await entries()
        for payload in (CATALOG, {"openai": {"models": {"other": _model(1, 1)}}}, CATALOG):
            await self._sync(payload)
            self.assertEqual(await entries(), before)
        expected = {
            "gpt-5.6-luna": "1",
            "gpt-4": "1",
            "o4-mini": "1",
            "o4-mini-2025-04-16": "1",
            "claude-opus-5-6": "0.123456",
            "private-llm": "0.123456",
            "my-org/private-llm": "0.123456",
        }
        for model, price in expected.items():
            with self.subTest(model=model):
                self.assertEqual(await self._cost(model), (Decimal(price), True))

    async def test_a_retired_model_keeps_its_legacy_price(self) -> None:
        await self._legacy("gpt-4")
        await self._sync()
        self.assertEqual(await self._cost("gpt-4"), (Decimal("30"), True))

    async def test_a_legacy_prefix_rule_still_prices_other_names(self) -> None:
        await self._legacy("claude-opus-5-6", operator="includes")
        await self._sync()
        self.assertEqual(await self._cost("claude-opus-5-6"), (Decimal("4"), True))
        self.assertEqual(await self._cost("proxy/claude-opus-5-6-x"), (Decimal("30"), True))

    async def test_a_model_that_changes_provider_has_one_row(self) -> None:
        await self._sync({"openrouter": {"models": {"m": _model(2, 2, context=10)}}})
        await self._sync({"openai": {"models": {"m": _model(1, 1, context=20)}}})
        self.assertEqual([(r.provider, r.model) for r in await self._rows()], [("OPENAI", "m")])

    async def test_a_failed_or_empty_answer_changes_nothing(self) -> None:
        await self._legacy("gpt-5.6-luna")
        async with self.database.sessions() as db:
            with _serve(error=httpx.ConnectError("boom")):
                self.assertEqual(await sync.sync_pricing_from_models_dev(db), 0)
        for payload in ({}, {"data": []}, {"openai": {"models": {}}}):
            self.assertEqual(await self._sync(payload), 0)
        self.assertEqual([r.source for r in await self._rows()], ["legacy"])

    async def test_fresh_legacy_rows_do_not_hold_back_the_first_sync(self) -> None:
        await self._legacy("gpt-4")
        async with self.database.sessions() as db:
            self.assertIsNone(await sync.last_synced_at(db))
            with _serve(CATALOG) as client:
                self.assertTrue(await sync.ensure_pricing_synced(db))
                await asyncio.gather(*sync_tasks())
            client.assert_called_once()
            self.assertFalse(await sync.ensure_pricing_synced(db))

    async def test_an_old_sync_is_repeated(self) -> None:
        await self._sync()
        with patch.object(sync, "SYNC_TTL", timedelta(0)):
            async with self.database.sessions() as db:
                self.assertTrue(await sync._is_stale(db))

    async def test_processes_that_start_together_fetch_once_and_all_know_the_windows(self) -> None:
        loaded = AsyncMock(wraps=sync.load_context_windows)
        with _serve(CATALOG) as client, patch.object(sync, "load_context_windows", loaded):
            await asyncio.gather(*(sync._sync_once(wait=True) for _ in range(4)))
        client.assert_called_once()
        self.assertEqual(loaded.await_count, 4)
        self.assertEqual(known_context_limit("gpt-5.6-luna"), 922_000)

    async def test_switched_off_never_fetches_but_uses_what_is_stored(self) -> None:
        await self._sync()
        with patch.object(sync.settings, "llm_pricing_sync_enabled", False), _serve() as client:
            async with self.database.sessions() as db:
                self.assertFalse(await sync.ensure_pricing_synced(db, force=True))
            await sync._sync_once(force=True, wait=True)
        client.assert_not_called()
        self.assertEqual(known_context_limit("gpt-5.6-luna"), 922_000)

    async def test_the_synced_window_beats_the_family_table(self) -> None:
        catalog = {
            "anthropic": {"models": {"claude-haiku-5-5": _model(1, 1, context=1_000_000)}},
            "zai": {"models": {"glm-5": _model(1, 1, context=202_752)}},
            "openai": {"models": {"brand-new": _model(1, 1, context=750_000)}},
            # A host may offer more than the model takes elsewhere: the table caps it.
            "opencode": {
                "models": {
                    "claude-sonnet-4-5": _model(1, 1, context=1_000_000),
                    "hy3-free": _model(0, 0, context=190_000),
                }
            },
        }
        await self._sync(catalog)
        async with self.database.sessions() as db:
            await sync.load_context_windows(db)
        client = MagicMock()
        expected = {
            "claude-haiku-5-5": 1_000_000,
            "GLM-5": 202_752,
            "brand-new": 750_000,
            "claude-sonnet-4-5": 200_000,
            "hy3-free": 190_000,
            # Not in the catalog: the table as before.
            "gemini-4-neon": 1_048_576,
        }
        for model, window in expected.items():
            with self.subTest(model=model):
                self.assertEqual(get_context_limit(model, client), window)
        client.models.retrieve.assert_not_called()


def sync_tasks() -> list[asyncio.Task]:
    """The background tasks `ensure_pricing_synced` started."""
    from app.services import background_tasks

    return list(background_tasks._BACKGROUND_TASKS)
