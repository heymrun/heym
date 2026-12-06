"""A file can be shared with chosen teams of its owner, and unshared from one team."""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api import files


class ScopedFileSharingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.owner_id = uuid.uuid4()
        self.sales, self.legal = uuid.uuid4(), uuid.uuid4()
        self.db = AsyncMock()
        self.db.add = MagicMock()
        self.db.execute = AsyncMock(
            side_effect=[
                MagicMock(scalars=lambda: MagicMock(all=lambda: [])),
                MagicMock(scalar=lambda: 1),
            ]
        )
        patcher = patch.object(
            files, "_current_user_team_ids", AsyncMock(return_value=[self.sales, self.legal])
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_only_the_chosen_team_is_added(self) -> None:
        await files._set_file_team_sharing(
            self.db,
            file_id=uuid.uuid4(),
            owner_id=self.owner_id,
            enabled=True,
            team_ids=[self.sales],
        )
        added = [call.args[0].team_id for call in self.db.add.call_args_list]
        self.assertEqual(added, [self.sales])

    async def test_a_team_the_owner_is_not_in_is_refused(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            await files._set_file_team_sharing(
                self.db,
                file_id=uuid.uuid4(),
                owner_id=self.owner_id,
                enabled=True,
                team_ids=[uuid.uuid4()],
            )
        self.assertEqual(raised.exception.status_code, 403)

    async def test_disabling_one_team_keeps_the_others(self) -> None:
        self.db.execute = AsyncMock(return_value=MagicMock(scalar=lambda: 1))
        await files._set_file_team_sharing(
            self.db,
            file_id=uuid.uuid4(),
            owner_id=self.owner_id,
            enabled=False,
            team_ids=[self.legal],
        )
        statement = str(self.db.execute.await_args_list[0].args[0])
        self.assertIn("file_team_shares.team_id IN", statement)

    async def test_without_team_ids_every_team_of_the_owner(self) -> None:
        await files._set_file_team_sharing(
            self.db, file_id=uuid.uuid4(), owner_id=self.owner_id, enabled=True
        )
        added = [call.args[0].team_id for call in self.db.add.call_args_list]
        self.assertEqual(added, [self.sales, self.legal])
