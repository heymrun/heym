"""The credential list names a connection whose sign-in ended, on real PostgreSQL.

Requires a migrated PostgreSQL test database, like the other ``*_postgres`` suites.
Each test owns and removes only its random fixture rows.
"""

from __future__ import annotations

import asyncio
import uuid
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from asyncpg import CannotConnectNowError, PostgresConnectionError
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError

from app.api import credentials as credentials_api
from app.api import slack_bot
from app.db.models import Credential, CredentialShare, CredentialType, User
from app.db.session import SessionLocal, async_session_maker, engine
from app.models.schemas import CredentialUpdate
from app.services.credential_sign_in import note_refused_secret
from app.services.encryption import encrypt_config

_GOOGLE = {"client_id": "client", "client_secret": "client-secret", "access_token": "access"}


class EndedSignInPostgresTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await engine.dispose()
        try:
            async with asyncio.timeout(10):
                async with engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))
        except (OSError, TimeoutError, PostgresConnectionError, CannotConnectNowError) as exc:
            await engine.dispose()
            self.skipTest(f"PostgreSQL is unavailable ({type(exc).__name__})")
        except DBAPIError as exc:
            if not exc.connection_invalidated:
                raise
            await engine.dispose()
            self.skipTest("PostgreSQL connection is unavailable")
        self.owner_id, self.member_id = uuid.uuid4(), uuid.uuid4()
        self.sheets_id, self.slack_id = uuid.uuid4(), uuid.uuid4()
        async with async_session_maker() as db:
            for user_id in (self.owner_id, self.member_id):
                email = f"{user_id.hex[:12]}@example.com"
                db.add(User(id=user_id, email=email, hashed_password="test-only", name=email))
            await db.flush()
            db.add(
                Credential(
                    id=self.sheets_id,
                    owner_id=self.owner_id,
                    name="Sheets",
                    type=CredentialType.google_sheets,
                    encrypted_config=encrypt_config({**_GOOGLE, "refresh_token": "refresh-1"}),
                )
            )
            db.add(
                Credential(
                    id=self.slack_id,
                    owner_id=self.owner_id,
                    name="Slack",
                    type=CredentialType.slack_bot,
                    encrypted_config=encrypt_config({"bot_token": "xoxb-1"}),
                )
            )
            await db.flush()
            db.add(CredentialShare(credential_id=self.sheets_id, user_id=self.member_id))
            await db.commit()

    async def asyncTearDown(self) -> None:
        async with async_session_maker() as db:
            await db.execute(delete(User).where(User.id.in_((self.owner_id, self.member_id))))
            await db.commit()
        await engine.dispose()

    async def _ended(self, user_id: uuid.UUID, credential_id: uuid.UUID) -> bool:
        async with async_session_maker() as db:
            user = await db.get(User, user_id)
            entries = await credentials_api.list_credentials(user, db)
            by_type = await credentials_api._list_credentials_of_types(
                db, user, [CredentialType.google_sheets, CredentialType.slack_bot]
            )
        found = {entry.id: entry.sign_in_ended for entry in entries}
        self.assertEqual(found, {entry.id: entry.sign_in_ended for entry in by_type})
        return found[credential_id]

    async def _row(self, credential_id: uuid.UUID) -> Credential:
        async with async_session_maker() as db:
            return (
                await db.execute(select(Credential).where(Credential.id == credential_id))
            ).scalar_one()

    async def test_the_owner_and_a_member_it_is_shared_with_see_the_ended_sign_in(self) -> None:
        before = await self._row(self.sheets_id)
        self.assertFalse(await self._ended(self.owner_id, self.sheets_id))

        await asyncio.to_thread(note_refused_secret, self.sheets_id, "refresh-1")

        self.assertTrue(await self._ended(self.owner_id, self.sheets_id))
        self.assertTrue(await self._ended(self.member_id, self.sheets_id))
        self.assertFalse(await self._ended(self.owner_id, self.slack_id))
        after = await self._row(self.sheets_id)
        self.assertEqual(after.updated_at, before.updated_at)
        self.assertEqual(after.encrypted_config, before.encrypted_config)
        self.assertNotIn("refresh-1", after.refused_secret_hash)

    async def _update(self, credential_id: uuid.UUID, change: CredentialUpdate) -> bool:
        async with async_session_maker() as db:
            owner = await db.get(User, self.owner_id)
            answer = await credentials_api.update_credential(credential_id, change, owner, db)
            await db.commit()
        self.assertEqual(answer.sign_in_ended, await self._ended(self.owner_id, credential_id))
        return answer.sign_in_ended

    async def test_only_a_new_token_ends_it_and_no_other_edit(self) -> None:
        await asyncio.to_thread(note_refused_secret, self.sheets_id, "refresh-1")
        await asyncio.to_thread(note_refused_secret, self.slack_id, "xoxb-1")

        self.assertTrue(await self._update(self.sheets_id, CredentialUpdate(name="Sheets 2")))
        other_secret = CredentialUpdate(config={"signing_secret": "other"})
        self.assertTrue(await self._update(self.slack_id, other_secret))

        async with async_session_maker() as db:
            row = await db.get(Credential, self.sheets_id)
            row.encrypted_config = encrypt_config({**_GOOGLE, "refresh_token": "refresh-2"})
            await db.commit()
        self.assertFalse(await self._ended(self.owner_id, self.sheets_id))
        new_token = CredentialUpdate(config={"bot_token": "xoxb-2"})
        self.assertFalse(await self._update(self.slack_id, new_token))

    async def test_a_late_refusal_of_the_old_token_does_not_touch_the_new_one(self) -> None:
        await asyncio.to_thread(note_refused_secret, self.sheets_id, "refresh-0")
        self.assertFalse(await self._ended(self.owner_id, self.sheets_id))

    async def test_a_row_that_the_run_holds_locked_is_not_waited_for(self) -> None:
        def note_while_locked() -> None:
            with SessionLocal() as db:
                db.query(Credential).filter(
                    Credential.id == self.sheets_id
                ).with_for_update().first()
                note_refused_secret(self.sheets_id, "refresh-1")

        async with asyncio.timeout(10):
            await asyncio.to_thread(note_while_locked)
        self.assertFalse(await self._ended(self.owner_id, self.sheets_id))

    async def test_opening_the_workspace_notes_and_forgets_a_refused_bot_token(self) -> None:
        async def workspace() -> object:
            async with async_session_maker() as db:
                owner = await db.get(User, self.owner_id)
                return await slack_bot.slack_workspace(self.slack_id, owner, db)

        refusal = slack_bot.slack.SlackApiError("Slack API error", token_ended=True)
        with patch.object(slack_bot.slack, "call_slack", side_effect=refusal):
            with self.assertRaises(slack_bot.HTTPException):
                await workspace()
        self.assertTrue(await self._ended(self.owner_id, self.slack_id))

        with patch.object(slack_bot.slack, "call_slack", return_value={"team": "Example"}):
            self.assertEqual((await workspace()).team, "Example")
        self.assertFalse(await self._ended(self.owner_id, self.slack_id))
