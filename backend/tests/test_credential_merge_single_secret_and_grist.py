"""Tests for preserving secrets on blank credential updates (issue #1194)."""

import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api.credentials import (
    merge_credential_config_for_update,
    update_credential,
    validate_credential_config,
)
from app.db.models import Credential, CredentialType
from app.models.schemas import CredentialUpdate


class TestSingleSecretCredentialMergeAndValidation(unittest.TestCase):
    _CASES = [
        (CredentialType.openai, "api_key", "sk-stored", "sk-rotated"),
        (CredentialType.google, "api_key", "AIza-stored", "AIza-rotated"),
        (CredentialType.elevenlabs, "api_key", "el-stored", "el-rotated"),
        (
            CredentialType.discord,
            "webhook_url",
            "https://discord.com/api/webhooks/1/a",
            "https://discord.com/api/webhooks/2/b",
        ),
        (CredentialType.discord_trigger, "public_key", "pk-stored", "pk-rotated"),
        (
            CredentialType.slack,
            "webhook_url",
            "https://hooks.slack.com/services/1/a",
            "https://hooks.slack.com/services/2/b",
        ),
        (CredentialType.slack_trigger, "signing_secret", "sec-stored", "sec-rotated"),
        (CredentialType.pgvector, "openai_api_key", "sk-pg-stored", "sk-pg-rotated"),
        (
            CredentialType.flaresolverr,
            "flaresolverr_url",
            "http://localhost:8191",
            "http://flaresolverr:8191",
        ),
    ]

    def test_blank_secret_keeps_stored_value(self) -> None:
        for cred_type, field, stored, _ in self._CASES:
            with self.subTest(cred_type=cred_type):
                merged = merge_credential_config_for_update(
                    cred_type,
                    {field: stored},
                    {field: ""},
                )
                self.assertEqual(merged[field], stored)
                validate_credential_config(cred_type, merged)

    def test_new_secret_replaces_stored_value(self) -> None:
        for cred_type, field, stored, rotated in self._CASES:
            with self.subTest(cred_type=cred_type):
                merged = merge_credential_config_for_update(
                    cred_type,
                    {field: stored},
                    {field: rotated},
                )
                self.assertEqual(merged[field], rotated)
                validate_credential_config(cred_type, merged)

    def test_create_with_blank_secret_returns_400(self) -> None:
        for cred_type, field, _, _ in self._CASES:
            with self.subTest(cred_type=cred_type):
                with self.assertRaises(HTTPException) as ctx:
                    validate_credential_config(cred_type, {field: ""})
                self.assertEqual(ctx.exception.status_code, 400)


class TestGristCredentialMergeAndValidation(unittest.TestCase):
    def _stored(self) -> dict:
        return {
            "api_key": "grist-stored-key",
            "server_url": "https://docs.getgrist.com",
        }

    def test_blank_server_url_and_blank_key_keep_stored_values(self) -> None:
        merged = merge_credential_config_for_update(
            CredentialType.grist,
            self._stored(),
            {"api_key": "", "server_url": ""},
        )
        self.assertEqual(merged["api_key"], "grist-stored-key")
        self.assertEqual(merged["server_url"], "https://docs.getgrist.com")
        validate_credential_config(CredentialType.grist, merged)

    def test_blank_server_url_with_new_key_keeps_stored_server_url(self) -> None:
        merged = merge_credential_config_for_update(
            CredentialType.grist,
            self._stored(),
            {"api_key": "grist-new-key", "server_url": ""},
        )
        self.assertEqual(merged["api_key"], "grist-new-key")
        self.assertEqual(merged["server_url"], "https://docs.getgrist.com")
        validate_credential_config(CredentialType.grist, merged)

    def test_new_server_url_with_blank_key_returns_400(self) -> None:
        merged = merge_credential_config_for_update(
            CredentialType.grist,
            self._stored(),
            {"api_key": "", "server_url": "https://grist.example.org"},
        )
        self.assertEqual(merged["server_url"], "https://grist.example.org")
        self.assertNotIn("api_key", merged)
        with self.assertRaises(HTTPException) as ctx:
            validate_credential_config(CredentialType.grist, merged)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_new_server_url_with_new_key_updates_both(self) -> None:
        merged = merge_credential_config_for_update(
            CredentialType.grist,
            self._stored(),
            {"api_key": "grist-other-key", "server_url": "https://grist.example.org"},
        )
        self.assertEqual(merged["api_key"], "grist-other-key")
        self.assertEqual(merged["server_url"], "https://grist.example.org")
        validate_credential_config(CredentialType.grist, merged)

    def test_create_with_blank_secret_or_server_returns_400(self) -> None:
        with self.assertRaises(HTTPException) as ctx_key:
            validate_credential_config(
                CredentialType.grist,
                {"api_key": "", "server_url": "https://docs.getgrist.com"},
            )
        self.assertEqual(ctx_key.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_url:
            validate_credential_config(
                CredentialType.grist,
                {"api_key": "grist-key", "server_url": ""},
            )
        self.assertEqual(ctx_url.exception.status_code, 400)


class TestUpdateCredentialRename(unittest.IsolatedAsyncioTestCase):
    async def test_rename_with_blank_secret_preserves_stored_key(self) -> None:
        user_id = uuid.uuid4()
        credential_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        current_user = MagicMock(id=user_id, email="owner@example.com")
        credential = Credential(
            id=credential_id,
            owner_id=user_id,
            name="Old Name",
            type=CredentialType.openai,
            encrypted_config="encrypted",
        )
        credential.created_at = now
        credential.updated_at = now

        cred_result = MagicMock()
        cred_result.scalar_one_or_none.return_value = credential
        dup_result = MagicMock()
        dup_result.scalar_one_or_none.return_value = None
        db = AsyncMock()
        db.execute = AsyncMock(side_effect=[cred_result, dup_result])

        with (
            patch("app.api.credentials.decrypt_config", return_value={"api_key": "sk-real"}),
            patch(
                "app.api.credentials.encrypt_config", return_value="new-encrypted"
            ) as mock_encrypt,
        ):
            updated = await update_credential(
                credential_id=credential_id,
                credential_data=CredentialUpdate(name="New Name", config={"api_key": ""}),
                current_user=current_user,
                db=db,
            )

        self.assertEqual(updated.name, "New Name")
        mock_encrypt.assert_called_once_with({"api_key": "sk-real"})
