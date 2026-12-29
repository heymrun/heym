"""Model prices and context windows from https://models.dev, synced once a day.

Upserts into llm_pricing and never changes a price in llm_pricing_override.
"""

import asyncio
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.config import settings
from app.db.models import LLMPricing, LLMPricingOverride
from app.db.session import async_session_maker
from app.services.background_tasks import spawn_background_task
from app.services.context_compressor import set_synced_context_windows, table_context_limit

logger = logging.getLogger(__name__)

MODELS_DEV_URL = "https://models.dev/api.json"
PRICING_SOURCE = "models.dev"
SYNC_TTL = timedelta(hours=24)
CHECK_INTERVAL_SECONDS = 3600
HTTP_TIMEOUT = 30.0
_LOCK_KEY = "llm_pricing_sync"
_UPSERT_CHUNK = 500
# What the price columns hold: Numeric(12, 6).
_MAX_PRICE = Decimal(1_000_000)

# models.dev lists the same model under many resellers, each with its own price. A trace names
# only the model, so there is one row per model name: from the company that makes the model, or
# else from the first of these hosts that lists it.
MODEL_MAKERS = (
    "openai",
    "anthropic",
    "google",
    "deepseek",
    "meta",
    "mistral",
    "xai",
    "moonshotai",
    "zai",
    "minimax",
    "xiaomi",
    "cohere",
    "perplexity",
    "alibaba",
)
MODEL_HOSTS = (
    "azure",
    "google-vertex",
    "amazon-bedrock",
    "openrouter",
    "opencode",
    "opencode-go",
    "groq",
    "cerebras",
    "togetherai",
    "fireworks-ai",
    "deepinfra",
)


@dataclass(frozen=True)
class CatalogModel:
    """One model as models.dev lists it, with the provider its numbers come from."""

    provider: str
    model: str
    input_per_1m_usd: Decimal
    output_per_1m_usd: Decimal
    context_window: int | None


def _price(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        price = Decimal(str(value))
    except InvalidOperation:
        return None
    return price if price.is_finite() and 0 <= price < _MAX_PRICE else None


def _context_window(limit: object) -> int | None:
    """The input limit where the provider has one, else the whole window."""
    if not isinstance(limit, Mapping):
        return None
    for key in ("input", "context"):
        value = limit.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2**31:
            return value
    return None


def parse_catalog(payload: object) -> list[CatalogModel]:
    """One entry per model name, in the order of `MODEL_MAKERS` and `MODEL_HOSTS`.

    Entries without a usable price are left out, and a field of the wrong shape never raises.
    """
    if not isinstance(payload, Mapping):
        return []
    found: dict[str, CatalogModel] = {}
    for provider_id in (*MODEL_MAKERS, *MODEL_HOSTS):
        provider = payload.get(provider_id)
        models = provider.get("models") if isinstance(provider, Mapping) else None
        if not isinstance(models, Mapping):
            continue
        for model_id, entry in models.items():
            if model_id in found or not model_id or len(model_id) > 200:
                continue
            cost = entry.get("cost") if isinstance(entry, Mapping) else None
            if not isinstance(cost, Mapping):
                continue
            input_price, output_price = _price(cost.get("input")), _price(cost.get("output"))
            if input_price is None or output_price is None:
                continue
            found[model_id] = CatalogModel(
                provider=provider_id.upper(),
                model=model_id,
                input_per_1m_usd=input_price,
                output_per_1m_usd=output_price,
                context_window=_context_window(entry.get("limit")),
            )
    return list(found.values())


async def _fetch_catalog() -> list[CatalogModel]:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        response = await client.get(MODELS_DEV_URL, headers={"User-Agent": "heym/1.0"})
        response.raise_for_status()
        body = response.content
    # Several megabytes of JSON: parsed off the event loop.
    return await asyncio.to_thread(lambda: parse_catalog(json.loads(body)))


async def sync_pricing_from_models_dev(db: AsyncSession) -> int:
    """Fetch the catalog and upsert its rows. Returns their count, 0 when the fetch failed."""
    try:
        catalog = await _fetch_catalog()
    except Exception as exc:
        logger.warning("models.dev pricing fetch failed: %s", exc)
        return 0
    if not catalog:
        logger.warning("models.dev answered without any priced model")
        return 0

    now = datetime.now(timezone.utc)
    for start in range(0, len(catalog), _UPSERT_CHUNK):
        stmt = pg_insert(LLMPricing).values(
            [
                {
                    "provider": item.provider,
                    "model": item.model,
                    "operator": "equals",
                    "input_per_1m_usd": item.input_per_1m_usd,
                    "output_per_1m_usd": item.output_per_1m_usd,
                    "context_window": item.context_window,
                    "source": PRICING_SOURCE,
                    "last_synced_at": now,
                }
                for item in catalog[start : start + _UPSERT_CHUNK]
            ]
        )
        await db.execute(
            stmt.on_conflict_do_update(
                constraint="uq_llm_pricing_pmo",
                set_={
                    "input_per_1m_usd": stmt.excluded.input_per_1m_usd,
                    "output_per_1m_usd": stmt.excluded.output_per_1m_usd,
                    "context_window": stmt.excluded.context_window,
                    "source": stmt.excluded.source,
                    "last_synced_at": now,
                    "updated_at": now,
                },
            )
        )
    await _drop_replaced_rows(db, now)
    await db.commit()
    return len(catalog)


async def _drop_replaced_rows(db: AsyncSession, now: datetime) -> None:
    """Remove the older row of every model this sync wrote under another provider.

    That is a legacy row, or one of a provider that lost the model since. A user's edit moves to
    the new row. Rows the sync did not write stay, because they price the traces of retired
    models, and so do the legacy prefix rules, which match more names than their own.
    """
    old, new = aliased(LLMPricing), aliased(LLMPricing)
    replaced = (
        old.model == new.model,
        old.operator == "equals",
        old.id != new.id,
        new.operator == "equals",
        new.source == PRICING_SOURCE,
        new.last_synced_at == now,
    )
    await db.execute(
        update(LLMPricingOverride)
        .where(LLMPricingOverride.base_pricing_id == old.id, *replaced)
        .values(base_pricing_id=new.id)
        .execution_options(synchronize_session=False)
    )
    await db.execute(
        delete(LLMPricing)
        .where(LLMPricing.id.in_(select(old.id).join(new, old.model == new.model).where(*replaced)))
        .execution_options(synchronize_session=False)
    )


async def last_synced_at(db: AsyncSession) -> datetime | None:
    """When models.dev was last synced; legacy rows do not count."""
    result = await db.execute(
        select(func.max(LLMPricing.last_synced_at)).where(LLMPricing.source == PRICING_SOURCE)
    )
    last_synced = result.scalar_one_or_none()
    if last_synced is not None and last_synced.tzinfo is None:
        last_synced = last_synced.replace(tzinfo=timezone.utc)
    return last_synced


async def _is_stale(db: AsyncSession) -> bool:
    last_synced = await last_synced_at(db)
    return last_synced is None or datetime.now(timezone.utc) - last_synced >= SYNC_TTL


async def load_context_windows(db: AsyncSession) -> None:
    """Hand the synced context windows to this process, where runs read them without a query.

    A host can offer a larger window than the model has elsewhere, and a run on a window that is
    too large fails, so only the maker's number may be above the built-in one.
    """
    result = await db.execute(
        select(LLMPricing.model, LLMPricing.provider, LLMPricing.context_window).where(
            LLMPricing.source == PRICING_SOURCE, LLMPricing.context_window.is_not(None)
        )
    )
    windows: dict[str, int] = {}
    for model, provider, tokens in result.all():
        if provider.lower() not in MODEL_MAKERS:
            tokens = min(tokens, table_context_limit(model) or tokens)
        windows[model.lower()] = tokens
    set_synced_context_windows(windows)


async def _sync_once(*, force: bool = False, wait: bool = False) -> None:
    """Sync when it is due, one process at a time, then load the context windows.

    With `wait`, a process that finds another one syncing waits for it, so that it loads what
    that one wrote. Without, it leaves the work to the other.
    """
    lock = "pg_advisory_xact_lock" if wait else "pg_try_advisory_xact_lock"
    async with async_session_maker() as db:
        if settings.llm_pricing_sync_enabled:
            locked = await db.execute(
                text(f"SELECT {lock}(hashtextextended(:key, 0))"), {"key": _LOCK_KEY}
            )
            if (wait or locked.scalar_one()) and (force or await _is_stale(db)):
                await sync_pricing_from_models_dev(db)
        await load_context_windows(db)


async def ensure_pricing_synced(db: AsyncSession, *, force: bool = False) -> bool:
    """If pricing is stale (or `force`), schedule a background sync.
    Returns True if a sync task was scheduled.
    """
    if not settings.llm_pricing_sync_enabled:
        return False
    if not force and not await _is_stale(db):
        return False

    spawn_background_task(_sync_once(force=force))
    return True


async def run_pricing_sync_loop() -> None:
    """Keep the prices and this process's context windows current, forever."""
    while True:
        try:
            await _sync_once(wait=True)
        except Exception:
            logger.exception("Model price sync failed")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
