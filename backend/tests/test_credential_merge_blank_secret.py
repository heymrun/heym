"""Regression test for credential updates wiping secrets on edit.

Editing a credential without re-entering its secret sent the blank secret to
PUT /api/credentials/{id}, and merge_credential_config_for_update returned the
incoming config verbatim for these types, so validate_credential_config
rejected the update with HTTP 400. A blank secret now keeps the stored value
and a non-blank one replaces it, the same rule bearer and custom already
follow. Grist is the exception: a blank server_url keeps the stored one, but
a changed server never inherits the stored key.
"""

import unittest
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api.credentials import (
    merge_credential_config_for_update,
    update_credential,
    validate_credential_config,
)
from app.db.models import Credential, CredentialType
from app.models.schemas import CredentialUpdate


def make_result(value: object) -> MagicMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


# (type, stored config, incoming edit config, expected merged config)
BLANK_KEEPS_STORED_CASES = [
    (
        CredentialType.openai,
        {"api_key": "sk-stored"},
        {"api_key": ""},
        {"api_key": "sk-stored"},
    ),
    (
        CredentialType.google,
        {"api_key": "google-stored"},
        {"api_key": ""},
        {"api_key": "google-stored"},
    ),
    (
        CredentialType.elevenlabs,
        {"api_key": "eleven-stored"},
        {"api_key": ""},
        {"api_key": "eleven-stored"},
    ),
    (
        CredentialType.discord,
        {"webhook_url": "https://discord.com/api/webhooks/stored"},
        {"webhook_url": ""},
        {"webhook_url": "https://discord.com/api/webhooks/stored"},
    ),
    (
        CredentialType.discord_trigger,
        {"public_key": "public-stored"},
        {"public_key": ""},
        {"public_key": "public-stored"},
    ),
    (
        CredentialType.slack,
        {"webhook_url": "https://hooks.slack.com/services/stored"},
        {"webhook_url": ""},
        {"webhook_url": "https://hooks.slack.com/services/stored"},
    ),
    (
        CredentialType.slack_trigger,
        {"signing_secret": "signing-stored"},
        {"signing_secret": ""},
        {"signing_secret": "signing-stored"},
    ),
    (
        CredentialType.pgvector,
        {"openai_api_key": "sk-stored"},
        {"openai_api_key": ""},
        {"openai_api_key": "sk-stored"},
    ),
    (
        CredentialType.flaresolverr,
        {"flaresolverr_url": "http://localhost:8191/v1"},
        {"flaresolverr_url": ""},
        {"flaresolverr_url": "http://localhost:8191/v1"},
    ),
    (
        CredentialType.grist,
        {"api_key": "grist-stored", "server_url": "https://grist.example.com"},
        {"api_key": "", "server_url": ""},
        {"api_key": "grist-stored", "server_url": "https://grist.example.com"},
    ),
]

# (type, stored config, incoming edit config, expected merged config)
NEW_VALUE_REPLACES_CASES = [
    (
        CredentialType.openai,
        {"api_key": "sk-stored"},
        {"api_key": "sk-new"},
        {"api_key": "sk-new"},
    ),
    (
        CredentialType.google,
        {"api_key": "google-stored"},
        {"api_key": "google-new"},
        {"api_key": "google-new"},
    ),
    (
        CredentialType.elevenlabs,
        {"api_key": "eleven-stored"},
        {"api_key": "eleven-new"},
        {"api_key": "eleven-new"},
    ),
    (
        CredentialType.discord,
        {"webhook_url": "https://discord.com/api/webhooks/stored"},
        {"webhook_url": "https://discord.com/api/webhooks/new"},
        {"webhook_url": "https://discord.com/api/webhooks/new"},
    ),
    (
        CredentialType.discord_trigger,
        {"public_key": "public-stored"},
        {"public_key": "public-new"},
        {"public_key": "public-new"},
    ),
    (
        CredentialType.slack,
        {"webhook_url": "https://hooks.slack.com/services/stored"},
        {"webhook_url": "https://hooks.slack.com/services/new"},
        {"webhook_url": "https://hooks.slack.com/services/new"},
    ),
    (
        CredentialType.slack_trigger,
        {"signing_secret": "signing-stored"},
        {"signing_secret": "signing-new"},
        {"signing_secret": "signing-new"},
    ),
    (
        CredentialType.pgvector,
        {"openai_api_key": "sk-stored"},
        {"openai_api_key": "sk-new"},
        {"openai_api_key": "sk-new"},
    ),
    (
        CredentialType.flaresolverr,
        {"flaresolverr_url": "http://localhost:8191/v1"},
        {"flaresolverr_url": "http://localhost:8192/v1"},
        {"flaresolverr_url": "http://localhost:8192/v1"},
    ),
    (
        CredentialType.grist,
        {"api_key": "grist-stored", "server_url": "https://grist.example.com"},
        {"api_key": "grist-new", "server_url": "https://grist.example.com"},
        {"api_key": "grist-new", "server_url": "https://grist.example.com"},
    ),
]

# (type, config a create with a blank secret would send)
BLANK_CREATE_CASES = [
    (CredentialType.openai, {"api_key": ""}),
    (CredentialType.google, {"api_key": ""}),
    (CredentialType.elevenlabs, {"api_key": ""}),
    (CredentialType.discord, {"webhook_url": ""}),
    (CredentialType.discord_trigger, {"public_key": ""}),
    (CredentialType.slack, {"webhook_url": ""}),
    (CredentialType.slack_trigger, {"signing_secret": ""}),
    (CredentialType.pgvector, {"openai_api_key": ""}),
    (CredentialType.grist, {"api_key": "", "server_url": "https://grist.example.com"}),
    (CredentialType.grist, {"api_key": "grist-key", "server_url": ""}),
    (CredentialType.flaresolverr, {"flaresolverr_url": ""}),
]


class TestBlankSecretKeepsStoredValue(unittest.TestCase):
    def test_blank_secret_keeps_stored_value(self) -> None:
        for credential_type, stored, incoming, expected in BLANK_KEEPS_STORED_CASES:
            with self.subTest(credential_type=credential_type):
                merged = merge_credential_config_for_update(credential_type, stored, incoming)
                self.assertEqual(merged, expected)

    def test_new_value_replaces_stored_value(self) -> None:
        for credential_type, stored, incoming, expected in NEW_VALUE_REPLACES_CASES:
            with self.subTest(credential_type=credential_type):
                merged = merge_credential_config_for_update(credential_type, stored, incoming)
                self.assertEqual(merged, expected)

    def test_create_with_blank_secret_still_returns_400(self) -> None:
        for credential_type, config in BLANK_CREATE_CASES:
            with self.subTest(credential_type=credential_type, config=config):
                with self.assertRaises(HTTPException) as ctx:
                    validate_credential_config(credential_type, config)
                self.assertEqual(ctx.exception.status_code, 400)


class TestGristCredentialMerge(unittest.TestCase):
    def _stored_config(self) -> dict:
        return {"api_key": "grist-stored", "server_url": "https://grist.example.com"}

    def test_new_server_url_with_blank_key_drops_the_key(self) -> None:
        merged = merge_credential_config_for_update(
            CredentialType.grist,
            self._stored_config(),
            {"api_key": "", "server_url": "https://other.example.com"},
        )
        self.assertEqual(merged["server_url"], "https://other.example.com")
        self.assertNotIn("api_key", merged)
        # The stored key belongs to the old server, so the update cannot pass
        # validation without a key for the new server.
        with self.assertRaises(HTTPException) as ctx:
            validate_credential_config(CredentialType.grist, merged)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_new_server_url_with_new_key_replaces_both(self) -> None:
        merged = merge_credential_config_for_update(
            CredentialType.grist,
            self._stored_config(),
            {"api_key": "grist-new", "server_url": "https://other.example.com"},
        )
        self.assertEqual(
            merged,
            {"api_key": "grist-new", "server_url": "https://other.example.com"},
        )
        validate_credential_config(CredentialType.grist, merged)


class TestRenameCredentialKeepsSecret(unittest.IsolatedAsyncioTestCase):
    async def test_put_rename_with_blank_secret_keeps_stored_key(self) -> None:
        user_id = uuid.uuid4()
        credential_id = uuid.uuid4()
        now = datetime.now(UTC)
        current_user = MagicMock(id=user_id)
        credential = Credential(
            id=credential_id,
            owner_id=user_id,
            name="OpenAI",
            type=CredentialType.openai,
            encrypted_config="encrypted",
        )
        credential.created_at = now
        credential.updated_at = now
        db = AsyncMock()
        # First query loads the credential; the rename check finds no duplicate.
        db.execute = AsyncMock(side_effect=[make_result(credential), make_result(None)])

        with patch(
            "app.api.credentials.decrypt_config",
            return_value={"api_key": "sk-stored"},
        ):
            with patch(
                "app.api.credentials.encrypt_config", return_value="new-encrypted"
            ) as mock_encrypt:
                result = await update_credential(
                    credential_id=credential_id,
                    credential_data=CredentialUpdate(
                        name="Renamed",
                        config={"api_key": ""},
                    ),
                    current_user=current_user,
                    db=db,
                )

        mock_encrypt.assert_called_once_with({"api_key": "sk-stored"})
        self.assertEqual(credential.name, "Renamed")
        self.assertEqual(result.name, "Renamed")
