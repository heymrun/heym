"""Admin removal of a Secret-backed row: GET the Secret, don't trust only the cache."""

from __future__ import annotations

import unittest
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

from app.api import admin_k8s_credentials as admin
from app.services.k8s_credentials.store import SecretCredential, SecretCredentialStore
from app.services.k8s_credentials.watcher import (
    SecretPresence,
    SecretWatcher,
    labelled_secret_presence,
)
from app.services.sandbox.kubernetes.config import KubeConfig

CONFIG = KubeConfig(
    server="https://k8s.test", namespace="heym", own_namespace="heym", in_cluster=False, token="t"
)
POINTER = "k8s:heym/heym-cred-llm"
CREDENTIAL_ID = uuid.uuid5(uuid.NAMESPACE_URL, "heym-cred-llm-admin-test")


def _credential(*, source: str = POINTER) -> SimpleNamespace:
    return SimpleNamespace(id=CREDENTIAL_ID, name="llm", source=source)


def _admin() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), email="admin@example.com", name="Admin")


def _synced_store(*, present: bool) -> SecretCredentialStore:
    store = SecretCredentialStore()
    store.enabled = True
    items = []
    if present:
        items.append(
            SecretCredential(
                namespace="heym",
                secret_name="heym-cred-llm",
                name="llm",
                type="openai",
                owner_email="admin@example.com",
                config={"api_key": "sk"},
            )
        )
    store.replace_all(items)
    return store


def _watcher() -> SecretWatcher:
    return SecretWatcher(CONFIG, "heym", store=_synced_store(present=False))


class LabelledSecretPresenceTests(IsolatedAsyncioTestCase):
    async def test_labelled_secret_is_present(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/api/v1/namespaces/heym/secrets/heym-cred-llm")
            self.assertEqual(request.headers["authorization"], "Bearer t")
            return httpx.Response(
                200, json={"metadata": {"labels": {"heym.run/credential": "true"}}}
            )

        presence = await labelled_secret_presence(
            CONFIG, "heym", "heym-cred-llm", transport=httpx.MockTransport(handler)
        )

        self.assertIs(presence, SecretPresence.PRESENT)

    async def test_missing_secret_is_absent(self) -> None:
        presence = await labelled_secret_presence(
            CONFIG,
            "heym",
            "heym-cred-llm",
            transport=httpx.MockTransport(lambda _r: httpx.Response(404)),
        )

        self.assertIs(presence, SecretPresence.ABSENT)

    async def test_unlabelled_secret_is_absent(self) -> None:
        presence = await labelled_secret_presence(
            CONFIG,
            "heym",
            "heym-cred-llm",
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"metadata": {"labels": {}}})
            ),
        )

        self.assertIs(presence, SecretPresence.ABSENT)

    async def test_forbidden_is_reported(self) -> None:
        presence = await labelled_secret_presence(
            CONFIG,
            "heym",
            "heym-cred-llm",
            transport=httpx.MockTransport(lambda _r: httpx.Response(403)),
        )

        self.assertIs(presence, SecretPresence.FORBIDDEN)

    async def test_unreachable_api_is_reported(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        presence = await labelled_secret_presence(
            CONFIG, "heym", "heym-cred-llm", transport=httpx.MockTransport(handler)
        )

        self.assertIs(presence, SecretPresence.UNREACHABLE)

    async def test_server_error_is_unreachable(self) -> None:
        presence = await labelled_secret_presence(
            CONFIG,
            "heym",
            "heym-cred-llm",
            transport=httpx.MockTransport(lambda _r: httpx.Response(503)),
        )

        self.assertIs(presence, SecretPresence.UNREACHABLE)


class RemoveUnavailableTests(IsolatedAsyncioTestCase):
    async def _remove(
        self,
        *,
        k8s_credentials: bool,
        watcher: SecretWatcher | None,
        store: SecretCredentialStore,
        transport: httpx.MockTransport | None = None,
    ) -> AsyncMock:
        credential = _credential()
        db = AsyncMock()
        db.execute = AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: credential))
        db.delete = AsyncMock()
        db.commit = AsyncMock()

        async def _presence(config, namespace, secret_name, **_kwargs):
            assert transport is not None
            return await labelled_secret_presence(
                config, namespace, secret_name, transport=transport
            )

        with ExitStack() as stack:
            stack.enter_context(patch.object(admin, "require_instance_admin", return_value=None))
            stack.enter_context(patch.object(admin.settings, "k8s_credentials", k8s_credentials))
            stack.enter_context(patch.object(admin, "store", store))
            stack.enter_context(
                patch.object(admin.lifecycle, "running_watcher", return_value=watcher)
            )
            stack.enter_context(patch.object(admin, "audit"))
            if transport is not None:
                stack.enter_context(
                    patch.object(admin, "labelled_secret_presence", side_effect=_presence)
                )
            await admin.remove_unavailable_k8s_credential(
                CREDENTIAL_ID,
                _admin(),
                db,  # type: ignore[arg-type]
            )
        return db

    async def test_labelled_secret_is_refused_with_409(self) -> None:
        transport = httpx.MockTransport(
            lambda _r: httpx.Response(
                200, json={"metadata": {"labels": {"heym.run/credential": "true"}}}
            )
        )

        with self.assertRaises(HTTPException) as ctx:
            await self._remove(
                k8s_credentials=True,
                watcher=_watcher(),
                store=_synced_store(present=False),
                transport=transport,
            )

        self.assertEqual(ctx.exception.status_code, 409)

    async def test_missing_secret_is_removed(self) -> None:
        db = await self._remove(
            k8s_credentials=True,
            watcher=_watcher(),
            store=_synced_store(present=True),
            transport=httpx.MockTransport(lambda _r: httpx.Response(404)),
        )

        db.delete.assert_awaited_once()
        db.commit.assert_awaited_once()

    async def test_unlabelled_secret_is_removed(self) -> None:
        db = await self._remove(
            k8s_credentials=True,
            watcher=_watcher(),
            store=_synced_store(present=True),
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"metadata": {"labels": {}}})
            ),
        )

        db.delete.assert_awaited_once()

    async def test_forbidden_falls_back_to_the_cache(self) -> None:
        transport = httpx.MockTransport(lambda _r: httpx.Response(403))

        with self.assertRaises(HTTPException) as ctx:
            await self._remove(
                k8s_credentials=True,
                watcher=_watcher(),
                store=_synced_store(present=True),
                transport=transport,
            )
        self.assertEqual(ctx.exception.status_code, 409)

        db = await self._remove(
            k8s_credentials=True,
            watcher=_watcher(),
            store=_synced_store(present=False),
            transport=transport,
        )
        db.delete.assert_awaited_once()

    async def test_unreachable_api_returns_503(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        with self.assertRaises(HTTPException) as ctx:
            await self._remove(
                k8s_credentials=True,
                watcher=_watcher(),
                store=_synced_store(present=False),
                transport=httpx.MockTransport(handler),
            )

        self.assertEqual(ctx.exception.status_code, 503)

    async def test_feature_off_keeps_todays_409_and_builds_no_client(self) -> None:
        presence = AsyncMock()
        with (
            patch.object(admin, "labelled_secret_presence", presence),
            self.assertRaises(HTTPException) as ctx,
        ):
            await self._remove(
                k8s_credentials=False,
                watcher=_watcher(),
                store=SecretCredentialStore(),
            )

        self.assertEqual(ctx.exception.status_code, 409)
        presence.assert_not_called()


if __name__ == "__main__":
    unittest.main()
