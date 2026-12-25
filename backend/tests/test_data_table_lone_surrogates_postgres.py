"""A data table with half an emoji in a row, against PostgreSQL.

JSON columns accept a lone surrogate, but it cannot be sent as UTF-8, so listing the rows
answered 500. PostgreSQL refuses to read such a row with ->>, so one of them also broke
every filter, sort and unique check of its table.
"""

import importlib.util
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

from app.api.data_tables import router
from app.api.deps import get_current_user
from app.db.models import DataTable, DataTableRow, User
from app.db.session import SessionLocal, engine
from app.services.workflow_executor import execute_workflow

_MIGRATION = (
    Path(__file__).resolve().parents[1] / "alembic/versions/179_repair_data_table_surrogates.py"
)


def _is_db_reachable() -> bool:
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


class DataTableLoneSurrogatesPostgresTests(unittest.TestCase):
    def setUp(self) -> None:
        if not _is_db_reachable():
            self.skipTest("PostgreSQL database is not reachable")
        self.user_id = uuid.uuid4()
        self.table_id = uuid.uuid4()
        with SessionLocal() as db:
            user = User(
                id=self.user_id,
                email=f"test-dt-surrogate-{self.user_id}@example.com",
                hashed_password="x",
                name="Data table surrogates",
            )
            db.add(user)
            db.flush()
            db.add(
                DataTable(
                    id=self.table_id,
                    name=f"dt_surrogate_{self.table_id.hex[:8]}",
                    owner_id=self.user_id,
                    columns=[
                        {"name": "title", "type": "string", "unique": True},
                        {"name": "status", "type": "string"},
                    ],
                )
            )
            db.commit()
        app = FastAPI()
        app.include_router(router, prefix="/api/data-tables")
        app.dependency_overrides[get_current_user] = lambda: user
        # One event loop for all requests: the pool of the app's engine belongs to a loop.
        self.client = TestClient(app).__enter__()
        self.rows_url = f"/api/data-tables/{self.table_id}/rows"

    def tearDown(self) -> None:
        self.client.portal.call(engine.dispose)
        self.client.__exit__(None, None, None)
        with SessionLocal() as db:
            db.execute(delete(DataTableRow).where(DataTableRow.table_id == self.table_id))
            db.execute(delete(DataTable).where(DataTable.id == self.table_id))
            db.execute(delete(User).where(User.id == self.user_id))
            db.commit()

    def _store_raw(self, stored_json: str) -> str:
        """Write a row the way it was stored before the repair."""
        row_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.execute(
                text(
                    "INSERT INTO data_table_rows (id, table_id, data, created_at, updated_at) "
                    "VALUES (:id, :table_id, CAST(:data AS json), now(), '2026-01-01')"
                ),
                {"id": row_id, "table_id": str(self.table_id), "data": stored_json},
            )
            db.commit()
        return row_id

    def _raw(self, row_id: str) -> tuple[str, str]:
        with SessionLocal() as db:
            row = db.execute(
                text("SELECT data::text, updated_at::date::text FROM data_table_rows WHERE id=:id"),
                {"id": row_id},
            ).one()
        return row[0], row[1]

    def _migrate(self) -> None:
        spec = importlib.util.spec_from_file_location("migration_179", _MIGRATION)
        assert spec and spec.loader
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with SessionLocal() as db:
            with patch.object(migration, "op") as op:
                op.get_bind.return_value = db.connection()
                migration.upgrade()
            db.commit()

    def _run_node(self, operation: str, **fields: Any) -> dict:
        nodes = [
            {"id": "start", "type": "textInput", "data": {"label": "start"}},
            {
                "id": "table",
                "type": "dataTable",
                "data": {
                    "label": "table",
                    "dataTableId": str(self.table_id),
                    "dataTableOperation": operation,
                    **fields,
                },
            },
        ]
        result = execute_workflow(
            workflow_id=uuid.uuid4(),
            nodes=nodes,
            edges=[{"id": "e1", "source": "start", "target": "table"}],
            inputs={"text": "cut \ud83d"},
            actor_user_id=self.user_id,
        )
        node = next(r for r in result.node_results if r["node_id"] == "table")
        self.assertEqual(node["status"], "success", node)
        return node["output"]

    def test_a_table_with_a_broken_row_opens(self) -> None:
        self._store_raw(r'{"title": "\ud800", "status": "new"}')
        self._store_raw(r'{"title": "\ud83d\ude00", "status": "new"}')

        response = self.client.get(self.rows_url)

        self.assertEqual(response.status_code, 200, response.text)
        titles = {row["data"]["title"] for row in response.json()}
        self.assertEqual(titles, {"\ufffd", "\U0001f600"})

    def test_a_new_value_is_stored_readable(self) -> None:
        response = self.client.post(
            self.rows_url,
            content=rb'{"data": {"title": "cut \ud83d", "status": "new"}}',
            headers={"content-type": "application/json"},
        )

        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["data"]["title"], "cut \ufffd")
        self.assertEqual(
            self._raw(response.json()["id"])[0], r'{"title": "cut \ufffd", "status": "new"}'
        )
        # The stored value counts, so the same cut text is a duplicate.
        again = self.client.post(
            self.rows_url,
            content=rb'{"data": {"title": "cut \ud83d"}}',
            headers={"content-type": "application/json"},
        )
        self.assertEqual(again.status_code, 409, again.text)

    def test_the_migration_repairs_only_broken_rows(self) -> None:
        broken = self._store_raw(r'{"title": "\ud800", "status": "a \ud83d\ude00"}')
        emoji = self._store_raw(r'{"title": "\ud83d\ude00", "status": "C:\\ud800"}')

        self._migrate()

        self.assertEqual(
            self._raw(broken), (r'{"title": "\ufffd", "status": "a \ud83d\ude00"}', "2026-01-01")
        )
        self.assertEqual(self._raw(emoji)[0], r'{"title": "\ud83d\ude00", "status": "C:\\ud800"}')
        found = self._run_node("find", dataTableFilter='{"status": "C:\\\\ud800"}')
        self.assertEqual(found["count"], 1)

    def test_an_upsert_finds_the_row_it_wrote(self) -> None:
        fields = {
            "dataTableFilter": '{"title": "$start.text"}',
            "dataTableData": '{"title": "$start.text", "status": "seen"}',
        }

        self.assertEqual(self._run_node("upsert", **fields)["operation"], "insert")
        self.assertEqual(self._run_node("upsert", **fields)["operation"], "update")

        with SessionLocal() as db:
            rows = db.execute(
                select(DataTableRow.data).where(DataTableRow.table_id == self.table_id)
            ).all()
        self.assertEqual([row[0]["title"] for row in rows], ["cut \ufffd"])


if __name__ == "__main__":
    unittest.main()
