"""MCP OAuth login: parametric credential names, and no token leaves the credential."""

import unittest
import uuid
from contextlib import asynccontextmanager
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import HTTPException

from app.api.credentials import (
    get_masked_value,
    get_public_credential_fields,
    reject_manual_mcp_login,
)
from app.config import settings
from app.db.models import Credential, CredentialType
from app.services.credential_catalog import CREDENTIAL_TYPE_PURPOSE, HTTP_CREDENTIAL_TYPES
from app.services.credential_context import credential_context_value
from app.services.encryption import decrypt_config, encrypt_config
from app.services.mcp_client_oauth import (
    McpOAuthError,
    PreparedLogin,
    assert_mcp_login_owner,
    assert_same_server,
    begin_login,
    build_authorization_url,
    canonical_server_url,
    credential_display_name,
    issue_state,
    mcp_login_for_user,
    pending_matches,
    read_state,
    validate_login_url,
)
from app.services.secret_tokens import hash_secret

_TOKEN = "plain-mcp-access-token-value"
_SERVER = "https://mcp.example.com/mcp"
_AUTH = "https://auth.example.com"
_REDIRECT = "http://localhost:4017/api/mcp/oauth/callback"


class McpOAuthNameTests(unittest.TestCase):
    def test_agent_name_uses_agent_and_mcp_labels(self) -> None:
        self.assertEqual(
            credential_display_name(is_agent=True, agent_label="Research", mcp_name="search"),
            "Research - search",
        )

    def test_mcp_call_name_ends_with_login(self) -> None:
        self.assertEqual(
            credential_display_name(is_agent=False, agent_label="ignored", mcp_name="search"),
            "search - login",
        )

    def test_blank_labels_fall_back_and_control_characters_are_stripped(self) -> None:
        self.assertEqual(
            credential_display_name(is_agent=True, agent_label="", mcp_name=""),
            "Agent - mcp",
        )
        named = credential_display_name(is_agent=False, agent_label="", mcp_name="bad\nname\r")
        self.assertEqual(named, "badname - login")
        self.assertLessEqual(len(named), 100)

    def test_long_labels_stay_within_the_credential_name_column(self) -> None:
        name = credential_display_name(is_agent=True, agent_label="A" * 80, mcp_name="B" * 80)
        self.assertLessEqual(len(name), 100)
        self.assertIn(" - ", name)


class McpOAuthUrlTests(unittest.TestCase):
    def test_canonical_url_drops_case_fragment_and_trailing_slash(self) -> None:
        self.assertEqual(
            canonical_server_url("HTTPS://Example.COM/mcp/#token"),
            "https://example.com/mcp",
        )
        self.assertEqual(
            canonical_server_url("https://example.com/mcp?x=1"),
            "https://example.com/mcp?x=1",
        )

    def test_userinfo_and_expressions_are_refused_before_any_request(self) -> None:
        with self.assertRaises(McpOAuthError):
            validate_login_url("https://user:secret@example.com/mcp")
        with self.assertRaises(McpOAuthError):
            validate_login_url("https://example.com/$input.url")

    def test_private_url_is_refused(self) -> None:
        with patch.object(settings, "mcp_allow_private_urls", False):
            with self.assertRaises(McpOAuthError):
                validate_login_url("http://127.0.0.1/mcp")

    def test_a_login_cannot_be_reused_for_a_different_server(self) -> None:
        assert_same_server("https://mcp.example.com/mcp", "HTTPS://mcp.example.com/mcp/")
        with self.assertRaises(McpOAuthError):
            assert_same_server("https://mcp.example.com/mcp", "https://other.example.com/mcp")


class McpOAuthSecretTests(unittest.IsolatedAsyncioTestCase):
    def test_authorization_url_has_the_challenge_and_not_the_verifier(self) -> None:
        prepared = PreparedLogin(
            server_url=_SERVER,
            authorization_endpoint=f"{_AUTH}/authorize",
            token_endpoint=f"{_AUTH}/token",
            auth_method="none",
            client_id="client-1",
            client_secret=None,
            redirect_uri=_REDIRECT,
            resource=_SERVER,
            scope="openid",
            code_verifier="v" * 50,
            code_challenge="c" * 43,
        )
        with patch("app.services.mcp_client_oauth._guard_mcp_http_url"):
            url = build_authorization_url(prepared, "signed-state")
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["code_challenge"], ["c" * 43])
        self.assertNotIn("code_verifier", query)
        self.assertNotIn(prepared.code_verifier, url)

    def test_stored_state_digest_does_not_authenticate(self) -> None:
        state = "raw-oauth-state"
        stored = hash_secret(state)
        pending = {"state_hash": stored, "expires_at": "2999-01-01T00:00:00+00:00"}
        self.assertTrue(pending_matches(pending, state))
        self.assertNotEqual(hash_secret(stored), stored)
        self.assertFalse(pending_matches(pending, stored))

    def test_state_round_trip_rejects_a_different_type(self) -> None:
        user_id = uuid.uuid4()
        credential_id = uuid.uuid4()
        state = issue_state(user_id, credential_id)
        self.assertEqual(read_state(state), (user_id, credential_id))
        self.assertFalse(pending_matches({"state_hash": hash_secret(hash_secret(state))}, state))

    def test_ciphertext_does_not_contain_the_access_token(self) -> None:
        blob = encrypt_config({"access_token": _TOKEN, "refresh_token": _TOKEN})
        self.assertNotIn(_TOKEN, blob)
        self.assertEqual(decrypt_config(blob)["access_token"], _TOKEN)

    def test_masked_value_and_public_fields_omit_the_token(self) -> None:
        config = {
            "access_token": _TOKEN,
            "refresh_token": _TOKEN,
            "server_url": f"https://mcp.example.com/mcp?token={_TOKEN}",
        }
        masked = get_masked_value(CredentialType.agent_mcp_login, config)
        fields = get_public_credential_fields(CredentialType.agent_mcp_login, config)
        self.assertEqual(masked, "connected")
        self.assertNotIn(_TOKEN, masked or "")
        self.assertEqual(fields, {"server_host": "mcp.example.com"})
        self.assertNotIn(_TOKEN, str(fields))

    def test_empty_login_is_not_connected(self) -> None:
        self.assertEqual(get_masked_value(CredentialType.agent_mcp_login, {}), "Not connected")

    async def test_credentials_expression_omits_the_login(self) -> None:
        credential = Credential(
            owner_id=uuid.uuid4(),
            name="Research - search",
            type=CredentialType.agent_mcp_login,
            encrypted_config="stored",
        )
        value = await credential_context_value(
            credential, {"access_token": _TOKEN, "api_key": _TOKEN}
        )
        self.assertIsNone(value)

    def test_manual_create_is_refused_and_the_type_is_not_an_http_credential(self) -> None:
        with self.assertRaises(HTTPException):
            reject_manual_mcp_login(CredentialType.agent_mcp_login)
        self.assertNotIn(CredentialType.agent_mcp_login, HTTP_CREDENTIAL_TYPES)
        self.assertIn(CredentialType.agent_mcp_login, CREDENTIAL_TYPE_PURPOSE)

    def test_use_allows_a_direct_share_and_a_team_share(self) -> None:
        from sqlalchemy.dialects import postgresql

        clause = mcp_login_for_user(uuid.uuid4(), uuid.uuid4())
        sql = str(clause.compile(dialect=postgresql.dialect()))
        self.assertIn("credential_shares", sql)
        self.assertIn("credential_team_shares", sql)

    def test_another_users_credential_is_refused(self) -> None:
        owner = uuid.uuid4()
        row = Credential(
            owner_id=owner,
            name="search - login",
            type=CredentialType.agent_mcp_login,
            encrypted_config="stored",
        )
        assert_mcp_login_owner(row, owner)
        with self.assertRaises(McpOAuthError):
            assert_mcp_login_owner(row, uuid.uuid4())
        row.type = CredentialType.bearer
        with self.assertRaises(McpOAuthError):
            assert_mcp_login_owner(row, owner)


def _discovery_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if request.url.host == "mcp.example.com" and path == "/mcp":
        return httpx.Response(
            401,
            headers={
                "www-authenticate": (
                    'Bearer resource_metadata="https://mcp.example.com/.well-known/'
                    'oauth-protected-resource"'
                )
            },
        )
    if "oauth-protected-resource" in path:
        return httpx.Response(
            200,
            json={
                "resource": _SERVER,
                "authorization_servers": [_AUTH],
            },
        )
    if path == "/.well-known/oauth-authorization-server":
        return httpx.Response(
            200,
            json={
                "issuer": _AUTH,
                "authorization_endpoint": f"{_AUTH}/authorize",
                "token_endpoint": f"{_AUTH}/token",
                "registration_endpoint": f"{_AUTH}/register",
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
            },
        )
    if path == "/register":
        return httpx.Response(
            201,
            json={
                "client_id": "client-1",
                "redirect_uris": [_REDIRECT],
                "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
        )
    return httpx.Response(404)


class McpOAuthDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_begin_login_registers_a_public_client_and_hides_the_verifier(self) -> None:
        @asynccontextmanager
        async def fake_client():
            transport = httpx.MockTransport(_discovery_handler)
            async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
                yield client

        with (
            patch("app.services.mcp_client_oauth._guard_mcp_http_url"),
            patch("app.services.mcp_client_oauth._oauth_http_client", fake_client),
        ):
            prepared = await begin_login(_SERVER, _REDIRECT)
            url = build_authorization_url(prepared, "state-1")

        self.assertEqual(prepared.client_id, "client-1")
        self.assertEqual(prepared.auth_method, "none")
        self.assertNotIn(prepared.code_verifier, url)
        self.assertIn("code_challenge=", url)
        self.assertIn("code_challenge_method=S256", url)
