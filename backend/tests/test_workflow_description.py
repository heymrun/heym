"""Tests for clearing and syncing workflow descriptions via PUT /api/workflows/{id}."""

import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.api.workflows import update_workflow
from app.models.schemas import WebhookBodyMode, WorkflowAuthType, WorkflowUpdate


def _make_workflow(
    *,
    owner_id: uuid.UUID,
    kind: str = "dashboard_widget",
    name: str = "Invoice Sync",
    description: str | None = "Syncs nightly invoices",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        kind=kind,
        name=name,
        description=description,
        nodes=[],
        edges=[],
        auth_type=WorkflowAuthType.anonymous,
        auth_header_key=None,
        auth_header_value=None,
        webhook_body_mode=WebhookBodyMode.generic,
        cache_ttl_seconds=None,
        rate_limit_requests=None,
        rate_limit_window_seconds=None,
        sse_enabled=False,
        sse_node_config=None,
        allow_anonymous=True,
        owner_id=owner_id,
        folder_id=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _make_db(widget: SimpleNamespace | None = None) -> AsyncMock:
    db = AsyncMock()
    execute_results = []
    if widget is not None:
        execute_results.append(SimpleNamespace(scalar_one_or_none=lambda: widget))
    execute_results.append(SimpleNamespace())
    db.execute = AsyncMock(side_effect=execute_results)
    db.add = lambda _row: None
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


class WorkflowDescriptionUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_clearing_description_clears_workflow_and_paired_widget(self) -> None:
        owner_id = uuid.uuid4()
        workflow = _make_workflow(owner_id=owner_id)
        widget = SimpleNamespace(
            workflow_id=workflow.id,
            title=workflow.name,
            description=workflow.description,
        )
        db = _make_db(widget)
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.workflows.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.workflows._build_workflow_response", return_value={"id": str(workflow.id)}
            ),
            patch("app.services.websocket_trigger_service.websocket_trigger_manager.request_sync"),
        ):
            await update_workflow(
                workflow_id=workflow.id,
                workflow_data=WorkflowUpdate(description=None),
                current_user=current_user,
                db=db,
            )

        self.assertIsNone(workflow.description)
        self.assertIsNone(widget.description)

    async def test_omitting_description_keeps_workflow_and_widget_description(self) -> None:
        owner_id = uuid.uuid4()
        workflow = _make_workflow(owner_id=owner_id)
        widget = SimpleNamespace(
            workflow_id=workflow.id,
            title=workflow.name,
            description=workflow.description,
        )
        db = _make_db(widget)
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.workflows.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.workflows._build_workflow_response", return_value={"id": str(workflow.id)}
            ),
            patch("app.services.websocket_trigger_service.websocket_trigger_manager.request_sync"),
        ):
            await update_workflow(
                workflow_id=workflow.id,
                workflow_data=WorkflowUpdate(name="Renamed"),
                current_user=current_user,
                db=db,
            )

        self.assertEqual(workflow.description, "Syncs nightly invoices")
        self.assertEqual(widget.title, "Renamed")
        self.assertEqual(widget.description, "Syncs nightly invoices")

    async def test_unchanged_description_does_not_sync_paired_widget(self) -> None:
        owner_id = uuid.uuid4()
        workflow = _make_workflow(owner_id=owner_id, description="Same")
        widget = SimpleNamespace(
            workflow_id=workflow.id,
            title=workflow.name,
            description="Kept",
        )
        db = _make_db()
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.workflows.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.workflows._build_workflow_response", return_value={"id": str(workflow.id)}
            ),
            patch("app.services.websocket_trigger_service.websocket_trigger_manager.request_sync"),
        ):
            await update_workflow(
                workflow_id=workflow.id,
                workflow_data=WorkflowUpdate(description="Same"),
                current_user=current_user,
                db=db,
            )

        self.assertEqual(workflow.description, "Same")
        self.assertEqual(widget.description, "Kept")

    async def test_updating_description_syncs_to_paired_widget(self) -> None:
        owner_id = uuid.uuid4()
        workflow = _make_workflow(owner_id=owner_id, description="Old")
        widget = SimpleNamespace(
            workflow_id=workflow.id,
            title=workflow.name,
            description="Old",
        )
        db = _make_db(widget)
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.workflows.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.workflows._build_workflow_response", return_value={"id": str(workflow.id)}
            ),
            patch("app.services.websocket_trigger_service.websocket_trigger_manager.request_sync"),
        ):
            await update_workflow(
                workflow_id=workflow.id,
                workflow_data=WorkflowUpdate(description="Updated"),
                current_user=current_user,
                db=db,
            )

        self.assertEqual(workflow.description, "Updated")
        self.assertEqual(widget.description, "Updated")

    async def test_clearing_ordinary_workflow_description_clears_it_without_widget_lookup(
        self,
    ) -> None:
        owner_id = uuid.uuid4()
        workflow = _make_workflow(owner_id=owner_id, kind="workflow")
        db = _make_db()
        current_user = SimpleNamespace(id=owner_id)

        with (
            patch("app.api.workflows.get_workflow_for_user", AsyncMock(return_value=workflow)),
            patch(
                "app.api.workflows._build_workflow_response", return_value={"id": str(workflow.id)}
            ),
            patch("app.services.websocket_trigger_service.websocket_trigger_manager.request_sync"),
        ):
            await update_workflow(
                workflow_id=workflow.id,
                workflow_data=WorkflowUpdate(description=None),
                current_user=current_user,
                db=db,
            )

        self.assertIsNone(workflow.description)


if __name__ == "__main__":
    unittest.main()
