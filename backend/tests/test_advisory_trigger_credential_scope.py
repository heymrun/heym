"""A trigger receives only with a credential its workflow's owner can reach.

A node stores its credential by id, and a workflow shared with someone shows them that
id and the trigger's node id. The IMAP, RabbitMQ, Telegram, Slack and Discord triggers
read the credential by id alone, so pasting another user's id into a trigger of one's
own workflow received that user's mail, queue messages and webhook events
(GHSA-m783-xxxr-873v). These tests keep the users, credentials, shares and workflows in
PostgreSQL and check who receives.

Requires a reachable PostgreSQL instance with migrations applied, like the other
real-database tests (see AGENTS.md, "PostgreSQL Integration Tests").
"""

import asyncio
import hashlib
import hmac
import json
import time
import unittest
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from sqlalchemy import delete
from starlette.datastructures import Headers
from starlette.requests import Request

from app.api import discord as discord_api
from app.api import slack as slack_api
from app.api import telegram as telegram_api
from app.db.models import (
    Credential,
    CredentialShare,
    CredentialTeamShare,
    CredentialType,
    Team,
    TeamMember,
    User,
    Workflow,
)
from app.db.session import async_session_maker, engine
from app.services.encryption import encrypt_config
from app.services.imap_trigger_service import ImapCursor, ImapTriggerManager, _CursorClaim
from app.services.rabbitmq_consumer import RabbitMQConsumerManager

IMAP_CONFIG = {"imap_host": "imap.example.com", "imap_username": "owner", "imap_password": "pw"}
RABBITMQ_CONFIG = {"rabbitmq_host": "rabbitmq.internal", "rabbitmq_password": "pw"}


def _request(body: dict[str, Any], headers: Callable[[bytes], dict[str, str]]) -> Request:
    raw_body = json.dumps(body).encode()
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": Headers(headers(raw_body)).raw,
        "query_string": b"",
    }

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": raw_body, "more_body": False}

    return Request(scope, receive)


def _telegram_request(secret: str) -> Request:
    return _request(
        {"update_id": 1, "message": {"text": "hello"}},
        lambda _body: {"x-telegram-bot-api-secret-token": secret},
    )


def _slack_request(secret: str) -> Request:
    timestamp = str(int(time.time()))

    def headers(body: bytes) -> dict[str, str]:
        signed = hmac.new(secret.encode(), f"v0:{timestamp}:".encode() + body, hashlib.sha256)
        return {
            "x-slack-request-timestamp": timestamp,
            "x-slack-signature": f"v0={signed.hexdigest()}",
        }

    return _request({"type": "event_callback", "event": {"type": "message"}}, headers)


def _discord_request(key: Ed25519PrivateKey) -> Request:
    timestamp = str(int(time.time()))
    return _request(
        {"type": 2, "token": "t", "application_id": "1", "data": {"name": "ask"}},
        lambda body: {
            "x-signature-timestamp": timestamp,
            "x-signature-ed25519": key.sign(timestamp.encode() + body).hex(),
        },
    )


@dataclass(frozen=True)
class Hook:
    """One webhook trigger: its route, its credential, and how its sender signs a request."""

    name: str
    module: ModuleType
    route: Callable[[str, Request], Awaitable[dict[str, Any]]]
    node_type: str
    credential_type: CredentialType
    new_secret: Callable[[], Any]
    config: Callable[[Any], dict[str, Any]]
    request: Callable[[Any], Request]
    wrong_secret_status: int


HOOKS = (
    Hook(
        name="telegram",
        module=telegram_api,
        route=telegram_api.telegram_webhook,
        node_type="telegramTrigger",
        credential_type=CredentialType.telegram,
        new_secret=lambda: uuid.uuid4().hex,
        config=lambda secret: {"bot_token": "1:test", "secret_token": secret},
        request=_telegram_request,
        wrong_secret_status=403,
    ),
    Hook(
        name="slack",
        module=slack_api,
        route=slack_api.slack_webhook,
        node_type="slackTrigger",
        credential_type=CredentialType.slack_trigger,
        new_secret=lambda: uuid.uuid4().hex,
        config=lambda secret: {"signing_secret": secret},
        request=_slack_request,
        wrong_secret_status=403,
    ),
    Hook(
        name="discord",
        module=discord_api,
        route=discord_api.discord_webhook,
        node_type="discordTrigger",
        credential_type=CredentialType.discord_trigger,
        new_secret=Ed25519PrivateKey.generate,
        # What a Discord credential stores is the app's public key, which Discord publishes.
        config=lambda key: {"public_key": key.public_key().public_bytes_raw().hex()},
        request=_discord_request,
        wrong_secret_status=401,
    ),
)


def _trigger(hook: Hook, node_id: str, credential_id: uuid.UUID) -> dict[str, Any]:
    return {"id": node_id, "type": hook.node_type, "data": {"credentialId": str(credential_id)}}


def _receive_workflow(owner_id: uuid.UUID, credential_id: uuid.UUID | str) -> SimpleNamespace:
    """A workflow of `owner_id` with one RabbitMQ receive node on the credential."""
    node = {
        "id": "queue",
        "type": "rabbitmq",
        "data": {
            "rabbitmqOperation": "receive",
            "credentialId": str(credential_id),
            "rabbitmqQueueName": "orders",
        },
    }
    return SimpleNamespace(id=uuid.uuid4(), owner_id=owner_id, nodes=[node])


class RealPostgresTriggerCredentialScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await engine.dispose()
        self.owner_id = uuid.uuid4()
        self.other_id = uuid.uuid4()
        self.team_id = uuid.uuid4()
        async with async_session_maker() as session:
            session.add_all(
                [
                    User(
                        id=user_id,
                        email=f"trigger-{label}-{user_id.hex[:12]}@example.com",
                        hashed_password="x",
                        name=label,
                    )
                    for user_id, label in ((self.owner_id, "owner"), (self.other_id, "other"))
                ]
            )
            await session.flush()
            session.add(Team(id=self.team_id, name="Trigger team", creator_id=self.owner_id))
            await session.flush()
            session.add(TeamMember(id=uuid.uuid4(), team_id=self.team_id, user_id=self.other_id))
            await session.commit()

    async def asyncTearDown(self) -> None:
        user_ids = [self.owner_id, self.other_id]
        async with async_session_maker() as session:
            await session.execute(delete(Workflow).where(Workflow.owner_id.in_(user_ids)))
            await session.execute(delete(Credential).where(Credential.owner_id.in_(user_ids)))
            await session.execute(delete(TeamMember).where(TeamMember.team_id == self.team_id))
            await session.execute(delete(Team).where(Team.id == self.team_id))
            await session.execute(delete(User).where(User.id.in_(user_ids)))
            await session.commit()
        await engine.dispose()

    async def _credential(
        self,
        owner_id: uuid.UUID,
        credential_type: CredentialType,
        config: dict[str, Any],
        *,
        created_days_ago: int = 0,
    ) -> uuid.UUID:
        credential_id = uuid.uuid4()
        async with async_session_maker() as session:
            session.add(
                Credential(
                    id=credential_id,
                    owner_id=owner_id,
                    name=f"trigger-{credential_id.hex[:12]}",
                    type=credential_type,
                    encrypted_config=encrypt_config(config),
                    created_at=datetime.now(timezone.utc) - timedelta(days=created_days_ago),
                )
            )
            await session.commit()
        return credential_id

    async def _own_trigger(
        self,
        hook: Hook,
        owner_id: uuid.UUID,
        node_id: str,
        secret: Any,
        *,
        credential_created_days_ago: int = 0,
    ) -> dict[str, Any]:
        """A trigger node on a new credential of `owner_id` that holds `secret`."""
        credential_id = await self._credential(
            owner_id,
            hook.credential_type,
            hook.config(secret),
            created_days_ago=credential_created_days_ago,
        )
        return _trigger(hook, node_id, credential_id)

    async def _share_with_other(self, credential_id: uuid.UUID, *, through_team: bool) -> None:
        async with async_session_maker() as session:
            if through_team:
                session.add(CredentialTeamShare(credential_id=credential_id, team_id=self.team_id))
            else:
                session.add(CredentialShare(credential_id=credential_id, user_id=self.other_id))
            await session.commit()

    async def _remove_shares(self, credential_id: uuid.UUID) -> None:
        async with async_session_maker() as session:
            for share in (CredentialShare, CredentialTeamShare):
                await session.execute(delete(share).where(share.credential_id == credential_id))
            await session.commit()

    async def _workflow(
        self,
        owner_id: uuid.UUID,
        nodes: list[dict[str, Any]],
        *,
        created_days_ago: int = 0,
        saved_minutes_ago: int = 0,
    ) -> uuid.UUID:
        workflow_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        async with async_session_maker() as session:
            session.add(
                Workflow(
                    id=workflow_id,
                    owner_id=owner_id,
                    name=f"trigger-{workflow_id.hex[:12]}",
                    nodes=nodes,
                    edges=[],
                    created_at=now - timedelta(days=created_days_ago),
                    updated_at=now - timedelta(minutes=saved_minutes_ago),
                )
            )
            await session.commit()
        return workflow_id

    async def _delete_workflow(self, workflow_id: uuid.UUID) -> None:
        async with async_session_maker() as session:
            await session.execute(delete(Workflow).where(Workflow.id == workflow_id))
            await session.commit()

    async def _deliver(self, hook: Hook, node_id: str, secret: Any) -> tuple[int, uuid.UUID | None]:
        """Send an event signed with `secret` to the node's webhook URL.

        Returns the HTTP status and the workflow the route started, if it started one.
        """
        with (
            patch.object(hook.module, "_execute_workflow_background", MagicMock()) as run,
            patch.object(hook.module, "spawn_background_task", MagicMock()),
        ):
            try:
                await hook.route(node_id, hook.request(secret))
            except HTTPException as exc:
                return exc.status_code, None
        return 200, run.call_args.args[0].id if run.called else None

    async def _imap_fetches(self, owner_id: uuid.UUID, credential_id: uuid.UUID) -> AsyncMock:
        """Poll an IMAP Trigger in a workflow of `owner_id`; the mailbox fetch it made, if any."""
        manager = ImapTriggerManager()
        node = {"id": "inbox", "type": "imapTrigger", "data": {"credentialId": str(credential_id)}}
        fetch = AsyncMock(return_value=(ImapCursor("1", 0), []))
        with patch.multiple(
            manager,
            _claim_cursor=AsyncMock(return_value=_CursorClaim(due=True)),
            _fetch_node_messages=fetch,
            _insert_baseline=AsyncMock(),
        ):
            await manager._poll_workflow_node(
                SimpleNamespace(id=uuid.uuid4(), owner_id=owner_id), node
            )
        return fetch

    async def _rabbitmq_configs(self, *workflows: SimpleNamespace) -> list[dict[str, Any] | None]:
        """Sync consumers for the receive workflows; the config each one starts with."""
        manager = RabbitMQConsumerManager()
        start = AsyncMock()
        with (
            patch.object(
                manager,
                "_get_workflows_with_rabbitmq_receive",
                AsyncMock(return_value=list(workflows)),
            ),
            patch.object(manager, "_start_consumer", start),
        ):
            await manager._sync_consumers()
            await asyncio.gather(*(c.start_task for c in manager._consumers.values()))
        started = {call.args[0].workflow_id: call.args[1] for call in start.await_args_list}
        return [started[workflow.id] for workflow in workflows]

    async def test_imap_trigger_opens_the_mailbox_only_for_an_owner_who_may_use_it(self) -> None:
        credential_id = await self._credential(self.owner_id, CredentialType.imap, IMAP_CONFIG)

        refused = await self._imap_fetches(self.other_id, credential_id)
        refused.assert_not_awaited()

        owned = await self._imap_fetches(self.owner_id, credential_id)
        owned.assert_awaited_once_with(IMAP_CONFIG, None)

        for through_team in (False, True):
            with self.subTest(through_team=through_team):
                await self._share_with_other(credential_id, through_team=through_team)
                shared = await self._imap_fetches(self.other_id, credential_id)
                shared.assert_awaited_once_with(IMAP_CONFIG, None)

                await self._remove_shares(credential_id)
                removed = await self._imap_fetches(self.other_id, credential_id)
                removed.assert_not_awaited()

    async def test_imap_trigger_refuses_an_accessible_credential_of_another_type(self) -> None:
        credential_id = await self._credential(
            self.owner_id, CredentialType.rabbitmq, RABBITMQ_CONFIG
        )

        fetch = await self._imap_fetches(self.owner_id, credential_id)

        fetch.assert_not_awaited()

    async def test_rabbitmq_consumer_gets_a_config_only_for_an_owner_who_may_use_it(self) -> None:
        credential_id = await self._credential(
            self.owner_id, CredentialType.rabbitmq, RABBITMQ_CONFIG
        )

        owned = _receive_workflow(self.owner_id, credential_id)
        other = _receive_workflow(self.other_id, credential_id)

        # Both workflows name the same credential in one sync: the node of the owner who
        # may not use it is kept, with no config to connect with.
        self.assertEqual(await self._rabbitmq_configs(owned, other), [RABBITMQ_CONFIG, None])

        for through_team in (False, True):
            with self.subTest(through_team=through_team):
                await self._share_with_other(credential_id, through_team=through_team)
                self.assertEqual(await self._rabbitmq_configs(other), [RABBITMQ_CONFIG])

                await self._remove_shares(credential_id)
                self.assertEqual(await self._rabbitmq_configs(other), [None])

    async def test_rabbitmq_another_spelling_of_the_id_does_not_take_the_owners_config(
        self,
    ) -> None:
        """Upper case, no hyphens and braces all name the same credential."""
        credential_id = await self._credential(
            self.owner_id, CredentialType.rabbitmq, RABBITMQ_CONFIG
        )
        spellings = (str(credential_id).upper(), credential_id.hex, f"{{{credential_id}}}")

        configs = await self._rabbitmq_configs(
            _receive_workflow(self.owner_id, credential_id),
            *(_receive_workflow(self.other_id, spelling) for spelling in spellings),
        )
        self.assertEqual(configs, [RABBITMQ_CONFIG, None, None, None])

        # The owner may spell the id any way.
        for spelling in spellings:
            with self.subTest(spelling=spelling):
                own = _receive_workflow(self.owner_id, spelling)
                self.assertEqual(await self._rabbitmq_configs(own), [RABBITMQ_CONFIG])

    async def test_rabbitmq_reports_a_refused_credential_and_does_not_connect(self) -> None:
        credential_id = await self._credential(
            self.owner_id, CredentialType.rabbitmq, RABBITMQ_CONFIG
        )
        manager = RabbitMQConsumerManager()
        workflow = _receive_workflow(self.other_id, credential_id)

        with (
            patch.object(
                manager, "_get_workflows_with_rabbitmq_receive", AsyncMock(return_value=[workflow])
            ),
            patch(
                "app.services.rabbitmq_consumer.aio_pika.connect_robust", new=AsyncMock()
            ) as connect,
            self.assertLogs("rabbitmq_consumer", level="ERROR") as logs,
        ):
            await manager._sync_consumers()
            await asyncio.gather(*(c.start_task for c in manager._consumers.values()))

        connect.assert_not_called()
        self.assertIn(f"Credential {credential_id} not found or unreadable", logs.output[0])

    async def test_a_pasted_credential_id_receives_no_webhook_events(self) -> None:
        for hook in HOOKS:
            with self.subTest(hook=hook.name):
                secret = hook.new_secret()
                node_id = f"node_{uuid.uuid4().hex}"
                nodes = [await self._own_trigger(hook, self.owner_id, node_id, secret)]
                owner_workflow = await self._workflow(self.owner_id, nodes, saved_minutes_ago=5)
                await self._workflow(self.other_id, nodes)

                with self.assertLogs("trigger_webhook_lookup", level="WARNING") as logs:
                    delivered = await self._deliver(hook, node_id, secret)
                self.assertEqual(delivered, (200, owner_workflow))
                self.assertIn("credential is missing or not available", logs.output[0])

                await self._delete_workflow(owner_workflow)
                self.assertEqual(await self._deliver(hook, node_id, secret), (404, None))

    async def test_webhook_events_reach_the_owner_and_those_the_credential_is_shared_with(
        self,
    ) -> None:
        for hook in HOOKS:
            secret = hook.new_secret()
            credential_id = await self._credential(
                self.owner_id, hook.credential_type, hook.config(secret)
            )

            with self.subTest(hook=hook.name, grant="owner"):
                node_id = f"node_{uuid.uuid4().hex}"
                workflow_id = await self._workflow(
                    self.owner_id, [_trigger(hook, node_id, credential_id)]
                )
                self.assertEqual(await self._deliver(hook, node_id, secret), (200, workflow_id))

            for through_team in (False, True):
                with self.subTest(hook=hook.name, through_team=through_team):
                    node_id = f"node_{uuid.uuid4().hex}"
                    workflow_id = await self._workflow(
                        self.other_id, [_trigger(hook, node_id, credential_id)]
                    )

                    await self._share_with_other(credential_id, through_team=through_team)
                    self.assertEqual(await self._deliver(hook, node_id, secret), (200, workflow_id))

                    await self._remove_shares(credential_id)
                    self.assertEqual(await self._deliver(hook, node_id, secret), (404, None))

    async def test_a_copy_on_the_shared_credential_receives_when_it_was_saved_last(self) -> None:
        """A copied workflow keeps its node ids, and the copy runs the bot once it is saved.

        The owner's trigger may still be on or switched off: the copy was saved last and
        its owner may use the shared credential, so the event runs there either way.
        """
        for hook in HOOKS:
            for owner_trigger_active in (True, False):
                with self.subTest(hook=hook.name, owner_trigger_active=owner_trigger_active):
                    secret = hook.new_secret()
                    node_id = f"node_{uuid.uuid4().hex}"
                    credential_id = await self._credential(
                        self.owner_id, hook.credential_type, hook.config(secret)
                    )
                    await self._share_with_other(credential_id, through_team=False)
                    trigger = _trigger(hook, node_id, credential_id)
                    owner_trigger = {
                        **trigger,
                        "data": {**trigger["data"], "active": owner_trigger_active},
                    }
                    await self._workflow(
                        self.owner_id, [owner_trigger], created_days_ago=30, saved_minutes_ago=10
                    )
                    copy = await self._workflow(self.other_id, [trigger])

                    self.assertEqual(await self._deliver(hook, node_id, secret), (200, copy))

    async def test_an_owners_copy_on_a_second_credential_receives_when_it_was_saved_last(
        self,
    ) -> None:
        """One owner, one Discord app, two credentials: the workflow saved last receives."""
        hook = next(hook for hook in HOOKS if hook.name == "discord")
        for old_trigger_active in (True, False):
            with self.subTest(old_trigger_active=old_trigger_active):
                key = hook.new_secret()
                node_id = f"node_{uuid.uuid4().hex}"
                old_trigger = await self._own_trigger(
                    hook, self.owner_id, node_id, key, credential_created_days_ago=10
                )
                old_trigger["data"]["active"] = old_trigger_active
                await self._workflow(self.owner_id, [old_trigger], saved_minutes_ago=10)
                copy = await self._workflow(
                    self.owner_id,
                    [
                        await self._own_trigger(
                            hook, self.owner_id, node_id, key, credential_created_days_ago=2
                        )
                    ],
                    saved_minutes_ago=5,
                )
                # Another owner's copied key, older than the copy's credential and saved last.
                await self._workflow(
                    self.other_id,
                    [
                        await self._own_trigger(
                            hook, self.other_id, node_id, key, credential_created_days_ago=5
                        )
                    ],
                )

                self.assertEqual(await self._deliver(hook, node_id, key), (200, copy))

    async def test_a_copied_key_in_another_owners_credential_does_not_take_the_events(self) -> None:
        """A Discord public key is published, so anyone can store it in a credential."""
        hook = next(hook for hook in HOOKS if hook.name == "discord")
        key = hook.new_secret()
        node_id = f"node_{uuid.uuid4().hex}"
        owner_nodes = [
            await self._own_trigger(
                hook, self.owner_id, node_id, key, credential_created_days_ago=10
            )
        ]
        copied_nodes = [await self._own_trigger(hook, self.other_id, node_id, key)]

        await self._workflow(self.owner_id, owner_nodes, created_days_ago=30, saved_minutes_ago=20)
        owner_latest = await self._workflow(
            self.owner_id, owner_nodes, created_days_ago=10, saved_minutes_ago=10
        )
        # The most recently saved of all, on a credential newer than the owner's.
        await self._workflow(self.other_id, copied_nodes, created_days_ago=20)

        self.assertEqual(await self._deliver(hook, node_id, key), (200, owner_latest))

    async def test_an_older_credential_that_does_not_verify_does_not_lift_a_copied_key(
        self,
    ) -> None:
        """Naming any older credential in a second workflow must not put its owner first."""
        hook = next(hook for hook in HOOKS if hook.name == "discord")
        for copied_key_saved_last in (True, False):
            with self.subTest(copied_key_saved_last=copied_key_saved_last):
                key = hook.new_secret()
                node_id = f"node_{uuid.uuid4().hex}"
                owner_trigger = await self._own_trigger(
                    hook, self.owner_id, node_id, key, credential_created_days_ago=10
                )
                owner_workflow = await self._workflow(
                    self.owner_id, [owner_trigger], saved_minutes_ago=10
                )
                older_id = await self._credential(
                    self.other_id, CredentialType.imap, IMAP_CONFIG, created_days_ago=30
                )
                await self._workflow(
                    self.other_id,
                    [_trigger(hook, node_id, older_id)],
                    saved_minutes_ago=5 if copied_key_saved_last else 0,
                )
                await self._workflow(
                    self.other_id,
                    [await self._own_trigger(hook, self.other_id, node_id, key)],
                    saved_minutes_ago=0 if copied_key_saved_last else 5,
                )

                self.assertEqual(await self._deliver(hook, node_id, key), (200, owner_workflow))

    async def test_an_older_workflow_that_gets_the_node_later_does_not_take_the_events(
        self,
    ) -> None:
        """The age that counts is the credential's, not the workflow's.

        An owner whose workflow is older than the first owner's adds a trigger with the
        same node id to it later, on a new credential that holds the same published
        Discord key. The first owner's credential is the older one, so their workflow
        still receives.
        """
        hook = next(hook for hook in HOOKS if hook.name == "discord")
        key = hook.new_secret()
        node_id = f"node_{uuid.uuid4().hex}"
        owner_workflow = await self._workflow(
            self.owner_id,
            [
                await self._own_trigger(
                    hook, self.owner_id, node_id, key, credential_created_days_ago=10
                )
            ],
            created_days_ago=10,
            saved_minutes_ago=10,
        )
        # Created before the first owner's workflow; the node arrives with a save made now.
        await self._workflow(
            self.other_id,
            [await self._own_trigger(hook, self.other_id, node_id, key)],
            created_days_ago=30,
        )

        self.assertEqual(await self._deliver(hook, node_id, key), (200, owner_workflow))

    async def test_a_malformed_node_with_the_same_id_does_not_break_the_webhook(self) -> None:
        """A save accepts any JSON as a node's `data`; such a node is no trigger."""
        for hook in HOOKS:
            with self.subTest(hook=hook.name):
                secret = hook.new_secret()
                node_id = f"node_{uuid.uuid4().hex}"
                owner_workflow = await self._workflow(
                    self.owner_id,
                    [await self._own_trigger(hook, self.owner_id, node_id, secret)],
                    saved_minutes_ago=5,
                )
                for data in ("x", ["x"], None):
                    await self._workflow(
                        self.other_id, [{"id": node_id, "type": hook.node_type, "data": data}]
                    )

                self.assertEqual(await self._deliver(hook, node_id, secret), (200, owner_workflow))

                await self._delete_workflow(owner_workflow)
                self.assertEqual(await self._deliver(hook, node_id, secret), (404, None))

    async def test_a_credential_that_cannot_be_checked_does_not_break_the_webhook(self) -> None:
        """A credential stores any JSON; a secret the check cannot handle is one owner's."""
        unusable = (
            ("telegram", {"bot_token": "1:test", "secret_token": "caf\u00e9"}),
            ("slack", {"signing_secret": 123}),
            ("slack", {"signing_secret": "\ud800"}),
            ("discord", {"public_key": 123}),
        )
        hooks = {hook.name: hook for hook in HOOKS}
        for name, config in unusable:
            hook = hooks[name]
            with self.subTest(hook=name, config=config):
                secret = hook.new_secret()
                node_id = f"node_{uuid.uuid4().hex}"
                owner_workflow = await self._workflow(
                    self.owner_id,
                    [await self._own_trigger(hook, self.owner_id, node_id, secret)],
                    saved_minutes_ago=5,
                )
                credential_id = await self._credential(self.other_id, hook.credential_type, config)
                # Saved last, so its credential is the first the lookup checks.
                await self._workflow(self.other_id, [_trigger(hook, node_id, credential_id)])

                self.assertEqual(await self._deliver(hook, node_id, secret), (200, owner_workflow))

    async def test_a_reused_node_id_still_delivers_by_the_credential_that_verifies(self) -> None:
        """Templates copy node ids, so two owners with their own bots can share one."""
        for hook in HOOKS:
            with self.subTest(hook=hook.name):
                node_id = f"node_{uuid.uuid4().hex}"
                expected = {}
                for age, user_id in enumerate((self.owner_id, self.other_id)):
                    secret = hook.new_secret()
                    nodes = [await self._own_trigger(hook, user_id, node_id, secret)]
                    workflow_id = await self._workflow(user_id, nodes, created_days_ago=10 - age)
                    expected[workflow_id] = secret

                for workflow_id, secret in expected.items():
                    self.assertEqual(await self._deliver(hook, node_id, secret), (200, workflow_id))

    async def test_a_second_node_with_the_same_id_does_not_lend_its_credential(self) -> None:
        """The route reads the credential of the trigger node, not of any node with its id."""
        for hook in HOOKS:
            with self.subTest(hook=hook.name):
                owner_secret, own_secret = hook.new_secret(), hook.new_secret()
                node_id = f"node_{uuid.uuid4().hex}"
                # The first node only borrows the trigger's id: it is not a trigger, and it
                # names the credential of an owner who has no workflow on this id.
                borrowed = await self._own_trigger(hook, self.owner_id, node_id, owner_secret)
                workflow_id = await self._workflow(
                    self.other_id,
                    [
                        {**borrowed, "type": "set"},
                        await self._own_trigger(hook, self.other_id, node_id, own_secret),
                    ],
                )

                self.assertEqual(
                    await self._deliver(hook, node_id, owner_secret),
                    (hook.wrong_secret_status, None),
                )
                self.assertEqual(await self._deliver(hook, node_id, own_secret), (200, workflow_id))


if __name__ == "__main__":
    unittest.main()
