"""Tests for GET /api/workflows/grist/columns credential resolution and access rules."""

import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import httpx
from fastapi import FastAPI

from app.api.deps import get_current_user
from app.api.workflows import router as workflows_router
from app.db.models import Credential, CredentialType
from app.db.session import get_db
from app.services.encryption import encrypt_config


def _scalar_result(value: object) -> Mock:
    result = Mock()
    result.scalar_one_or_none.return_value = value
    return result


def _grist_credential(
    credential_id: uuid.UUID,
    owner_id: uuid.UUID,
    server_url: str = "https://grist.example.com",
    api_key: str = "grist-secret",
    credential_type: CredentialType = CredentialType.grist,
) -> Credential:
    return Credential(
        id=credential_id,
        owner_id=owner_id,
        name="Grist",
        type=credential_type,
        encrypted_config=encrypt_config({"server_url": server_url, "api_key": api_key}),
    )


class GristColumnsEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.user_id = uuid.uuid4()
        self.app = FastAPI()
        self.app.include_router(workflows_router, prefix="/api/workflows")
        self.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=self.user_id)
        self.db = AsyncMock()
        self.app.dependency_overrides[get_db] = lambda: self.db

    def _mock_grist_client(self, columns: list[dict]) -> MagicMock:
        response = httpx.Response(
            200,
            json={"columns": columns},
            request=httpx.Request("GET", "https://grist.example.com"),
        )
        client = MagicMock()
        client.get.return_value = response
        return client

    async def test_uses_requested_owned_credential_and_returns_id_and_label(self) -> None:
        cred_id = uuid.uuid4()
        cred = _grist_credential(
            cred_id,
            self.user_id,
            server_url="https://second.grist.example",
            api_key="second-key",
        )
        self.db.execute = AsyncMock(return_value=_scalar_result(cred))
        client = self._mock_grist_client(
            [
                {
                    "id": "First_Name",
                    "fields": {"label": "First Name", "type": "Text"},
                }
            ]
        )

        with patch("app.services.grist_pool.get_grist_client", return_value=client) as get_client:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://test",
            ) as http:
                resp = await http.get(
                    "/api/workflows/grist/columns",
                    params={"doc_id": "doc1", "table_id": "Table1", "credential_id": str(cred_id)},
                )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            json.loads(resp.text),
            {"columns": [{"id": "First_Name", "name": "First Name", "type": "Text"}]},
        )
        get_client.assert_called_once_with("https://second.grist.example", "second-key")
        client.get.assert_called_once_with("/api/docs/doc1/tables/Table1/columns")

    async def test_accepts_credential_shared_directly_with_user(self) -> None:
        cred_id = uuid.uuid4()
        other_owner = uuid.uuid4()
        shared_cred = _grist_credential(
            cred_id,
            other_owner,
            server_url="https://shared.grist.example",
            api_key="shared-key",
        )
        # First query checks owner_id == user_id (None), second checks CredentialShare (hit).
        self.db.execute = AsyncMock(side_effect=[_scalar_result(None), _scalar_result(shared_cred)])
        client = self._mock_grist_client(
            [{"id": "Email", "fields": {"label": "Email", "type": "Text"}}]
        )

        with patch("app.services.grist_pool.get_grist_client", return_value=client) as get_client:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://test",
            ) as http:
                resp = await http.get(
                    "/api/workflows/grist/columns",
                    params={"doc_id": "doc1", "table_id": "Table1", "credential_id": str(cred_id)},
                )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {"columns": [{"id": "Email", "name": "Email", "type": "Text"}]},
        )
        get_client.assert_called_once_with("https://shared.grist.example", "shared-key")
        self.assertEqual(self.db.execute.await_count, 2)

    async def test_accepts_credential_shared_with_users_team(self) -> None:
        cred_id = uuid.uuid4()
        other_owner = uuid.uuid4()
        team_cred = _grist_credential(
            cred_id,
            other_owner,
            server_url="https://team.grist.example",
            api_key="team-key",
        )
        # Owner check -> None, direct share check -> None, team share check -> team_cred.
        self.db.execute = AsyncMock(
            side_effect=[
                _scalar_result(None),
                _scalar_result(None),
                _scalar_result(team_cred),
            ]
        )
        client = self._mock_grist_client(
            [{"id": "Status", "fields": {"label": "Status", "type": "Choice"}}]
        )

        with patch("app.services.grist_pool.get_grist_client", return_value=client) as get_client:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://test",
            ) as http:
                resp = await http.get(
                    "/api/workflows/grist/columns",
                    params={"doc_id": "doc1", "table_id": "Table1", "credential_id": str(cred_id)},
                )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {"columns": [{"id": "Status", "name": "Status", "type": "Choice"}]},
        )
        get_client.assert_called_once_with("https://team.grist.example", "team-key")
        self.assertEqual(self.db.execute.await_count, 3)

    async def test_returns_404_for_other_users_unshared_credential(self) -> None:
        self.db.execute = AsyncMock(return_value=_scalar_result(None))

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
        ) as http:
            resp = await http.get(
                "/api/workflows/grist/columns",
                params={
                    "doc_id": "doc1",
                    "table_id": "Table1",
                    "credential_id": str(uuid.uuid4()),
                },
            )

        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["detail"], "Grist credential not found")

    async def test_returns_404_for_non_grist_credential(self) -> None:
        cred_id = uuid.uuid4()
        non_grist_cred = _grist_credential(
            cred_id,
            self.user_id,
            credential_type=CredentialType.slack_bot,
        )
        self.db.execute = AsyncMock(return_value=_scalar_result(non_grist_cred))

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
        ) as http:
            resp = await http.get(
                "/api/workflows/grist/columns",
                params={"doc_id": "doc1", "table_id": "Table1", "credential_id": str(cred_id)},
            )

        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["detail"], "Grist credential not found")

    async def test_requires_credential_id_query_parameter(self) -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
        ) as http:
            resp = await http.get(
                "/api/workflows/grist/columns",
                params={"doc_id": "doc1", "table_id": "Table1"},
            )

        self.assertEqual(resp.status_code, 422)

    async def test_invalid_grist_config_preserves_400_status(self) -> None:
        cred_id = uuid.uuid4()
        empty_cred = Credential(
            id=cred_id,
            owner_id=self.user_id,
            name="Incomplete Grist",
            type=CredentialType.grist,
            encrypted_config=encrypt_config({"server_url": "", "api_key": ""}),
        )
        self.db.execute = AsyncMock(return_value=_scalar_result(empty_cred))

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
        ) as http:
            resp = await http.get(
                "/api/workflows/grist/columns",
                params={"doc_id": "doc1", "table_id": "Table1", "credential_id": str(cred_id)},
            )

        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["detail"], "Invalid Grist configuration")
