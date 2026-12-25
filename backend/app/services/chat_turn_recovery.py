"""Continues chat turns whose process went away (see `chat_turns.py`).

Every process stamps the turns it runs. The main instance, which serves the chats, takes over
those without a stamp, also the ones it left behind itself when it restarted.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid

import sqlalchemy as sa

from app.db.session import async_session_maker
from app.services.chat_turns import HEARTBEAT_SECONDS, STALE_AFTER_SECONDS, WORKER_ID
from app.services.cluster import identity

logger = logging.getLogger(__name__)

# A few at a time, so a restart with many open chats does not hit the models all at once.
CLAIMS_PER_PASS = 3
# A process that shuts down releases its turns, but not at once: others that shut down with it
# must not take them.
RELEASED_AFTER_SECONDS = 10
HAND_OVER_TIMEOUT_SECONDS = 5.0

_SETTLE = sa.text(
    """
    WITH ended AS (
        UPDATE dashboard_conversations AS c SET is_running = false
        WHERE c.is_running
          AND NOT EXISTS (SELECT 1 FROM dashboard_chat_turns t WHERE t.conversation_id = c.id)
        RETURNING c.id
    )
    INSERT INTO chat_stream_events (conversation_id, payload, is_done)
    SELECT id, '', TRUE FROM ended
    """
)
_STAMP = sa.text(
    """
    UPDATE dashboard_chat_turns SET heartbeat_at = now()
    WHERE worker_id = :me AND conversation_id = ANY(:running)
    """
)
_TAKEN_OVER = sa.text(
    """
    SELECT conversation_id FROM dashboard_chat_turns
    WHERE conversation_id = ANY(:running) AND worker_id <> :me
    """
)
_CLAIM = sa.text(
    """
    UPDATE dashboard_chat_turns
    SET worker_id = :me, heartbeat_at = now(), recoveries = recoveries + 1
    WHERE conversation_id IN (
        SELECT conversation_id FROM dashboard_chat_turns
        WHERE heartbeat_at < now() - make_interval(secs => :stale)
        ORDER BY started_at LIMIT :few FOR UPDATE SKIP LOCKED
    )
    RETURNING conversation_id
    """
)
_RELEASE = sa.text(
    """
    UPDATE dashboard_chat_turns
    SET heartbeat_at = now() - make_interval(secs => :quiet) WHERE worker_id = :me
    """
)


async def settle_unknown_turns() -> None:
    """End conversations marked as running that have no turn to continue.

    They come from a version that did not record its turns.
    """
    async with async_session_maker() as db:
        await db.execute(_SETTLE)
        await db.commit()


class ChatTurnRecoveryService:
    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        """Stop this process's turns and leave them for the next one."""
        from app.api import chats

        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        with contextlib.suppress(Exception):
            await chats.hand_over(chats.running_here(), HAND_OVER_TIMEOUT_SECONDS)
            async with async_session_maker() as db:
                await db.execute(
                    _RELEASE,
                    {"me": WORKER_ID, "quiet": STALE_AFTER_SECONDS - RELEASED_AFTER_SECONDS},
                )
                await db.commit()

    async def _run_loop(self) -> None:
        in_touch = True
        while True:
            try:
                await self.keep_turns()
                # After a time without the database every turn looks left behind, also those of
                # processes that are fine: give them one pass to say so.
                if in_touch and identity.is_main():
                    await self.continue_left_turns()
                in_touch = True
            except Exception:
                in_touch = False
                logger.exception("Chat turn recovery pass failed")
            await asyncio.sleep(HEARTBEAT_SECONDS)

    async def keep_turns(self) -> None:
        """Stamp the turns that run here, and stop the ones another process has taken over."""
        from app.api import chats

        running = [uuid.UUID(conv_id) for conv_id in chats.running_here()]
        if not running:
            return
        async with async_session_maker() as db:
            await db.execute(_STAMP, {"me": WORKER_ID, "running": running})
            taken = await db.scalars(_TAKEN_OVER, {"me": WORKER_ID, "running": running})
            lost = [str(conversation_id) for conversation_id in taken]
            await db.commit()
        if lost:
            await chats.hand_over(lost, HAND_OVER_TIMEOUT_SECONDS)

    async def continue_left_turns(self) -> None:
        from app.api import chats

        async with async_session_maker() as db:
            claimed = await db.scalars(
                _CLAIM, {"me": WORKER_ID, "stale": STALE_AFTER_SECONDS, "few": CLAIMS_PER_PASS}
            )
            conversation_ids = list(claimed)
            await db.commit()
        for conversation_id in conversation_ids:
            logger.info("Continuing the chat turn of %s after a restart", conversation_id)
            try:
                await chats.continue_turn(conversation_id)
            except Exception:
                logger.exception("Could not continue the chat turn of %s", conversation_id)


chat_turn_recovery_service = ChatTurnRecoveryService()
