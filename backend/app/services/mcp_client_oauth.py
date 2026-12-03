"""OAuth login for a remote MCP server used by an Agent or MCP Call connection.

The workflow stores ``auth`` and ``oauthCredentialId`` only. The access token, refresh
token, client secret and PKCE verifier stay in the credential's encrypted config.
"""

from __future__ import annotations

import base64
import secrets
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx
import jwt
from cryptography.fernet import InvalidToken
from mcp.client.auth.oauth2 import (
    OAuthClientMetadata,
    OAuthFlowError,
    PKCEParameters,
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    create_client_registration_request,
    create_oauth_metadata_request,
    extract_resource_metadata_from_www_auth,
    extract_scope_from_www_auth,
    get_client_metadata_scopes,
    handle_auth_metadata_response,
    handle_protected_resource_response,
    handle_registration_response,
    handle_token_response_scopes,
    validate_metadata_issuer,
)
from mcp.shared.auth import OAuthMetadata, OAuthToken, ProtectedResourceMetadata
from mcp.shared.auth_utils import (
    calculate_token_expiry,
    check_resource_allowed,
    resource_url_from_server_url,
)
from pydantic import AnyUrl
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Credential, CredentialType
from app.db.session import SessionLocal
from app.services.credential_access import accessible_credential_clause
from app.services.encryption import decrypt_config, encrypt_config
from app.services.mcp_tool_executor import _guard_mcp_http_url, _install_egress_pin
from app.services.secret_tokens import hash_secret

_STATE_TYPE = "mcp_client_oauth"
_PENDING_MINUTES = 10
_REFRESH_SKEW = timedelta(seconds=60)
_MAX_URL_LENGTH = 2048
_PROTOCOL_VERSION = "2025-11-25"
_LOGIN_AGAIN = "Use OAuth Login again before calling this MCP server."
_NO_OAUTH = "This MCP server does not advertise OAuth. Add an Authorization header instead."


class McpOAuthError(Exception):
    """A login or token failure safe to show to the user. The message has no secrets."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class PreparedLogin:
    """A discovered client and a fresh PKCE pair. The verifier never leaves the server."""

    server_url: str
    authorization_endpoint: str
    token_endpoint: str
    auth_method: str
    client_id: str
    client_secret: str | None
    redirect_uri: str
    resource: str | None
    scope: str | None
    code_verifier: str
    code_challenge: str


@dataclass(frozen=True)
class StartedLogin:
    """What the browser needs to open the provider. No token and no verifier."""

    authorization_url: str
    credential_id: uuid.UUID
    server_url: str


@dataclass(frozen=True)
class CompletedLogin:
    """A finished login. The caller audits this; the tokens stay in the credential."""

    credential_id: uuid.UUID
    user_id: uuid.UUID
    credential_name: str


def credential_display_name(*, is_agent: bool, agent_label: str, mcp_name: str) -> str:
    """Name one login. An agent uses ``{agent} - {mcp}``; anything else uses ``{mcp} - login``."""
    if is_agent:
        agent = _piece(agent_label, 48) or "Agent"
        mcp = _piece(mcp_name, 48) or "mcp"
        return _fit_name(f"{agent} - {mcp}")
    mcp = _piece(mcp_name, 90) or "mcp"
    return _fit_name(f"{mcp} - login")


def canonical_server_url(url: str) -> str:
    """One stable URL per server: lowercase host, no fragment, no userinfo, no trailing slash."""
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise McpOAuthError("MCP server URL must use http or https.")
    if parsed.username or parsed.password:
        raise McpOAuthError("MCP server URL must not include a username or password.")
    host = parsed.hostname
    if not host:
        raise McpOAuthError("MCP server URL must include a host.")
    host = host.lower()
    netloc = f"[{host}]" if ":" in host else host
    try:
        port = parsed.port
    except ValueError as exc:
        raise McpOAuthError("MCP server URL includes an invalid port.") from exc
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        netloc = f"{netloc}:{port}"
    path = parsed.path or ""
    if len(path) > 1:
        path = path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def validate_login_url(url: str) -> str:
    """Refuse expressions, userinfo and non-public hosts, and return the canonical URL."""
    if not isinstance(url, str) or not url.strip() or len(url) > _MAX_URL_LENGTH:
        raise McpOAuthError("Enter the MCP server URL before using OAuth Login.")
    if "$" in url:
        raise McpOAuthError("OAuth Login needs a concrete server URL, not an expression.")
    canonical = canonical_server_url(url)
    try:
        _guard_mcp_http_url(canonical)
    except ValueError as exc:
        raise McpOAuthError(str(exc)) from exc
    return canonical


def mcp_login_for_user(user_id: uuid.UUID, credential_id: uuid.UUID):
    """The login a user may run: they own it, or it was shared with them or their team."""
    return and_(
        Credential.id == credential_id,
        Credential.type == CredentialType.agent_mcp_login,
        accessible_credential_clause(user_id),
    )


def assert_mcp_login_owner(row: Any, user_id: uuid.UUID) -> None:
    """A pending login is finished only by the user who started it."""
    if (
        row is None
        or getattr(row, "owner_id", None) != user_id
        or getattr(row, "type", None) != CredentialType.agent_mcp_login
    ):
        raise McpOAuthError(_LOGIN_AGAIN)


def assert_same_server(stored_url: str, requested_url: str) -> None:
    """A login for one server cannot be replayed against another."""
    if canonical_server_url(stored_url) != canonical_server_url(requested_url):
        raise McpOAuthError("This MCP login is for a different server. Use OAuth Login again.")


def build_authorization_url(prepared: PreparedLogin, state: str) -> str:
    """The browser URL. It carries the challenge and the state, never the verifier."""
    _guard_authorization_endpoint(prepared.authorization_endpoint)
    params = {
        "response_type": "code",
        "client_id": prepared.client_id,
        "redirect_uri": prepared.redirect_uri,
        "state": state,
        "code_challenge": prepared.code_challenge,
        "code_challenge_method": "S256",
    }
    if prepared.resource:
        params["resource"] = prepared.resource
    if prepared.scope:
        params["scope"] = prepared.scope
    return f"{prepared.authorization_endpoint}?{urlencode(params)}"


def issue_state(user_id: uuid.UUID, credential_id: uuid.UUID) -> str:
    """Sign a 10-minute state. The verifier is not in it; only its hash is stored."""
    return jwt.encode(
        {
            "typ": _STATE_TYPE,
            "uid": str(user_id),
            "cid": str(credential_id),
            "exp": datetime.now(timezone.utc) + timedelta(minutes=_PENDING_MINUTES),
        },
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )


def read_state(state: str) -> tuple[uuid.UUID, uuid.UUID]:
    """Return ``(user id, credential id)`` from a state we signed, or refuse it."""
    try:
        payload = jwt.decode(state, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise McpOAuthError("The login session expired. Use OAuth Login again.") from exc
    if not isinstance(payload, dict) or payload.get("typ") != _STATE_TYPE:
        raise McpOAuthError("The login session expired. Use OAuth Login again.")
    return _as_uuid(payload.get("uid")), _as_uuid(payload.get("cid"))


def pending_matches(pending: object, state: str) -> bool:
    """True only for the original state, still inside its window. A stored digest does not match."""
    if not isinstance(pending, dict) or not state:
        return False
    stored = str(pending.get("state_hash") or "")
    expires_at = _parse_expiry(pending.get("expires_at"))
    if not stored or expires_at is None or expires_at < datetime.now(timezone.utc):
        return False
    return secrets.compare_digest(stored, hash_secret(state))


def mcp_oauth_redirect_uri(origin: str) -> str:
    """Callback on the public site origin, so the popup and the opener share one origin."""
    return f"{origin.rstrip('/')}/api/mcp/oauth/callback"


async def begin_login(server_url: str, redirect_uri: str) -> PreparedLogin:
    """Discover the server, register a public client when it allows one, and mint PKCE."""
    canonical = validate_login_url(server_url)
    async with _oauth_http_client() as client:
        return await _discover(client, canonical, redirect_uri)


async def start_login(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    url: str,
    is_agent: bool,
    agent_label: str,
    mcp_name: str,
    credential_id: uuid.UUID | None,
    redirect_uri: str,
) -> StartedLogin:
    """Persist a pending login on the owner's credential and return the authorization URL."""
    canonical = validate_login_url(url)
    # Discover before taking the row lock so a slow provider cannot pin the credential.
    existing = await _owned_login(db, user_id, credential_id)
    prepared = await _prepare_for_row(existing, canonical, redirect_uri)
    row = await _owned_login(db, user_id, credential_id, lock=True)
    name = await _claim_name(
        db,
        user_id,
        row.id if row is not None else None,
        credential_display_name(
            is_agent=is_agent,
            agent_label=agent_label,
            mcp_name=mcp_name or _host_label(canonical),
        ),
    )
    if row is None:
        row = Credential(
            owner_id=user_id,
            name=name,
            type=CredentialType.agent_mcp_login,
            encrypted_config=encrypt_config({"server_url": canonical}),
        )
        db.add(row)
        try:
            await db.flush()
        except IntegrityError as exc:
            await db.rollback()
            raise McpOAuthError(
                "A credential with this name already exists. Rename it, then use OAuth Login again."
            ) from exc
    state = issue_state(user_id, row.id)
    row.name = name
    row.encrypted_config = encrypt_config(_pending_config(prepared, state))
    await db.flush()
    return StartedLogin(
        authorization_url=build_authorization_url(prepared, state),
        credential_id=row.id,
        server_url=canonical,
    )


async def complete_login(db: AsyncSession, *, code: str, state: str) -> CompletedLogin:
    """Exchange one authorization code and drop the pending login so it cannot be reused."""
    auth_code = _clean_code(code)
    user_id, credential_id = read_state(state)
    row = await _locked_login(db, user_id, credential_id)
    try:
        config = decrypt_config(row.encrypted_config)
    except InvalidToken as exc:
        raise McpOAuthError("The login session expired. Use OAuth Login again.") from exc
    pending = config.get("pending")
    if not pending_matches(pending, state):
        raise McpOAuthError("The login session expired. Use OAuth Login again.")
    assert isinstance(pending, dict)
    exchange = _exchange_from_pending(pending)
    config.pop("pending", None)
    try:
        token = await _exchange_authorization_code(exchange, auth_code)
    except McpOAuthError:
        row.encrypted_config = encrypt_config(config)
        await db.commit()
        raise
    _write_token(config, token)
    row.encrypted_config = encrypt_config(config)
    await db.commit()
    return CompletedLogin(credential_id=row.id, user_id=row.owner_id, credential_name=row.name)


async def login_status(
    db: AsyncSession, *, user_id: uuid.UUID, credential_id: uuid.UUID, url: str
) -> bool:
    """Whether this user can use a token for this exact server. Never returns the token."""
    result = await db.execute(select(Credential).where(mcp_login_for_user(user_id, credential_id)))
    row = result.scalar_one_or_none()
    if row is None:
        return False
    try:
        config = decrypt_config(row.encrypted_config)
        assert_same_server(str(config.get("server_url") or ""), url)
    except (McpOAuthError, InvalidToken, ValueError):
        return False
    return bool(str(config.get("access_token") or "").strip())


def access_token_for(user_id: object, credential_id: object, server_url: str) -> str:
    """Return a usable access token, refreshing it under a row lock when it is due.

    Runs on a worker thread with the sync engine. The async engine's connections are
    bound to the loop that created them, and tool calls already sit inside ``asyncio.run``.
    """
    runner_id = _as_uuid(user_id)
    login_id = _as_uuid(credential_id)
    with SessionLocal() as db:
        row = db.execute(
            select(Credential).where(mcp_login_for_user(runner_id, login_id)).with_for_update()
        ).scalar_one_or_none()
        if row is None:
            raise McpOAuthError(_LOGIN_AGAIN)
        try:
            config = decrypt_config(row.encrypted_config)
        except InvalidToken as exc:
            raise McpOAuthError(_LOGIN_AGAIN) from exc
        assert_same_server(str(config.get("server_url") or ""), server_url)
        token = str(config.get("access_token") or "")
        if not token:
            raise McpOAuthError(_LOGIN_AGAIN)
        expires_at = _parse_expiry(config.get("expires_at"))
        if expires_at is None or expires_at - _REFRESH_SKEW > datetime.now(timezone.utc):
            db.rollback()
            return token
        refresh_token = str(config.get("refresh_token") or "")
        if not refresh_token:
            db.rollback()
            raise McpOAuthError("The MCP login expired. Use OAuth Login again.")
        refreshed = _refresh_sync(config, refresh_token)
        _write_token(config, refreshed, previous_refresh=refresh_token)
        row.encrypted_config = encrypt_config(config)
        db.commit()
        return str(config["access_token"])


def _write_token(config: dict[str, Any], token: OAuthToken, previous_refresh: str = "") -> None:
    """Store the new access token. A refresh that omits a refresh token keeps the old one."""
    config["access_token"] = token.access_token
    if token.refresh_token:
        config["refresh_token"] = token.refresh_token
    elif previous_refresh:
        config["refresh_token"] = previous_refresh
    expires_at = _expiry_from_token(token)
    if expires_at:
        config["expires_at"] = expires_at
    else:
        config.pop("expires_at", None)
    if token.scope:
        config["scope"] = token.scope


async def _prepare_for_row(
    row: Credential | None, canonical: str, redirect_uri: str
) -> PreparedLogin:
    """Reuse a client registered for this same server. A different URL starts over."""
    if row is not None:
        try:
            config = decrypt_config(row.encrypted_config)
        except InvalidToken:
            config = {}
        if str(config.get("server_url") or "") == canonical and _client_reusable(
            config, redirect_uri
        ):
            pkce = PKCEParameters.generate()
            return PreparedLogin(
                server_url=canonical,
                authorization_endpoint=str(config["authorization_endpoint"]),
                token_endpoint=str(config["token_endpoint"]),
                auth_method=str(config.get("token_endpoint_auth_method") or "none"),
                client_id=str(config["client_id"]),
                client_secret=str(config.get("client_secret") or "") or None,
                redirect_uri=redirect_uri,
                resource=str(config.get("resource") or "") or None,
                scope=str(config.get("scope") or "") or None,
                code_verifier=pkce.code_verifier,
                code_challenge=pkce.code_challenge,
            )
    return await begin_login(canonical, redirect_uri)


def _client_reusable(config: dict[str, Any], redirect_uri: str) -> bool:
    if not config.get("client_id") or not config.get("token_endpoint"):
        return False
    if not config.get("authorization_endpoint"):
        return False
    try:
        _guard_authorization_endpoint(str(config["authorization_endpoint"]))
        _guard_mcp_http_url(str(config["token_endpoint"]))
    except (McpOAuthError, ValueError):
        return False
    return str(config.get("redirect_uri") or redirect_uri) == redirect_uri


def _pending_config(prepared: PreparedLogin, state: str) -> dict[str, Any]:
    """Replace any previous token. A new login must not keep the last server's access token."""
    return {
        "server_url": prepared.server_url,
        "client_id": prepared.client_id,
        "client_secret": prepared.client_secret or "",
        "token_endpoint": prepared.token_endpoint,
        "authorization_endpoint": prepared.authorization_endpoint,
        "token_endpoint_auth_method": prepared.auth_method,
        "resource": prepared.resource or "",
        "scope": prepared.scope or "",
        "redirect_uri": prepared.redirect_uri,
        "pending": {
            "state_hash": hash_secret(state),
            "expires_at": (
                datetime.now(timezone.utc) + timedelta(minutes=_PENDING_MINUTES)
            ).isoformat(),
            "code_verifier": prepared.code_verifier,
            "redirect_uri": prepared.redirect_uri,
            "token_endpoint": prepared.token_endpoint,
            "token_endpoint_auth_method": prepared.auth_method,
            "client_id": prepared.client_id,
            "client_secret": prepared.client_secret or "",
            "resource": prepared.resource or "",
            "scope": prepared.scope or "",
            "server_url": prepared.server_url,
        },
    }


async def _discover(client: httpx.AsyncClient, server_url: str, redirect_uri: str) -> PreparedLogin:
    probe = await _probe(client, server_url)
    www_url = extract_resource_metadata_from_www_auth(probe) if probe is not None else None
    www_scope = extract_scope_from_www_auth(probe) if probe is not None else None
    prm = await _discover_resource(client, www_url, server_url)
    metadata, issuer = await _discover_authorization_server(client, prm, server_url)
    if probe is None and prm is None and metadata is None:
        raise McpOAuthError(_NO_OAUTH)
    if metadata is None:
        if probe is None and prm is None:
            raise McpOAuthError(_NO_OAUTH)
        raise McpOAuthError(
            "This MCP server did not publish OAuth authorization-server metadata. "
            "Add an Authorization header instead."
        )
    if not metadata.registration_endpoint:
        raise McpOAuthError(
            "This MCP server does not offer dynamic client registration. "
            "Add an Authorization header instead."
        )
    _require_s256(metadata)
    method = _choose_auth_method(metadata)
    scope = get_client_metadata_scopes(www_scope, prm, metadata)
    client_info = await _register(client, metadata, redirect_uri, method, scope, issuer)
    resource = _resource_parameter(server_url, prm)
    _reject_private_endpoint(str(metadata.authorization_endpoint), "authorization")
    _reject_private_endpoint(str(metadata.token_endpoint), "token")
    pkce = PKCEParameters.generate()
    secret = _secret_text(getattr(client_info, "client_secret", None))
    auth_method = str(getattr(client_info, "token_endpoint_auth_method", None) or method)
    if auth_method not in ("none", "client_secret_post", "client_secret_basic"):
        auth_method = method
    return PreparedLogin(
        server_url=server_url,
        authorization_endpoint=str(metadata.authorization_endpoint),
        token_endpoint=str(metadata.token_endpoint),
        auth_method=auth_method,
        client_id=str(client_info.client_id or ""),
        client_secret=secret,
        redirect_uri=redirect_uri,
        resource=resource,
        scope=scope,
        code_verifier=pkce.code_verifier,
        code_challenge=pkce.code_challenge,
    )


async def _probe(client: httpx.AsyncClient, url: str) -> httpx.Response | None:
    """Read only the status and WWW-Authenticate, so an SSE stream cannot hold the probe open."""
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": _PROTOCOL_VERSION,
    }
    attempts: tuple[tuple[str, dict[str, Any]], ...] = (
        ("GET", {}),
        (
            "POST",
            {
                "json": {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": _PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": "Heym", "version": "1"},
                    },
                },
                "headers": {**headers, "Content-Type": "application/json"},
            },
        ),
    )
    for method, extra in attempts:
        request_headers = dict(headers)
        request_headers.update(extra.pop("headers", {}))
        try:
            async with client.stream(
                method, url, headers=request_headers, timeout=8.0, **extra
            ) as response:
                status = response.status_code
                www = response.headers.get("www-authenticate")
        except httpx.HTTPError:
            continue
        if status == 401:
            snapshot = {"www-authenticate": www} if www else {}
            return httpx.Response(status, headers=snapshot)
    return None


async def _discover_resource(
    client: httpx.AsyncClient, www_url: str | None, server_url: str
) -> ProtectedResourceMetadata | None:
    for url in build_protected_resource_metadata_discovery_urls(www_url, server_url):
        response = await _send_guarded(client, create_oauth_metadata_request(url))
        if response is None:
            continue
        found = await handle_protected_resource_response(response)
        if found is not None:
            return found
    return None


async def _discover_authorization_server(
    client: httpx.AsyncClient,
    prm: ProtectedResourceMetadata | None,
    server_url: str,
) -> tuple[OAuthMetadata | None, str]:
    auth_server = None
    if prm is not None and prm.authorization_servers:
        auth_server = str(prm.authorization_servers[0])
    issuer = auth_server or _origin(server_url)
    metadata: OAuthMetadata | None = None
    for url in build_oauth_authorization_server_metadata_discovery_urls(auth_server, server_url):
        response = await _send_guarded(client, create_oauth_metadata_request(url))
        if response is None:
            continue
        try:
            ok, found = await handle_auth_metadata_response(response)
        except OAuthFlowError as exc:
            raise McpOAuthError("Could not read OAuth metadata from the MCP server.") from exc
        if not ok:
            break
        if found is None:
            continue
        try:
            validate_metadata_issuer(found, issuer)
        except OAuthFlowError as exc:
            raise McpOAuthError(
                "The MCP server's OAuth metadata did not match its issuer."
            ) from exc
        metadata = found
        break
    return metadata, issuer


async def _register(
    client: httpx.AsyncClient,
    metadata: OAuthMetadata,
    redirect_uri: str,
    method: str,
    scope: str | None,
    issuer: str,
) -> Any:
    kwargs: dict[str, Any] = {
        "redirect_uris": [AnyUrl(redirect_uri)],
        "token_endpoint_auth_method": method,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "client_name": "Heym",
    }
    if scope:
        kwargs["scope"] = scope
    request = create_client_registration_request(
        metadata, OAuthClientMetadata(**kwargs), _origin(issuer)
    )
    response = await _send_guarded(client, request)
    if response is None:
        raise McpOAuthError("The MCP server's registration endpoint is not allowed.")
    try:
        info = await handle_registration_response(response)
    except Exception as exc:
        # The SDK raises its registration error without importing it, so any failure
        # here becomes the same message. The provider body is not included.
        raise McpOAuthError("The MCP server refused client registration.") from exc
    if not getattr(info, "client_id", None):
        raise McpOAuthError("The MCP server refused client registration.")
    return info


def _require_s256(metadata: OAuthMetadata) -> None:
    methods = list(metadata.code_challenge_methods_supported or [])
    if methods and "S256" not in methods:
        raise McpOAuthError("This MCP server does not support PKCE S256.")


def _choose_auth_method(metadata: OAuthMetadata) -> str:
    methods = list(metadata.token_endpoint_auth_methods_supported or [])
    if not methods or "none" in methods:
        return "none"
    if "client_secret_post" in methods:
        return "client_secret_post"
    if "client_secret_basic" in methods:
        return "client_secret_basic"
    raise McpOAuthError(
        "This MCP server does not advertise a supported client authentication method."
    )


def _resource_parameter(server_url: str, prm: ProtectedResourceMetadata | None) -> str | None:
    """Include RFC 8707 resource when protected-resource metadata names this server."""
    if prm is None:
        return None
    resource = resource_url_from_server_url(server_url)
    if prm.resource:
        advertised = str(prm.resource)
        if check_resource_allowed(requested_resource=resource, configured_resource=advertised):
            return advertised
    return resource


@dataclass(frozen=True)
class _Exchange:
    token_endpoint: str
    auth_method: str
    client_id: str
    client_secret: str | None
    redirect_uri: str
    resource: str | None
    code_verifier: str


def _exchange_from_pending(pending: dict[str, Any]) -> _Exchange:
    return _Exchange(
        token_endpoint=str(pending.get("token_endpoint") or ""),
        auth_method=str(pending.get("token_endpoint_auth_method") or "none"),
        client_id=str(pending.get("client_id") or ""),
        client_secret=str(pending.get("client_secret") or "") or None,
        redirect_uri=str(pending.get("redirect_uri") or ""),
        resource=str(pending.get("resource") or "") or None,
        code_verifier=str(pending.get("code_verifier") or ""),
    )


async def _exchange_authorization_code(exchange: _Exchange, code: str) -> OAuthToken:
    data, headers = _token_auth(
        exchange,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": exchange.redirect_uri,
            "client_id": exchange.client_id,
            "code_verifier": exchange.code_verifier,
        },
    )
    if exchange.resource:
        data["resource"] = exchange.resource
    try:
        _guard_mcp_http_url(exchange.token_endpoint)
    except ValueError as exc:
        raise McpOAuthError("The MCP server's token endpoint is not allowed.") from exc
    async with _oauth_http_client() as client:
        try:
            response = await client.post(exchange.token_endpoint, data=data, headers=headers)
        except httpx.HTTPError as exc:
            raise McpOAuthError("The MCP server did not complete the login.") from exc
    return await _token_from_response(response)


def _refresh_sync(config: dict[str, Any], refresh_token: str) -> OAuthToken:
    endpoint = str(config.get("token_endpoint") or "")
    exchange = _Exchange(
        token_endpoint=endpoint,
        auth_method=str(config.get("token_endpoint_auth_method") or "none"),
        client_id=str(config.get("client_id") or ""),
        client_secret=str(config.get("client_secret") or "") or None,
        redirect_uri="",
        resource=str(config.get("resource") or "") or None,
        code_verifier="",
    )
    data, headers = _token_auth(
        exchange,
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": exchange.client_id,
        },
    )
    if exchange.resource:
        data["resource"] = exchange.resource
    try:
        _guard_mcp_http_url(endpoint)
    except ValueError as exc:
        raise McpOAuthError("The MCP server's token endpoint is not allowed.") from exc
    try:
        with httpx.Client(timeout=20.0, follow_redirects=False, trust_env=False) as client:
            response = client.post(endpoint, data=data, headers=headers)
    except httpx.HTTPError as exc:
        raise McpOAuthError("The MCP login could not be refreshed. Use OAuth Login again.") from exc
    if response.status_code != 200:
        raise McpOAuthError("The MCP login expired. Use OAuth Login again.")
    try:
        return OAuthToken.model_validate(response.json())
    except ValueError as exc:
        raise McpOAuthError("The MCP login expired. Use OAuth Login again.") from exc


def _token_auth(exchange: _Exchange, data: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """Attach the registered client the way the MCP SDK does, without logging the secret."""
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    method = exchange.auth_method
    secret = exchange.client_secret or ""
    if method == "client_secret_basic":
        if not secret:
            raise McpOAuthError(_LOGIN_AGAIN)
        encoded_id = quote(exchange.client_id, safe="")
        encoded_secret = quote(secret, safe="")
        credentials = f"{encoded_id}:{encoded_secret}"
        headers["Authorization"] = "Basic " + base64.b64encode(credentials.encode()).decode()
        return data, headers
    if method == "client_secret_post":
        if not secret:
            raise McpOAuthError(_LOGIN_AGAIN)
        data = dict(data)
        data["client_secret"] = secret
    return data, headers


async def _token_from_response(response: httpx.Response) -> OAuthToken:
    if response.status_code != 200:
        raise McpOAuthError("The MCP server refused the login. Use OAuth Login again.")
    try:
        return await handle_token_response_scopes(response)
    except (OAuthFlowError, ValueError) as exc:
        raise McpOAuthError("The MCP server refused the login. Use OAuth Login again.") from exc


async def _send_guarded(client: httpx.AsyncClient, request: httpx.Request) -> httpx.Response | None:
    """Send one discovered URL, or skip it when the egress guard refuses the host."""
    try:
        _guard_mcp_http_url(str(request.url))
    except ValueError:
        return None
    try:
        return await client.send(request)
    except httpx.HTTPError:
        return None


def _guard_authorization_endpoint(url: str) -> None:
    _reject_private_endpoint(url, "authorization")


def _reject_private_endpoint(url: str, kind: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise McpOAuthError(f"The MCP server's {kind} endpoint is not allowed.")
    try:
        _guard_mcp_http_url(url)
    except ValueError as exc:
        raise McpOAuthError(f"The MCP server's {kind} endpoint is not allowed.") from exc


@asynccontextmanager
async def _oauth_http_client():
    """A client that does not follow redirects and does not take a proxy from the environment."""
    client = httpx.AsyncClient(timeout=20.0, follow_redirects=False, trust_env=False)
    _install_egress_pin(client)
    try:
        yield client
    finally:
        await client.aclose()


async def _owned_login(
    db: AsyncSession,
    user_id: uuid.UUID,
    credential_id: uuid.UUID | None,
    *,
    lock: bool = False,
) -> Credential | None:
    if credential_id is None:
        return None
    stmt = select(Credential).where(
        Credential.id == credential_id,
        Credential.owner_id == user_id,
        Credential.type == CredentialType.agent_mcp_login,
    )
    if lock:
        stmt = stmt.with_for_update()
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def _locked_login(
    db: AsyncSession, user_id: uuid.UUID, credential_id: uuid.UUID
) -> Credential:
    result = await db.execute(
        select(Credential)
        .where(
            Credential.id == credential_id,
            Credential.owner_id == user_id,
            Credential.type == CredentialType.agent_mcp_login,
        )
        .with_for_update()
    )
    row = result.scalar_one_or_none()
    assert_mcp_login_owner(row, user_id)
    assert row is not None
    return row


async def _claim_name(
    db: AsyncSession, user_id: uuid.UUID, keep_id: uuid.UUID | None, base: str
) -> str:
    """Pick a free name. Never overwrite a credential of another type."""
    candidate = base
    for number in range(2, 30):
        result = await db.execute(
            select(Credential).where(Credential.owner_id == user_id, Credential.name == candidate)
        )
        existing = result.scalar_one_or_none()
        if existing is None or existing.id == keep_id:
            return candidate
        if existing.type != CredentialType.agent_mcp_login and candidate == base:
            raise McpOAuthError(
                f"A credential named {base} already exists. Rename it, then use OAuth Login again."
            )
        candidate = _with_suffix(base, number)
    raise McpOAuthError("Could not name the MCP login credential.")


def _piece(value: str, limit: int) -> str:
    cleaned = "".join(ch for ch in value if ch.isprintable() and ch not in "\r\n\t\x7f")
    return " ".join(cleaned.split())[:limit].rstrip()


def _fit_name(name: str) -> str:
    return " ".join(name.split())[:100].rstrip()


def _with_suffix(base: str, number: int) -> str:
    suffix = f" {number}"
    return f"{base[: 100 - len(suffix)].rstrip()}{suffix}"


def _host_label(url: str) -> str:
    return urlsplit(url).hostname or "mcp"


def _origin(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def _as_uuid(value: object) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise McpOAuthError(_LOGIN_AGAIN) from exc


def _clean_code(code: str) -> str:
    if not isinstance(code, str):
        raise McpOAuthError("The login session expired. Use OAuth Login again.")
    cleaned = code.strip()
    if not cleaned or len(cleaned) > 512 or any(ch.isspace() for ch in cleaned):
        raise McpOAuthError("The login session expired. Use OAuth Login again.")
    return cleaned


def _parse_expiry(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _expiry_from_token(token: OAuthToken) -> str | None:
    expires_at = calculate_token_expiry(token.expires_in)
    if not expires_at:
        return None
    return datetime.fromtimestamp(expires_at, timezone.utc).isoformat()


def _secret_text(value: object) -> str | None:
    if value is None:
        return None
    revealed = value.get_secret_value() if hasattr(value, "get_secret_value") else value
    text = str(revealed).strip()
    return text or None
