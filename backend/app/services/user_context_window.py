"""The context window a user entered for a model in the LLM Cost Table."""

import logging
import uuid

from sqlalchemy import or_, select

from app.db.models import LLMPricingOverride
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)


def user_context_window(user_id: uuid.UUID, model: str) -> int | None:
    """The user's own window for this model, by its name or as `provider/model`.

    Runs read it on every model turn, so a change counts at once in every process. It never
    fails a run: without an answer the limit Heym knows applies.
    """
    exact = LLMPricingOverride.model == model
    try:
        with SessionLocal() as db:
            return db.execute(
                select(LLMPricingOverride.context_window)
                .where(
                    LLMPricingOverride.user_id == user_id,
                    LLMPricingOverride.context_window.is_not(None),
                    or_(
                        exact, LLMPricingOverride.provider + "/" + LLMPricingOverride.model == model
                    ),
                )
                .order_by(exact.desc())
                .limit(1)
            ).scalar_one_or_none()
    except Exception as exc:
        logger.warning("Could not read the user's context window: %s", type(exc).__name__)
        return None
