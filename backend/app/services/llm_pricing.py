"""LLM pricing resolver: matches trace models against global pricing rows + user overrides."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LLMPricing, LLMPricingOverride


@dataclass(frozen=True)
class PricingRule:
    """A global pricing row, as `_match_global_rule` reads it."""

    model: str
    operator: str
    input_per_1m_usd: Decimal
    output_per_1m_usd: Decimal


@dataclass(frozen=True)
class PricingOverride:
    """A user's own price for a model, or an edit of a global row."""

    provider: str | None
    model: str
    input_per_1m_usd: Decimal
    output_per_1m_usd: Decimal
    base_pricing_id: uuid.UUID | None


@dataclass(frozen=True)
class PricingRules:
    rules: Sequence[PricingRule | LLMPricing]
    overrides: Sequence[PricingOverride | LLMPricingOverride]


def _match_global_rule(
    model: str, rules: Sequence[PricingRule | LLMPricing]
) -> PricingRule | LLMPricing | None:
    """The rule for a model. Priority: equals > startsWith > includes (legacy rows only).
    Within startsWith/includes, the longest matching rule.model wins (most specific).
    """
    equals_match = next((r for r in rules if r.operator == "equals" and r.model == model), None)
    if equals_match is not None:
        return equals_match

    starts = [r for r in rules if r.operator == "startsWith" and model.startswith(r.model)]
    if starts:
        return max(starts, key=lambda r: len(r.model))

    includes = [r for r in rules if r.operator == "includes" and r.model in model]
    if includes:
        return max(includes, key=lambda r: len(r.model))

    return None


async def resolve_costs_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    model_token_pairs: list[tuple[str, int, int]],
) -> list[tuple[Decimal | None, bool]]:
    """For each (model, prompt_tokens, completion_tokens), return (cost_usd, is_priced).

    Fetches all global + user-override rows once and resolves in-memory.
    """
    if not model_token_pairs:
        return []

    global_result = await db.execute(select(LLMPricing))
    global_rules: list[LLMPricing] = list(global_result.scalars().all())

    override_result = await db.execute(
        select(LLMPricingOverride).where(LLMPricingOverride.user_id == user_id)
    )
    overrides: list[LLMPricingOverride] = list(override_result.scalars().all())
    return resolve_costs(PricingRules(rules=global_rules, overrides=overrides), model_token_pairs)


async def load_pricing_rules(db: AsyncSession, user_id: uuid.UUID) -> PricingRules:
    """Global rules and the user's overrides, read with explicit columns (Heym Work's grants)."""
    global_rows = await db.execute(
        select(
            LLMPricing.model,
            LLMPricing.operator,
            LLMPricing.input_per_1m_usd,
            LLMPricing.output_per_1m_usd,
        )
    )
    override_rows = await db.execute(
        select(
            LLMPricingOverride.provider,
            LLMPricingOverride.model,
            LLMPricingOverride.input_per_1m_usd,
            LLMPricingOverride.output_per_1m_usd,
            LLMPricingOverride.base_pricing_id,
        ).where(LLMPricingOverride.user_id == user_id)
    )
    return PricingRules(
        rules=[PricingRule(*row) for row in global_rows.all()],
        overrides=[PricingOverride(*row) for row in override_rows.all()],
    )


def resolve_costs(
    pricing: PricingRules, model_token_pairs: list[tuple[str, int, int]]
) -> list[tuple[Decimal | None, bool]]:
    """For each (model, prompt_tokens, completion_tokens), return (cost_usd, is_priced)."""
    global_rules = list(pricing.rules)
    overrides = list(pricing.overrides)
    override_by_model = {o.model: o for o in overrides}
    # A custom row entered as "provider/model" is stored as provider + model; the pricing
    # table shows it in place of a global "provider/model" row, so a trace under that full
    # name uses it too.
    for o in overrides:
        if o.base_pricing_id is None and o.provider:
            override_by_model.setdefault(f"{o.provider}/{o.model}", o)
    # An edit of a global row applies wherever that row's rule matches, as the table shows,
    # not only to a trace whose model is spelled exactly like the rule.
    edited_rule_by_model = {o.model: o for o in overrides if o.base_pricing_id is not None}

    out: list[tuple[Decimal | None, bool]] = []
    for model, prompt_tok, completion_tok in model_token_pairs:
        prompt_tok = max(0, int(prompt_tok or 0))
        completion_tok = max(0, int(completion_tok or 0))

        override = override_by_model.get(model)
        if override is None:
            matched = _match_global_rule(model, global_rules)
            if matched is not None:
                override = edited_rule_by_model.get(matched.model)
        if override is not None:
            cost = (
                Decimal(prompt_tok) * override.input_per_1m_usd
                + Decimal(completion_tok) * override.output_per_1m_usd
            ) / Decimal(1_000_000)
            out.append((cost, True))
            continue

        rule = _match_global_rule(model, global_rules)
        if rule is None:
            out.append((None, False))
            continue

        cost = (
            Decimal(prompt_tok) * rule.input_per_1m_usd
            + Decimal(completion_tok) * rule.output_per_1m_usd
        ) / Decimal(1_000_000)
        out.append((cost, True))

    return out
