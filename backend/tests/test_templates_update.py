"""Route-level tests for PATCH /api/templates/workflow/{id} and /node/{id}."""

import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import HTTPException, status

from app.api.templates import update_node_template, update_workflow_template
from app.db.models import TemplateVisibility
from app.models.schemas import UpdateNodeTemplateRequest, UpdateWorkflowTemplateRequest


def _user() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), email="author@example.com", name="Author")


def _wf_template(
    author_id: uuid.UUID,
    *,
    name: str = "Workflow Template",
    description: str | None = "Original description",
    tags: list[str] | None = None,
    visibility: TemplateVisibility = TemplateVisibility.everyone,
    shared_with: list[str] | None = None,
    shared_with_teams: list[str] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        author_id=author_id,
        author=SimpleNamespace(name="Author"),
        name=name,
        description=description,
        tags=["ai", "ops"] if tags is None else list(tags),
        nodes=[],
        edges=[],
        canvas_snapshot=None,
        visibility=visibility,
        shared_with=[] if shared_with is None else list(shared_with),
        shared_with_teams=[] if shared_with_teams is None else list(shared_with_teams),
        use_count=0,
        created_at=datetime.now(timezone.utc),
    )


def _nd_template(
    author_id: uuid.UUID,
    *,
    name: str = "Node Template",
    description: str | None = "Original node description",
    tags: list[str] | None = None,
    visibility: TemplateVisibility = TemplateVisibility.everyone,
    shared_with: list[str] | None = None,
    shared_with_teams: list[str] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        author_id=author_id,
        author=SimpleNamespace(name="Author"),
        name=name,
        description=description,
        tags=["http"] if tags is None else list(tags),
        node_type="httpRequest",
        node_data={"url": "https://example.com"},
        visibility=visibility,
        shared_with=[] if shared_with is None else list(shared_with),
        shared_with_teams=[] if shared_with_teams is None else list(shared_with_teams),
        use_count=0,
        created_at=datetime.now(timezone.utc),
    )


def _db(template: object | None) -> AsyncMock:
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=lambda *_args, **_kwargs: MagicMock(
            scalar_one_or_none=MagicMock(return_value=template)
        )
    )
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


class WorkflowTemplateUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_null_description_clears_it(self) -> None:
        author = _user()
        template = _wf_template(author.id, description="Existing description")
        db = _db(template)
        payload = UpdateWorkflowTemplateRequest.model_validate({"description": None})

        response = await update_workflow_template(template.id, payload, db=db, current_user=author)

        self.assertIsNone(template.description)
        self.assertIsNone(response.description)
        self.assertEqual(template.name, "Workflow Template")
        self.assertEqual(template.tags, ["ai", "ops"])
        self.assertEqual(template.visibility, TemplateVisibility.everyone)
        db.commit.assert_awaited_once()
        db.refresh.assert_awaited_once_with(template)

    async def test_modal_payload_with_null_description_clears_description(self) -> None:
        author = _user()
        template = _wf_template(author.id, description="Existing description")
        db = _db(template)
        payload = UpdateWorkflowTemplateRequest.model_validate(
            {
                "name": "Updated Workflow Template",
                "description": None,
                "tags": ["cleaned"],
                "visibility": "specific_users",
                "shared_with": ["teammate@example.com"],
                "shared_with_teams": ["team-1"],
            }
        )

        response = await update_workflow_template(template.id, payload, db=db, current_user=author)

        self.assertIsNone(template.description)
        self.assertIsNone(response.description)
        self.assertEqual(response.name, "Updated Workflow Template")
        self.assertEqual(response.tags, ["cleaned"])
        self.assertEqual(response.visibility, TemplateVisibility.specific_users)
        self.assertEqual(response.shared_with, ["teammate@example.com"])
        self.assertEqual(response.shared_with_teams, ["team-1"])

    async def test_omitted_description_keeps_stored_value(self) -> None:
        author = _user()
        template = _wf_template(author.id, description="Kept description")
        db = _db(template)
        payload = UpdateWorkflowTemplateRequest.model_validate({"name": "Renamed Template"})

        response = await update_workflow_template(template.id, payload, db=db, current_user=author)

        self.assertEqual(template.name, "Renamed Template")
        self.assertEqual(template.description, "Kept description")
        self.assertEqual(response.description, "Kept description")
        db.commit.assert_awaited_once()

    async def test_null_non_nullable_fields_leave_stored_values_unchanged(self) -> None:
        author = _user()
        template = _wf_template(
            author.id,
            name="Keep Name",
            description="Keep Description",
            tags=["alpha", "beta"],
            visibility=TemplateVisibility.specific_users,
            shared_with=["user@example.com"],
            shared_with_teams=["team-1"],
        )
        db = _db(template)
        payload = UpdateWorkflowTemplateRequest.model_validate(
            {
                "name": None,
                "visibility": None,
                "tags": None,
                "shared_with": None,
                "shared_with_teams": None,
            }
        )

        response = await update_workflow_template(template.id, payload, db=db, current_user=author)

        self.assertEqual(template.name, "Keep Name")
        self.assertEqual(template.description, "Keep Description")
        self.assertEqual(template.visibility, TemplateVisibility.specific_users)
        self.assertEqual(template.tags, ["alpha", "beta"])
        self.assertEqual(template.shared_with, ["user@example.com"])
        self.assertEqual(template.shared_with_teams, ["team-1"])
        self.assertEqual(response.name, "Keep Name")
        self.assertEqual(response.visibility, TemplateVisibility.specific_users)
        self.assertEqual(response.tags, ["alpha", "beta"])

    async def test_null_name_visibility_tags_with_null_description_clears_only_description(
        self,
    ) -> None:
        author = _user()
        template = _wf_template(
            author.id,
            name="Keep Name",
            description="Clear Me",
            tags=["alpha"],
            visibility=TemplateVisibility.everyone,
        )
        db = _db(template)
        payload = UpdateWorkflowTemplateRequest.model_validate(
            {
                "name": None,
                "description": None,
                "visibility": None,
                "tags": None,
            }
        )

        response = await update_workflow_template(template.id, payload, db=db, current_user=author)

        self.assertIsNone(template.description)
        self.assertIsNone(response.description)
        self.assertEqual(template.name, "Keep Name")
        self.assertEqual(template.visibility, TemplateVisibility.everyone)
        self.assertEqual(template.tags, ["alpha"])

    async def test_non_author_rejected_without_mutation(self) -> None:
        caller = _user()
        template = _wf_template(uuid.uuid4(), description="Untouched")
        db = _db(template)
        payload = UpdateWorkflowTemplateRequest.model_validate({"description": None})

        with self.assertRaises(HTTPException) as ctx:
            await update_workflow_template(template.id, payload, db=db, current_user=caller)

        self.assertEqual(ctx.exception.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(template.description, "Untouched")
        db.commit.assert_not_awaited()


class NodeTemplateUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_null_description_clears_it(self) -> None:
        author = _user()
        template = _nd_template(author.id, description="Existing node description")
        db = _db(template)
        payload = UpdateNodeTemplateRequest.model_validate({"description": None})

        response = await update_node_template(template.id, payload, db=db, current_user=author)

        self.assertIsNone(template.description)
        self.assertIsNone(response.description)
        self.assertEqual(template.name, "Node Template")
        self.assertEqual(template.tags, ["http"])
        self.assertEqual(template.visibility, TemplateVisibility.everyone)
        db.commit.assert_awaited_once()
        db.refresh.assert_awaited_once_with(template)

    async def test_modal_payload_with_null_description_clears_description(self) -> None:
        author = _user()
        template = _nd_template(author.id, description="Existing node description")
        db = _db(template)
        payload = UpdateNodeTemplateRequest.model_validate(
            {
                "name": "Updated Node Template",
                "description": None,
                "tags": ["api"],
                "visibility": "specific_users",
                "shared_with": ["teammate@example.com"],
                "shared_with_teams": ["team-2"],
            }
        )

        response = await update_node_template(template.id, payload, db=db, current_user=author)

        self.assertIsNone(template.description)
        self.assertIsNone(response.description)
        self.assertEqual(response.name, "Updated Node Template")
        self.assertEqual(response.tags, ["api"])
        self.assertEqual(response.visibility, TemplateVisibility.specific_users)
        self.assertEqual(response.shared_with, ["teammate@example.com"])
        self.assertEqual(response.shared_with_teams, ["team-2"])

    async def test_omitted_description_keeps_stored_value(self) -> None:
        author = _user()
        template = _nd_template(author.id, description="Kept node description")
        db = _db(template)
        payload = UpdateNodeTemplateRequest.model_validate({"name": "Renamed Node"})

        response = await update_node_template(template.id, payload, db=db, current_user=author)

        self.assertEqual(template.name, "Renamed Node")
        self.assertEqual(template.description, "Kept node description")
        self.assertEqual(response.description, "Kept node description")
        db.commit.assert_awaited_once()

    async def test_null_non_nullable_fields_leave_stored_values_unchanged(self) -> None:
        author = _user()
        template = _nd_template(
            author.id,
            name="Keep Node",
            description="Keep Node Description",
            tags=["http", "webhook"],
            visibility=TemplateVisibility.specific_users,
            shared_with=["user@example.com"],
            shared_with_teams=["team-2"],
        )
        db = _db(template)
        payload = UpdateNodeTemplateRequest.model_validate(
            {
                "name": None,
                "visibility": None,
                "tags": None,
                "shared_with": None,
                "shared_with_teams": None,
            }
        )

        response = await update_node_template(template.id, payload, db=db, current_user=author)

        self.assertEqual(template.name, "Keep Node")
        self.assertEqual(template.description, "Keep Node Description")
        self.assertEqual(template.visibility, TemplateVisibility.specific_users)
        self.assertEqual(template.tags, ["http", "webhook"])
        self.assertEqual(template.shared_with, ["user@example.com"])
        self.assertEqual(template.shared_with_teams, ["team-2"])
        self.assertEqual(response.name, "Keep Node")
        self.assertEqual(response.visibility, TemplateVisibility.specific_users)
        self.assertEqual(response.tags, ["http", "webhook"])

    async def test_null_name_visibility_tags_with_null_description_clears_only_description(
        self,
    ) -> None:
        author = _user()
        template = _nd_template(
            author.id,
            name="Keep Node",
            description="Clear Node Me",
            tags=["http"],
            visibility=TemplateVisibility.everyone,
        )
        db = _db(template)
        payload = UpdateNodeTemplateRequest.model_validate(
            {
                "name": None,
                "description": None,
                "visibility": None,
                "tags": None,
            }
        )

        response = await update_node_template(template.id, payload, db=db, current_user=author)

        self.assertIsNone(template.description)
        self.assertIsNone(response.description)
        self.assertEqual(template.name, "Keep Node")
        self.assertEqual(template.visibility, TemplateVisibility.everyone)
        self.assertEqual(template.tags, ["http"])

    async def test_missing_template_returns_404(self) -> None:
        caller = _user()
        db = _db(None)
        payload = UpdateNodeTemplateRequest.model_validate({"description": None})

        with self.assertRaises(HTTPException) as ctx:
            await update_node_template(uuid.uuid4(), payload, db=db, current_user=caller)

        self.assertEqual(ctx.exception.status_code, status.HTTP_404_NOT_FOUND)
        db.commit.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
