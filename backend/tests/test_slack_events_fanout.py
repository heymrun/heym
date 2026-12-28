"""One events URL per Slack credential: scopes, DMs, redeliveries and who may listen."""

import hashlib
import hmac
import json
import time
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.requests import Request

from app.api import slack as slack_api
from app.services import slack_mention_channels
from app.services.slack_mention_channels import MentionedChannel, mention_channels
from app.services.slack_service import SlackApiError, SlackBotConfig

SECRET = "signing-secret"
CREDENTIAL = str(uuid.uuid4())


def _request(body: dict, *, secret: str = SECRET, extra: dict | None = None) -> Request:
    raw = json.dumps(body).encode()
    stamp = str(int(time.time()))
    signature = (
        "v0="
        + hmac.new(
            secret.encode(), f"v0:{stamp}:{raw.decode()}".encode(), hashlib.sha256
        ).hexdigest()
    )
    headers = Headers(
        {
            "content-type": "application/json",
            "x-slack-request-timestamp": stamp,
            "x-slack-signature": signature,
            **(extra or {}),
        }
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": headers.raw,
        "query_string": b"",
    }

    async def receive() -> dict:
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request(scope, receive)


def _event(event: dict, event_id: str | None = None) -> dict:
    return {"type": "event_callback", "event_id": event_id or uuid.uuid4().hex, "event": event}


DM = {"type": "message", "channel_type": "im", "channel": "D01", "user": "U1", "text": "hi"}
CHANNEL_MESSAGE = {
    "type": "message",
    "channel_type": "channel",
    "channel": "C01",
    "user": "U1",
    "text": "x",
}
MENTION = {"type": "app_mention", "channel": "C01", "user": "U1", "text": "<@B1> help"}
SUPPORT_MENTION = {**MENTION, "channel": "C0SUPPORT1"}
REACTION = {
    "type": "reaction_added",
    "user": "U1",
    "reaction": "eyes",
    "item": {"type": "message", "channel": "C01", "ts": "1.2"},
}


class EventScopeTests(unittest.TestCase):
    def _matches(self, scope: str, event: dict, **data: str) -> bool:
        return slack_api._event_matches({"slackEventScope": scope, **data}, {"event": event})

    def test_older_nodes_still_start_on_every_event(self) -> None:
        self.assertTrue(slack_api._event_matches({}, {"event": {"type": "reaction_added"}}))

    def test_direct_messages_only_start_on_dms(self) -> None:
        self.assertTrue(self._matches("directMessages", DM))
        self.assertFalse(self._matches("directMessages", CHANNEL_MESSAGE))

    def test_messages_skip_mentions_and_housekeeping(self) -> None:
        self.assertTrue(self._matches("messages", DM))
        self.assertTrue(self._matches("messages", CHANNEL_MESSAGE))
        self.assertFalse(self._matches("messages", MENTION))
        self.assertFalse(self._matches("messages", {**CHANNEL_MESSAGE, "subtype": "channel_join"}))
        self.assertTrue(self._matches("messages", {**CHANNEL_MESSAGE, "subtype": "file_share"}))

    def test_mentions_and_one_channel(self) -> None:
        self.assertTrue(self._matches("mentions", MENTION))
        self.assertFalse(self._matches("mentions", CHANNEL_MESSAGE))
        self.assertTrue(self._matches("channel", CHANNEL_MESSAGE, slackEventChannel="C01"))
        self.assertFalse(self._matches("channel", CHANNEL_MESSAGE, slackEventChannel="C02"))
        self.assertFalse(self._matches("channel", CHANNEL_MESSAGE))

    def test_reactions_only_start_when_one_is_added(self) -> None:
        self.assertTrue(self._matches("reactions", REACTION))
        self.assertFalse(self._matches("reactions", {**REACTION, "type": "reaction_removed"}))
        self.assertFalse(self._matches("reactions", {"type": "emoji_changed", "subtype": "add"}))
        self.assertFalse(self._matches("reactions", CHANNEL_MESSAGE))
        self.assertFalse(slack_api._event_matches({"slackEventScope": "reactions"}, {}))

    def test_message_scopes_never_start_on_reactions_or_emoji(self) -> None:
        for scope in ("messages", "directMessages", "mentions"):
            for event in (REACTION, {"type": "emoji_changed", "subtype": "add"}):
                self.assertFalse(self._matches(scope, event), (scope, event["type"]))
        self.assertFalse(self._matches("channel", REACTION, slackEventChannel="C01"))

    def test_messages_hear_private_channels_and_group_dms(self) -> None:
        for channel_type in ("group", "mpim"):
            event = {**CHANNEL_MESSAGE, "channel_type": channel_type}
            self.assertTrue(self._matches("messages", event), channel_type)
            self.assertFalse(self._matches("directMessages", event), channel_type)


class FilesOnlyTests(unittest.TestCase):
    FILE = {"id": "F0CASE001", "name": "claim.pdf"}

    def test_only_messages_with_files_start_it(self) -> None:
        data = {"slackEventScope": "channel", "slackEventChannel": "C01"}
        shared = {**CHANNEL_MESSAGE, "subtype": "file_share", "files": [self.FILE]}
        on = {**data, "slackEventFilesOnly": True}
        self.assertTrue(slack_api._event_matches(on, {"event": shared}))
        self.assertFalse(slack_api._event_matches(on, {"event": CHANNEL_MESSAGE}))
        self.assertFalse(slack_api._event_matches(on, {"event": {**CHANNEL_MESSAGE, "files": []}}))
        self.assertTrue(slack_api._event_matches(data, {"event": CHANNEL_MESSAGE}))

    def test_files_only_applies_to_every_event_scope(self) -> None:
        on = {"slackEventFilesOnly": True}
        self.assertFalse(slack_api._event_matches(on, {"event": {"type": "reaction_added"}}))
        self.assertTrue(slack_api._event_matches(on, {"event": {**DM, "files": [self.FILE]}}))

    def test_files_only_left_on_does_not_block_reactions(self) -> None:
        on = {"slackEventScope": "reactions", "slackEventFilesOnly": True}
        self.assertTrue(slack_api._event_matches(on, {"event": REACTION}))

    def test_the_bots_own_reaction_is_an_echo(self) -> None:
        authorizations = [{"user_id": "U0BOT1", "is_bot": True}]
        own = {"event": {**REACTION, "user": "U0BOT1"}, "authorizations": authorizations}
        self.assertTrue(slack_api._is_bot_echo(own))
        self.assertFalse(
            slack_api._is_bot_echo({"event": REACTION, "authorizations": authorizations})
        )

    def test_the_apps_own_upload_is_an_echo(self) -> None:
        upload = {**CHANNEL_MESSAGE, "user": "U0BOT1", "subtype": "file_share"}
        authorizations = [{"user_id": "U0BOT1", "is_bot": True}]
        self.assertTrue(slack_api._is_bot_echo({"event": upload, "authorizations": authorizations}))
        person = {"event": CHANNEL_MESSAGE, "authorizations": authorizations}
        self.assertFalse(slack_api._is_bot_echo(person))
        not_bot = [{"user_id": "U0BOT1", "is_bot": False}]
        self.assertFalse(slack_api._is_bot_echo({"event": upload, "authorizations": not_bot}))


def _workflow(*nodes: dict, owner: uuid.UUID | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), owner_id=owner or uuid.uuid4(), nodes=list(nodes))


def _trigger(node_id: str, **data: object) -> dict:
    return {"id": node_id, "type": "slackTrigger", "data": {"credentialId": CREDENTIAL, **data}}


class ListeningTriggerTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_active_triggers_in_workflows_whose_owner_may_use_the_credential(
        self,
    ) -> None:
        allowed = _workflow(
            _trigger("a"), _trigger("off", active=False), {"id": "x", "type": "llm", "data": {}}
        )
        stranger = _workflow(_trigger("b"))
        result = MagicMock()
        result.scalars.return_value = [allowed, stranger]
        db = AsyncMock()
        db.execute.return_value = result

        async def access(_db: object, _cred: uuid.UUID, owner_id: uuid.UUID) -> object:
            return object() if owner_id == allowed.owner_id else None

        with patch.object(slack_api, "get_accessible_credential", side_effect=access):
            targets = await slack_api._listening_triggers(db, CREDENTIAL)

        self.assertEqual(
            [(workflow.id, node_id) for workflow, node_id, _ in targets], [(allowed.id, "a")]
        )


class EventsEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        # The claim itself is a Postgres row, covered in test_slack_event_claims_postgres.
        claimed: set[tuple[str, str]] = set()

        async def claim(event_id: object, scope: str) -> bool:
            if not event_id:
                return True
            key = (str(event_id), scope)
            if key in claimed:
                return False
            claimed.add(key)
            return True

        patcher = patch.object(slack_api, "claim_slack_event", side_effect=claim)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _patches(self, targets: list, *, bot: bool = True) -> tuple:
        return (
            patch.object(slack_api, "_get_signing_secret", AsyncMock(return_value=SECRET)),
            patch.object(slack_api, "_listening_triggers", AsyncMock(return_value=targets)),
            patch.object(slack_api, "_is_bot_credential", AsyncMock(return_value=bot)),
            patch.object(slack_api, "_execute_workflow_background", new=AsyncMock()),
        )

    async def test_url_verification_answers_the_challenge(self) -> None:
        response = await slack_api.slack_events(
            CREDENTIAL, _request({"type": "url_verification", "challenge": "c1"})
        )
        self.assertEqual(response, {"challenge": "c1"})

    async def test_a_wrong_signature_is_refused(self) -> None:
        secret, *_ = self._patches([])
        with secret:
            with self.assertRaises(HTTPException) as caught:
                await slack_api.slack_events(CREDENTIAL, _request(_event(DM), secret="wrong"))
        self.assertEqual(caught.exception.status_code, 403)

    async def test_a_dm_starts_only_the_workflows_listening_for_it(self) -> None:
        dms = _workflow(_trigger("dm", slackEventScope="directMessages"))
        support = _workflow(_trigger("support", slackEventScope="channel", slackEventChannel="C09"))
        everything = _workflow(_trigger("all"))
        targets = [
            (dms, "dm", dms.nodes[0]["data"]),
            (support, "support", support.nodes[0]["data"]),
            (everything, "all", everything.nodes[0]["data"]),
        ]
        secret, listening, bot, background = self._patches(targets)
        with secret, listening, bot, background as run:
            response = await slack_api.slack_events(CREDENTIAL, _request(_event(DM)))

        self.assertEqual(response, {"ok": True})
        self.assertEqual([call.args[1] for call in run.call_args_list], ["dm", "all"])

    async def test_the_bots_own_post_and_a_redelivery_start_nothing(self) -> None:
        workflow = _workflow(_trigger("all"))
        targets = [(workflow, "all", workflow.nodes[0]["data"])]
        event_id = uuid.uuid4().hex
        secret, listening, bot, background = self._patches(targets)
        with secret, listening, bot, background as run:
            await slack_api.slack_events(CREDENTIAL, _request(_event({**DM, "bot_id": "B1"})))
            await slack_api.slack_events(CREDENTIAL, _request(_event(DM, event_id)))
            await slack_api.slack_events(
                CREDENTIAL, _request(_event(DM, event_id), extra={"x-slack-retry-num": "1"})
            )

        self.assertEqual(run.call_count, 1)

    async def test_a_credential_without_a_signing_secret_accepts_nothing(self) -> None:
        with patch.object(slack_api, "_get_signing_secret", AsyncMock(return_value=None)):
            with self.assertRaises(HTTPException) as caught:
                await slack_api.slack_events(CREDENTIAL, _request(_event(DM)))
        self.assertEqual(caught.exception.status_code, 400)

    async def test_a_mention_starts_only_the_workflows_that_listen_in_its_channel(self) -> None:
        support = _workflow(
            _trigger(
                "support", slackEventScope="mentions", slackMentionChannels="C0OTHER123, C0SUPPORT1"
            )
        )
        sales = _workflow(
            _trigger("sales", slackEventScope="mentions", slackMentionChannels="C0OTHER123")
        )
        anywhere = _workflow(_trigger("anywhere", slackEventScope="mentions"))
        targets = [
            (workflow, workflow.nodes[0]["id"], workflow.nodes[0]["data"])
            for workflow in (support, sales, anywhere)
        ]
        secret, listening, bot, background = self._patches(targets)
        with secret, listening, bot, background as run:
            await slack_api.slack_events(CREDENTIAL, _request(_event(SUPPORT_MENTION)))

        self.assertEqual([call.args[1] for call in run.call_args_list], ["support", "anywhere"])

    async def test_the_workflows_own_webhook_url_has_the_same_channel_filter(self) -> None:
        for channels, runs in (("C0SUPPORT1", 1), ("C0OTHER123", 0), ("", 1)):
            with self.subTest(channels=channels):
                workflow = _workflow(
                    _trigger("own", slackEventScope="mentions", slackMentionChannels=channels)
                )
                secret, _, bot, background = self._patches([])
                found = patch.object(
                    slack_api, "_find_workflow_by_node_id", AsyncMock(return_value=workflow)
                )
                with secret, bot, found, background as run:
                    response = await slack_api.slack_webhook(
                        "own", _request(_event(SUPPORT_MENTION))
                    )
                self.assertEqual(response, {"ok": True})
                self.assertEqual(run.call_count, runs)


class MentionChannelTests(unittest.IsolatedAsyncioTestCase):
    def _slack(self, answer: object, *, bot: bool = True) -> tuple:
        config = SlackBotConfig(bot_token="xoxb-test", signing_secret=SECRET) if bot else None
        side_effect = answer if isinstance(answer, Exception) else None
        return (
            patch.object(slack_mention_channels, "bot_credential", AsyncMock(return_value=config)),
            patch.object(
                slack_mention_channels.slack,
                "call_slack",
                return_value=answer,
                side_effect=side_effect,
            ),
        )

    async def _allows(self, channels: object, **data: object) -> bool:
        node_data = {"slackEventScope": "mentions", "slackMentionChannels": channels, **data}
        return await MentionedChannel(CREDENTIAL, {"event": SUPPORT_MENTION}).allowed_by(node_data)

    def test_the_list_takes_commas_spaces_lines_and_lists(self) -> None:
        for raw in ("C1, #ops", "C1,#ops,", " C1\n#ops ", ["C1", " #ops", "", None]):
            with self.subTest(raw=raw):
                self.assertEqual(mention_channels({"slackMentionChannels": raw}), ["C1", "#ops"])
        for raw in (None, "", " , ", []):
            with self.subTest(raw=raw):
                self.assertEqual(mention_channels({"slackMentionChannels": raw}), [])

    async def test_ids_are_compared_without_asking_slack(self) -> None:
        credential, call = self._slack({})
        with credential, call as asked:
            self.assertTrue(await self._allows("C0OTHER123, C0SUPPORT1"))
            self.assertFalse(await self._allows("C0OTHER123"))
            self.assertTrue(await self._allows(""))
        asked.assert_not_called()

    async def test_names_are_looked_up_once_for_all_triggers(self) -> None:
        credential, call = self._slack({"ok": True, "channel": {"name": "support"}})
        channel = MentionedChannel(CREDENTIAL, {"event": SUPPORT_MENTION})
        with credential, call as asked:
            allowed = [
                await channel.allowed_by(
                    {"slackEventScope": "mentions", "slackMentionChannels": channels}
                )
                for channels in ("#support, #sales", "Support", "#sales", "#support-de", "#")
            ]
        self.assertEqual(allowed, [True, True, False, False, False])
        asked.assert_called_once_with(
            "xoxb-test", "conversations.info", {"channel": "C0SUPPORT1"}, read=True
        )

    async def test_a_name_that_cannot_be_looked_up_starts_nothing(self) -> None:
        for answer, bot in ((SlackApiError("missing_scope"), True), ({}, True), ({}, False)):
            with self.subTest(answer=answer, bot=bot):
                credential, call = self._slack(answer, bot=bot)
                with credential, call:
                    self.assertFalse(await self._allows("#support"))
                    self.assertTrue(await self._allows("#support, C0SUPPORT1"))

    async def test_a_filter_left_from_another_scope_changes_nothing(self) -> None:
        for scope in ("all", "messages", "channel", None):
            with self.subTest(scope=scope):
                self.assertTrue(await self._allows("C0OTHER123", slackEventScope=scope))
        # `slackEventChannel` belongs to the `channel` scope and never limited mentions.
        self.assertTrue(await self._allows("", slackEventChannel="C0OTHER123"))


if __name__ == "__main__":
    unittest.main()
