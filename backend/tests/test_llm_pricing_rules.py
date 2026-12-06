"""The explicit-column pricing path gives the same costs as the Traces tab's."""

import unittest
import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from app.services.llm_pricing import (
    PricingOverride,
    PricingRule,
    PricingRules,
    load_pricing_rules,
    resolve_costs,
)


class PricingRulesTests(unittest.IsolatedAsyncioTestCase):
    def test_override_beats_rule_and_unknown_is_unpriced(self) -> None:
        rules = PricingRules(
            rules=[PricingRule("gpt-4o", "equals", Decimal("2"), Decimal("8"))],
            overrides=[PricingOverride(None, "gpt-4o", Decimal("1"), Decimal("1"), None)],
        )
        priced, unknown = resolve_costs(rules, [("gpt-4o", 1_000_000, 0), ("mystery", 10, 10)])
        self.assertEqual(priced, (Decimal("1"), True))
        self.assertEqual(unknown, (None, False))

    async def test_loader_selects_columns_not_rows(self) -> None:
        db = AsyncMock()
        db.execute = AsyncMock(
            side_effect=[
                MagicMock(all=lambda: [("gpt-4o", "equals", Decimal("2"), Decimal("8"))]),
                MagicMock(all=lambda: []),
            ]
        )
        loaded = await load_pricing_rules(db, uuid.uuid4())
        self.assertEqual(loaded.rules[0].model, "gpt-4o")
        first_select = db.execute.await_args_list[0].args[0]
        self.assertEqual(
            [c.name for c in first_select.selected_columns],
            ["model", "operator", "input_per_1m_usd", "output_per_1m_usd"],
        )
