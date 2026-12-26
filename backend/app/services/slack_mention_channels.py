"""The channels a Slack Trigger that starts on mentions is limited to.

An event names its channel by id only. Ids in the filter are compared as they are; a
`#name` needs the credential's bot token to ask Slack what the channel is called.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from app.db.session import async_session_maker
from app.services import slack_service as slack
from app.services.credential_sign_in import noting_ended_slack_token
from app.services.slack_interactions import bot_credential

logger = logging.getLogger("slack_webhook")

_CHANNEL_ID = re.compile(r"^[CGD][A-Z0-9]{6,}$")
_SEPARATORS = re.compile(r"[,\s]+")


def mention_channels(node_data: dict[str, Any]) -> list[str]:
    """The channel ids and names in `slackMentionChannels`; empty means every channel."""
    raw = node_data.get("slackMentionChannels")
    parts = raw if isinstance(raw, list) else _SEPARATORS.split(str(raw or ""))
    return [text for text in (str(part or "").strip() for part in parts) if text]


class MentionedChannel:
    """The channel one event came from. Its name is asked from Slack at most once."""

    def __init__(self, credential_id: str, body: dict[str, Any]) -> None:
        event = body.get("event")
        self._credential_id = credential_id
        self._channel_id = str(event.get("channel") or "") if isinstance(event, dict) else ""
        self._name: str | None = None

    async def allowed_by(self, node_data: dict[str, Any]) -> bool:
        """Whether the node's channel filter lets this event start a run.

        Only the `mentions` scope has the filter. A name that cannot be looked up does not
        match, so a filtered trigger never starts for a channel outside its list.
        """
        if node_data.get("slackEventScope") != "mentions":
            return True
        wanted = mention_channels(node_data)
        if not wanted or self._channel_id in wanted:
            return True
        names = {entry.lstrip("#").lower() for entry in wanted if not _CHANNEL_ID.match(entry)}
        names.discard("")
        return bool(names) and await self._channel_name() in names

    async def _channel_name(self) -> str:
        if self._name is None:
            self._name = await self._ask_slack()
        return self._name

    async def _ask_slack(self) -> str:
        if not self._channel_id:
            return ""
        async with async_session_maker() as db:
            config = await bot_credential(db, self._credential_id)
        if config is None:
            logger.warning(
                "Slack Trigger on credential %s filters mentions by channel name, which needs "
                "a Slack Bot credential; use channel ids",
                self._credential_id,
            )
            return ""

        def call() -> dict:
            with noting_ended_slack_token(self._credential_id, config.bot_token):
                return slack.call_slack(
                    config.bot_token,
                    "conversations.info",
                    {"channel": self._channel_id},
                    read=True,
                )

        try:
            channel = (await asyncio.to_thread(call)).get("channel")
        except slack.SlackApiError as exc:
            logger.warning("Slack channel %s could not be looked up: %s", self._channel_id, exc)
            return ""
        return str(channel.get("name") or "").lower() if isinstance(channel, dict) else ""
