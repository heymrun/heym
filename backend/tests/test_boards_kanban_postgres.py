"""Board API behavior for team kanban use, on a real PostgreSQL."""

import asyncio
import io
import unittest
import uuid
from datetime import date
from unittest.mock import MagicMock, patch

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.api import boards as boards_api
from app.api import chat_boards
from app.db.models import (
    Board,
    BoardCard,
    BoardCardActivity,
    BoardCardRun,
    BoardColumn,
    BoardColumnWorkflow,
    User,
    Workflow,
)
from app.models.board_schemas import (
    BoardCreateRequest,
    BoardUpdateRequest,
    CardCreateRequest,
    CardMoveRequest,
    CardUpdateRequest,
    ColumnCreateRequest,
    ColumnUpdateRequest,
    CommentCreateRequest,
)
from app.services import board_run_service
from tests.board_pg_support import cleanup, connect_or_skip, make_board, make_user, share_board

BASE = "http://heym.test"


class KanbanPgCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = await connect_or_skip(self)
        self.owner = await make_user(self.engine, "owner")
        self.users = [self.owner]
        self.teams = []

    async def asyncTearDown(self) -> None:
        await cleanup(self.engine, self.users, self.teams)

    def session(self) -> AsyncSession:
        return AsyncSession(self.engine, expire_on_commit=False)

    async def card_in(self, board_id: uuid.UUID, column_id: uuid.UUID, title: str) -> uuid.UUID:
        async with self.session() as db:
            card = await boards_api.create_card(
                board_id=board_id,
                request=CardCreateRequest(title=title, column_id=column_id),
                db=db,
                current_user=self.owner,
            )
            return card.id


class BoardListTests(KanbanPgCase):
    async def test_finds_parent_boards_by_column_or_card_with_board_permissions(self) -> None:
        board, columns = await make_board(self.engine, self.owner)
        another, _ = await make_board(self.engine, self.owner)
        card_id = await self.card_in(board.id, columns[0].id, "Saved picker target")
        reader = await make_user(self.engine, "reader")
        outsider = await make_user(self.engine, "outsider")
        self.users.extend([reader, outsider])
        await share_board(self.engine, board, reader, "read")

        async with self.session() as db:
            unfiltered = await boards_api.list_boards(db=db, current_user=self.owner)
            self.assertEqual({item.id for item in unfiltered}, {board.id, another.id})
            for filters in ({"column_id": columns[0].id}, {"card_id": card_id}):
                with self.subTest(filters=filters):
                    owned = await boards_api.list_boards(db=db, current_user=self.owner, **filters)
                    shared = await boards_api.list_boards(db=db, current_user=reader, **filters)
                    hidden = await boards_api.list_boards(db=db, current_user=outsider, **filters)
                    self.assertEqual(
                        [(item.id, item.permission) for item in owned], [(board.id, "owner")]
                    )
                    self.assertEqual(
                        [(item.id, item.permission) for item in shared], [(board.id, "read")]
                    )
                    self.assertEqual(hidden, [])
            unknown = await boards_api.list_boards(
                db=db, current_user=self.owner, card_id=uuid.uuid4()
            )
            self.assertEqual(unknown, [])


class AutoAdvanceTests(KanbanPgCase):
    async def test_new_boards_advance_and_the_setting_round_trips(self) -> None:
        async with self.session() as db:
            created = await boards_api.create_board(
                request=BoardCreateRequest(name="Team", auto_advance=False),
                db=db,
                current_user=self.owner,
            )
            self.assertFalse(created.auto_advance)
            updated = await boards_api.update_board(
                board_id=created.id,
                request=BoardUpdateRequest(auto_advance=True),
                db=db,
                current_user=self.owner,
            )
            self.assertTrue(updated.auto_advance)
            state = await boards_api.get_board_state(
                board_id=created.id, db=db, current_user=self.owner
            )
            self.assertTrue(state.auto_advance)

    async def test_a_null_description_clears_it_and_a_missing_one_keeps_it(self) -> None:
        async with self.session() as db:
            created = await boards_api.create_board(
                request=BoardCreateRequest(name="Launch", description="Q3 launch tasks"),
                db=db,
                current_user=self.owner,
            )
            kept = await boards_api.update_board(
                board_id=created.id,
                request=BoardUpdateRequest(auto_advance=False),
                db=db,
                current_user=self.owner,
            )
            self.assertEqual(kept.description, "Q3 launch tasks")
            # What the edit dialog sends once the description is deleted.
            cleared = await boards_api.update_board(
                board_id=created.id,
                request=BoardUpdateRequest(name="Launch", description=None, auto_advance=True),
                db=db,
                current_user=self.owner,
            )
            self.assertIsNone(cleared.description)
        async with self.session() as db:
            await boards_api.update_board(
                board_id=created.id,
                request=BoardUpdateRequest(description="Q4 launch tasks"),
                db=db,
                current_user=self.owner,
            )
            answer = await chat_boards.call_board_tool(
                db,
                self.owner,
                "update_board",
                {"board_id": str(created.id), "description": None},
                BASE,
            )
            self.assertTrue(answer["updated"])
            self.assertIsNone((await db.get(Board, created.id)).description)
        # The model learns it from the tool description, as update_board_task says it.
        self.assertIn("null clears the description", chat_boards._TOOLS["update_board"][1])

    async def test_a_null_column_color_clears_it_and_a_missing_one_keeps_it(self) -> None:
        async with self.session() as db:
            created = await boards_api.create_board(
                request=BoardCreateRequest(name="Launch"),
                db=db,
                current_user=self.owner,
            )
            column = await boards_api.create_column(
                board_id=created.id,
                request=ColumnCreateRequest(name="Triage", color="#8b5cf6"),
                db=db,
                current_user=self.owner,
            )
            renamed = await boards_api.update_column(
                board_id=created.id,
                column_id=column.id,
                request=ColumnUpdateRequest(name="Inbox"),
                db=db,
                current_user=self.owner,
            )
            self.assertEqual(renamed.color, "#8b5cf6")
            reordered = await boards_api.update_column(
                board_id=created.id,
                column_id=column.id,
                request=ColumnUpdateRequest(position=0),
                db=db,
                current_user=self.owner,
            )
            self.assertEqual(reordered.position, 0)
            self.assertEqual(reordered.color, "#8b5cf6")
            # What the Column settings dialog sends when "No color" is selected.
            cleared = await boards_api.update_column(
                board_id=created.id,
                column_id=column.id,
                request=ColumnUpdateRequest(
                    name="Inbox",
                    color=None,
                    ai_instructions=None,
                    workflow_ids=[],
                ),
                db=db,
                current_user=self.owner,
            )
            self.assertIsNone(cleared.color)
        async with self.session() as db:
            self.assertIsNone((await db.get(BoardColumn, column.id)).color)
            await boards_api.update_column(
                board_id=created.id,
                column_id=column.id,
                request=ColumnUpdateRequest(color="#22d3ee"),
                db=db,
                current_user=self.owner,
            )
            answer = await chat_boards.call_board_tool(
                db,
                self.owner,
                "update_board_column",
                {"board_id": str(created.id), "column_id": str(column.id), "color": None},
                BASE,
            )
            self.assertTrue(answer["updated"])
            self.assertIsNone(answer["column"]["color"])
            self.assertIsNone((await db.get(BoardColumn, column.id)).color)
        # The model learns it from the tool description, as update_board says it.
        self.assertIn("null clears the color", chat_boards._TOOLS["update_board_column"][1])

    async def test_without_auto_advance_a_card_stays_in_an_empty_column(self) -> None:
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Contract review")
        async with self.session() as db:
            await boards_api.move_card(
                board_id=board.id,
                card_id=card_id,
                request=CardMoveRequest(to_column_id=columns[2].id),
                db=db,
                current_user=self.owner,
            )
        async with self.session() as db:
            card = await db.get(BoardCard, card_id)
            self.assertEqual(card.column_id, columns[2].id)
            self.assertEqual(card.run_status, "idle")

    async def test_with_auto_advance_a_card_passes_empty_columns(self) -> None:
        board, columns = await make_board(self.engine, self.owner, auto_advance=True)
        card_id = await self.card_in(board.id, columns[0].id, "Contract review")
        async with self.session() as db:
            await boards_api.move_card(
                board_id=board.id,
                card_id=card_id,
                request=CardMoveRequest(to_column_id=columns[2].id),
                db=db,
                current_user=self.owner,
            )
        async with self.session() as db:
            card = await db.get(BoardCard, card_id)
            self.assertEqual(card.column_id, columns[3].id)

    async def test_user_moves_before_auto_advance_obtains_lock_is_preserved(
        self,
    ) -> None:
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(owner_id=self.owner.id, name="Move Before Lock Board", auto_advance=True)
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            await db.flush()
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task Pre-move",
                position=0,
                run_status="success",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            development_id = columns[2].id
            backlog_id = columns[0].id

        async with self.session() as user_db:
            await boards_api.move_card(
                board_id=board_id,
                card_id=card_id,
                request=CardMoveRequest(to_column_id=backlog_id),
                db=user_db,
                current_user=self.owner,
            )

        async with self.session() as session:
            await board_run_service._auto_advance(
                card_id=card_id,
                board_id=board_id,
                from_column_id=development_id,
                actor_user_id=self.owner.id,
                session_factory=lambda: session,
            )

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)

    async def test_user_moves_while_auto_advance_holds_lock_waits_and_completes(
        self,
    ) -> None:
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(owner_id=self.owner.id, name="Lock Race Board", auto_advance=True)
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            await db.flush()
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task Lock Test",
                position=0,
                run_status="success",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            development_id = columns[2].id
            backlog_id = columns[0].id

        lock_acquired_event = asyncio.Event()
        resume_advance_event = asyncio.Event()
        lock_hook_fired = False

        original_get = AsyncSession.get

        async def hook_get(session_self, entity, ident, *args, **kwargs):
            nonlocal lock_hook_fired
            result = await original_get(session_self, entity, ident, *args, **kwargs)
            if (
                not lock_hook_fired
                and kwargs.get("with_for_update")
                and entity is BoardCard
                and ident == card_id
            ):
                lock_hook_fired = True
                lock_acquired_event.set()
                await asyncio.wait_for(resume_advance_event.wait(), timeout=5)
            return result

        async def run_advance():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.get = lambda entity, ident, *a, **kw: hook_get(session, entity, ident, *a, **kw)
            try:
                await board_run_service._auto_advance(
                    card_id=card_id,
                    board_id=board_id,
                    from_column_id=development_id,
                    actor_user_id=self.owner.id,
                    session_factory=lambda: session,
                )
            finally:
                await session.close()

        advance_task = asyncio.create_task(run_advance())
        try:
            await asyncio.wait_for(lock_acquired_event.wait(), timeout=5)

            async def run_user_move():
                async with self.session() as user_db:
                    await boards_api.move_card(
                        board_id=board_id,
                        card_id=card_id,
                        request=CardMoveRequest(to_column_id=backlog_id),
                        db=user_db,
                        current_user=self.owner,
                    )

            user_move_task = asyncio.create_task(run_user_move())
            try:
                await asyncio.sleep(0.05)
                self.assertFalse(user_move_task.done())

                resume_advance_event.set()
                await asyncio.wait_for(user_move_task, timeout=5)
                await asyncio.wait_for(advance_task, timeout=5)
            finally:
                if not user_move_task.done():
                    user_move_task.cancel()
                    try:
                        await user_move_task
                    except (asyncio.CancelledError, Exception):
                        pass
        finally:
            resume_advance_event.set()
            if not advance_task.done():
                advance_task.cancel()
                try:
                    await advance_task
                except (asyncio.CancelledError, Exception):
                    pass

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)

    async def test_concurrent_user_move_during_empty_column_cascade_is_preserved(
        self,
    ) -> None:
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(owner_id=self.owner.id, name="Auto-advance Race Board", auto_advance=True)
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            await db.flush()
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task 1",
                position=0,
                run_status="success",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            staging_id = columns[3].id
            backlog_id = columns[0].id

        paused_event = asyncio.Event()
        resume_event = asyncio.Event()
        first_empty_col_committed = False
        original_commit = AsyncSession.commit

        async def hook_commit(session_self):
            nonlocal first_empty_col_committed
            await original_commit(session_self)
            if not first_empty_col_committed:
                c = await session_self.get(BoardCard, card_id)
                if c is not None and c.column_id == staging_id:
                    first_empty_col_committed = True
                    paused_event.set()
                    await asyncio.wait_for(resume_event.wait(), timeout=5)

        async def run_advance():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hook_commit(session)
            try:
                await board_run_service._auto_advance(
                    card_id=card_id,
                    board_id=board_id,
                    from_column_id=columns[2].id,
                    actor_user_id=self.owner.id,
                    session_factory=lambda: session,
                )
            finally:
                await session.close()

        advance_task = asyncio.create_task(run_advance())
        try:
            await asyncio.wait_for(paused_event.wait(), timeout=5)

            async with self.session() as user_db:
                await boards_api.move_card(
                    board_id=board_id,
                    card_id=card_id,
                    request=CardMoveRequest(to_column_id=backlog_id),
                    db=user_db,
                    current_user=self.owner,
                )

            resume_event.set()
            await asyncio.wait_for(advance_task, timeout=5)
        finally:
            resume_event.set()
            if not advance_task.done():
                advance_task.cancel()
                try:
                    await advance_task
                except (asyncio.CancelledError, Exception):
                    pass

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)

    async def test_concurrent_column_deletion_during_empty_column_cascade_is_preserved(
        self,
    ) -> None:
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(
                owner_id=self.owner.id, name="Column Delete Race Board", auto_advance=True
            )
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            await db.flush()
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task 2",
                position=0,
                run_status="success",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            staging_id = columns[3].id
            backlog_id = columns[0].id

        paused_event = asyncio.Event()
        resume_event = asyncio.Event()
        first_empty_col_committed = False
        original_commit = AsyncSession.commit

        async def hook_commit(session_self):
            nonlocal first_empty_col_committed
            await original_commit(session_self)
            if not first_empty_col_committed:
                c = await session_self.get(BoardCard, card_id)
                if c is not None and c.column_id == staging_id:
                    first_empty_col_committed = True
                    paused_event.set()
                    await asyncio.wait_for(resume_event.wait(), timeout=5)

        async def run_advance():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hook_commit(session)
            try:
                await board_run_service._auto_advance(
                    card_id=card_id,
                    board_id=board_id,
                    from_column_id=columns[2].id,
                    actor_user_id=self.owner.id,
                    session_factory=lambda: session,
                )
            finally:
                await session.close()

        advance_task = asyncio.create_task(run_advance())
        try:
            await asyncio.wait_for(paused_event.wait(), timeout=5)

            async with self.session() as user_db:
                await boards_api.delete_column(
                    board_id=board_id,
                    column_id=staging_id,
                    move_cards_to_column_id=backlog_id,
                    db=user_db,
                    current_user=self.owner,
                )

            resume_event.set()
            await asyncio.wait_for(advance_task, timeout=5)
        finally:
            resume_event.set()
            if not advance_task.done():
                advance_task.cancel()
                try:
                    await advance_task
                except (asyncio.CancelledError, Exception):
                    pass

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)

    async def test_mid_cascade_move_to_empty_column_settles_running_to_success(
        self,
    ) -> None:
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(
                owner_id=self.owner.id,
                name="Settle Idle Mid Cascade Board",
                auto_advance=True,
            )
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            await db.flush()
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task Settle Mid Cascade",
                position=0,
                run_status="running",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            staging_id = columns[3].id
            backlog_id = columns[0].id

        paused_event = asyncio.Event()
        resume_event = asyncio.Event()
        first_empty_col_committed = False
        original_commit = AsyncSession.commit

        async def hook_commit(session_self):
            nonlocal first_empty_col_committed
            await original_commit(session_self)
            if not first_empty_col_committed:
                c = await session_self.get(BoardCard, card_id)
                if c is not None and c.column_id == staging_id:
                    first_empty_col_committed = True
                    paused_event.set()
                    await asyncio.wait_for(resume_event.wait(), timeout=5)

        async def run_advance():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hook_commit(session)
            try:
                await board_run_service._auto_advance(
                    card_id=card_id,
                    board_id=board_id,
                    from_column_id=columns[2].id,
                    actor_user_id=self.owner.id,
                    session_factory=lambda: session,
                )
            finally:
                await session.close()

        advance_task = asyncio.create_task(run_advance())
        try:
            await asyncio.wait_for(paused_event.wait(), timeout=5)

            async with self.session() as user_db:
                await boards_api.move_card(
                    board_id=board_id,
                    card_id=card_id,
                    request=CardMoveRequest(to_column_id=backlog_id),
                    db=user_db,
                    current_user=self.owner,
                )

            resume_event.set()
            await asyncio.wait_for(advance_task, timeout=5)
        finally:
            resume_event.set()
            if not advance_task.done():
                advance_task.cancel()
                try:
                    await advance_task
                except (asyncio.CancelledError, Exception):
                    pass

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)
            self.assertEqual(final_card.run_status, "success")

    async def test_concurrent_empty_column_deletion_without_target_stops_cascade_cleanly(
        self,
    ) -> None:
        """Deleting an empty column ahead of a cascading card without a target column must stop
        the cascade cleanly without foreign key error or card deletion."""
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(
                owner_id=self.owner.id, name="Cascade Column Delete Board", auto_advance=True
            )
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            await db.flush()
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task Cascade",
                position=0,
                run_status="success",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            staging_id = columns[3].id
            qa_id = columns[4].id
            done_id = columns[5].id

        paused_event = asyncio.Event()
        resume_event = asyncio.Event()
        staging_committed = False
        original_commit = AsyncSession.commit

        async def hook_commit(session_self):
            nonlocal staging_committed
            await original_commit(session_self)
            if not staging_committed:
                c = await session_self.get(BoardCard, card_id)
                if c is not None and c.column_id == staging_id:
                    staging_committed = True
                    paused_event.set()
                    await asyncio.wait_for(resume_event.wait(), timeout=5)

        async def run_advance():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hook_commit(session)
            try:
                await board_run_service._auto_advance(
                    card_id=card_id,
                    board_id=board_id,
                    from_column_id=columns[2].id,
                    actor_user_id=self.owner.id,
                    session_factory=lambda: session,
                )
            finally:
                await session.close()

        advance_task = asyncio.create_task(run_advance())
        try:
            await asyncio.wait_for(paused_event.wait(), timeout=5)

            # While card is in Staging, delete QA (the next empty column) with no target
            async with self.session() as user_db:
                await boards_api.delete_column(
                    board_id=board_id,
                    column_id=qa_id,
                    move_cards_to_column_id=None,
                    db=user_db,
                    current_user=self.owner,
                )

            resume_event.set()
            await asyncio.wait_for(advance_task, timeout=5)
        finally:
            resume_event.set()
            if not advance_task.done():
                advance_task.cancel()
                try:
                    await advance_task
                except (asyncio.CancelledError, Exception):
                    pass

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            # Card safely skips deleted QA column and reaches Done
            self.assertEqual(final_card.column_id, done_id)
            self.assertEqual(final_card.run_status, "success")

    async def test_mid_cascade_move_to_column_with_workflow_preserves_running_status(
        self,
    ) -> None:
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(
                owner_id=self.owner.id,
                name="Preserve Running Mid Cascade Board",
                auto_advance=True,
            )
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            workflow = Workflow(name="Backlog Triage", owner_id=self.owner.id, nodes=[], edges=[])
            db.add(workflow)
            await db.flush()
            link = BoardColumnWorkflow(column_id=columns[0].id, workflow_id=workflow.id, position=0)
            db.add(link)
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task Active Chain",
                position=0,
                run_status="running",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            staging_id = columns[3].id
            backlog_id = columns[0].id

        paused_event = asyncio.Event()
        resume_event = asyncio.Event()
        first_empty_col_committed = False
        original_commit = AsyncSession.commit

        async def hook_commit(session_self):
            nonlocal first_empty_col_committed
            await original_commit(session_self)
            if not first_empty_col_committed:
                c = await session_self.get(BoardCard, card_id)
                if c is not None and c.column_id == staging_id:
                    first_empty_col_committed = True
                    paused_event.set()
                    await asyncio.wait_for(resume_event.wait(), timeout=5)

        async def run_advance():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hook_commit(session)
            try:
                await board_run_service._auto_advance(
                    card_id=card_id,
                    board_id=board_id,
                    from_column_id=columns[2].id,
                    actor_user_id=self.owner.id,
                    session_factory=lambda: session,
                )
            finally:
                await session.close()

        advance_task = asyncio.create_task(run_advance())
        try:
            await asyncio.wait_for(paused_event.wait(), timeout=5)

            with patch.object(board_run_service, "_spawn_chain", MagicMock()):
                async with self.session() as user_db:
                    await boards_api.move_card(
                        board_id=board_id,
                        card_id=card_id,
                        request=CardMoveRequest(to_column_id=backlog_id),
                        db=user_db,
                        current_user=self.owner,
                    )

            resume_event.set()
            await asyncio.wait_for(advance_task, timeout=5)
        finally:
            resume_event.set()
            if not advance_task.done():
                advance_task.cancel()
                try:
                    await advance_task
                except (asyncio.CancelledError, Exception):
                    pass

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)
            self.assertEqual(final_card.run_status, "running")

    async def test_mid_cascade_settle_success_before_enqueue_recovers_running_status(
        self,
    ) -> None:
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(
                owner_id=self.owner.id,
                name="Settle Before Enqueue Race Board",
                auto_advance=True,
            )
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            workflow = Workflow(name="Backlog Triage", owner_id=self.owner.id, nodes=[], edges=[])
            db.add(workflow)
            await db.flush()
            link = BoardColumnWorkflow(column_id=columns[0].id, workflow_id=workflow.id, position=0)
            db.add(link)
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task Active Chain Race",
                position=0,
                run_status="running",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            development_id = columns[2].id
            staging_id = columns[3].id
            backlog_id = columns[0].id

        paused_advance_event = asyncio.Event()
        resume_advance_event = asyncio.Event()
        first_empty_col_committed = False
        original_commit = AsyncSession.commit

        async def hook_advance_commit(session_self):
            nonlocal first_empty_col_committed
            await original_commit(session_self)
            if not first_empty_col_committed:
                c = await session_self.get(BoardCard, card_id)
                if c is not None and c.column_id == staging_id:
                    first_empty_col_committed = True
                    paused_advance_event.set()
                    await asyncio.wait_for(resume_advance_event.wait(), timeout=5)

        async def run_advance():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hook_advance_commit(session)
            try:
                await board_run_service._auto_advance(
                    card_id=card_id,
                    board_id=board_id,
                    from_column_id=development_id,
                    actor_user_id=self.owner.id,
                    session_factory=lambda: session,
                )
            finally:
                await session.close()

        advance_task = asyncio.create_task(run_advance())
        try:
            await asyncio.wait_for(paused_advance_event.wait(), timeout=5)

            move_col_committed = False

            async def hook_user_commit(session_self):
                nonlocal move_col_committed
                await original_commit(session_self)
                if not move_col_committed:
                    move_col_committed = True
                    resume_advance_event.set()
                    await asyncio.wait_for(advance_task, timeout=5)

            with patch.object(board_run_service, "_spawn_chain", MagicMock()):
                async with self.session() as user_db:
                    user_db.commit = lambda: hook_user_commit(user_db)
                    await boards_api.move_card(
                        board_id=board_id,
                        card_id=card_id,
                        request=CardMoveRequest(to_column_id=backlog_id),
                        db=user_db,
                        current_user=self.owner,
                    )
        finally:
            resume_advance_event.set()
            if not advance_task.done():
                advance_task.cancel()
                try:
                    await advance_task
                except (asyncio.CancelledError, Exception):
                    pass

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)
            self.assertEqual(final_card.run_status, "running")

    async def test_pre_cascade_move_settles_stale_running_status_if_idle(
        self,
    ) -> None:
        col_names = ["Backlog", "Planning", "Development", "Staging", "QA", "Done"]
        async with self.session() as db:
            board = Board(
                owner_id=self.owner.id,
                name="Pre Cascade Settle Board",
                auto_advance=True,
            )
            db.add(board)
            await db.flush()
            columns = [
                BoardColumn(id=uuid.uuid4(), board_id=board.id, name=name, position=idx)
                for idx, name in enumerate(col_names)
            ]
            db.add_all(columns)
            await db.flush()
            # Card was marked running (e.g. by answer_card_comment) in Development
            card = BoardCard(
                board_id=board.id,
                column_id=columns[2].id,
                title="Task Pre Cascade",
                position=0,
                run_status="running",
            )
            db.add(card)
            await db.commit()
            card_id = card.id
            board_id = board.id
            development_id = columns[2].id
            backlog_id = columns[0].id

        # User moves the card to Backlog before auto-advance starts
        async with self.session() as user_db:
            await boards_api.move_card(
                board_id=board_id,
                card_id=card_id,
                request=CardMoveRequest(to_column_id=backlog_id),
                db=user_db,
                current_user=self.owner,
            )

        # Now auto-advance fires from Development
        async with self.session() as session:
            await board_run_service._auto_advance(
                card_id=card_id,
                board_id=board_id,
                from_column_id=development_id,
                actor_user_id=self.owner.id,
                session_factory=lambda: session,
            )

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)
            self.assertEqual(final_card.run_status, "success")


class CardFieldApiTests(KanbanPgCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.writer = await make_user(self.engine, "writer")
        self.reader = await make_user(self.engine, "reader")
        self.outsider = await make_user(self.engine, "outsider")
        self.users += [self.writer, self.reader, self.outsider]
        self.board, self.columns = await make_board(self.engine, self.owner, auto_advance=False)
        await share_board(self.engine, self.board, self.writer, "write")
        await share_board(self.engine, self.board, self.reader, "read")
        self.card_id = await self.card_in(self.board.id, self.columns[0].id, "NDA for Acme")

    async def update(self, user, **fields):
        async with self.session() as db:
            return await boards_api.update_card(
                board_id=self.board.id,
                card_id=self.card_id,
                request=CardUpdateRequest(**fields),
                db=db,
                current_user=user,
            )

    async def test_fields_round_trip_and_merge(self) -> None:
        card = await self.update(
            self.writer,
            assignee_user_id=self.writer.id,
            priority="high",
            due_date=date(2026, 11, 10),
            labels=["Acme", " acme ", "NDA"],
        )
        self.assertEqual(card.fields.assignee_user_id, self.writer.id)
        self.assertEqual(card.fields.labels, ["Acme", "NDA"])
        self.assertEqual(card.fields.due_date, date(2026, 11, 10))
        card = await self.update(self.writer, priority=None)
        self.assertIsNone(card.fields.priority)
        self.assertEqual(card.fields.assignee_user_id, self.writer.id)

    async def test_create_takes_fields(self) -> None:
        async with self.session() as db:
            card = await boards_api.create_card(
                board_id=self.board.id,
                request=CardCreateRequest(title="Brief", priority="urgent", labels=["Beta"]),
                db=db,
                current_user=self.writer,
            )
        self.assertEqual(card.fields.priority, "urgent")
        self.assertEqual(card.fields.labels, ["Beta"])

    async def test_raw_metadata_write_keeps_attachments_and_fields(self) -> None:
        async with self.session() as db:
            row = await db.get(BoardCard, self.card_id)
            row.card_metadata = {"attachments": [{"file_id": "f"}], "priority": "low"}
            await db.commit()
        card = await self.update(self.owner, card_metadata={"note": "x"})
        self.assertEqual(card.card_metadata["attachments"], [{"file_id": "f"}])
        self.assertEqual(card.fields.priority, "low")
        self.assertEqual(card.card_metadata["note"], "x")

    async def test_assignee_must_be_a_member(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            await self.update(self.owner, assignee_user_id=self.outsider.id)
        self.assertEqual(ctx.exception.status_code, 400)

    async def test_reader_cannot_write(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            await self.update(self.reader, priority="low")
        self.assertEqual(ctx.exception.status_code, 403)

    async def test_reader_cannot_create_or_delete_cards(self) -> None:
        async def board_cards() -> list[tuple[uuid.UUID, uuid.UUID, str]]:
            async with self.session() as db:
                rows = await db.execute(
                    select(BoardCard.id, BoardCard.column_id, BoardCard.title)
                    .where(BoardCard.board_id == self.board.id)
                    .order_by(BoardCard.position)
                )
                return [tuple(row) for row in rows.all()]

        before = await board_cards()
        self.assertEqual(before, [(self.card_id, self.columns[0].id, "NDA for Acme")])

        with self.assertRaises(HTTPException) as create_ctx:
            async with self.session() as db:
                await boards_api.create_card(
                    board_id=self.board.id,
                    request=CardCreateRequest(
                        title="Unauthorized card", column_id=self.columns[0].id
                    ),
                    db=db,
                    current_user=self.reader,
                )
        self.assertEqual(create_ctx.exception.status_code, 403)

        with self.assertRaises(HTTPException) as delete_ctx:
            async with self.session() as db:
                await boards_api.delete_card(
                    board_id=self.board.id,
                    card_id=self.card_id,
                    db=db,
                    current_user=self.reader,
                )
        self.assertEqual(delete_ctx.exception.status_code, 403)

        self.assertEqual(await board_cards(), before)

    async def test_reader_cannot_edit_card_detail(self) -> None:
        attachment_id = uuid.uuid4()
        attachment = {
            "file_id": str(attachment_id),
            "name": "brief.txt",
            "url": "/api/files/dl/test-token",
            "mime_type": "text/plain",
            "size": 5,
        }
        async with self.session() as db:
            comment = await boards_api.create_card_comment(
                board_id=self.board.id,
                card_id=self.card_id,
                request=CommentCreateRequest(content="Owner note"),
                db=db,
                current_user=self.owner,
            )
            row = await db.get(BoardCard, self.card_id)
            row.content = "Original description"
            row.card_metadata = {"attachments": [attachment]}
            await db.commit()
            expected_metadata = dict(row.card_metadata)
            expected_status = row.run_status
            expected_activity_ids = set(
                (
                    await db.execute(
                        select(BoardCardActivity.id).where(
                            BoardCardActivity.card_id == self.card_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            expected_run_ids = set(
                (
                    await db.execute(
                        select(BoardCardRun.id).where(BoardCardRun.card_id == self.card_id)
                    )
                )
                .scalars()
                .all()
            )

        request = Request(scope={"type": "http", "method": "POST", "path": "/", "headers": []})
        upload = UploadFile(filename="extra.txt", file=io.BytesIO(b"hello"))
        actions = [
            lambda db: boards_api.create_card_comment(
                board_id=self.board.id,
                card_id=self.card_id,
                request=CommentCreateRequest(content="Reader note"),
                db=db,
                current_user=self.reader,
            ),
            lambda db: boards_api.delete_card_activity(
                board_id=self.board.id,
                card_id=self.card_id,
                activity_id=comment.id,
                db=db,
                current_user=self.reader,
            ),
            lambda db: boards_api.add_card_attachment(
                board_id=self.board.id,
                card_id=self.card_id,
                request=request,
                file=upload,
                db=db,
                current_user=self.reader,
            ),
            lambda db: boards_api.delete_card_attachment(
                board_id=self.board.id,
                card_id=self.card_id,
                file_id=attachment_id,
                db=db,
                current_user=self.reader,
            ),
            lambda db: boards_api.run_card_chain(
                board_id=self.board.id,
                card_id=self.card_id,
                db=db,
                current_user=self.reader,
            ),
        ]
        for action in actions:
            async with self.session() as db:
                with self.assertRaises(HTTPException) as ctx:
                    await action(db)
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertEqual(ctx.exception.detail, "Read-only access to this board")

        async with self.session() as db:
            card = await db.get(BoardCard, self.card_id)
            self.assertEqual(card.content, "Original description")
            self.assertEqual(card.card_metadata, expected_metadata)
            self.assertEqual(card.run_status, expected_status)
            activity_ids = set(
                (
                    await db.execute(
                        select(BoardCardActivity.id).where(
                            BoardCardActivity.card_id == self.card_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            run_ids = set(
                (
                    await db.execute(
                        select(BoardCardRun.id).where(BoardCardRun.card_id == self.card_id)
                    )
                )
                .scalars()
                .all()
            )
        self.assertEqual(activity_ids, expected_activity_ids)
        self.assertEqual(run_ids, expected_run_ids)

    async def test_stale_edit_version_conflicts_with_the_current_card(self) -> None:
        first = await self.update(self.owner, title="NDA for Acme v2")
        await self.update(self.writer, title="NDA for Acme v3")
        with self.assertRaises(HTTPException) as ctx:
            await self.update(self.owner, title="mine", expected_edit_version=first.edit_version)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.detail["card"]["title"], "NDA for Acme v3")

    async def test_matching_edit_version_saves(self) -> None:
        first = await self.update(self.owner, title="v2")
        saved = await self.update(self.owner, title="v3", expected_edit_version=first.edit_version)
        self.assertEqual(saved.title, "v3")

    async def test_members_endpoint(self) -> None:
        async with self.session() as db:
            members = await boards_api.list_board_members(
                board_id=self.board.id, db=db, current_user=self.reader
            )
        self.assertEqual(
            {m.user_id for m in members}, {self.owner.id, self.writer.id, self.reader.id}
        )
        async with self.session() as db:
            with self.assertRaises(HTTPException) as ctx:
                await boards_api.list_board_members(
                    board_id=self.board.id, db=db, current_user=self.outsider
                )
        self.assertEqual(ctx.exception.status_code, 404)


class OrderTests(KanbanPgCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.board, self.columns = await make_board(self.engine, self.owner, auto_advance=False)

    async def order(self, column_id: uuid.UUID) -> list[str]:
        async with self.session() as db:
            rows = await db.execute(
                select(BoardCard.title)
                .where(BoardCard.column_id == column_id)
                .order_by(BoardCard.position)
            )
            return list(rows.scalars().all())

    async def move(self, card_id: uuid.UUID, column_id: uuid.UUID, position: int | None = None):
        async with self.session() as db:
            return await boards_api.move_card(
                board_id=self.board.id,
                card_id=card_id,
                request=CardMoveRequest(to_column_id=column_id, position=position),
                db=db,
                current_user=self.owner,
            )

    async def test_new_cards_go_on_top(self) -> None:
        await self.card_in(self.board.id, self.columns[0].id, "a")
        await self.card_in(self.board.id, self.columns[0].id, "b")
        self.assertEqual(await self.order(self.columns[0].id), ["b", "a"])

    async def test_moved_card_goes_on_top_or_to_the_given_index(self) -> None:
        a = await self.card_in(self.board.id, self.columns[0].id, "a")
        b = await self.card_in(self.board.id, self.columns[0].id, "b")
        c = await self.card_in(self.board.id, self.columns[1].id, "c")
        await self.move(a, self.columns[1].id)
        self.assertEqual(await self.order(self.columns[1].id), ["a", "c"])
        await self.move(b, self.columns[1].id, position=2)
        self.assertEqual(await self.order(self.columns[1].id), ["a", "c", "b"])
        await self.move(c, self.columns[1].id, position=0)
        self.assertEqual(await self.order(self.columns[1].id), ["c", "a", "b"])
        self.assertEqual(await self.order(self.columns[0].id), [])

    async def test_same_column_move_without_position_keeps_the_place(self) -> None:
        a = await self.card_in(self.board.id, self.columns[0].id, "a")
        await self.card_in(self.board.id, self.columns[0].id, "b")
        await self.move(a, self.columns[0].id)
        self.assertEqual(await self.order(self.columns[0].id), ["b", "a"])

    async def test_reorder_in_place_through_update(self) -> None:
        ids = {}
        for title in ("a", "b", "c"):
            ids[title] = await self.card_in(self.board.id, self.columns[0].id, title)
        async with self.session() as db:
            await boards_api.update_card(
                board_id=self.board.id,
                card_id=ids["a"],
                request=CardUpdateRequest(position=0),
                db=db,
                current_user=self.owner,
            )
        self.assertEqual(await self.order(self.columns[0].id), ["a", "c", "b"])


class ColumnDeleteTests(KanbanPgCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.board, self.columns = await make_board(self.engine, self.owner, auto_advance=False)
        self.a = await self.card_in(self.board.id, self.columns[1].id, "a")
        self.b = await self.card_in(self.board.id, self.columns[1].id, "b")
        await self.card_in(self.board.id, self.columns[0].id, "z")

    async def delete(self, move_to: uuid.UUID | None):
        async with self.session() as db:
            await boards_api.delete_column(
                board_id=self.board.id,
                column_id=self.columns[1].id,
                move_cards_to_column_id=move_to,
                db=db,
                current_user=self.owner,
            )

    async def test_refuses_without_a_target(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            await self.delete(None)
        self.assertEqual(ctx.exception.status_code, 409)

    async def test_moves_cards_on_top_of_the_target_without_running_chains(self) -> None:
        await self.delete(self.columns[0].id)
        async with self.session() as db:
            rows = await db.execute(
                select(BoardCard.title, BoardCard.run_status)
                .where(BoardCard.column_id == self.columns[0].id)
                .order_by(BoardCard.position)
            )
            self.assertEqual(
                [tuple(r) for r in rows.all()], [("b", "idle"), ("a", "idle"), ("z", "idle")]
            )

    async def test_refuses_while_a_card_waits_for_a_review(self) -> None:
        async with self.session() as db:
            card = await db.get(BoardCard, self.a)
            card.run_status = "pending"
            await db.commit()
        with self.assertRaises(HTTPException) as ctx:
            await self.delete(self.columns[0].id)
        self.assertEqual(ctx.exception.status_code, 409)

    async def test_target_must_be_another_column_of_the_board(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            await self.delete(self.columns[1].id)
        self.assertEqual(ctx.exception.status_code, 400)

    async def test_concurrent_move_into_column_being_deleted_preserves_card(self) -> None:
        """When a column is deleted concurrently with a card moving into it, the card must not be
        deleted. The requests serialize via row-locking: either the move completes first and the
        delete raises 409 (or moves the card), or the delete completes first and the move
        raises 404 (Column not found)."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Target Card")
        planning_id = columns[1].id
        backlog_id = columns[0].id

        delete_paused = asyncio.Event()
        resume_delete = asyncio.Event()

        original_execute = AsyncSession.execute

        async def hook_execute(session_self, stmt, *args, **kwargs):
            res = await original_execute(session_self, stmt, *args, **kwargs)
            sql = str(stmt)
            if "board_columns" in sql and "FOR UPDATE" in sql:
                params = getattr(stmt.compile(), "params", {})
                if planning_id in params.values() or str(planning_id) in sql:
                    delete_paused.set()
                    await asyncio.wait_for(resume_delete.wait(), timeout=5)
            return res

        async def run_delete():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.execute = lambda stmt, *a, **kw: hook_execute(session, stmt, *a, **kw)
            try:
                await boards_api.delete_column(
                    board_id=board.id,
                    column_id=planning_id,
                    move_cards_to_column_id=None,
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        delete_task = asyncio.create_task(run_delete())
        try:
            await asyncio.wait_for(delete_paused.wait(), timeout=5)

            async def run_move():
                async with self.session() as move_db:
                    return await boards_api.move_card(
                        board_id=board.id,
                        card_id=card_id,
                        request=CardMoveRequest(to_column_id=planning_id),
                        db=move_db,
                        current_user=self.owner,
                    )

            move_task = asyncio.create_task(run_move())
            await asyncio.sleep(0.05)
            # move_task is blocked in Postgres waiting for delete_column's FOR UPDATE lock
            self.assertFalse(move_task.done())

            # Now let delete_column finish deleting Planning
            resume_delete.set()
            await asyncio.wait_for(delete_task, timeout=5)

            # move_task unblocks and raises 404 (Column not found) instead of 500
            with self.assertRaises(HTTPException) as ctx:
                await asyncio.wait_for(move_task, timeout=5)
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertEqual(ctx.exception.detail, "Column not found")
        finally:
            resume_delete.set()
            for t in (delete_task, move_task if "move_task" in locals() else None):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

        # Most importantly: the card STILL EXISTS in Backlog! It was not deleted!
        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, backlog_id)

    async def test_concurrent_move_commits_before_delete_column_causes_conflict(self) -> None:
        """When move_card has flushed moving a card into a column before delete_column attempts
        to delete that column, delete_column must wait for move_card. Once move_card commits,
        delete_column must see the card and reject the delete with 409 Conflict."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Target Card")
        planning_id = columns[1].id

        move_flushed = asyncio.Event()
        resume_move = asyncio.Event()

        original_commit = AsyncSession.commit

        async def hooked_commit(session_self):
            move_flushed.set()
            await asyncio.wait_for(resume_move.wait(), timeout=5)
            return await original_commit(session_self)

        async def run_move():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hooked_commit(session)
            try:
                return await boards_api.move_card(
                    board_id=board.id,
                    card_id=card_id,
                    request=CardMoveRequest(to_column_id=planning_id),
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        move_task = asyncio.create_task(run_move())
        del_task = None
        try:
            await asyncio.wait_for(move_flushed.wait(), timeout=5)

            async def run_delete():
                async with self.session() as del_db:
                    await boards_api.delete_column(
                        board_id=board.id,
                        column_id=planning_id,
                        move_cards_to_column_id=None,
                        db=del_db,
                        current_user=self.owner,
                    )

            del_task = asyncio.create_task(run_delete())
            await asyncio.sleep(0.05)
            # del_task is blocked waiting for move_card's FOR KEY SHARE lock on planning_id
            self.assertFalse(del_task.done())

            resume_move.set()
            await asyncio.wait_for(move_task, timeout=5)

            with self.assertRaises(HTTPException) as ctx:
                await asyncio.wait_for(del_task, timeout=5)
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.detail, "Move or delete the cards in this column first")
        finally:
            resume_move.set()
            for t in (move_task, del_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

        async with self.session() as db:
            col = await db.get(BoardColumn, planning_id)
            self.assertIsNotNone(col)
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            self.assertEqual(final_card.column_id, planning_id)

    async def test_move_card_when_card_deleted_concurrently_answers_404(self) -> None:
        """When a card is deleted while move_card is processing, it answers 404 Not Found."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Doomed Card")

        del_flushed = asyncio.Event()
        resume_del = asyncio.Event()

        async def run_del():
            async with self.session() as del_db:
                c = await del_db.get(BoardCard, card_id)
                if c is not None:
                    await del_db.delete(c)
                    await del_db.flush()
                del_flushed.set()
                await asyncio.wait_for(resume_del.wait(), timeout=5)
                await del_db.commit()

        del_task = asyncio.create_task(run_del())
        move_task = None
        try:
            await asyncio.wait_for(del_flushed.wait(), timeout=5)

            async def run_move():
                async with self.session() as db:
                    return await boards_api.move_card(
                        board_id=board.id,
                        card_id=card_id,
                        request=CardMoveRequest(to_column_id=columns[1].id),
                        db=db,
                        current_user=self.owner,
                    )

            move_task = asyncio.create_task(run_move())
            await asyncio.sleep(0.05)
            self.assertFalse(move_task.done())

            resume_del.set()
            await asyncio.wait_for(del_task, timeout=5)

            with self.assertRaises(HTTPException) as ctx:
                await asyncio.wait_for(move_task, timeout=5)
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertEqual(ctx.exception.detail, "Card not found")
        finally:
            resume_del.set()
            for t in (del_task, move_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

    async def test_flushed_move_concurrent_delete_column_does_not_pull_card(self) -> None:
        """When move_card has flushed its database update moving a card out of a column,
        a concurrent delete_column on the source column must wait for the move to commit
        rather than reading a stale snapshot and pulling the card to move_cards_to_column_id."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        backlog = columns[0]
        planning = columns[1]
        done = columns[3]

        card_id = await self.card_in(board.id, backlog.id, "Moving Card")

        move_flushed = asyncio.Event()
        resume_move = asyncio.Event()

        original_commit = AsyncSession.commit

        async def hooked_commit(session_self):
            move_flushed.set()
            await asyncio.wait_for(resume_move.wait(), timeout=5)
            return await original_commit(session_self)

        async def run_move():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hooked_commit(session)
            try:
                return await boards_api.move_card(
                    board_id=board.id,
                    card_id=card_id,
                    request=CardMoveRequest(to_column_id=planning.id),
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        move_task = asyncio.create_task(run_move())
        del_task = None
        try:
            await asyncio.wait_for(move_flushed.wait(), timeout=5)

            async def run_delete():
                async with self.session() as del_db:
                    await boards_api.delete_column(
                        board_id=board.id,
                        column_id=backlog.id,
                        move_cards_to_column_id=done.id,
                        db=del_db,
                        current_user=self.owner,
                    )

            del_task = asyncio.create_task(run_delete())
            # With with_for_update(), del_task blocks on the locked card
            await asyncio.sleep(0.05)
            self.assertFalse(del_task.done())

            resume_move.set()
            await asyncio.wait_for(asyncio.gather(move_task, del_task), timeout=5)
        finally:
            resume_move.set()
            for t in (move_task, del_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

        async with self.session() as db:
            final_card = await db.get(BoardCard, card_id)
            self.assertIsNotNone(final_card)
            assert final_card is not None
            # The card must be in Planning, NOT pulled into Done!
            self.assertEqual(final_card.column_id, planning.id)
            col = await db.get(BoardColumn, backlog.id)
            self.assertIsNone(col)

    async def test_concurrent_create_card_explicit_column_deleted_answers_404(self) -> None:
        """When a column is deleted concurrently while a card is being created in it with an
        explicit column_id, create_card must answer 404 (Column not found) instead of 500."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        target_column_id = columns[1].id

        delete_paused = asyncio.Event()
        resume_delete = asyncio.Event()

        original_execute = AsyncSession.execute

        async def hook_execute(session_self, stmt, *args, **kwargs):
            res = await original_execute(session_self, stmt, *args, **kwargs)
            sql = str(stmt)
            if "board_columns" in sql and "FOR UPDATE" in sql:
                params = getattr(stmt.compile(), "params", {})
                if target_column_id in params.values() or str(target_column_id) in sql:
                    delete_paused.set()
                    await asyncio.wait_for(resume_delete.wait(), timeout=5)
            return res

        async def run_delete():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.execute = lambda stmt, *a, **kw: hook_execute(session, stmt, *a, **kw)
            try:
                await boards_api.delete_column(
                    board_id=board.id,
                    column_id=target_column_id,
                    move_cards_to_column_id=None,
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        delete_task = asyncio.create_task(run_delete())
        create_task = None
        try:
            await asyncio.wait_for(delete_paused.wait(), timeout=5)

            async def run_create():
                async with self.session() as create_db:
                    return await boards_api.create_card(
                        board_id=board.id,
                        request=CardCreateRequest(title="Race Card", column_id=target_column_id),
                        db=create_db,
                        current_user=self.owner,
                    )

            create_task = asyncio.create_task(run_create())
            await asyncio.sleep(0.05)
            # create_task is blocked waiting for delete_column's FOR UPDATE lock on the column
            self.assertFalse(create_task.done())

            resume_delete.set()
            await asyncio.wait_for(delete_task, timeout=5)

            with self.assertRaises(HTTPException) as ctx:
                await asyncio.wait_for(create_task, timeout=5)
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertEqual(ctx.exception.detail, "Column not found")
        finally:
            resume_delete.set()
            for t in (delete_task, create_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

        async with self.session() as db:
            col = await db.get(BoardColumn, target_column_id)
            self.assertIsNone(col)
            cards = (
                (await db.execute(select(BoardCard).where(BoardCard.board_id == board.id)))
                .scalars()
                .all()
            )
            self.assertEqual(len(cards), 0)

    async def test_concurrent_create_card_default_column_deleted_answers_400(self) -> None:
        """When the first column is deleted concurrently while a card is being created with
        column_id=None (default first column), create_card answers 400 (Board has no columns)."""
        col_id = uuid.uuid4()
        async with self.session() as db:
            board = Board(owner_id=self.owner.id, name="Single Col Board", auto_advance=False)
            db.add(board)
            await db.flush()
            col = BoardColumn(id=col_id, board_id=board.id, name="Solo", position=0)
            db.add(col)
            await db.commit()

        delete_paused = asyncio.Event()
        resume_delete = asyncio.Event()

        original_execute = AsyncSession.execute

        async def hook_execute(session_self, stmt, *args, **kwargs):
            res = await original_execute(session_self, stmt, *args, **kwargs)
            sql = str(stmt)
            if "board_columns" in sql and "FOR UPDATE" in sql:
                params = getattr(stmt.compile(), "params", {})
                if col_id in params.values() or str(col_id) in sql:
                    delete_paused.set()
                    await asyncio.wait_for(resume_delete.wait(), timeout=5)
            return res

        async def run_delete():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.execute = lambda stmt, *a, **kw: hook_execute(session, stmt, *a, **kw)
            try:
                await boards_api.delete_column(
                    board_id=board.id,
                    column_id=col_id,
                    move_cards_to_column_id=None,
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        delete_task = asyncio.create_task(run_delete())
        create_task = None
        try:
            await asyncio.wait_for(delete_paused.wait(), timeout=5)

            async def run_create():
                async with self.session() as create_db:
                    return await boards_api.create_card(
                        board_id=board.id,
                        request=CardCreateRequest(title="Default Col Race Card", column_id=None),
                        db=create_db,
                        current_user=self.owner,
                    )

            create_task = asyncio.create_task(run_create())
            await asyncio.sleep(0.05)
            # create_task is blocked waiting for delete_column's FOR UPDATE lock on the column
            self.assertFalse(create_task.done())

            resume_delete.set()
            await asyncio.wait_for(delete_task, timeout=5)

            with self.assertRaises(HTTPException) as ctx:
                await asyncio.wait_for(create_task, timeout=5)
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertEqual(ctx.exception.detail, "Board has no columns")
        finally:
            resume_delete.set()
            for t in (delete_task, create_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

        async with self.session() as db:
            col_check = await db.get(BoardColumn, col_id)
            self.assertIsNone(col_check)
            cards = (
                (await db.execute(select(BoardCard).where(BoardCard.board_id == board.id)))
                .scalars()
                .all()
            )
            self.assertEqual(len(cards), 0)

    async def test_create_card_commits_before_delete_column_causes_conflict(self) -> None:
        """When create_card starts and locks the column with FOR KEY SHARE, concurrent delete_column
        must wait. Once create commits, delete_column sees the card and returns 409 Conflict."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        target_column_id = columns[1].id

        create_flushed = asyncio.Event()
        resume_create = asyncio.Event()

        original_commit = AsyncSession.commit

        async def hooked_commit(session_self):
            create_flushed.set()
            await asyncio.wait_for(resume_create.wait(), timeout=5)
            return await original_commit(session_self)

        async def run_create():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.commit = lambda: hooked_commit(session)
            try:
                return await boards_api.create_card(
                    board_id=board.id,
                    request=CardCreateRequest(title="Winning Card", column_id=target_column_id),
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        create_task = asyncio.create_task(run_create())
        del_task = None
        try:
            await asyncio.wait_for(create_flushed.wait(), timeout=5)

            async def run_delete():
                async with self.session() as del_db:
                    await boards_api.delete_column(
                        board_id=board.id,
                        column_id=target_column_id,
                        move_cards_to_column_id=None,
                        db=del_db,
                        current_user=self.owner,
                    )

            del_task = asyncio.create_task(run_delete())
            await asyncio.sleep(0.05)
            # del_task is blocked waiting for create_card's FOR KEY SHARE lock on target_column_id
            self.assertFalse(del_task.done())

            resume_create.set()
            card = await asyncio.wait_for(create_task, timeout=5)

            with self.assertRaises(HTTPException) as ctx:
                await asyncio.wait_for(del_task, timeout=5)
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.detail, "Move or delete the cards in this column first")
        finally:
            resume_create.set()
            for t in (create_task, del_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

        async with self.session() as db:
            col = await db.get(BoardColumn, target_column_id)
            self.assertIsNotNone(col)
            persisted_card = await db.get(BoardCard, card.id)
            self.assertIsNotNone(persisted_card)
            assert persisted_card is not None
            self.assertEqual(persisted_card.column_id, target_column_id)

    async def test_concurrent_create_card_board_deleted_answers_board_not_found(self) -> None:
        """When a board is deleted concurrently during create_card (including post-commit refresh),
        create_card answers 404 (Board not found) rather than Column not found."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        target_column_id = columns[1].id

        create_committed = asyncio.Event()
        resume_create = asyncio.Event()

        original_refresh = AsyncSession.refresh

        async def hooked_refresh(session_self, instance, *args, **kwargs):
            if isinstance(instance, BoardCard):
                create_committed.set()
                await asyncio.wait_for(resume_create.wait(), timeout=5)
            return await original_refresh(session_self, instance, *args, **kwargs)

        async def run_create():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.refresh = lambda inst, *a, **kw: hooked_refresh(session, inst, *a, **kw)
            try:
                return await boards_api.create_card(
                    board_id=board.id,
                    request=CardCreateRequest(title="Doomed Card", column_id=target_column_id),
                    db=session,
                    current_user=self.owner,
                )
            finally:
                session.expunge_all()
                await session.close()

        create_task = asyncio.create_task(run_create())
        del_task = None
        try:
            await asyncio.wait_for(create_committed.wait(), timeout=5)

            async def run_delete_board():
                async with self.session() as db:
                    await boards_api.delete_board(board_id=board.id, db=db, current_user=self.owner)

            del_task = asyncio.create_task(run_delete_board())
            await asyncio.wait_for(del_task, timeout=5)

            resume_create.set()
            with self.assertRaises(HTTPException) as ctx:
                await asyncio.wait_for(create_task, timeout=5)
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertEqual(ctx.exception.detail, "Board not found")
        finally:
            resume_create.set()
            for t in (create_task, del_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

    async def test_concurrent_create_card_board_tool_session_usable(self) -> None:
        """Running create_board_task while delete_column holds its lock returns error without
        expiring the session user, so subsequent board tools in the same session succeed."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        target_column_id = columns[1].id

        delete_paused = asyncio.Event()
        resume_delete = asyncio.Event()

        original_execute = AsyncSession.execute

        async def hook_execute(session_self, stmt, *args, **kwargs):
            res = await original_execute(session_self, stmt, *args, **kwargs)
            sql = str(stmt)
            if "board_columns" in sql and "FOR UPDATE" in sql:
                params = getattr(stmt.compile(), "params", {})
                if target_column_id in params.values() or str(target_column_id) in sql:
                    delete_paused.set()
                    await asyncio.wait_for(resume_delete.wait(), timeout=5)
            return res

        async def run_delete():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.execute = lambda stmt, *a, **kw: hook_execute(session, stmt, *a, **kw)
            try:
                await boards_api.delete_column(
                    board_id=board.id,
                    column_id=target_column_id,
                    move_cards_to_column_id=None,
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        delete_task = asyncio.create_task(run_delete())
        tool_task = None
        session = self.session()
        try:
            user = (
                await session.execute(select(User).where(User.id == self.owner.id))
            ).scalar_one()

            await asyncio.wait_for(delete_paused.wait(), timeout=5)

            tool_task = asyncio.create_task(
                chat_boards.call_board_tool(
                    session,
                    user,
                    "create_board_task",
                    {
                        "board_id": str(board.id),
                        "title": "Task in deleted col",
                        "column_id": str(target_column_id),
                    },
                    BASE,
                )
            )
            await asyncio.sleep(0.05)
            # tool_task is blocked waiting for delete_column's FOR UPDATE lock
            self.assertFalse(tool_task.done())

            resume_delete.set()
            await asyncio.wait_for(delete_task, timeout=5)

            result = await asyncio.wait_for(tool_task, timeout=5)
            self.assertEqual(result.get("error"), "Column not found")

            next_result = await chat_boards.call_board_tool(
                session,
                user,
                "list_boards",
                {},
                BASE,
            )
            self.assertIn("boards", next_result)
        finally:
            resume_delete.set()
            for t in (delete_task, tool_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass
            await session.close()

    async def test_concurrent_move_card_board_tool_session_usable(self) -> None:
        """Running move_board_task while delete_column holds its lock returns error without
        expiring the session user, so subsequent board tools in the same session succeed."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Move Tool Task")
        target_column_id = columns[1].id

        delete_paused = asyncio.Event()
        resume_delete = asyncio.Event()

        original_execute = AsyncSession.execute

        async def hook_execute(session_self, stmt, *args, **kwargs):
            res = await original_execute(session_self, stmt, *args, **kwargs)
            sql = str(stmt)
            if "board_columns" in sql and "FOR UPDATE" in sql:
                params = getattr(stmt.compile(), "params", {})
                if target_column_id in params.values() or str(target_column_id) in sql:
                    delete_paused.set()
                    await asyncio.wait_for(resume_delete.wait(), timeout=5)
            return res

        async def run_delete():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.execute = lambda stmt, *a, **kw: hook_execute(session, stmt, *a, **kw)
            try:
                await boards_api.delete_column(
                    board_id=board.id,
                    column_id=target_column_id,
                    move_cards_to_column_id=None,
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        delete_task = asyncio.create_task(run_delete())
        tool_task = None
        session = self.session()
        try:
            user = (
                await session.execute(select(User).where(User.id == self.owner.id))
            ).scalar_one()

            await asyncio.wait_for(delete_paused.wait(), timeout=5)

            tool_task = asyncio.create_task(
                chat_boards.call_board_tool(
                    session,
                    user,
                    "move_board_task",
                    {
                        "board_id": str(board.id),
                        "card_id": str(card_id),
                        "to_column_id": str(target_column_id),
                    },
                    BASE,
                )
            )
            await asyncio.sleep(0.05)
            # tool_task is blocked waiting for delete_column's FOR UPDATE lock
            self.assertFalse(tool_task.done())

            resume_delete.set()
            await asyncio.wait_for(delete_task, timeout=5)

            result = await asyncio.wait_for(tool_task, timeout=5)
            self.assertEqual(result.get("error"), "Column not found")

            next_result = await chat_boards.call_board_tool(
                session,
                user,
                "list_boards",
                {},
                BASE,
            )
            self.assertIn("boards", next_result)
        finally:
            resume_delete.set()
            for t in (delete_task, tool_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass
            await session.close()

    async def test_move_card_when_card_deleted_right_after_move_commits_answers_404(self) -> None:
        """When a card is deleted immediately after move_card commits, enqueue_card_chain returns
        blocked and move_card re-locks the card FOR UPDATE, answering 404 rather than 500."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Volatile Card")
        target_column_id = columns[1].id

        original_commit = AsyncSession.commit
        first_commit_done = False

        async def hook_commit(session_self):
            nonlocal first_commit_done
            await original_commit(session_self)
            if not first_commit_done:
                first_commit_done = True
                async with self.session() as del_db:
                    c = await del_db.get(BoardCard, card_id)
                    if c is not None:
                        await del_db.delete(c)
                        await del_db.commit()

        session = AsyncSession(self.engine, expire_on_commit=False)
        session.commit = lambda: hook_commit(session)
        try:
            with self.assertRaises(HTTPException) as ctx:
                await boards_api.move_card(
                    board_id=board.id,
                    card_id=card_id,
                    request=CardMoveRequest(to_column_id=target_column_id),
                    db=session,
                    current_user=self.owner,
                )
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertEqual(ctx.exception.detail, "Card not found")
        finally:
            await session.close()

    async def test_move_card_re_reads_cached_card_with_populate_existing(self) -> None:
        """When a session has an old version of a card cached in identity map, _get_board_card
        with for_update=True uses populate_existing=True to refresh its attributes from the DB."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Cached Card")

        async with self.session() as session:
            card = await session.get(BoardCard, card_id)
            assert card is not None
            self.assertEqual(card.column_id, columns[0].id)

            async with self.session() as other_session:
                other_card = await other_session.get(BoardCard, card_id)
                assert other_card is not None
                other_card.column_id = columns[2].id
                await other_session.commit()

            reloaded_card = await boards_api._get_board_card(
                session, board, card_id, for_update=True
            )
            self.assertEqual(reloaded_card.column_id, columns[2].id)
            self.assertEqual(card.column_id, columns[2].id)

    async def test_concurrent_move_card_when_delete_board_locks_first_answers_404(self) -> None:
        """When delete_board locks the board FOR UPDATE first, concurrent move_card waits on
        the board FOR KEY SHARE lock, unblocks when delete commits, and answers 404 Board not found."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Target Card")
        target_column_id = columns[1].id

        delete_paused = asyncio.Event()
        resume_delete = asyncio.Event()

        original_execute = AsyncSession.execute

        async def hook_execute(session_self, stmt, *args, **kwargs):
            res = await original_execute(session_self, stmt, *args, **kwargs)
            sql = str(stmt)
            if "boards" in sql and "FOR UPDATE" in sql:
                params = getattr(stmt.compile(), "params", {})
                if board.id in params.values() or str(board.id) in sql:
                    delete_paused.set()
                    await asyncio.wait_for(resume_delete.wait(), timeout=5)
            return res

        async def run_delete():
            session = AsyncSession(self.engine, expire_on_commit=False)
            session.execute = lambda stmt, *a, **kw: hook_execute(session, stmt, *a, **kw)
            try:
                await boards_api.delete_board(
                    board_id=board.id,
                    db=session,
                    current_user=self.owner,
                )
            finally:
                await session.close()

        delete_task = asyncio.create_task(run_delete())
        move_task = None
        try:
            await asyncio.wait_for(delete_paused.wait(), timeout=5)

            async def run_move():
                async with self.session() as move_db:
                    return await boards_api.move_card(
                        board_id=board.id,
                        card_id=card_id,
                        request=CardMoveRequest(to_column_id=target_column_id),
                        db=move_db,
                        current_user=self.owner,
                    )

            move_task = asyncio.create_task(run_move())
            await asyncio.sleep(0.05)
            # move_task is blocked waiting for delete_board's FOR UPDATE lock on the board row
            self.assertFalse(move_task.done())

            resume_delete.set()
            await asyncio.wait_for(delete_task, timeout=5)

            with self.assertRaises(HTTPException) as ctx:
                await asyncio.wait_for(move_task, timeout=5)
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertEqual(ctx.exception.detail, "Board not found")
        finally:
            resume_delete.set()
            for t in (delete_task, move_task):
                if t and not t.done():
                    t.cancel()
                    try:
                        await t
                    except (asyncio.CancelledError, Exception):
                        pass

    async def test_concurrent_move_card_and_delete_board(self) -> None:
        """When move_card and delete_board run concurrently, both take the board row first
        so they serialize cleanly without deadlock: delete_board answers 204, and move_card
        answers 404 (Board not found) or succeeds."""
        for _ in range(5):
            board, columns = await make_board(self.engine, self.owner, auto_advance=False)
            card_id = await self.card_in(board.id, columns[0].id, "Race Card")
            target_column_id = columns[1].id

            async def run_delete():
                async with self.session() as del_db:
                    return await boards_api.delete_board(
                        board_id=board.id,
                        db=del_db,
                        current_user=self.owner,
                    )

            async def run_move():
                async with self.session() as move_db:
                    return await boards_api.move_card(
                        board_id=board.id,
                        card_id=card_id,
                        request=CardMoveRequest(to_column_id=target_column_id),
                        db=move_db,
                        current_user=self.owner,
                    )

            results = await asyncio.gather(run_delete(), run_move(), return_exceptions=True)
            del_res, move_res = results

            # delete_board must always succeed (returning None for 204 NO_CONTENT)
            if isinstance(del_res, Exception):
                raise del_res
            self.assertIsNone(del_res)

            # move_card must either succeed (BoardCardResponse) or return 404 "Board not found"
            if isinstance(move_res, Exception):
                self.assertIsInstance(move_res, HTTPException)
                self.assertEqual(move_res.status_code, 404)
                self.assertEqual(move_res.detail, "Board not found")
            else:
                self.assertEqual(move_res.id, card_id)

            async with self.session() as db:
                self.assertIsNone(await db.get(Board, board.id))

    async def test_failed_move_board_task_releases_card_lock_allowing_immediate_move(self) -> None:
        """When move_board_task fails on an unknown column inside an uncommitted chat session,
        call_board_tool rolls back the savepoint so the card does not stay locked FOR UPDATE.
        A move of the same card from another session succeeds immediately without waiting."""
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        card_id = await self.card_in(board.id, columns[0].id, "Target Card")
        unknown_column_id = uuid.uuid4()

        chat_session = self.session()
        try:
            user = (
                await chat_session.execute(select(User).where(User.id == self.owner.id))
            ).scalar_one()

            result = await chat_boards.call_board_tool(
                chat_session,
                user,
                "move_board_task",
                {
                    "board_id": str(board.id),
                    "card_id": str(card_id),
                    "to_column_id": str(unknown_column_id),
                },
                BASE,
            )
            self.assertEqual(result.get("error"), "Column not found")

            # The chat session is still open and uncommitted. Another session moves the same card.
            async with self.session() as other_session:
                moved = await asyncio.wait_for(
                    boards_api.move_card(
                        board_id=board.id,
                        card_id=card_id,
                        request=CardMoveRequest(to_column_id=columns[1].id),
                        db=other_session,
                        current_user=self.owner,
                    ),
                    timeout=1.0,
                )
                self.assertEqual(moved.column_id, columns[1].id)

            # The chat session remains in a valid state and can run subsequent board tools.
            list_res = await chat_boards.call_board_tool(
                chat_session,
                user,
                "list_boards",
                {},
                BASE,
            )
            self.assertIn("boards", list_res)
        finally:
            await chat_session.close()

    async def test_concurrent_delete_board_and_delete_column(self) -> None:
        """When delete_board and delete_column run concurrently, both take the board row first
        (delete_board FOR UPDATE, delete_column FOR KEY SHARE) so they serialize cleanly without deadlock."""
        for _ in range(5):
            board, columns = await make_board(self.engine, self.owner, auto_advance=False)
            target_column = columns[1]

            async def run_delete_board():
                async with self.session() as del_board_db:
                    return await boards_api.delete_board(
                        board_id=board.id,
                        db=del_board_db,
                        current_user=self.owner,
                    )

            async def run_delete_column():
                async with self.session() as del_col_db:
                    return await boards_api.delete_column(
                        board_id=board.id,
                        column_id=target_column.id,
                        move_cards_to_column_id=None,
                        db=del_col_db,
                        current_user=self.owner,
                    )

            results = await asyncio.gather(
                run_delete_board(), run_delete_column(), return_exceptions=True
            )
            del_board_res, del_col_res = results

            # delete_board must always succeed (returning None for 204 NO_CONTENT)
            if isinstance(del_board_res, Exception):
                raise del_board_res
            self.assertIsNone(del_board_res)

            # delete_column must either succeed (None for 204) or return 404 "Board not found"
            if isinstance(del_col_res, Exception):
                self.assertIsInstance(del_col_res, HTTPException)
                self.assertEqual(del_col_res.status_code, 404)
                self.assertEqual(del_col_res.detail, "Board not found")
            else:
                self.assertIsNone(del_col_res)

            async with self.session() as db:
                self.assertIsNone(await db.get(Board, board.id))

    async def test_concurrent_delete_board_and_auto_advance(self) -> None:
        """When delete_board and _auto_advance run concurrently, both take the board row first
        so they serialize cleanly without deadlock."""
        for _ in range(5):
            board, columns = await make_board(self.engine, self.owner, auto_advance=True)
            card_id = await self.card_in(board.id, columns[2].id, "Cascade Card")

            async def run_delete_board():
                async with self.session() as del_board_db:
                    return await boards_api.delete_board(
                        board_id=board.id,
                        db=del_board_db,
                        current_user=self.owner,
                    )

            async def run_auto_advance():
                await board_run_service._auto_advance(
                    card_id=card_id,
                    board_id=board.id,
                    from_column_id=columns[2].id,
                    actor_user_id=self.owner.id,
                    session_factory=self.session,
                )

            results = await asyncio.gather(
                run_delete_board(), run_auto_advance(), return_exceptions=True
            )
            del_board_res, auto_res = results

            # delete_board must always succeed (returning None for 204 NO_CONTENT)
            if isinstance(del_board_res, Exception):
                raise del_board_res
            self.assertIsNone(del_board_res)

            # _auto_advance never raises
            if isinstance(auto_res, Exception):
                raise auto_res

            async with self.session() as db:
                self.assertIsNone(await db.get(Board, board.id))


class RevisionTests(KanbanPgCase):
    async def revision(self, board_id: uuid.UUID) -> str:
        async with self.session() as db:
            response = await boards_api.get_board_revision(
                board_id=board_id, db=db, current_user=self.owner
            )
            return response.revision

    async def test_every_kind_of_change_moves_the_revision(self) -> None:
        board, columns = await make_board(self.engine, self.owner, auto_advance=False)
        first = await self.revision(board.id)
        self.assertEqual(await self.revision(board.id), first)
        seen = {first}

        card_id = await self.card_in(board.id, columns[0].id, "a")
        seen.add(await self.revision(board.id))
        async with self.session() as db:
            await boards_api.update_card(
                board_id=board.id,
                card_id=card_id,
                request=CardUpdateRequest(priority="high"),
                db=db,
                current_user=self.owner,
            )
        seen.add(await self.revision(board.id))
        async with self.session() as db:
            await boards_api.update_column(
                board_id=board.id,
                column_id=columns[1].id,
                request=ColumnUpdateRequest(name="Review"),
                db=db,
                current_user=self.owner,
            )
        seen.add(await self.revision(board.id))
        async with self.session() as db:
            await boards_api.delete_card(
                board_id=board.id, card_id=card_id, db=db, current_user=self.owner
            )
        seen.add(await self.revision(board.id))
        async with self.session() as db:
            await boards_api.update_board(
                board_id=board.id,
                request=BoardUpdateRequest(name="Legal 2"),
                db=db,
                current_user=self.owner,
            )
        seen.add(await self.revision(board.id))
        self.assertEqual(len(seen), 6)

    async def test_a_chain_change_moves_the_revision(self) -> None:
        board, columns = await make_board(self.engine, self.owner)
        async with self.session() as db:
            workflow = Workflow(name="Draft", owner_id=self.owner.id, nodes=[], edges=[])
            db.add(workflow)
            await db.commit()
        before = await self.revision(board.id)
        async with self.session() as db:
            await boards_api.update_column(
                board_id=board.id,
                column_id=columns[1].id,
                request=ColumnUpdateRequest(workflow_ids=[workflow.id]),
                db=db,
                current_user=self.owner,
            )
        self.assertNotEqual(await self.revision(board.id), before)

    async def test_outsider_cannot_read_the_revision(self) -> None:
        board, _ = await make_board(self.engine, self.owner)
        outsider = await make_user(self.engine, "outsider")
        self.users.append(outsider)
        async with self.session() as db:
            with self.assertRaises(HTTPException) as ctx:
                await boards_api.get_board_revision(board_id=board.id, db=db, current_user=outsider)
        self.assertEqual(ctx.exception.status_code, 404)
