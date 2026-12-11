"""Work OAuth state stays bound to its provider, owner and registered origin."""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException
from starlette.requests import Request

from app.api import gmail_oauth, google_meet_oauth, outlook_calendar_oauth, outlook_oauth
from app.api import work_credential_oauth as work_oauth

PROVIDERS = {
    "gmail": gmail_oauth,
    "google-meet": google_meet_oauth,
    "outlook": outlook_oauth,
    "outlook-calendar": outlook_calendar_oauth,
}


class TestWorkCredentialOAuth(unittest.IsolatedAsyncioTestCase):
    async def test_each_provider_uses_registered_origin_and_checks_state_before_exchange(
        self,
    ) -> None:
        owner_id, credential_id = uuid.uuid4(), uuid.uuid4()
        user = MagicMock(id=owner_id)
        credential = MagicMock(id=credential_id, encrypted_config="stored-config")
        db = AsyncMock()
        db.execute.return_value = MagicMock()
        db.execute.return_value.scalar_one_or_none.return_value = credential
        request = Request({"type": "http", "headers": [(b"origin", b"https://unrelated.test")]})
        with patch.object(
            work_oauth,
            "get_work_integration",
            return_value=MagicMock(enabled=True, work_url="https://work.test"),
        ):
            for name, provider in PROVIDERS.items():
                with (
                    self.subTest(provider=name),
                    patch.object(
                        provider,
                        "decrypt_config",
                        return_value={"client_id": "client", "client_secret": "dummy-secret"},
                    ),
                    patch.object(
                        provider, "_exchange_code", return_value=credential_id
                    ) as exchange,
                ):
                    result = await provider.authorize(
                        provider.AuthorizeRequest(credential_id=credential_id),
                        request,
                        user,
                        db,
                        "work",
                    )
                    params = parse_qs(urlparse(result.auth_url).query)
                    self.assertEqual(
                        params["redirect_uri"],
                        [f"https://work.test/api/credentials/{name}/oauth/callback"],
                    )
                    self.assertIn("select_account", params["prompt"][0].split())
                    self.assertNotIn("dummy-secret", result.auth_url)
                    state = params["state"][0]
                    body = work_oauth.CompleteRequest(code="provider-code", state=state)

                    other_user = MagicMock(id=uuid.uuid4())
                    with self.assertRaises(HTTPException):
                        await provider.complete_work_oauth(body, other_user, db, "work")
                    with self.assertRaises(HTTPException):
                        await provider.complete_work_oauth(body, user, db, None)
                    other_provider = (
                        gmail_oauth if provider is google_meet_oauth else google_meet_oauth
                    )
                    with self.assertRaises(HTTPException):
                        await other_provider.complete_work_oauth(body, user, db, "work")
                    response = await provider.callback("provider-code", state, None, db)
                    self.assertIn("Invalid or expired state", response.body.decode())
                    exchange.assert_not_awaited()

                    completion = await provider.complete_work_oauth(body, user, db, "work")
                    self.assertEqual(completion.credential_id, credential_id)
                    exchange.assert_awaited_once_with(
                        "provider-code", provider.handle_callback_state(state), db
                    )
