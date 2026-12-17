"""Tests for updating and clearing vector store descriptions via PUT /api/vector-stores/{id}."""

import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.api.vector_stores import update_vector_store
from app.models.schemas import VectorStoreUpdate


def _make_store(
    *,
    owner_id: uuid.UUID,
    name: str = "Product Docs",
    description: str | None = "Production docs index",
) -> SimpleNamespace:
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=uuid.uuid4(),
        name=name,
        description=description,
        collection_name="product_docs",
        owner_id=owner_id,
        credential_id=uuid.uuid4(),
        created_at=now,
        updated_at=now,
    )


def _make_db(store: SimpleNamespace, *, name_conflict: bool = False) -> AsyncMock:
    db = AsyncMock()
    execute_results = [SimpleNamespace(scalar_one_or_none=lambda: store)]
    if name_conflict:
        execute_results.append(SimpleNamespace(scalar_one_or_none=lambda: SimpleNamespace()))
    else:
        execute_results.append(SimpleNamespace(scalar_one_or_none=lambda: None))
    db.execute = AsyncMock(side_effect=execute_results)
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    return db


class VectorStoreDescriptionUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_null_description_clears_stored_description(self) -> None:
        owner_id = uuid.uuid4()
        store = _make_store(owner_id=owner_id)
        db = _make_db(store)
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.vector_stores.audit", Mock()),
            patch("app.api.vector_stores._get_store_stats", AsyncMock(return_value=None)),
            patch("app.api.vector_stores._store_backend", AsyncMock(return_value="qdrant")),
        ):
            response = await update_vector_store(
                vector_store_id=store.id,
                data=VectorStoreUpdate(description=None),
                current_user=current_user,
                db=db,
            )

        self.assertIsNone(store.description)
        self.assertIsNone(response.description)

    async def test_omitted_description_keeps_stored_description(self) -> None:
        owner_id = uuid.uuid4()
        store = _make_store(owner_id=owner_id)
        db = _make_db(store)
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.vector_stores.audit", Mock()),
            patch("app.api.vector_stores._get_store_stats", AsyncMock(return_value=None)),
            patch("app.api.vector_stores._store_backend", AsyncMock(return_value="qdrant")),
        ):
            response = await update_vector_store(
                vector_store_id=store.id,
                data=VectorStoreUpdate(),
                current_user=current_user,
                db=db,
            )

        self.assertEqual(store.description, "Production docs index")
        self.assertEqual(response.description, "Production docs index")

    async def test_empty_string_description_is_stored_as_is(self) -> None:
        owner_id = uuid.uuid4()
        store = _make_store(owner_id=owner_id)
        db = _make_db(store)
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.vector_stores.audit", Mock()),
            patch("app.api.vector_stores._get_store_stats", AsyncMock(return_value=None)),
            patch("app.api.vector_stores._store_backend", AsyncMock(return_value="qdrant")),
        ):
            response = await update_vector_store(
                vector_store_id=store.id,
                data=VectorStoreUpdate(description=""),
                current_user=current_user,
                db=db,
            )

        self.assertEqual(store.description, "")
        self.assertEqual(response.description, "")

    async def test_name_only_update_keeps_stored_description(self) -> None:
        owner_id = uuid.uuid4()
        store = _make_store(owner_id=owner_id)
        db = _make_db(store)
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.vector_stores.audit", Mock()),
            patch("app.api.vector_stores._get_store_stats", AsyncMock(return_value=None)),
            patch("app.api.vector_stores._store_backend", AsyncMock(return_value="qdrant")),
        ):
            response = await update_vector_store(
                vector_store_id=store.id,
                data=VectorStoreUpdate(name="Renamed Docs"),
                current_user=current_user,
                db=db,
            )

        self.assertEqual(store.name, "Renamed Docs")
        self.assertEqual(response.name, "Renamed Docs")
        self.assertEqual(store.description, "Production docs index")
        self.assertEqual(response.description, "Production docs index")


if __name__ == "__main__":
    unittest.main()
