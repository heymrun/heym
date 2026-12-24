"""The workflow list says which rows the caller owns, so the home page can tell a newcomer."""

import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch

from app.api.workflows import list_workflows
from app.config import settings
from app.db.models import User, Workflow


def _workflow(owner_id: uuid.UUID, name: str) -> Workflow:
    now = datetime.now(timezone.utc)
    return Workflow(
        id=uuid.uuid4(),
        name=name,
        owner_id=owner_id,
        nodes=[],
        edges=[],
        created_at=now,
        updated_at=now,
    )


def _rows(*items: object) -> Mock:
    result = Mock()
    result.scalars.return_value.all.return_value = list(items)
    return result


class WorkflowListOwnershipTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.user = User(id=uuid.uuid4(), email="anna@example.com", name="Anna")
        self.owner = User(id=uuid.uuid4(), email="ben@example.com", name="Ben")
        self.own = _workflow(self.user.id, "Own")
        self.other = _workflow(self.owner.id, "From somebody else")
        patcher = patch("app.api.workflows.fetch_last_trigger_sources", AsyncMock(return_value={}))
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _owned_by_name(self, *results: Mock) -> dict[str, bool | None]:
        db = AsyncMock()
        db.execute.side_effect = results
        rows = await list_workflows(self.user, db)
        return {row.name: row.is_owner for row in rows}

    async def test_a_shared_workflow_is_not_the_callers_own(self) -> None:
        with patch.object(settings, "admin_emails", ""):
            owned = await self._owned_by_name(_rows(self.own, self.other), _rows())

        self.assertEqual(owned, {"Own": True, "From somebody else": False})

    async def test_an_admin_does_not_own_the_workflows_of_other_people(self) -> None:
        owners = Mock()
        owners.all.return_value = [(self.owner.id, self.owner.email)]
        with patch.object(settings, "admin_emails", self.user.email):
            owned = await self._owned_by_name(_rows(self.other), _rows(), owners)

        self.assertEqual(owned, {"From somebody else": False})
