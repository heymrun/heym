"""Tests for team name validation and description updates on POST/PATCH /api/teams."""

import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

from app.api.teams import create_team, update_team
from app.models.schemas import (
    TeamCreate,
    TeamDetailResponse,
    TeamResponse,
    TeamUpdate,
)


def _result(
    *,
    scalar: int | None = None,
    scalar_one: object | None = None,
    all_rows: list | None = None,
) -> MagicMock:
    result = MagicMock()
    result.scalar_one_or_none = MagicMock(return_value=scalar_one)
    result.scalar = MagicMock(return_value=scalar)
    result.all = MagicMock(return_value=all_rows or [])
    return result


def _make_team(
    *,
    creator_id: uuid.UUID,
    name: str = "Platform Ops",
    description: str | None = "Initial platform team description",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        name=name,
        description=description,
        creator_id=creator_id,
        created_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )


def _make_update_db(team: SimpleNamespace, creator: SimpleNamespace) -> AsyncMock:
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _result(scalar_one=team),
            _result(scalar=1),
            _result(scalar_one=creator),
        ]
    )
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


def _make_create_db(creator: SimpleNamespace) -> AsyncMock:
    db = AsyncMock()
    added: list[object] = []
    member_row = SimpleNamespace(
        id=uuid.uuid4(),
        created_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )

    def _add(obj: object) -> None:
        added.append(obj)

    def _assign_defaults(obj: object | None = None) -> None:
        targets = [obj] if obj is not None else added
        for target in targets:
            if getattr(target, "id", None) is None:
                setattr(target, "id", uuid.uuid4())
            if getattr(target, "created_at", None) is None:
                setattr(target, "created_at", datetime(2026, 12, 19, tzinfo=timezone.utc))

    db.add = MagicMock(side_effect=_add)
    db.flush = AsyncMock(side_effect=_assign_defaults)
    db.refresh = AsyncMock(side_effect=_assign_defaults)
    db.commit = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _result(scalar_one=None),
            _result(all_rows=[(member_row, creator)]),
        ]
    )
    return db


class TeamSchemaValidationTests(unittest.TestCase):
    def test_team_create_trims_name_and_allows_255_chars(self) -> None:
        trimmed = TeamCreate(name="  Platform Ops  ", description="Core team")
        self.assertEqual(trimmed.name, "Platform Ops")

        max_name = "a" * 255
        self.assertEqual(TeamCreate(name=max_name).name, max_name)

    def test_team_create_rejects_blank_whitespace_and_256_char_names(self) -> None:
        for invalid_name in ("", "   \t\n  ", "a" * 256):
            with self.subTest(name=repr(invalid_name)), self.assertRaises(ValidationError):
                TeamCreate(name=invalid_name)

        with self.assertRaises(ValidationError):
            TeamCreate.model_validate({"name": None})

    def test_team_update_trims_name_and_allows_255_chars(self) -> None:
        trimmed = TeamUpdate(name="  Renamed Ops  ")
        self.assertEqual(trimmed.name, "Renamed Ops")

        max_name = "a" * 255
        self.assertEqual(TeamUpdate(name=max_name).name, max_name)

    def test_team_update_rejects_blank_whitespace_and_256_char_names(self) -> None:
        for invalid_name in ("", "   \t\n  ", "a" * 256):
            with self.subTest(name=repr(invalid_name)), self.assertRaises(ValidationError):
                TeamUpdate(name=invalid_name)

    def test_team_update_allows_omitted_and_null_name(self) -> None:
        omitted = TeamUpdate()
        self.assertIsNone(omitted.name)
        self.assertNotIn("name", omitted.model_fields_set)

        explicit_null = TeamUpdate.model_validate({"name": None, "description": None})
        self.assertIsNone(explicit_null.name)
        self.assertIn("name", explicit_null.model_fields_set)
        self.assertIsNone(explicit_null.description)
        self.assertIn("description", explicit_null.model_fields_set)

    def test_team_response_models_still_allow_empty_name(self) -> None:
        team_id = uuid.uuid4()
        creator_id = uuid.uuid4()
        now = datetime(2026, 12, 19, tzinfo=timezone.utc)

        summary = TeamResponse(
            id=team_id,
            name="",
            description=None,
            creator_id=creator_id,
            creator_email="c@example.com",
            creator_name="Creator",
            member_count=1,
            created_at=now,
        )
        detail = TeamDetailResponse(
            id=team_id,
            name="",
            description=None,
            creator_id=creator_id,
            creator_email="c@example.com",
            creator_name="Creator",
            member_count=0,
            created_at=now,
            members=[],
        )

        self.assertEqual(summary.name, "")
        self.assertEqual(detail.name, "")


class TeamCreateAndUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_team_persists_trimmed_name(self) -> None:
        creator = SimpleNamespace(id=uuid.uuid4(), email="c@example.com", name="Creator")
        db = _make_create_db(creator)

        with patch("app.api.teams.audit"):
            response = await create_team(
                data=TeamCreate(name="  Platform Ops  ", description="Core infra"),
                db=db,
                current_user=creator,
            )

        created_team = db.add.call_args_list[0].args[0]
        self.assertEqual(created_team.name, "Platform Ops")
        self.assertEqual(response.name, "Platform Ops")
        self.assertEqual(response.description, "Core infra")

    async def test_null_description_clears_stored_description(self) -> None:
        creator = SimpleNamespace(id=uuid.uuid4(), email="c@example.com", name="Creator")
        team = _make_team(creator_id=creator.id)
        db = _make_update_db(team, creator)

        with patch("app.api.teams.audit"):
            response = await update_team(
                team_id=team.id,
                data=TeamUpdate(description=None),
                db=db,
                current_user=creator,
            )

        self.assertIsNone(team.description)
        self.assertIsNone(response.description)
        self.assertEqual(team.name, "Platform Ops")

    async def test_omitted_description_keeps_stored_description(self) -> None:
        creator = SimpleNamespace(id=uuid.uuid4(), email="c@example.com", name="Creator")
        team = _make_team(creator_id=creator.id)
        db = _make_update_db(team, creator)

        with patch("app.api.teams.audit"):
            response = await update_team(
                team_id=team.id,
                data=TeamUpdate(),
                db=db,
                current_user=creator,
            )

        self.assertEqual(team.description, "Initial platform team description")
        self.assertEqual(response.description, "Initial platform team description")

    async def test_empty_string_description_is_stored_as_is(self) -> None:
        creator = SimpleNamespace(id=uuid.uuid4(), email="c@example.com", name="Creator")
        team = _make_team(creator_id=creator.id)
        db = _make_update_db(team, creator)

        with patch("app.api.teams.audit"):
            response = await update_team(
                team_id=team.id,
                data=TeamUpdate(description=""),
                db=db,
                current_user=creator,
            )

        self.assertEqual(team.description, "")
        self.assertEqual(response.description, "")

    async def test_name_only_update_trims_name_and_keeps_stored_description(self) -> None:
        creator = SimpleNamespace(id=uuid.uuid4(), email="c@example.com", name="Creator")
        team = _make_team(creator_id=creator.id)
        db = _make_update_db(team, creator)

        with patch("app.api.teams.audit"):
            response = await update_team(
                team_id=team.id,
                data=TeamUpdate(name="  Renamed Ops  "),
                db=db,
                current_user=creator,
            )

        self.assertEqual(team.name, "Renamed Ops")
        self.assertEqual(response.name, "Renamed Ops")
        self.assertEqual(team.description, "Initial platform team description")
        self.assertEqual(response.description, "Initial platform team description")

    async def test_null_name_is_ignored_while_description_can_be_cleared(self) -> None:
        creator = SimpleNamespace(id=uuid.uuid4(), email="c@example.com", name="Creator")
        team = _make_team(creator_id=creator.id)
        db = _make_update_db(team, creator)

        with patch("app.api.teams.audit"):
            response = await update_team(
                team_id=team.id,
                data=TeamUpdate.model_validate({"name": None, "description": None}),
                db=db,
                current_user=creator,
            )

        self.assertEqual(team.name, "Platform Ops")
        self.assertEqual(response.name, "Platform Ops")
        self.assertIsNone(team.description)
        self.assertIsNone(response.description)

    async def test_null_name_alone_is_ignored(self) -> None:
        creator = SimpleNamespace(id=uuid.uuid4(), email="c@example.com", name="Creator")
        team = _make_team(creator_id=creator.id)
        db = _make_update_db(team, creator)

        with patch("app.api.teams.audit"):
            response = await update_team(
                team_id=team.id,
                data=TeamUpdate.model_validate({"name": None}),
                db=db,
                current_user=creator,
            )

        self.assertEqual(team.name, "Platform Ops")
        self.assertEqual(response.name, "Platform Ops")
        self.assertEqual(team.description, "Initial platform team description")
        self.assertEqual(response.description, "Initial platform team description")


if __name__ == "__main__":
    unittest.main()
