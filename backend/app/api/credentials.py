import uuid
from urllib.parse import urlparse, urlsplit

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_user
from app.db.models import (
    Credential,
    CredentialShare,
    CredentialTeamShare,
    CredentialType,
    Team,
    TeamMember,
    User,
)
from app.db.session import get_db
from app.models.schemas import (
    ClickHouseColumnsResponse,
    CodexUsageResponse,
    CredentialCreate,
    CredentialForIntellisense,
    CredentialListResponse,
    CredentialResponse,
    CredentialShareRequest,
    CredentialShareResponse,
    CredentialTestRequest,
    CredentialTestResponse,
    CredentialUpdate,
    LLMModel,
    ModelRouterConfigResponse,
    NotionDataSourcesResponse,
    NotionPagesResponse,
    OpenCodeUsageResponse,
    SupabaseColumnsResponse,
    SupabaseTablesResponse,
    TeamShareRequest,
    TeamShareResponse,
)
from app.services.audit_log import OUTCOME_DENIED, audit
from app.services.chat_browser.cookies import BrowserSessionError, session_config
from app.services.codex_usage_service import fetch_codex_usage
from app.services.credential_access import team_shared_credential_clause
from app.services.credential_sign_in import sign_in_ended
from app.services.decision_models import (
    DecisionProviderError,
    DecisionRequestError,
    call_decision_model,
)
from app.services.embedding import (
    EMBEDDING_DIMENSIONS,
    EmbeddingService,
    as_bool,
    embedding_config_from_credential,
)
from app.services.encryption import decrypt_config, encrypt_config, mask_api_key
from app.services.exchange_server import connection as exchange_connection
from app.services.google_endpoint import google_base_url, google_location, google_project_id
from app.services.k8s_credentials.store import CredentialUnavailableError
from app.services.model_router import ModelRouterConfigError, parse_router_config
from app.services.opencode_usage_service import fetch_opencode_usage
from app.services.outlook_service import oauth_tenant
from app.services.user_lookup import find_user_by_email
from app.services.vector_store import VECTOR_STORE_BACKENDS
from app.services.vector_store_pg import pgvector_dimension_message

router = APIRouter()


def _merge_exchange_config(existing_config: dict, incoming_config: dict) -> dict:
    """An Exchange Server sign-in; a blank password keeps the stored one for the same login.

    The stored password is never carried to another server or user name: an editor could
    otherwise point it at a host of their choosing.
    """
    incoming = exchange_connection.ews_settings(incoming_config)
    merged: dict = {
        "auth_mode": exchange_connection.AUTH_MODE_EWS,
        "ews_email": incoming.email,
        "ews_username": str(incoming_config.get("ews_username") or "").strip(),
        "ews_server": incoming.server,
        "ews_password": incoming.password,
    }
    if not incoming.password and exchange_connection.is_ews(existing_config):
        stored = exchange_connection.ews_settings(existing_config)
        same_login = (
            stored.username.lower() == incoming.username.lower()
            and stored.server.lower() == incoming.server.lower()
        )
        if same_login:
            merged["ews_password"] = stored.password
    return merged


def merge_credential_config_for_update(
    credential_type: CredentialType,
    existing_config: dict,
    incoming_config: dict,
) -> dict:
    """Merge update payload into an existing credential config when needed."""
    if credential_type == CredentialType.rag:
        # The dialog leaves secret inputs blank unless the user retypes them, so a
        # blank key means "keep the stored one" rather than "clear it".
        merged_config = dict(existing_config)
        for key in (
            "embedding_base_url",
            "embedding_model",
            "embedding_dimensions",
            "embedding_request_dimensions",
            "db_type",
            "qdrant_host",
            "qdrant_port",
        ):
            if key in incoming_config:
                merged_config[key] = incoming_config[key]
        for key in ("embedding_api_key", "qdrant_api_key"):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        return merged_config

    if credential_type == CredentialType.decision:
        # base_url is prefilled from public_fields and always resent; the API key input
        # is blank unless retyped, so a blank value means "keep the stored one" rather
        # than "clear it". Without this, saving an edit would wipe the owner's key.
        merged_config = dict(existing_config)
        if "base_url" in incoming_config:
            merged_config["base_url"] = incoming_config["base_url"]
        incoming_key = str(incoming_config.get("api_key", "") or "").strip()
        if incoming_key:
            merged_config["api_key"] = incoming_key
        return merged_config

    if credential_type in (CredentialType.outlook, CredentialType.outlook_calendar) and (
        exchange_connection.is_ews(incoming_config)
    ):
        return _merge_exchange_config(existing_config, incoming_config)

    if credential_type == CredentialType.notion:
        merged_config = dict(existing_config)
        incoming_auth_mode = str(incoming_config.get("auth_mode", "") or "").strip()
        if incoming_auth_mode == "oauth":
            merged_config.pop("api_token", None)
        elif str(incoming_config.get("api_token", "") or "").strip():
            merged_config.pop("access_token", None)
            incoming_auth_mode = "token"
        for key in ("api_token", "client_id", "client_secret", "access_token", "auth_mode"):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        if incoming_auth_mode:
            merged_config["auth_mode"] = incoming_auth_mode
        return merged_config

    if credential_type == CredentialType.linear:
        merged_config = dict(existing_config)
        incoming_auth_mode = str(incoming_config.get("auth_mode", "") or "").strip()
        if incoming_auth_mode == "oauth":
            merged_config.pop("api_key", None)
        elif str(incoming_config.get("api_key", "") or "").strip():
            merged_config.pop("access_token", None)
            merged_config.pop("refresh_token", None)
            merged_config.pop("token_expiry", None)
            incoming_auth_mode = "api_key"
        for key in (
            "api_key",
            "client_id",
            "client_secret",
            "access_token",
            "refresh_token",
            "token_expiry",
            "auth_mode",
        ):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        if incoming_auth_mode:
            merged_config["auth_mode"] = incoming_auth_mode
        return merged_config

    if credential_type == CredentialType.codex:
        merged_config = dict(existing_config)
        incoming_auth_mode = str(incoming_config.get("auth_mode", "") or "").strip()
        chatgpt_keys = ("access_token", "refresh_token", "id_token", "account_id", "expires_at")
        if incoming_auth_mode == "chatgpt":
            # Full ChatGPT bundle from a fresh sign-in replaces any prior token/bundle.
            for key in (*chatgpt_keys, "auth_mode"):
                merged_config.pop(key, None)
            for key in (*chatgpt_keys, "auth_mode"):
                if key in incoming_config:
                    merged_config[key] = incoming_config[key]
            return merged_config
        incoming_access_token = str(incoming_config.get("access_token", "") or "").strip()
        if incoming_access_token:
            # A pasted access token switches the credential to token mode.
            for key in ("refresh_token", "id_token", "account_id", "expires_at"):
                merged_config.pop(key, None)
            merged_config["access_token"] = incoming_access_token
            merged_config["auth_mode"] = "access_token"
        return merged_config

    if credential_type == CredentialType.sentry:
        merged_config = dict(existing_config)

        incoming_api_token = str(incoming_config.get("api_token", "") or "").strip()
        if incoming_api_token:
            merged_config["api_token"] = incoming_api_token

        if "base_url" in incoming_config:
            incoming_base_url = str(incoming_config.get("base_url") or "").strip()
            if incoming_base_url:
                merged_config["base_url"] = incoming_base_url
            else:
                merged_config.pop("base_url", None)

        return merged_config

    if credential_type == CredentialType.jira:
        merged_config = dict(existing_config)
        existing_auth_mode = _jira_auth_mode(existing_config)
        incoming_auth_mode = str(incoming_config.get("auth_mode", "") or "").strip().lower()
        if incoming_auth_mode and incoming_auth_mode != existing_auth_mode:
            # Switching modes never carries the old secret over: it would be sent
            # under the wrong scheme, and an orphaned secret should not stay stored.
            merged_config.pop("api_token", None)
            merged_config.pop("api_key", None)
            if incoming_auth_mode == _JIRA_AUTH_MODE_PAT:
                merged_config.pop("email", None)
            merged_config["auth_mode"] = incoming_auth_mode
        for key in ("email", "api_token", "base_url", "api_version", "deployment"):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        if _jira_auth_mode(merged_config) == _JIRA_AUTH_MODE_PAT:
            merged_config.pop("email", None)
        return merged_config

    if credential_type == CredentialType.slack_bot:
        merged_config = dict(existing_config)
        for key in ("bot_token", "signing_secret"):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        return merged_config

    if credential_type == CredentialType.telegram:
        merged_config = dict(existing_config)
        incoming_bot_token = str(incoming_config.get("bot_token", "") or "").strip()
        if incoming_bot_token:
            merged_config["bot_token"] = incoming_bot_token
        incoming_secret_token = str(incoming_config.get("secret_token", "") or "").strip()
        if incoming_secret_token:
            merged_config["secret_token"] = incoming_secret_token
        return merged_config

    if credential_type == CredentialType.clickhouse:
        merged_config = dict(existing_config)
        for key in ("host", "username", "database"):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        if "port" in incoming_config:
            merged_config["port"] = incoming_config["port"]
        incoming_password = str(incoming_config.get("password", "") or "").strip()
        if incoming_password:
            merged_config["password"] = incoming_password
        if "secure" in incoming_config:
            merged_config["secure"] = incoming_config["secure"]
        return merged_config

    if credential_type == CredentialType.bearer:
        merged_config = dict(existing_config)
        incoming_token = str(incoming_config.get("bearer_token", "") or "").strip()
        if incoming_token:
            merged_config["bearer_token"] = incoming_token
        return merged_config

    if credential_type == CredentialType.smtp:
        merged_config = dict(existing_config)
        for key in ("smtp_server", "smtp_port", "smtp_email"):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        incoming_password = str(incoming_config.get("smtp_password", "") or "").strip()
        if incoming_password:
            merged_config["smtp_password"] = incoming_password
        # Blank clears the visible sender; an absent key (older clients) keeps it.
        if "smtp_from" in incoming_config:
            merged_config["smtp_from"] = str(incoming_config.get("smtp_from") or "").strip()
        return merged_config

    if credential_type == CredentialType.redis:
        merged_config = dict(existing_config)
        for key in ("redis_host", "redis_port", "redis_db"):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        incoming_password = str(incoming_config.get("redis_password", "") or "").strip()
        if incoming_password:
            merged_config["redis_password"] = incoming_password
        return merged_config

    if credential_type == CredentialType.cohere:
        merged_config = dict(existing_config)
        incoming_api_key = str(incoming_config.get("api_key", "") or "").strip()
        if incoming_api_key:
            merged_config["api_key"] = incoming_api_key
        # base_url and model are public fields the dialog prefills and resends; a blank
        # value clears them, an absent one (a key-only rotation) keeps what is stored.
        for key in ("base_url", "model"):
            if key in incoming_config:
                value = str(incoming_config.get(key) or "").strip()
                if value:
                    merged_config[key] = value
                else:
                    merged_config.pop(key, None)
        return merged_config

    if credential_type == CredentialType.opencode:
        merged_config = dict(existing_config)
        incoming_api_key = str(incoming_config.get("api_key", "") or "").strip()
        if incoming_api_key:
            merged_config["api_key"] = incoming_api_key
        if "base_url" in incoming_config:
            incoming_base_url = str(incoming_config.get("base_url") or "").strip()
            if incoming_base_url:
                merged_config["base_url"] = incoming_base_url
            else:
                merged_config.pop("base_url", None)
        return merged_config

    if credential_type == CredentialType.custom:
        merged_config = dict(existing_config)
        incoming_api_key = str(incoming_config.get("api_key", "") or "").strip()
        if incoming_api_key:
            merged_config["api_key"] = incoming_api_key
        if "base_url" in incoming_config:
            incoming_base_url = str(incoming_config.get("base_url", "") or "").strip()
            if incoming_base_url:
                merged_config["base_url"] = incoming_base_url
        return merged_config

    if credential_type == CredentialType.header:
        merged_config = dict(existing_config)
        if "header_key" in incoming_config:
            incoming_key = str(incoming_config.get("header_key", "") or "").strip()
            if incoming_key:
                merged_config["header_key"] = incoming_key
        incoming_value = str(incoming_config.get("header_value", "") or "").strip()
        if incoming_value:
            merged_config["header_value"] = incoming_value
        return merged_config

    if credential_type == CredentialType.rabbitmq:
        merged_config = dict(existing_config)
        for key in ("rabbitmq_host", "rabbitmq_port", "rabbitmq_username", "rabbitmq_vhost"):
            if key in incoming_config:
                incoming_value = str(incoming_config.get(key, "") or "").strip()
                if incoming_value:
                    merged_config[key] = incoming_value
        incoming_password = str(incoming_config.get("rabbitmq_password", "") or "").strip()
        if incoming_password:
            merged_config["rabbitmq_password"] = incoming_password
        return merged_config

    if credential_type == CredentialType.s3:
        merged_config = dict(existing_config)
        incoming_key_id = str(incoming_config.get("aws_access_key_id", "") or "").strip()
        incoming_secret = str(incoming_config.get("aws_secret_access_key", "") or "").strip()

        if incoming_key_id or incoming_secret:
            if not incoming_key_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Amazon S3 credential requires aws_access_key_id",
                )
            if not incoming_secret:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Amazon S3 credential requires aws_secret_access_key",
                )
            merged_config["aws_access_key_id"] = incoming_key_id
            merged_config["aws_secret_access_key"] = incoming_secret
            merged_config["aws_session_token"] = str(
                incoming_config.get("aws_session_token", "") or ""
            ).strip()

        if "aws_region" in incoming_config:
            incoming_region = str(incoming_config.get("aws_region", "") or "").strip()
            if incoming_region:
                merged_config["aws_region"] = incoming_region
        return merged_config

    if credential_type == CredentialType.imap:
        merged_config = dict(existing_config)
        for key in ("imap_host", "imap_port", "imap_username", "imap_mailbox"):
            if key in incoming_config:
                incoming_value = str(incoming_config.get(key, "") or "").strip()
                if incoming_value:
                    merged_config[key] = incoming_value
        if "imap_use_ssl" in incoming_config:
            merged_config["imap_use_ssl"] = incoming_config["imap_use_ssl"]
        incoming_password = str(incoming_config.get("imap_password", "") or "").strip()
        if incoming_password:
            merged_config["imap_password"] = incoming_password
        return merged_config

    if credential_type == CredentialType.qdrant:
        merged_config = dict(existing_config)
        for key in ("qdrant_host", "qdrant_port"):
            if key in incoming_config:
                merged_config[key] = incoming_config[key]
        for key in ("qdrant_api_key", "openai_api_key"):
            incoming_value = str(incoming_config.get(key, "") or "").strip()
            if incoming_value:
                merged_config[key] = incoming_value
        return merged_config

    if credential_type == CredentialType.browser_session:
        # A blank field keeps what is stored: the form never shows the cookies again.
        return {
            **existing_config,
            **{
                key: incoming_config[key]
                for key in ("base_url", "cookies")
                if incoming_config.get(key)
            },
        }

    single_secret_fields = {
        CredentialType.openai: "api_key",
        CredentialType.elevenlabs: "api_key",
        CredentialType.discord: "webhook_url",
        CredentialType.discord_trigger: "public_key",
        CredentialType.slack: "webhook_url",
        CredentialType.slack_trigger: "signing_secret",
        CredentialType.pgvector: "openai_api_key",
        CredentialType.flaresolverr: "flaresolverr_url",
    }
    secret_field = single_secret_fields.get(credential_type)
    if secret_field is not None:
        merged_config = dict(existing_config)
        incoming_value = str(incoming_config.get(secret_field, "") or "").strip()
        if incoming_value:
            merged_config[secret_field] = incoming_value
        return merged_config

    if credential_type == CredentialType.google:
        merged_config = dict(existing_config)
        incoming_key = str(incoming_config.get("api_key", "") or "").strip()
        if incoming_key:
            merged_config["api_key"] = incoming_key
        # Both are public fields; a blank one goes back to its default. The key may stay, since
        # every host they can name is Google's.
        for key in ("project_id", "location"):
            if key in incoming_config:
                value = str(incoming_config.get(key) or "").strip()
                if value:
                    merged_config[key] = value
                else:
                    merged_config.pop(key, None)
        return merged_config

    if credential_type == CredentialType.grist:
        merged_config = dict(existing_config)
        existing_server_url = str(existing_config.get("server_url", "") or "").strip()
        incoming_server_url = str(incoming_config.get("server_url", "") or "").strip()
        incoming_api_key = str(incoming_config.get("api_key", "") or "").strip()
        if incoming_server_url:
            merged_config["server_url"] = incoming_server_url
        if incoming_api_key:
            merged_config["api_key"] = incoming_api_key
        elif incoming_server_url and incoming_server_url != existing_server_url:
            merged_config.pop("api_key", None)
        return merged_config

    if credential_type != CredentialType.github:
        return incoming_config

    merged_config = dict(existing_config)

    incoming_api_key = str(incoming_config.get("api_key", "") or "").strip()
    if incoming_api_key:
        merged_config["api_key"] = incoming_api_key

    if "base_url" in incoming_config:
        incoming_base_url = str(incoming_config.get("base_url") or "").strip()
        if incoming_base_url:
            merged_config["base_url"] = incoming_base_url
        else:
            merged_config.pop("base_url", None)

    return merged_config


_JIRA_AUTH_MODE_BASIC = "basic"
_JIRA_AUTH_MODE_PAT = "pat"


def _jira_auth_mode(config: dict) -> str:
    """Return the Jira auth mode; a missing value means legacy Basic auth."""
    raw_mode = str(config.get("auth_mode", "") or "").strip().lower()
    return raw_mode or _JIRA_AUTH_MODE_BASIC


def get_masked_value(credential_type: CredentialType, config: dict) -> str | None:
    if credential_type == CredentialType.agent_mcp_login:
        # The word "connected" is the whole value. A token prefix would leak the secret.
        return "connected" if str(config.get("access_token") or "").strip() else "Not connected"
    if credential_type == CredentialType.browser_session:
        host = urlsplit(str(config.get("base_url") or "")).hostname
        count = len(config.get("cookies") or [])
        return f"{host} ({count} cookie{'' if count == 1 else 's'})" if host else None
    if credential_type == CredentialType.codex:
        access_token = str(config.get("access_token", "")).strip()
        return mask_api_key(access_token) if access_token else None
    if credential_type == CredentialType.header:
        header_value = config.get("header_value", "")
        return mask_api_key(header_value)
    if credential_type == CredentialType.telegram:
        bot_token = config.get("bot_token", "")
        return mask_api_key(bot_token)
    if credential_type == CredentialType.discord:
        webhook_url = config.get("webhook_url", "")
        return mask_api_key(webhook_url)
    if credential_type == CredentialType.discord_trigger:
        public_key = config.get("public_key", "")
        return mask_api_key(public_key)
    if credential_type == CredentialType.slack:
        webhook_url = config.get("webhook_url", "")
        return mask_api_key(webhook_url)
    if credential_type == CredentialType.slack_trigger:
        signing_secret = config.get("signing_secret", "")
        return mask_api_key(signing_secret)
    if credential_type == CredentialType.slack_bot:
        return mask_api_key(config.get("bot_token", ""))
    if credential_type == CredentialType.imap:
        imap_username = str(config.get("imap_username", "")).strip()
        imap_host = str(config.get("imap_host", "")).strip()
        mailbox = str(config.get("imap_mailbox", "INBOX")).strip() or "INBOX"
        if imap_username and imap_host:
            return f"{imap_username}@{imap_host} ({mailbox})"
        if imap_host:
            return imap_host
        return None
    elif credential_type in (
        CredentialType.openai,
        CredentialType.google,
        CredentialType.github,
        CredentialType.custom,
        CredentialType.elevenlabs,
        CredentialType.opencode,
    ):
        api_key = config.get("api_key", "")
        return mask_api_key(api_key)
    elif credential_type == CredentialType.jira:
        api_token = str(config.get("api_token", "")).strip()
        return mask_api_key(api_token)
    elif credential_type == CredentialType.qdrant:
        openai_api_key = config.get("openai_api_key", "")
        return mask_api_key(openai_api_key)
    elif credential_type == CredentialType.pgvector:
        openai_api_key = config.get("openai_api_key", "")
        return mask_api_key(openai_api_key)
    elif credential_type == CredentialType.rag:
        embedding_api_key = str(config.get("embedding_api_key", "") or "").strip()
        if embedding_api_key:
            return mask_api_key(embedding_api_key)
        model = str(config.get("embedding_model", "") or "").strip()
        return model or None
    elif credential_type == CredentialType.decision:
        api_key = str(config.get("api_key", "") or "").strip()
        if api_key:
            return mask_api_key(api_key)
        base_url = str(config.get("base_url", "") or "").strip()
        return urlparse(base_url).hostname or None
    elif credential_type == CredentialType.model_router:
        # A router holds references, never a key of its own, so there is nothing to mask.
        return None
    elif credential_type == CredentialType.grist:
        api_key = config.get("api_key", "")
        return mask_api_key(api_key)
    elif credential_type == CredentialType.flaresolverr:
        flaresolverr_url = config.get("flaresolverr_url", "")
        return mask_api_key(flaresolverr_url)
    elif credential_type == CredentialType.google_sheets:
        if config.get("refresh_token", "").strip():
            return "connected"
        client_id = config.get("client_id", "")
        return mask_api_key(client_id) if client_id else None
    elif credential_type == CredentialType.bigquery:
        if config.get("refresh_token", "").strip():
            return "connected"
        client_id = config.get("client_id", "")
        return mask_api_key(client_id) if client_id else None
    elif credential_type in (
        CredentialType.outlook,
        CredentialType.outlook_calendar,
    ) and exchange_connection.is_ews(config):
        settings = exchange_connection.ews_settings(config)
        return f"Exchange Server ({settings.email})" if settings.email else "Exchange Server"
    elif credential_type in (
        CredentialType.google_drive,
        CredentialType.google_meet,
        CredentialType.gmail,
        CredentialType.outlook,
        CredentialType.outlook_calendar,
    ):
        if config.get("refresh_token", "").strip():
            email_address = str(config.get("email_address", "")).strip()
            return f"connected ({email_address})" if email_address else "connected"
        client_id = config.get("client_id", "")
        return mask_api_key(client_id) if client_id else None
    elif credential_type == CredentialType.supabase:
        supabase_url = str(config.get("supabase_url", "")).strip()
        supabase_schema = str(config.get("supabase_schema", "public")).strip() or "public"
        if supabase_url:
            return f"{supabase_url} ({supabase_schema})"
        return None
    elif credential_type == CredentialType.notion:
        auth_mode = str(config.get("auth_mode", "")).strip()
        access_token = str(config.get("access_token", "")).strip()
        api_token = str(config.get("api_token", "")).strip()
        if access_token:
            workspace_name = str(config.get("workspace_name", "")).strip()
            if workspace_name:
                return f"connected ({workspace_name})"
            return "connected"
        if auth_mode == "oauth":
            return "Not connected"
        return mask_api_key(api_token)
    elif credential_type == CredentialType.sentry:
        api_token = str(config.get("api_token", "")).strip()
        return mask_api_key(api_token)
    elif credential_type == CredentialType.linear:
        auth_mode = str(config.get("auth_mode", "")).strip()
        access_token = str(config.get("access_token", "")).strip()
        if access_token:
            return "connected"
        if auth_mode == "oauth":
            return "Not connected"
        return mask_api_key(str(config.get("api_key", "") or ""))
    elif credential_type == CredentialType.s3:
        access_key = str(config.get("aws_access_key_id", "")).strip()
        region = str(config.get("aws_region", "")).strip()
        if access_key and region:
            return f"{mask_api_key(access_key)} ({region})"
        return mask_api_key(access_key) if access_key else None
    elif credential_type == CredentialType.clickhouse:
        host = str(config.get("host", "")).strip()
        database = str(config.get("database", "default")).strip() or "default"
        if host:
            return f"{host} ({database})"
        return None
    elif credential_type == CredentialType.bearer:
        bearer_token = config.get("bearer_token", "")
        return mask_api_key(bearer_token)
    elif credential_type == CredentialType.smtp:
        smtp_server = str(config.get("smtp_server", "")).strip()
        smtp_email = str(config.get("smtp_email", "")).strip()
        if smtp_email and smtp_server:
            return f"{smtp_email} ({smtp_server})"
        return smtp_server or None
    elif credential_type == CredentialType.redis:
        redis_host = str(config.get("redis_host", "")).strip()
        redis_db = str(config.get("redis_db", "0")).strip() or "0"
        if redis_host:
            return f"{redis_host} (db {redis_db})"
        return None
    elif credential_type == CredentialType.cohere:
        api_key = config.get("api_key", "")
        return mask_api_key(api_key)
    elif credential_type == CredentialType.rabbitmq:
        host = str(config.get("rabbitmq_host", "")).strip()
        user = str(config.get("rabbitmq_username", "")).strip()
        if host and user:
            return f"{user}@{host}"
        return host or None
    return None


UNREADABLE_CREDENTIAL_DETAIL = (
    "This credential's value can't be read with the configured encryption keys. "
    "Enter its whole value again, or delete it."
)


def display_config(credential: Credential) -> tuple[dict, str | None, bool]:
    """The config to describe a credential with, the masked value, and whether it's unreadable.

    A Secret-backed credential shows its Secret rather than the first characters of
    its value, and lists even when this process has no value for it, so one deleted
    Secret can't fail a whole page. Its public fields come from this process's copy.
    A row no configured key decrypts (ENCRYPTION_KEY changed the hard way) lists as
    unreadable instead of failing its owner's page: only the owner can re-enter it.
    """
    if credential.source:
        try:
            config = decrypt_config(credential.encrypted_config)
        except CredentialUnavailableError:
            config = {}
        return config, credential.source, False
    try:
        config = decrypt_config(credential.encrypted_config)
    except InvalidToken:
        return {}, None, True
    return config, get_masked_value(credential.type, config), False


def refuse_secret_backed(credential: Credential) -> None:
    """409 for any change to a credential managed by a Kubernetes Secret."""
    if credential.source:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Managed by Kubernetes Secret {credential.source.removeprefix('k8s:')}",
        )


_MCP_LOGIN_MANAGED = (
    "This credential is created by OAuth Login and can't be edited. Delete it to sign out."
)


def reject_manual_mcp_login(credential_type: CredentialType) -> None:
    """OAuth Login is the only writer. A blank editor save would wipe the tokens."""
    if credential_type == CredentialType.agent_mcp_login:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_MCP_LOGIN_MANAGED)


def refuse_mcp_login_credential(credential: Credential) -> None:
    """Reject a hand edit. Sharing uses the same path as every other credential."""
    reject_manual_mcp_login(credential.type)


def get_header_key(credential_type: CredentialType, config: dict) -> str | None:
    if credential_type == CredentialType.header:
        return config.get("header_key")
    return None


def get_public_credential_fields(
    credential_type: CredentialType, config: dict
) -> dict[str, str | None]:
    """Return non-secret credential fields that the UI may safely hydrate for editing."""
    if credential_type == CredentialType.agent_mcp_login:
        host = urlsplit(str(config.get("server_url") or "")).hostname or None
        return {"server_host": host}
    if credential_type == CredentialType.browser_session:
        return {
            "base_url": str(config.get("base_url") or "") or None,
            "cookie_count": str(len(config.get("cookies") or [])),
        }
    if credential_type == CredentialType.slack_bot:
        from app.services.hitl_service import build_default_public_base_url

        # Slack must reach Heym itself, so the setup URL is Heym's, not the viewing app's origin.
        return {
            "public_base_url": build_default_public_base_url(),
            "signing_secret_set": "true"
            if str(config.get("signing_secret") or "").strip()
            else None,
        }
    if credential_type == CredentialType.supabase:
        supabase_url = str(config.get("supabase_url", "")).strip() or None
        supabase_schema = str(config.get("supabase_schema", "public")).strip() or "public"
        return {
            "supabase_url": supabase_url,
            "supabase_schema": supabase_schema,
        }
    if credential_type in (
        CredentialType.outlook,
        CredentialType.outlook_calendar,
    ) and exchange_connection.is_ews(config):
        settings = exchange_connection.ews_settings(config)
        return {
            "auth_mode": exchange_connection.AUTH_MODE_EWS,
            "ews_email": settings.email or None,
            "ews_username": str(config.get("ews_username") or "").strip() or None,
            "ews_server": settings.server or None,
            "can_send": "true",
        }
    if credential_type == CredentialType.outlook:
        from app.services.outlook_service import has_send_scope

        # Outlook Send warns before a run when the sign-in predates Mail.Send.
        connected = bool(str(config.get("refresh_token") or "").strip())
        return {
            "tenant": str(config.get("tenant") or "").strip() or "common",
            "can_send": "true" if connected and has_send_scope(config.get("scope")) else None,
        }
    if credential_type == CredentialType.outlook_calendar:
        return {"tenant": str(config.get("tenant") or "").strip() or "common"}
    if credential_type == CredentialType.notion:
        auth_mode = str(config.get("auth_mode", "token")).strip() or "token"
        fields: dict[str, str | None] = {"auth_mode": auth_mode}
        if auth_mode == "oauth":
            workspace_name = str(config.get("workspace_name", "")).strip()
            fields["workspace_name"] = workspace_name or None
        return fields
    if credential_type == CredentialType.linear:
        auth_mode = str(config.get("auth_mode", "api_key")).strip() or "api_key"
        return {"auth_mode": auth_mode}
    if credential_type == CredentialType.jira:
        base_url = str(config.get("base_url", "")).strip() or None
        email = str(config.get("email", "")).strip() or None
        api_version = str(config.get("api_version", "") or "").strip() or None
        deployment = str(config.get("deployment", "") or "").strip() or "cloud"
        return {
            "base_url": base_url,
            "email": email,
            "api_version": api_version,
            "deployment": deployment,
            "auth_mode": _jira_auth_mode(config),
        }
    if credential_type == CredentialType.codex:
        auth_mode = str(config.get("auth_mode", "access_token")).strip() or "access_token"
        fields: dict[str, str | None] = {"auth_mode": auth_mode}
        if auth_mode == "chatgpt":
            account_id = str(config.get("account_id", "")).strip()
            fields["account_id"] = account_id or None
        return fields
    if credential_type == CredentialType.rag:
        return {
            "embedding_base_url": str(config.get("embedding_base_url", "")).strip() or None,
            "embedding_model": str(config.get("embedding_model", "")).strip() or None,
            "embedding_dimensions": str(config.get("embedding_dimensions") or EMBEDDING_DIMENSIONS),
            "embedding_request_dimensions": str(
                as_bool(config.get("embedding_request_dimensions"))
            ).lower(),
            "db_type": str(config.get("db_type", "qdrant")).strip() or "qdrant",
            "qdrant_host": str(config.get("qdrant_host", "") or "").strip() or None,
            "qdrant_port": str(config.get("qdrant_port") or 6333),
        }
    if credential_type == CredentialType.qdrant:
        return {
            "qdrant_host": str(config.get("qdrant_host", "") or "").strip() or None,
            "qdrant_port": str(config.get("qdrant_port") or 6333),
        }
    if credential_type == CredentialType.decision:
        return {"base_url": str(config.get("base_url", "")).strip() or None}
    if credential_type == CredentialType.cohere:
        return {
            "base_url": str(config.get("base_url", "") or "").strip() or None,
            "model": str(config.get("model", "") or "").strip() or None,
        }
    if credential_type == CredentialType.model_router:
        options = config.get("options")
        option_count = len(options) if isinstance(options, list) else 0
        return {
            "decision_model": str(config.get("decision_model", "") or "").strip() or None,
            "option_count": str(option_count),
        }
    if credential_type == CredentialType.clickhouse:
        port = config.get("port")
        secure = config.get("secure")
        return {
            "host": str(config.get("host", "")).strip() or None,
            "port": str(port) if port is not None else None,
            "username": str(config.get("username", "")).strip() or None,
            "database": str(config.get("database", "")).strip() or None,
            "secure": str(bool(secure)).lower() if secure is not None else None,
        }
    if credential_type == CredentialType.smtp:
        return {
            "smtp_server": str(config.get("smtp_server", "")).strip() or None,
            "smtp_port": str(config.get("smtp_port", "")).strip() or None,
            "smtp_email": str(config.get("smtp_email", "")).strip() or None,
            "smtp_from": str(config.get("smtp_from") or "").strip() or None,
        }
    if credential_type == CredentialType.redis:
        return {
            "redis_host": str(config.get("redis_host", "")).strip() or None,
            "redis_port": str(config.get("redis_port", "")).strip() or None,
            "redis_db": str(config.get("redis_db", "")).strip() or None,
        }
    if credential_type == CredentialType.google:
        return {
            "project_id": google_project_id(config) or None,
            "location": google_location(config) if google_project_id(config) else None,
        }
    if credential_type == CredentialType.opencode:
        return {"base_url": str(config.get("base_url") or "").strip() or None}
    if credential_type == CredentialType.github:
        return {"base_url": str(config.get("base_url") or "").strip() or None}
    if credential_type == CredentialType.sentry:
        return {"base_url": str(config.get("base_url") or "").strip() or None}
    if credential_type == CredentialType.custom:
        return {"base_url": str(config.get("base_url", "")).strip() or None}
    if credential_type == CredentialType.header:
        return {"header_key": str(config.get("header_key", "")).strip() or None}
    if credential_type == CredentialType.rabbitmq:
        return {
            "rabbitmq_host": str(config.get("rabbitmq_host", "")).strip() or None,
            "rabbitmq_port": str(config.get("rabbitmq_port", "")).strip() or None,
            "rabbitmq_username": str(config.get("rabbitmq_username", "")).strip() or None,
            "rabbitmq_vhost": str(config.get("rabbitmq_vhost", "")).strip() or None,
        }
    if credential_type == CredentialType.s3:
        return {"aws_region": str(config.get("aws_region", "")).strip() or None}
    if credential_type == CredentialType.imap:
        use_ssl = config.get("imap_use_ssl")
        return {
            "imap_host": str(config.get("imap_host", "")).strip() or None,
            "imap_port": str(config.get("imap_port", "")).strip() or None,
            "imap_username": str(config.get("imap_username", "")).strip() or None,
            "imap_mailbox": str(config.get("imap_mailbox", "INBOX")).strip() or "INBOX",
            "imap_use_ssl": str(bool(use_ssl)).lower() if use_ssl is not None else None,
        }
    return {}


async def _get_accessible_credential(
    db: AsyncSession,
    credential_id: uuid.UUID,
    current_user: User,
) -> Credential | None:
    """Return a credential the user owns or has been shared."""
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id,
            Credential.owner_id == current_user.id,
        )
    )
    credential = result.scalar_one_or_none()
    if credential is not None:
        return credential

    shared_result = await db.execute(
        select(Credential)
        .join(CredentialShare, CredentialShare.credential_id == Credential.id)
        .where(Credential.id == credential_id, CredentialShare.user_id == current_user.id)
    )
    credential = shared_result.scalar_one_or_none()
    if credential is not None:
        return credential

    team_result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id,
            team_shared_credential_clause(current_user.id),
        )
    )
    return team_result.scalar_one_or_none()


def _merge_supabase_test_config(
    inline_config: dict,
    stored_config: dict,
) -> dict[str, str]:
    """Merge inline form values with stored secrets for connection tests."""
    merged = dict(stored_config)
    for key in ("supabase_url", "supabase_key", "supabase_schema"):
        inline_value = str(inline_config.get(key, "")).strip()
        if inline_value:
            merged[key] = inline_value
    return merged


def _merge_clickhouse_test_config(
    inline_config: dict,
    stored_config: dict,
) -> dict:
    """Merge inline ClickHouse form values with stored secrets for connection tests."""
    merged = dict(stored_config)
    for key in ("host", "port", "username", "database", "secure"):
        if key in inline_config and inline_config.get(key) not in (None, ""):
            merged[key] = inline_config[key]
    inline_password = str(inline_config.get("password", "") or "")
    if inline_password:
        merged["password"] = inline_password
    return merged


def _merge_supabase_update_config(
    inline_config: dict,
    stored_config: dict,
) -> dict[str, str]:
    """Merge edited Supabase fields while preserving the stored API key when left blank."""
    merged = dict(stored_config)
    if "supabase_url" in inline_config:
        merged["supabase_url"] = str(inline_config.get("supabase_url", "")).strip()
    if "supabase_schema" in inline_config:
        merged["supabase_schema"] = (
            str(inline_config.get("supabase_schema", "")).strip() or "public"
        )

    inline_key = str(inline_config.get("supabase_key", "")).strip()
    if inline_key:
        merged["supabase_key"] = inline_key
    return merged


def _merge_linear_test_config(
    inline_config: dict,
    stored_config: dict,
) -> dict:
    """Merge inline form values with stored secrets for Linear connection tests."""
    merged = dict(stored_config)
    incoming_auth_mode = str(inline_config.get("auth_mode", "") or "").strip()
    if incoming_auth_mode:
        merged["auth_mode"] = incoming_auth_mode
    for key in ("api_key", "client_id", "client_secret", "access_token", "refresh_token"):
        inline_value = str(inline_config.get(key, "") or "").strip()
        if inline_value:
            merged[key] = inline_value
    return merged


def _merge_notion_test_config(inline_config: dict, stored_config: dict) -> dict:
    """Merge inline form values with stored secrets for Notion connection tests."""
    merged = dict(inline_config)
    for key in ("api_token", "client_id", "client_secret", "access_token", "auth_mode"):
        if not str(merged.get(key, "")).strip():
            stored_value = stored_config.get(key, "")
            if stored_value:
                merged[key] = stored_value
    return merged


@router.get("", response_model=list[CredentialListResponse])
async def list_credentials(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CredentialListResponse]:
    owned_result = await db.execute(
        select(Credential)
        .where(Credential.owner_id == current_user.id)
        .order_by(Credential.created_at.desc())
    )
    owned_credentials = owned_result.scalars().all()

    shared_result = await db.execute(
        select(Credential, User.email)
        .join(CredentialShare, CredentialShare.credential_id == Credential.id)
        .join(User, User.id == Credential.owner_id)
        .where(CredentialShare.user_id == current_user.id)
        .order_by(Credential.created_at.desc())
    )
    shared_credentials = shared_result.all()

    shared_team_result = await db.execute(
        select(Credential, Team.name)
        .join(CredentialTeamShare, CredentialTeamShare.credential_id == Credential.id)
        .join(TeamMember, TeamMember.team_id == CredentialTeamShare.team_id)
        .join(Team, Team.id == CredentialTeamShare.team_id)
        .where(TeamMember.user_id == current_user.id)
        .order_by(Credential.created_at.desc())
    )
    shared_team_credentials = shared_team_result.all()

    seen_ids: set[uuid.UUID] = set()
    responses = []
    for cred in owned_credentials:
        config, masked, unreadable = display_config(cred)
        header_key = get_header_key(cred.type, config)
        responses.append(
            CredentialListResponse(
                id=cred.id,
                name=cred.name,
                type=cred.type,
                masked_value=masked,
                header_key=header_key,
                public_fields=get_public_credential_fields(cred.type, config),
                source=cred.source,
                unreadable=unreadable,
                sign_in_ended=sign_in_ended(cred.type, config, cred.refused_secret_hash),
                created_at=cred.created_at,
                is_shared=False,
                shared_by=None,
                shared_by_team=None,
            )
        )
        seen_ids.add(cred.id)

    for cred, owner_email in shared_credentials:
        if cred.id in seen_ids:
            continue
        seen_ids.add(cred.id)
        config, masked, unreadable = display_config(cred)
        header_key = get_header_key(cred.type, config)
        responses.append(
            CredentialListResponse(
                id=cred.id,
                name=cred.name,
                type=cred.type,
                masked_value=masked,
                header_key=header_key,
                public_fields=get_public_credential_fields(cred.type, config),
                source=cred.source,
                unreadable=unreadable,
                sign_in_ended=sign_in_ended(cred.type, config, cred.refused_secret_hash),
                created_at=cred.created_at,
                is_shared=True,
                shared_by=owner_email,
                shared_by_team=None,
            )
        )

    for cred, team_name in shared_team_credentials:
        if cred.id in seen_ids:
            continue
        seen_ids.add(cred.id)
        config, masked, unreadable = display_config(cred)
        header_key = get_header_key(cred.type, config)
        responses.append(
            CredentialListResponse(
                id=cred.id,
                name=cred.name,
                type=cred.type,
                masked_value=masked,
                header_key=header_key,
                public_fields=get_public_credential_fields(cred.type, config),
                source=cred.source,
                unreadable=unreadable,
                sign_in_ended=sign_in_ended(cred.type, config, cred.refused_secret_hash),
                created_at=cred.created_at,
                is_shared=True,
                shared_by=None,
                shared_by_team=team_name,
            )
        )

    return responses


# `$credentials.<name>` resolves to nothing for these.
_NOT_IN_EXPRESSIONS = (CredentialType.agent_mcp_login, CredentialType.browser_session)


@router.get("/available", response_model=list[CredentialForIntellisense])
async def list_available_credentials(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CredentialForIntellisense]:
    owned_result = await db.execute(
        select(Credential.name, Credential.type).where(Credential.owner_id == current_user.id)
    )
    owned_rows = owned_result.all()

    shared_result = await db.execute(
        select(Credential.name, Credential.type)
        .join(CredentialShare, CredentialShare.credential_id == Credential.id)
        .where(CredentialShare.user_id == current_user.id)
    )
    shared_rows = shared_result.all()

    shared_team_result = await db.execute(
        select(Credential.name, Credential.type)
        .join(CredentialTeamShare, CredentialTeamShare.credential_id == Credential.id)
        .join(TeamMember, TeamMember.team_id == CredentialTeamShare.team_id)
        .where(TeamMember.user_id == current_user.id)
    )
    shared_team_rows = shared_team_result.all()

    seen = set()
    credentials = []
    for row in owned_rows:
        if row.type in _NOT_IN_EXPRESSIONS:
            continue
        if row.name not in seen:
            seen.add(row.name)
            credentials.append(CredentialForIntellisense(name=row.name, type=row.type))
    for row in shared_rows:
        if row.type in _NOT_IN_EXPRESSIONS:
            continue
        if row.name not in seen:
            seen.add(row.name)
            credentials.append(CredentialForIntellisense(name=row.name, type=row.type))
    for row in shared_team_rows:
        if row.type in _NOT_IN_EXPRESSIONS:
            continue
        if row.name not in seen:
            seen.add(row.name)
            credentials.append(CredentialForIntellisense(name=row.name, type=row.type))

    return credentials


@router.get("/by-type/{credential_type}", response_model=list[CredentialListResponse])
async def list_credentials_by_type(
    credential_type: CredentialType,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CredentialListResponse]:
    owned_result = await db.execute(
        select(Credential)
        .where(Credential.owner_id == current_user.id, Credential.type == credential_type)
        .order_by(Credential.name.asc())
    )
    owned_credentials = owned_result.scalars().all()

    shared_result = await db.execute(
        select(Credential, User.email)
        .join(CredentialShare, CredentialShare.credential_id == Credential.id)
        .join(User, User.id == Credential.owner_id)
        .where(CredentialShare.user_id == current_user.id, Credential.type == credential_type)
        .order_by(Credential.name.asc())
    )
    shared_credentials = shared_result.all()

    shared_team_result = await db.execute(
        select(Credential, Team.name)
        .join(CredentialTeamShare, CredentialTeamShare.credential_id == Credential.id)
        .join(TeamMember, TeamMember.team_id == CredentialTeamShare.team_id)
        .join(Team, Team.id == CredentialTeamShare.team_id)
        .where(TeamMember.user_id == current_user.id, Credential.type == credential_type)
        .order_by(Credential.name.asc())
    )
    shared_team_credentials = shared_team_result.all()

    seen_ids: set[uuid.UUID] = set()
    responses = []
    for cred in owned_credentials:
        config, masked, unreadable = display_config(cred)
        header_key = get_header_key(cred.type, config)
        responses.append(
            CredentialListResponse(
                id=cred.id,
                name=cred.name,
                type=cred.type,
                masked_value=masked,
                header_key=header_key,
                public_fields=get_public_credential_fields(cred.type, config),
                source=cred.source,
                unreadable=unreadable,
                sign_in_ended=sign_in_ended(cred.type, config, cred.refused_secret_hash),
                created_at=cred.created_at,
                is_shared=False,
                shared_by=None,
                shared_by_team=None,
            )
        )
        seen_ids.add(cred.id)

    for cred, owner_email in shared_credentials:
        if cred.id in seen_ids:
            continue
        seen_ids.add(cred.id)
        config, masked, unreadable = display_config(cred)
        header_key = get_header_key(cred.type, config)
        responses.append(
            CredentialListResponse(
                id=cred.id,
                name=cred.name,
                type=cred.type,
                masked_value=masked,
                header_key=header_key,
                public_fields=get_public_credential_fields(cred.type, config),
                source=cred.source,
                unreadable=unreadable,
                sign_in_ended=sign_in_ended(cred.type, config, cred.refused_secret_hash),
                created_at=cred.created_at,
                is_shared=True,
                shared_by=owner_email,
                shared_by_team=None,
            )
        )

    for cred, team_name in shared_team_credentials:
        if cred.id in seen_ids:
            continue
        seen_ids.add(cred.id)
        config, masked, unreadable = display_config(cred)
        header_key = get_header_key(cred.type, config)
        responses.append(
            CredentialListResponse(
                id=cred.id,
                name=cred.name,
                type=cred.type,
                masked_value=masked,
                header_key=header_key,
                public_fields=get_public_credential_fields(cred.type, config),
                source=cred.source,
                unreadable=unreadable,
                sign_in_ended=sign_in_ended(cred.type, config, cred.refused_secret_hash),
                created_at=cred.created_at,
                is_shared=True,
                shared_by=None,
                shared_by_team=team_name,
            )
        )

    return responses


async def _list_credentials_of_types(
    db: AsyncSession,
    current_user: User,
    types: list[CredentialType],
) -> list[CredentialListResponse]:
    """List the user's own credentials of these types plus those shared with them.

    A credential can arrive by more than one route (owned, shared directly, shared
    with a team the user belongs to); the first route wins so the list never repeats
    an entry, and ownership outranks a share.
    """
    owned_result = await db.execute(
        select(Credential)
        .where(
            Credential.owner_id == current_user.id,
            Credential.type.in_(types),
        )
        .order_by(Credential.name.asc())
    )
    owned_credentials = owned_result.scalars().all()

    shared_result = await db.execute(
        select(Credential, User.email)
        .join(CredentialShare, CredentialShare.credential_id == Credential.id)
        .join(User, User.id == Credential.owner_id)
        .where(
            CredentialShare.user_id == current_user.id,
            Credential.type.in_(types),
        )
        .order_by(Credential.name.asc())
    )
    shared_credentials = shared_result.all()

    shared_team_result = await db.execute(
        select(Credential, Team.name)
        .join(CredentialTeamShare, CredentialTeamShare.credential_id == Credential.id)
        .join(TeamMember, TeamMember.team_id == CredentialTeamShare.team_id)
        .join(Team, Team.id == CredentialTeamShare.team_id)
        .where(
            TeamMember.user_id == current_user.id,
            Credential.type.in_(types),
        )
        .order_by(Credential.name.asc())
    )
    shared_team_credentials = shared_team_result.all()

    seen_ids: set[uuid.UUID] = set()
    responses = []

    def _entry(
        cred: Credential,
        *,
        is_shared: bool,
        shared_by: str | None,
        shared_by_team: str | None,
    ) -> CredentialListResponse:
        config, masked, unreadable = display_config(cred)
        return CredentialListResponse(
            id=cred.id,
            name=cred.name,
            type=cred.type,
            masked_value=masked,
            source=cred.source,
            unreadable=unreadable,
            sign_in_ended=sign_in_ended(cred.type, config, cred.refused_secret_hash),
            header_key=get_header_key(cred.type, config),
            public_fields=get_public_credential_fields(cred.type, config),
            created_at=cred.created_at,
            is_shared=is_shared,
            shared_by=shared_by,
            shared_by_team=shared_by_team,
        )

    for cred in owned_credentials:
        seen_ids.add(cred.id)
        responses.append(_entry(cred, is_shared=False, shared_by=None, shared_by_team=None))

    for cred, owner_email in shared_credentials:
        if cred.id in seen_ids:
            continue
        seen_ids.add(cred.id)
        responses.append(_entry(cred, is_shared=True, shared_by=owner_email, shared_by_team=None))

    for cred, team_name in shared_team_credentials:
        if cred.id in seen_ids:
            continue
        seen_ids.add(cred.id)
        responses.append(_entry(cred, is_shared=True, shared_by=None, shared_by_team=team_name))

    return responses


@router.get("/llm", response_model=list[CredentialListResponse])
async def list_llm_credentials(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CredentialListResponse]:
    return await _list_credentials_of_types(
        db,
        current_user,
        [
            CredentialType.openai,
            CredentialType.google,
            CredentialType.custom,
            CredentialType.model_router,
        ],
    )


@router.get("/decision", response_model=list[CredentialListResponse])
async def list_decision_credentials(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CredentialListResponse]:
    """Decision models speak their own protocol, so they never mix with LLM pickers."""
    return await _list_credentials_of_types(db, current_user, [CredentialType.decision])


ROUTER_OPTION_CREDENTIAL_TYPES = (
    CredentialType.openai,
    CredentialType.google,
    CredentialType.custom,
)


async def validate_model_router_references(
    db: AsyncSession,
    config: dict,
    owner: User,
) -> None:
    """Reject a router whose owner cannot reach what it points at.

    This is the only access check in the router's life. At run time the referenced
    credentials are loaded without re-checking the caller, because using a router is
    itself the grant. Doing the check here keeps that grant to credentials the owner
    genuinely held when they built the router.
    """
    try:
        router_config = parse_router_config(config)
    except ModelRouterConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        decision_uuid = uuid.UUID(router_config.decision_credential_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Model Router needs a valid decision model credential",
        ) from exc

    decision_credential = await _get_accessible_credential(db, decision_uuid, owner)
    if decision_credential is None or decision_credential.type != CredentialType.decision:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Model Router needs a decision model credential you can access",
        )

    for option in router_config.options:
        try:
            option_uuid = uuid.UUID(option.credential_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Model option '{option.label}' has an invalid credential",
            ) from exc

        option_credential = await _get_accessible_credential(db, option_uuid, owner)
        if option_credential is not None and option_credential.type == CredentialType.model_router:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Model option '{option.label}' points at another Model Router, "
                    "which is not allowed"
                ),
            )
        if (
            option_credential is None
            or option_credential.type not in ROUTER_OPTION_CREDENTIAL_TYPES
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Model option '{option.label}' needs an OpenAI, Google or Custom "
                    "credential you can access"
                ),
            )


@router.post("", response_model=CredentialResponse, status_code=status.HTTP_201_CREATED)
async def create_credential(
    credential_data: CredentialCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CredentialResponse:
    existing = await db.execute(
        select(Credential).where(
            Credential.owner_id == current_user.id, Credential.name == credential_data.name
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential with this name already exists",
        )

    reject_manual_mcp_login(credential_data.type)
    validate_credential_config(
        credential_data.type,
        credential_data.config,
        allow_pending_oauth=True,
    )
    if credential_data.type == CredentialType.model_router:
        await validate_model_router_references(db, credential_data.config, current_user)
    encrypted = encrypt_config(credential_data.config)

    credential = Credential(
        owner_id=current_user.id,
        name=credential_data.name,
        type=credential_data.type,
        encrypted_config=encrypted,
    )
    db.add(credential)
    await db.flush()
    await db.refresh(credential)

    masked = get_masked_value(credential.type, credential_data.config)
    header_key = get_header_key(credential.type, credential_data.config)

    audit(
        action="credential.create",
        actor=current_user,
        target_type="credential",
        target_id=credential.id,
        target_name=credential.name,
        credential_type=credential.type.value,
    )
    return CredentialResponse(
        id=credential.id,
        name=credential.name,
        type=credential.type,
        masked_value=masked,
        header_key=header_key,
        public_fields=get_public_credential_fields(credential.type, credential_data.config),
        created_at=credential.created_at,
        updated_at=credential.updated_at,
    )


DECISION_TEST_PROBE_STATE = "Heym decision credential connection test."


async def _test_exchange_server(
    credential_type: CredentialType, config: dict
) -> CredentialTestResponse:
    """Sign in to the Exchange Server and open the inbox (Mail) or calendar (Calendar)."""
    from app.services.outlook_service import OutlookApiError

    if not exchange_connection.is_ews(config):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Connection test is for Exchange Server sign-in; Microsoft accounts use Connect",
        )
    validate_credential_config(credential_type, config)
    try:
        message = await run_in_threadpool(
            exchange_connection.check_connection,
            config,
            calendar=credential_type == CredentialType.outlook_calendar,
        )
    except OutlookApiError as exc:
        return CredentialTestResponse(success=False, message=str(exc))
    return CredentialTestResponse(success=True, message=message)


async def _test_decision_endpoint(config: dict, model: str) -> CredentialTestResponse:
    """Send the smallest possible evaluation so a bad URL, key or model surfaces here."""
    body = {
        "model": (model or "").strip() or "jev-latest",
        "state": DECISION_TEST_PROBE_STATE,
        "questions": {"probe": {"type": "noul", "instructions": "Is this a connection test?"}},
    }
    try:
        await run_in_threadpool(
            lambda: call_decision_model(
                base_url=str(config.get("base_url") or ""),
                api_key=str(config.get("api_key") or ""),
                body=body,
                timeout=15.0,
                trace_context=None,
            )
        )
    except (DecisionProviderError, DecisionRequestError) as exc:
        return CredentialTestResponse(success=False, message=str(exc))
    except Exception as exc:
        # The endpoint is user-supplied, so an unreachable host or a blocked private
        # address is an expected outcome of a test rather than a server error.
        return CredentialTestResponse(success=False, message=f"Connection failed: {exc}")
    return CredentialTestResponse(success=True, message="Decision endpoint reachable")


RAG_TEST_PROBE_TEXT = "Heym RAG credential connection test."


async def _test_rag_embedding_endpoint(config: dict) -> CredentialTestResponse:
    """Embed a probe string so a bad URL, key, or dimension count surfaces in the dialog."""
    embedding_config = embedding_config_from_credential(config)
    service = EmbeddingService(embedding_config)
    try:
        embedding = await run_in_threadpool(service.embed_text, RAG_TEST_PROBE_TEXT)
    except ValueError as exc:
        return CredentialTestResponse(success=False, message=str(exc))
    except Exception as exc:
        # The endpoint is user-supplied, so unreachable hosts and auth failures are
        # expected outcomes of a test rather than server errors.
        return CredentialTestResponse(
            success=False,
            message=f"Could not reach the embedding endpoint: {exc}",
        )
    if embedding_config.request_dimensions:
        return CredentialTestResponse(
            success=True,
            message=(f"Connected. The endpoint honored the requested {len(embedding)} dimensions."),
        )
    return CredentialTestResponse(
        success=True,
        message=f"Connected. Model returned {len(embedding)} dimensions.",
    )


@router.post("/test", response_model=CredentialTestResponse)
async def run_credential_connection_test(
    test_data: CredentialTestRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CredentialTestResponse:
    """Test whether a credential configuration can reach the external service."""
    if test_data.type not in {
        CredentialType.supabase,
        CredentialType.jira,
        CredentialType.linear,
        CredentialType.notion,
        CredentialType.clickhouse,
        CredentialType.sentry,
        CredentialType.rag,
        CredentialType.decision,
        CredentialType.outlook,
        CredentialType.outlook_calendar,
    }:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Connection test is not supported for this credential type",
        )

    config = dict(test_data.config or {})
    if test_data.credential_id is not None:
        credential = await _get_accessible_credential(db, test_data.credential_id, current_user)
        if credential is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Credential not found",
            )
        if credential.type != test_data.type:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Credential type does not match the requested test",
            )
        if credential.owner_id != current_user.id and config:
            # A share grants use of a credential, not sight of it.
            audit(
                action="credential.connection_test",
                outcome=OUTCOME_DENIED,
                actor=current_user,
                target_type="credential",
                target_id=credential.id,
                target_name=credential.name,
                reason="config_override_by_non_owner",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Only the credential owner can override configuration in a "
                    "connection test. Retry without a config body to test the "
                    "stored configuration."
                ),
            )
        try:
            stored_config = decrypt_config(credential.encrypted_config)
        except InvalidToken:
            # Only the owner's entered value can be tested; a non-owner's was refused above.
            if not config:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=UNREADABLE_CREDENTIAL_DETAIL,
                ) from None
            stored_config = {}
        if test_data.type == CredentialType.supabase:
            config = _merge_supabase_test_config(config, stored_config)
        elif test_data.type == CredentialType.linear:
            config = _merge_linear_test_config(config, stored_config)
        elif test_data.type == CredentialType.jira:
            config = merge_credential_config_for_update(
                CredentialType.jira,
                stored_config,
                {k: v for k, v in config.items() if v},
            )
        elif test_data.type == CredentialType.clickhouse:
            config = _merge_clickhouse_test_config(config, stored_config)
        elif test_data.type == CredentialType.sentry:
            config = merge_credential_config_for_update(
                CredentialType.sentry,
                stored_config,
                config,
            )
        elif test_data.type == CredentialType.rag:
            config = {**stored_config, **{k: v for k, v in config.items() if v not in (None, "")}}
        elif test_data.type == CredentialType.decision:
            config = {**stored_config, **{k: v for k, v in config.items() if v not in (None, "")}}
        elif test_data.type in (CredentialType.outlook, CredentialType.outlook_calendar):
            config = (
                merge_credential_config_for_update(test_data.type, stored_config, config)
                if config
                else stored_config
            )
        else:
            config = _merge_notion_test_config(config, stored_config)

    if test_data.type == CredentialType.decision:
        validate_credential_config(test_data.type, config)
        return await _test_decision_endpoint(config, str(config.get("model") or ""))

    if test_data.type in (CredentialType.outlook, CredentialType.outlook_calendar):
        return await _test_exchange_server(test_data.type, config)

    if test_data.type == CredentialType.rag:
        # Only the embedding half is exercised here. Validating the vector store
        # choice too would reject exactly the case the test exists to diagnose:
        # a pgvector selection whose dimension count is still unknown.
        _validate_rag_embedding_fields(config)
        return await _test_rag_embedding_endpoint(config)

    validate_credential_config(test_data.type, config)

    try:
        if test_data.type == CredentialType.supabase:
            from app.services.supabase_service import SupabaseService

            SupabaseService(config).test_connection()
            return CredentialTestResponse(success=True, message="Connection successful")

        if test_data.type == CredentialType.linear:
            from app.services.linear_service import LinearService

            service = LinearService(config)
            try:
                viewer = service.test_connection()
            finally:
                service.close()
            viewer_name = str(
                viewer.get("displayName") or viewer.get("name") or viewer.get("email") or ""
            )
            if viewer_name:
                return CredentialTestResponse(
                    success=True,
                    message=f"Connected as {viewer_name}",
                )
            return CredentialTestResponse(success=True, message="Connection successful")

        if test_data.type == CredentialType.jira:
            from app.services.jira_service import JiraService

            service = JiraService(config)
            try:
                user = service.test_connection()
            finally:
                service.close()
            user_name = str(
                user.get("displayName") or user.get("emailAddress") or user.get("accountId") or ""
            )
            if user_name:
                return CredentialTestResponse(success=True, message=f"Connected as {user_name}")
            return CredentialTestResponse(success=True, message="Connection successful")

        if test_data.type == CredentialType.clickhouse:
            from app.services.clickhouse_service import ClickHouseService

            await run_in_threadpool(ClickHouseService(config).test_connection)
            return CredentialTestResponse(success=True, message="Connection successful")

        if test_data.type == CredentialType.sentry:
            from app.services.sentry_service import SentryService

            service = SentryService(config)
            try:
                result = await run_in_threadpool(service.test_connection)
            finally:
                service.close()
            count = int(result.get("count", 0))
            message = (
                "Connected. At least one organization is visible."
                if count > 0
                else "Connected. No organizations are visible."
            )
            return CredentialTestResponse(
                success=True,
                message=message,
            )

        from app.services.notion_service import NotionService

        with NotionService(config) as service:
            await run_in_threadpool(service.test_connection)
        return CredentialTestResponse(success=True, message="Connection successful")
    except ValueError as exc:
        return CredentialTestResponse(success=False, message=str(exc))


@router.get(
    "/{credential_id}/notion/data-sources",
    response_model=NotionDataSourcesResponse,
)
async def list_notion_data_sources(
    credential_id: uuid.UUID,
    query: str = "",
    start_cursor: str | None = None,
    page_size: int = 50,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NotionDataSourcesResponse:
    """List Notion data sources available to an accessible credential."""
    credential = await _get_accessible_credential(db, credential_id, current_user)
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type != CredentialType.notion:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential type does not support Notion data source discovery",
        )

    from app.services.notion_service import NotionService

    try:
        with NotionService(decrypt_config(credential.encrypted_config)) as service:
            result = await run_in_threadpool(
                service.list_data_sources,
                query,
                start_cursor=start_cursor,
                page_size=page_size,
            )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return NotionDataSourcesResponse(**result)


@router.get(
    "/{credential_id}/notion/pages",
    response_model=NotionPagesResponse,
)
async def list_notion_pages(
    credential_id: uuid.UUID,
    query: str = "",
    start_cursor: str | None = None,
    page_size: int = 50,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NotionPagesResponse:
    """List ordinary Notion pages available as page parents."""
    credential = await _get_accessible_credential(db, credential_id, current_user)
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type != CredentialType.notion:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential type does not support Notion page discovery",
        )

    from app.services.notion_service import NotionService

    try:
        with NotionService(decrypt_config(credential.encrypted_config)) as service:
            result = await run_in_threadpool(
                service.list_pages,
                query,
                start_cursor=start_cursor,
                page_size=page_size,
            )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return NotionPagesResponse(**result)


@router.get("/{credential_id}/supabase/tables", response_model=SupabaseTablesResponse)
async def list_supabase_tables(
    credential_id: uuid.UUID,
    schema: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SupabaseTablesResponse:
    credential = await _get_accessible_credential(db, credential_id, current_user)
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type != CredentialType.supabase:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential type does not support Supabase table discovery",
        )

    config = decrypt_config(credential.encrypted_config)
    from app.services.supabase_service import SupabaseService

    effective_schema = (
        (schema or "").strip() or str(config.get("supabase_schema") or "").strip() or "public"
    )
    try:
        result = SupabaseService(config).list_tables(schema=effective_schema)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return SupabaseTablesResponse(**result)


@router.get("/{credential_id}/supabase/columns", response_model=SupabaseColumnsResponse)
async def list_supabase_columns(
    credential_id: uuid.UUID,
    table: str,
    schema: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SupabaseColumnsResponse:
    credential = await _get_accessible_credential(db, credential_id, current_user)
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type != CredentialType.supabase:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential type does not support Supabase column discovery",
        )

    config = decrypt_config(credential.encrypted_config)
    from app.services.supabase_service import SupabaseService

    effective_schema = (
        (schema or "").strip() or str(config.get("supabase_schema") or "").strip() or "public"
    )
    try:
        result = SupabaseService(config).list_columns(
            table,
            schema=effective_schema,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return SupabaseColumnsResponse(**result)


@router.get("/{credential_id}/clickhouse/columns", response_model=ClickHouseColumnsResponse)
async def list_clickhouse_columns(
    credential_id: uuid.UUID,
    table: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ClickHouseColumnsResponse:
    credential = await _get_accessible_credential(db, credential_id, current_user)
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type != CredentialType.clickhouse:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential type does not support ClickHouse column discovery",
        )

    config = decrypt_config(credential.encrypted_config)
    from app.services.clickhouse_service import ClickHouseService

    try:
        result = await run_in_threadpool(ClickHouseService(config).list_columns, table)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return ClickHouseColumnsResponse(**result)


@router.get("/{credential_id}", response_model=CredentialResponse)
async def get_credential(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CredentialResponse:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()

    if credential is None:
        shared_result = await db.execute(
            select(Credential)
            .join(CredentialShare, CredentialShare.credential_id == Credential.id)
            .where(Credential.id == credential_id, CredentialShare.user_id == current_user.id)
        )
        credential = shared_result.scalar_one_or_none()

    if credential is None:
        team_result = await db.execute(
            select(Credential).where(
                Credential.id == credential_id,
                team_shared_credential_clause(current_user.id),
            )
        )
        credential = team_result.scalar_one_or_none()

    if credential is None:
        audit(
            action="credential.detail_view",
            outcome=OUTCOME_DENIED,
            actor=current_user,
            target_type="credential",
            target_id=credential_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    config, masked, unreadable = display_config(credential)
    header_key = get_header_key(credential.type, config)

    audit(
        action="credential.detail_view",
        actor=current_user,
        target_type="credential",
        target_id=credential.id,
        target_name=credential.name,
        owned=credential.owner_id == current_user.id,
    )
    return CredentialResponse(
        id=credential.id,
        name=credential.name,
        type=credential.type,
        masked_value=masked,
        source=credential.source,
        unreadable=unreadable,
        sign_in_ended=sign_in_ended(credential.type, config, credential.refused_secret_hash),
        header_key=header_key,
        public_fields=get_public_credential_fields(credential.type, config),
        created_at=credential.created_at,
        updated_at=credential.updated_at,
    )


@router.put("/{credential_id}", response_model=CredentialResponse)
async def update_credential(
    credential_id: uuid.UUID,
    credential_data: CredentialUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CredentialResponse:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()

    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    refuse_secret_backed(credential)
    refuse_mcp_login_credential(credential)

    if credential_data.name is not None:
        existing = await db.execute(
            select(Credential).where(
                Credential.owner_id == current_user.id,
                Credential.name == credential_data.name,
                Credential.id != credential_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Credential with this name already exists",
            )
        credential.name = credential_data.name

    try:
        config = decrypt_config(credential.encrypted_config)
        unreadable = False
    except InvalidToken:
        # Stored under a key no instance has any more. The owner can enter the whole
        # value again in place, which keeps the id the workflows point at.
        if credential_data.config is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=UNREADABLE_CREDENTIAL_DETAIL,
            ) from None
        config, unreadable = {}, True

    if credential_data.config is not None:
        if unreadable:
            # Nothing to merge into: the new value must be complete on its own.
            config = dict(credential_data.config)
        else:
            config = (
                _merge_supabase_update_config(credential_data.config, config)
                if credential.type == CredentialType.supabase
                else merge_credential_config_for_update(
                    credential.type,
                    config,
                    credential_data.config,
                )
            )
        validate_credential_config(
            credential.type,
            config,
            allow_pending_oauth=credential.type in {CredentialType.linear, CredentialType.notion},
        )
        if credential.type == CredentialType.model_router:
            await validate_model_router_references(db, config, current_user)
        credential.encrypted_config = encrypt_config(config)

    await db.flush()
    await db.refresh(credential)

    masked = get_masked_value(credential.type, config)
    header_key = get_header_key(credential.type, config)

    audit(
        action="credential.update",
        actor=current_user,
        target_type="credential",
        target_id=credential.id,
        target_name=credential.name,
        config_changed=credential_data.config is not None,
    )
    return CredentialResponse(
        id=credential.id,
        name=credential.name,
        type=credential.type,
        masked_value=masked,
        sign_in_ended=sign_in_ended(credential.type, config, credential.refused_secret_hash),
        header_key=header_key,
        public_fields=get_public_credential_fields(credential.type, config),
        created_at=credential.created_at,
        updated_at=credential.updated_at,
    )


@router.delete("/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credential(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()

    if credential is None:
        audit(
            action="credential.delete",
            outcome=OUTCOME_DENIED,
            actor=current_user,
            target_type="credential",
            target_id=credential_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    refuse_secret_backed(credential)

    audit(
        action="credential.delete",
        actor=current_user,
        target_type="credential",
        target_id=credential.id,
        target_name=credential.name,
        credential_type=credential.type.value,
    )
    await db.delete(credential)


MODEL_ROUTER_AUTO_MODEL_ID = "auto"
MODEL_ROUTER_BATCH_MESSAGE = (
    "Batch mode is not available for Model Router credentials: a batch job runs "
    "against one fixed model."
)
MODEL_ROUTER_RESPONSES_MESSAGE = (
    "Auto Model does not support the Responses API. Pick a specific credential and model to use it."
)


def build_model_router_models() -> list[LLMModel]:
    """The one pseudo-model a router offers; the real model is chosen per request."""
    return [
        LLMModel(
            id=MODEL_ROUTER_AUTO_MODEL_ID,
            name="Auto",
            is_reasoning=False,
            supports_batch=False,
            batch_support_reason=MODEL_ROUTER_BATCH_MESSAGE,
            supports_responses=False,
            responses_support_reason=MODEL_ROUTER_RESPONSES_MESSAGE,
            context_window=None,
        )
    ]


@router.get("/{credential_id}/model-router", response_model=ModelRouterConfigResponse)
async def get_model_router_config(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ModelRouterConfigResponse:
    """Return a router's config so the credential dialog can edit it.

    Returned in full because it contains no secret: only the ids of credentials the
    caller already has access to through this router, plus the routing criteria.
    """
    credential = await _get_accessible_credential(db, credential_id, current_user)
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type != CredentialType.model_router:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This credential is not a Model Router",
        )
    return ModelRouterConfigResponse(**decrypt_config(credential.encrypted_config))


async def list_credential_models(credential: Credential) -> list[LLMModel]:
    """The models an LLM credential offers. Raises ValueError for a type that lists none,
    and for an endpoint the SSRF guard blocks."""
    if credential.type == CredentialType.model_router:
        return build_model_router_models()
    if credential.type not in (CredentialType.openai, CredentialType.google, CredentialType.custom):
        raise ValueError("This credential type does not support model listing")

    config = decrypt_config(credential.encrypted_config)

    from app.services.context_compressor import KNOWN_LIMITS
    from app.services.llm_provider import fetch_models

    models = await fetch_models(credential.type, config)
    for m in models:
        model_lower = m.id.lower()
        for key, limit in KNOWN_LIMITS.items():
            if key in model_lower:
                m.context_window = limit
                break
    return models


@router.get("/{credential_id}/models", response_model=list[LLMModel])
async def get_credential_models(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[LLMModel]:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()

    if credential is None:
        shared_result = await db.execute(
            select(Credential)
            .join(CredentialShare, CredentialShare.credential_id == Credential.id)
            .where(Credential.id == credential_id, CredentialShare.user_id == current_user.id)
        )
        credential = shared_result.scalar_one_or_none()

    if credential is None:
        team_result = await db.execute(
            select(Credential).where(
                Credential.id == credential_id,
                team_shared_credential_clause(current_user.id),
            )
        )
        credential = team_result.scalar_one_or_none()

    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    try:
        return await list_credential_models(credential)
    except ValueError as exc:
        # SsrfBlockedError is a ValueError: both are a 400 for the caller.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{credential_id}/codex-usage", response_model=CodexUsageResponse)
async def get_codex_usage(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CodexUsageResponse:
    credential = await _get_accessible_credential(db, credential_id, current_user)
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type != CredentialType.codex:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Usage is only available for Codex credentials",
        )
    config = decrypt_config(credential.encrypted_config)
    return await fetch_codex_usage(
        credential_id=str(credential.id),
        access_token=str(config.get("access_token") or ""),
        account_id=str(config.get("account_id") or "") or None,
    )


@router.get("/{credential_id}/opencode-usage", response_model=OpenCodeUsageResponse)
async def get_opencode_usage(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OpenCodeUsageResponse:
    credential = await _get_accessible_credential(db, credential_id, current_user)
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type != CredentialType.opencode:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Usage is only available for OpenCode credentials",
        )
    config = decrypt_config(credential.encrypted_config)
    return await fetch_opencode_usage(
        credential_id=str(credential.id),
        api_key=str(config.get("api_key") or ""),
        base_url=str(config.get("base_url") or ""),
    )


def _validate_rag_embedding_fields(config: dict) -> int:
    """Validate the embedding half of a RAG credential and return its dimension count."""
    if not str(config.get("embedding_base_url", "") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="RAG credential requires embedding_base_url",
        )
    if not str(config.get("embedding_model", "") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="RAG credential requires embedding_model",
        )

    try:
        dimensions = int(config.get("embedding_dimensions") or EMBEDDING_DIMENSIONS)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="RAG credential requires embedding_dimensions to be a positive integer",
        ) from None
    if dimensions <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="RAG credential requires embedding_dimensions to be a positive integer",
        )
    return dimensions


def _validate_rag_config(config: dict) -> None:
    """Validate a RAG credential: custom embedding endpoint plus vector store choice."""
    dimensions = _validate_rag_embedding_fields(config)

    db_type = str(config.get("db_type", "") or "").strip()
    if db_type not in VECTOR_STORE_BACKENDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"RAG credential requires db_type to be one of: {', '.join(VECTOR_STORE_BACKENDS)}"
            ),
        )

    if db_type == "pgvector" and dimensions != EMBEDDING_DIMENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=pgvector_dimension_message(dimensions),
        )

    if db_type == "qdrant" and not str(config.get("qdrant_host", "") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="RAG credential requires qdrant_host when db_type is qdrant",
        )


def validate_credential_config(
    credential_type: CredentialType,
    config: dict,
    *,
    allow_pending_oauth: bool = False,
) -> None:
    if credential_type == CredentialType.openai:
        if "api_key" not in config or not config["api_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="OpenAI credential requires api_key",
            )
    elif credential_type == CredentialType.codex:
        if str(config.get("api_key") or "").strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Codex credential requires access_token and does not accept api_key",
            )
        if "access_token" not in config or not str(config["access_token"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Codex credential requires access_token",
            )
        if (
            str(config.get("auth_mode") or "").strip() == "chatgpt"
            and not str(config.get("refresh_token") or "").strip()
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="ChatGPT Codex credential requires refresh_token; complete the ChatGPT "
                "sign-in again",
            )
    elif credential_type == CredentialType.google:
        if "api_key" not in config or not config["api_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Google credential requires api_key",
            )
        try:
            google_base_url(config)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    elif credential_type == CredentialType.github:
        if "api_key" not in config or not config["api_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="GitHub credential requires api_key",
            )
        github_base_url = str(config.get("base_url", "") or "").strip()
        if github_base_url:
            parsed = urlparse(github_base_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="GitHub credential base_url must be a valid http(s) URL",
                )
    elif credential_type == CredentialType.jira:
        jira_auth_mode = _jira_auth_mode(config)
        if jira_auth_mode not in {_JIRA_AUTH_MODE_BASIC, _JIRA_AUTH_MODE_PAT}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Jira credential auth_mode must be basic or pat",
            )
        if jira_auth_mode == _JIRA_AUTH_MODE_BASIC and (
            "email" not in config or not str(config["email"]).strip()
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Jira credential requires email",
            )
        if "api_token" not in config or not str(config["api_token"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Jira credential requires api_token",
            )
        jira_base_url = str(config.get("base_url", "") or "").strip()
        if not jira_base_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Jira credential requires base_url",
            )
        parsed = urlparse(jira_base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Jira credential base_url must be a valid http(s) URL",
            )
        deployment = str(config.get("deployment", "") or "cloud").strip()
        if deployment not in {"cloud", "data_center"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Jira credential deployment must be cloud or data_center",
            )
        if jira_auth_mode == _JIRA_AUTH_MODE_PAT and deployment != "data_center":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Jira personal access token auth requires a Data Center deployment",
            )
    elif credential_type == CredentialType.sentry:
        if "api_token" not in config or not str(config["api_token"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Sentry credential requires api_token",
            )
        sentry_base_url = str(config.get("base_url", "") or "").strip()
        if sentry_base_url:
            parsed = urlparse(sentry_base_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Sentry credential base_url must be a valid http(s) URL",
                )
    elif credential_type == CredentialType.linear:
        has_token = bool(str(config.get("api_key") or config.get("access_token") or "").strip())
        uses_oauth = str(config.get("auth_mode", "")).strip() == "oauth"
        has_oauth_client = bool(
            str(config.get("client_id", "")).strip()
            and str(config.get("client_secret", "")).strip()
        )
        if uses_oauth and not has_oauth_client:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Linear OAuth requires client_id and client_secret",
            )
        if not has_token and not uses_oauth:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Linear credential requires api_key or OAuth client credentials",
            )
        if uses_oauth and not has_token and not allow_pending_oauth:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Linear OAuth credential requires a completed authorization",
            )
    elif credential_type == CredentialType.custom:
        if "api_key" not in config or not config["api_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Custom credential requires api_key",
            )
        if "base_url" not in config or not config["base_url"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Custom credential requires base_url",
            )
    elif credential_type == CredentialType.browser_session:
        try:
            checked = session_config(config)
        except BrowserSessionError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
        # Stored in one spelling, without what the export added.
        config.clear()
        config.update(checked)
    elif credential_type == CredentialType.elevenlabs:
        if "api_key" not in config or not config["api_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="ElevenLabs credential requires api_key",
            )
    elif credential_type == CredentialType.header:
        if "header_value" not in config or not config["header_value"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Header credential requires header_value",
            )
    elif credential_type == CredentialType.telegram:
        if "bot_token" not in config or not config["bot_token"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Telegram credential requires bot_token",
            )
    elif credential_type == CredentialType.discord:
        if "webhook_url" not in config or not config["webhook_url"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Discord credential requires webhook_url",
            )
    elif credential_type == CredentialType.discord_trigger:
        if "public_key" not in config or not str(config["public_key"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Discord Trigger credential requires public_key",
            )
    elif credential_type == CredentialType.slack:
        if "webhook_url" not in config or not config["webhook_url"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Slack credential requires webhook_url",
            )
    elif credential_type == CredentialType.slack_trigger:
        if "signing_secret" not in config or not config["signing_secret"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Slack Trigger credential requires signing_secret",
            )
    elif credential_type == CredentialType.slack_bot:
        if not str(config.get("bot_token") or "").strip().startswith("xox"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Slack Bot credential requires a bot_token that starts with xoxb-",
            )
    elif credential_type == CredentialType.imap:
        if "imap_host" not in config or not config["imap_host"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="IMAP credential requires imap_host",
            )
        if "imap_port" not in config or not config["imap_port"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="IMAP credential requires imap_port",
            )
        if "imap_username" not in config or not config["imap_username"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="IMAP credential requires imap_username",
            )
        if "imap_password" not in config or not config["imap_password"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="IMAP credential requires imap_password",
            )
    elif credential_type == CredentialType.qdrant:
        if "qdrant_host" not in config or not config["qdrant_host"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="QDrant credential requires qdrant_host",
            )
        if "openai_api_key" not in config or not config["openai_api_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="QDrant credential requires openai_api_key",
            )
    elif credential_type == CredentialType.pgvector:
        if "openai_api_key" not in config or not config["openai_api_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Postgres vector credential requires openai_api_key",
            )
    elif credential_type == CredentialType.rag:
        _validate_rag_config(config)
    elif credential_type == CredentialType.decision:
        base_url = str(config.get("base_url", "") or "").strip()
        if not base_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Decision credential requires base_url",
            )
        if not base_url.startswith(("http://", "https://")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Decision credential base_url must start with http:// or https://",
            )
    elif credential_type == CredentialType.model_router:
        try:
            parse_router_config(config)
        except ModelRouterConfigError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
    elif credential_type == CredentialType.grist:
        if "api_key" not in config or not config["api_key"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Grist credential requires api_key",
            )
        if "server_url" not in config or not config["server_url"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Grist credential requires server_url",
            )
    elif credential_type == CredentialType.rabbitmq:
        if "rabbitmq_host" not in config or not config["rabbitmq_host"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="RabbitMQ credential requires rabbitmq_host",
            )
        if "rabbitmq_username" not in config or not config["rabbitmq_username"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="RabbitMQ credential requires rabbitmq_username",
            )
        if "rabbitmq_password" not in config or not config["rabbitmq_password"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="RabbitMQ credential requires rabbitmq_password",
            )
    elif credential_type == CredentialType.google_sheets:
        if "client_id" not in config or not config["client_id"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Google Sheets credential requires client_id",
            )
        if "client_secret" not in config or not config["client_secret"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Google Sheets credential requires client_secret",
            )
    elif credential_type == CredentialType.bigquery:
        if "client_id" not in config or not config["client_id"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="BigQuery credential requires client_id",
            )
        if "client_secret" not in config or not config["client_secret"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="BigQuery credential requires client_secret",
            )
    elif credential_type in (
        CredentialType.google_drive,
        CredentialType.google_meet,
        CredentialType.gmail,
    ):
        google_label = {
            CredentialType.google_meet: "Google Meet",
            CredentialType.gmail: "Gmail",
        }.get(credential_type, "Google Drive")
        if "client_id" not in config or not config["client_id"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{google_label} credential requires client_id",
            )
        if "client_secret" not in config or not config["client_secret"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{google_label} credential requires client_secret",
            )
    elif credential_type in (
        CredentialType.outlook,
        CredentialType.outlook_calendar,
    ) and exchange_connection.is_ews(config):
        problem = exchange_connection.validation_problem(config)
        if problem:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)
    elif credential_type in (CredentialType.outlook, CredentialType.outlook_calendar):
        outlook_label = (
            "Outlook Calendar" if credential_type == CredentialType.outlook_calendar else "Outlook"
        )
        for key in ("client_id", "client_secret"):
            if not str(config.get(key) or "").strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{outlook_label} credential requires {key}",
                )
        try:
            oauth_tenant(config)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    elif credential_type == CredentialType.supabase:
        if "supabase_url" not in config or not str(config["supabase_url"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Supabase credential requires supabase_url",
            )
        if "supabase_key" not in config or not str(config["supabase_key"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Supabase credential requires supabase_key",
            )
    elif credential_type == CredentialType.notion:
        has_token = bool(str(config.get("api_token") or config.get("access_token") or "").strip())
        uses_oauth = str(config.get("auth_mode", "")).strip() == "oauth"
        has_oauth_client = bool(
            str(config.get("client_id", "")).strip()
            and str(config.get("client_secret", "")).strip()
        )
        if uses_oauth and not has_oauth_client:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Notion OAuth requires client_id and client_secret",
            )
        if not has_token and not uses_oauth:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Notion credential requires api_token or OAuth client credentials",
            )
        if uses_oauth and not has_token and not allow_pending_oauth:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Notion OAuth credential requires a completed authorization",
            )
    elif credential_type == CredentialType.s3:
        if "aws_access_key_id" not in config or not str(config["aws_access_key_id"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Amazon S3 credential requires aws_access_key_id",
            )
        if (
            "aws_secret_access_key" not in config
            or not str(config["aws_secret_access_key"]).strip()
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Amazon S3 credential requires aws_secret_access_key",
            )
        if "aws_region" not in config or not str(config["aws_region"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Amazon S3 credential requires aws_region",
            )
    elif credential_type == CredentialType.flaresolverr:
        if "flaresolverr_url" not in config or not config["flaresolverr_url"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="FlareSolverr credential requires flaresolverr_url",
            )
    elif credential_type == CredentialType.clickhouse:
        if "host" not in config or not str(config["host"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="ClickHouse credential requires host",
            )
    elif credential_type == CredentialType.bearer:
        if "bearer_token" not in config or not str(config["bearer_token"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Bearer credential requires bearer_token",
            )
    elif credential_type == CredentialType.smtp:
        for field in ("smtp_server", "smtp_port", "smtp_email", "smtp_password"):
            if field not in config or not str(config[field]).strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"SMTP credential requires {field}",
                )
    elif credential_type == CredentialType.redis:
        for field in ("redis_host", "redis_port"):
            if field not in config or not str(config[field]).strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Redis credential requires {field}",
                )
    elif credential_type == CredentialType.cohere:
        if "api_key" not in config or not str(config["api_key"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cohere credential requires api_key",
            )
        base_url = str(config.get("base_url", "") or "").strip()
        if base_url and not base_url.startswith(("http://", "https://")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cohere credential base_url must start with http:// or https://",
            )
    elif credential_type == CredentialType.opencode:
        if "api_key" not in config or not str(config["api_key"]).strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="OpenCode credential requires api_key",
            )


@router.get("/{credential_id}/shares", response_model=list[CredentialShareResponse])
async def list_credential_shares(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CredentialShareResponse]:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()

    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    shares_result = await db.execute(
        select(CredentialShare, User)
        .join(User, CredentialShare.user_id == User.id)
        .where(CredentialShare.credential_id == credential_id)
    )
    rows = shares_result.all()

    return [
        CredentialShareResponse(
            id=share.id,
            user_id=user.id,
            email=user.email,
            name=user.name,
            shared_at=share.created_at,
        )
        for share, user in rows
    ]


@router.post("/{credential_id}/shares", response_model=CredentialShareResponse)
async def create_credential_share(
    credential_id: uuid.UUID,
    share_data: CredentialShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CredentialShareResponse:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()

    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    refuse_secret_backed(credential)

    target_user = await find_user_by_email(db, share_data.email)

    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    if target_user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot share with yourself",
        )

    existing_result = await db.execute(
        select(CredentialShare).where(
            CredentialShare.credential_id == credential_id,
            CredentialShare.user_id == target_user.id,
        )
    )
    existing = existing_result.scalar_one_or_none()

    if existing:
        return CredentialShareResponse(
            id=existing.id,
            user_id=target_user.id,
            email=target_user.email,
            name=target_user.name,
            shared_at=existing.created_at,
        )

    share = CredentialShare(credential_id=credential_id, user_id=target_user.id)
    db.add(share)
    await db.flush()
    await db.refresh(share)

    audit(
        action="credential.share_add",
        actor=current_user,
        target_type="credential",
        target_id=credential_id,
        target_name=credential.name,
        grantee_id=target_user.id,
        grantee_email=target_user.email,
    )
    return CredentialShareResponse(
        id=share.id,
        user_id=target_user.id,
        email=target_user.email,
        name=target_user.name,
        shared_at=share.created_at,
    )


@router.delete("/{credential_id}/shares/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credential_share(
    credential_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()

    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    refuse_secret_backed(credential)

    share_result = await db.execute(
        select(CredentialShare).where(
            CredentialShare.credential_id == credential_id,
            CredentialShare.user_id == user_id,
        )
    )
    share = share_result.scalar_one_or_none()

    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Share not found",
        )

    audit(
        action="credential.share_remove",
        actor=current_user,
        target_type="credential",
        target_id=credential_id,
        target_name=credential.name,
        grantee_id=user_id,
    )
    await db.delete(share)
    await db.commit()


@router.get("/{credential_id}/team-shares", response_model=list[TeamShareResponse])
async def list_credential_team_shares(
    credential_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TeamShareResponse]:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    shares_result = await db.execute(
        select(CredentialTeamShare, Team)
        .join(Team, Team.id == CredentialTeamShare.team_id)
        .where(CredentialTeamShare.credential_id == credential_id)
        .order_by(Team.name.asc())
    )
    return [
        TeamShareResponse(
            id=share.id,
            team_id=team.id,
            team_name=team.name,
            shared_at=share.created_at,
        )
        for share, team in shares_result.all()
    ]


@router.post("/{credential_id}/team-shares", response_model=TeamShareResponse)
async def create_credential_team_share(
    credential_id: uuid.UUID,
    payload: TeamShareRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TeamShareResponse:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    refuse_secret_backed(credential)
    team_result = await db.execute(
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(Team.id == payload.team_id, TeamMember.user_id == current_user.id)
    )
    team = team_result.scalar_one_or_none()
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Team not found or you are not a member",
        )
    existing = await db.execute(
        select(CredentialTeamShare).where(
            CredentialTeamShare.credential_id == credential_id,
            CredentialTeamShare.team_id == payload.team_id,
        )
    )
    share = existing.scalar_one_or_none()
    if share:
        return TeamShareResponse(
            id=share.id,
            team_id=team.id,
            team_name=team.name,
            shared_at=share.created_at,
        )
    share = CredentialTeamShare(credential_id=credential_id, team_id=payload.team_id)
    db.add(share)
    await db.flush()
    await db.refresh(share)
    await db.commit()
    audit(
        action="credential.team_share_add",
        actor=current_user,
        target_type="credential",
        target_id=credential_id,
        target_name=credential.name,
        team_id=team.id,
        team_name=team.name,
    )
    return TeamShareResponse(
        id=share.id,
        team_id=team.id,
        team_name=team.name,
        shared_at=share.created_at,
    )


@router.delete("/{credential_id}/team-shares/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credential_team_share(
    credential_id: uuid.UUID,
    team_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(
        select(Credential).where(
            Credential.id == credential_id, Credential.owner_id == current_user.id
        )
    )
    credential = result.scalar_one_or_none()
    if credential is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    refuse_secret_backed(credential)
    share_result = await db.execute(
        select(CredentialTeamShare).where(
            CredentialTeamShare.credential_id == credential_id,
            CredentialTeamShare.team_id == team_id,
        )
    )
    share = share_result.scalar_one_or_none()
    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Team share not found",
        )
    audit(
        action="credential.team_share_remove",
        actor=current_user,
        target_type="credential",
        target_id=credential_id,
        target_name=credential.name,
        team_id=team_id,
    )
    await db.delete(share)
    await db.commit()
