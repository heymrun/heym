"""An ended sign-in is noted on the credential, and only an ended one."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import httpx
from fastapi import HTTPException

from app.db.models import CredentialType
from app.services import (
    bigquery_service,
    credential_sign_in,
    gmail_service,
    google_drive_service,
    google_meet_service,
    google_sheets_service,
    linear_service,
    outlook_service,
    slack_service,
)
from app.services.secret_tokens import hash_secret

_CREDENTIAL = "7d3c0f0e-4f6b-4d1c-9d2f-0d4e3d4d8a11"


def _config(**extra: str) -> dict:
    return {
        "client_id": "client",
        "client_secret": "client-secret",
        "refresh_token": "refresh-1",
        "access_token": "access",
        "token_expiry": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
        **extra,
    }


def _answer(status: int, body: object | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, request=httpx.Request("POST", "https://token.test"))


_REFRESH_ERRORS = (
    httpx.HTTPError,
    ValueError,
    HTTPException,
    gmail_service.GmailApiError,
    outlook_service.OutlookApiError,
)


class RefusedRefreshTokenTests(unittest.TestCase):
    """Every service that refreshes a token reports what the provider answered."""

    def setUp(self) -> None:
        self.note = patch.object(credential_sign_in, "note_refused_secret").start()
        self.addCleanup(patch.stopall)

    def _refresh(self, name: str, answer: httpx.Response) -> None:
        db = MagicMock()
        services = {
            "sheets": (google_sheets_service, "GoogleSheetsService", "_refresh_token"),
            "drive": (google_drive_service, "GoogleDriveService", "_refresh_token"),
            "bigquery": (bigquery_service, "BigQueryService", "_refresh_token"),
            "gmail": (gmail_service, "GmailService", "_refresh"),
            "outlook": (outlook_service, "OutlookService", "_refresh"),
            "meet": (google_meet_service, "GoogleMeetService", "access_token"),
        }
        if name == "linear":
            client = MagicMock()
            client.post.return_value = answer
            service = linear_service.LinearService(
                _config(auth_mode="oauth"), client=client, credential_id=_CREDENTIAL
            )
            service._refresh_oauth_token()
            return
        module, cls, method = services[name]
        with patch.object(module.httpx, "post", return_value=answer):
            getattr(getattr(module, cls)(_CREDENTIAL, _config(), db), method)()

    def test_a_refused_refresh_token_is_noted_and_the_error_stays(self) -> None:
        for name in ("sheets", "drive", "bigquery", "gmail", "outlook", "meet", "linear"):
            with self.subTest(service=name):
                self.note.reset_mock()
                with self.assertRaises(_REFRESH_ERRORS):
                    self._refresh(name, _answer(400, {"error": "invalid_grant"}))
                self.note.assert_called_once_with(_CREDENTIAL, "refresh-1")

    def test_microsoft_asks_for_a_person_in_other_words_too(self) -> None:
        for error in ("interaction_required", "consent_required", "login_required"):
            with self.subTest(error=error):
                self.note.reset_mock()
                with self.assertRaises(outlook_service.OutlookApiError):
                    self._refresh("outlook", _answer(400, {"error": error}))
                self.note.assert_called_once()

    def test_nothing_else_counts_as_an_ended_sign_in(self) -> None:
        answers = (
            _answer(401, {"error": "invalid_client"}),
            _answer(400, {"error": {"code": "invalid_grant"}}),
            _answer(400, ["invalid_grant"]),
            _answer(503, {"error": "invalid_grant"}),
            httpx.Response(
                400, text="invalid_grant", request=httpx.Request("POST", "https://token.test")
            ),
        )
        for answer in answers:
            with self.subTest(answer=answer.text, status=answer.status_code):
                with self.assertRaises(httpx.HTTPError):
                    self._refresh("sheets", answer)
        self.note.assert_not_called()

    def test_a_refresh_that_works_notes_nothing(self) -> None:
        self._refresh("sheets", _answer(200, {"access_token": "new", "expires_in": 3600}))
        self.note.assert_not_called()


class EndedSlackTokenTests(unittest.TestCase):
    def _call(self, body: dict) -> None:
        client = MagicMock()
        client.post.return_value = _answer(200, body)
        with (
            patch.object(slack_service.ssrf_guard, "get_guarded_http_client", return_value=client),
            credential_sign_in.noting_ended_slack_token(_CREDENTIAL, "xoxb-1"),
        ):
            slack_service.call_slack("xoxb-1", "chat.postMessage", {})

    def test_a_token_slack_no_longer_knows_is_noted(self) -> None:
        for error in ("token_revoked", "account_inactive", "invalid_auth", "token_expired"):
            with (
                self.subTest(error=error),
                patch.object(credential_sign_in, "note_refused_secret") as note,
            ):
                with self.assertRaises(slack_service.SlackApiError):
                    self._call({"ok": False, "error": error})
                note.assert_called_once_with(_CREDENTIAL, "xoxb-1")

    def test_a_missing_permission_is_not_an_ended_token(self) -> None:
        with patch.object(credential_sign_in, "note_refused_secret") as note:
            for error in ("missing_scope", "channel_not_found", "not_in_channel"):
                with self.assertRaises(slack_service.SlackApiError):
                    self._call({"ok": False, "error": error})
            self._call({"ok": True})
        note.assert_not_called()


class SignInEndedTests(unittest.TestCase):
    def test_only_the_refused_secret_itself_counts(self) -> None:
        refused = hash_secret("refresh-1")
        ended = credential_sign_in.sign_in_ended
        sheets = CredentialType.google_sheets

        self.assertTrue(ended(sheets, {"refresh_token": "refresh-1"}, refused))
        self.assertFalse(ended(sheets, {"refresh_token": "refresh-2"}, refused))
        self.assertFalse(ended(sheets, {"refresh_token": "refresh-1"}, None))
        self.assertFalse(ended(sheets, {}, refused))
        self.assertTrue(ended(CredentialType.slack_bot, {"bot_token": "refresh-1"}, refused))

    def test_the_stored_hash_is_not_the_secret(self) -> None:
        refused = hash_secret("refresh-1")
        self.assertFalse(
            credential_sign_in.sign_in_ended(
                CredentialType.google_sheets, {"refresh_token": refused}, refused
            )
        )

    def test_a_database_that_is_away_does_not_change_the_run(self) -> None:
        with (
            patch.object(credential_sign_in, "SessionLocal", side_effect=OSError("no database")),
            self.assertLogs(credential_sign_in.logger, "WARNING") as logs,
        ):
            credential_sign_in.note_refused_secret(_CREDENTIAL, "refresh-1")
            credential_sign_in.note_refused_secret("not-an-id", "refresh-1")
        self.assertNotIn("refresh-1", " ".join(logs.output))


if __name__ == "__main__":
    unittest.main()
