"""AI requests behind a heartbeat stream, run once per Idempotency-Key across processes."""

import asyncio
import json
import unittest
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi import FastAPI, HTTPException
from sqlalchemy import func, select
from starlette.datastructures import Headers

from app.api import agent_memory as agent_memory_api
from app.api import chats as chats_api
from app.api.deps import get_current_user
from app.db.models import CredentialType, DashboardChatQuickPrompts, StreamedOperation, User
from app.db.session import get_db
from app.models.agent_memory_schemas import MemoryAiInsertResponse, MemoryGraphResponse
from app.services import result_stream, streamed_operations
from app.services.streamed_operations import (
    AI_FAILED,
    KEY_REUSED,
    STOPPED,
    request_fingerprint,
    run_ai_operation,
)
from tests.isolated_postgres import create_isolated_database
from tests.route_requests import json_request

SSE = "text/event-stream"
BODY = b'{"text": "Ada works for Acme."}'


def _stream_request(key: str | None = None, body: bytes = BODY) -> Any:
    headers = {"accept": SSE}
    if key is not None:
        headers["idempotency-key"] = key
    return SimpleNamespace(
        headers=Headers(headers),
        method="POST",
        url=SimpleNamespace(path="/api/ai/thing", query=""),
        body=AsyncMock(return_value=body),
    )


async def _until_event(events: AsyncIterator[str]) -> tuple[int, dict[str, Any]]:
    """The heartbeats sent before the final event, and that event."""
    beats = 0
    async for frame in events:
        if frame == result_stream.HEARTBEAT:
            beats += 1
            continue
        return beats, json.loads(frame.removeprefix("data: "))
    raise AssertionError("The stream ended without a final event")


class _Session:
    def __init__(self, user: Any) -> None:
        self.get = AsyncMock(return_value=user)
        self.commit = AsyncMock()

    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _Sessions:
    """Stands in for async_session_maker and keeps the sessions it opened."""

    def __init__(self, user: Any) -> None:
        self.user = user
        self.opened: list[_Session] = []

    def __call__(self) -> _Session:
        session = _Session(self.user)
        self.opened.append(session)
        return session


class RunAiOperationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.user = SimpleNamespace(id=uuid.uuid4())
        self.session_user = SimpleNamespace(id=self.user.id)
        self.sessions = _Sessions(self.session_user)
        sessions = patch.object(streamed_operations, "async_session_maker", self.sessions)
        sessions.start()
        self.addCleanup(sessions.stop)
        beat = patch.object(result_stream, "HEARTBEAT_SECONDS", 0.001)
        beat.start()
        self.addCleanup(beat.stop)
        self.db = AsyncMock()

    async def test_json_clients_get_the_answer_from_the_request_session(self) -> None:
        operation = AsyncMock(return_value={"instructions": "Be brief."})
        result = await run_ai_operation(json_request(), self.db, self.user, operation)
        self.assertEqual(result, {"instructions": "Be brief."})
        operation.assert_awaited_once_with(self.db, self.user)
        self.db.commit.assert_not_awaited()
        self.assertEqual(self.sessions.opened, [])

    async def test_a_long_run_sends_heartbeats_then_its_committed_result(self) -> None:
        release = asyncio.Event()
        seen: dict[str, Any] = {}

        async def operation(session: Any, user: Any) -> dict[str, str]:
            seen.update(session=session, user=user)
            await release.wait()
            return {"instructions": "Be brief."}

        response = await run_ai_operation(_stream_request(), self.db, self.user, operation)
        self.assertEqual(response.media_type, SSE)
        self.assertEqual(response.headers["x-accel-buffering"], "no")
        self.assertIn("no-transform", response.headers["cache-control"])
        events = response.body_iterator
        for _ in range(3):
            self.assertEqual(await anext(events), result_stream.HEARTBEAT)
        # The request's connection is released, and the run has a session of its own.
        self.db.commit.assert_awaited_once()
        session = self.sessions.opened[0]
        self.assertIs(seen["session"], session)
        self.assertIs(seen["user"], self.session_user)
        session.commit.assert_not_awaited()
        release.set()
        _, event = await _until_event(events)
        self.assertEqual(event, {"type": "result", "result": {"instructions": "Be brief."}})
        session.commit.assert_awaited_once()

    async def test_refusals_and_failures_end_the_stream_with_an_error(self) -> None:
        async def refuse(_session: Any, _user: Any) -> None:
            raise HTTPException(404, "Workflow not found")

        async def fail(_session: Any, _user: Any) -> None:
            raise RuntimeError("sk-private-key")

        for operation, expected in [
            (refuse, {"type": "error", "status": 404, "detail": "Workflow not found"}),
            (fail, {"type": "error", "status": 500, "detail": AI_FAILED}),
        ]:
            with (
                self.subTest(status=expected["status"]),
                patch.object(result_stream.logger, "exception"),
            ):
                response = await run_ai_operation(_stream_request(), self.db, self.user, operation)
                frames = [frame async for frame in response.body_iterator]
                self.assertEqual(json.loads(frames[-1].removeprefix("data: ")), expected)
                self.assertNotIn("sk-private-key", "".join(frames))
                self.sessions.opened[-1].commit.assert_not_awaited()

    async def test_a_dropped_connection_does_not_stop_the_run_or_its_commit(self) -> None:
        release = asyncio.Event()

        async def operation(_session: Any, _user: Any) -> dict[str, int]:
            await release.wait()
            return {"entities_applied": 2}

        response = await run_ai_operation(_stream_request(), self.db, self.user, operation)
        events = response.body_iterator
        await anext(events)
        running = set(result_stream._RUNNING)
        await events.aclose()
        release.set()
        results = await asyncio.wait_for(asyncio.gather(*running), 1)
        self.assertEqual(results[0]["result"], {"entities_applied": 2})
        self.sessions.opened[0].commit.assert_awaited_once()

    async def test_a_malformed_idempotency_key_is_refused_before_anything_runs(self) -> None:
        operation = AsyncMock()
        for key in ["short", "x" * 129, "has space here", "slash/in/key"]:
            with self.subTest(key=key), self.assertRaises(HTTPException) as raised:
                await run_ai_operation(_stream_request(key), self.db, self.user, operation)
            self.assertEqual(raised.exception.status_code, 400)
        operation.assert_not_awaited()
        self.db.commit.assert_not_awaited()

    def test_the_fingerprint_covers_method_path_query_and_body(self) -> None:
        base = request_fingerprint("POST", "/api/a", "", b"{}")
        self.assertEqual(base, request_fingerprint("POST", "/api/a", "", b"{}"))
        for other in [
            request_fingerprint("PUT", "/api/a", "", b"{}"),
            request_fingerprint("POST", "/api/b", "", b"{}"),
            request_fingerprint("POST", "/api/a", "x=1", b"{}"),
            request_fingerprint("POST", "/api/a", "", b'{"a":1}'),
            request_fingerprint("POST", "/api/a{}", "", b""),
        ]:
            self.assertNotEqual(base, other)


class IdempotentStreamPostgresTests(unittest.IsolatedAsyncioTestCase):
    """Retries with the same key, against a real database as separate processes see it."""

    async def asyncSetUp(self) -> None:
        self.database = await create_isolated_database(self)
        self.addAsyncCleanup(self.database.drop)
        for target, name, value in [
            (streamed_operations, "async_session_maker", self.database.sessions),
            (streamed_operations, "POLL_SECONDS", 0.01),
            (result_stream, "HEARTBEAT_SECONDS", 0.02),
        ]:
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        async with self.database.sessions() as session:
            user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", name="Ada")
            session.add(user)
            await session.commit()
        self.user = SimpleNamespace(id=user.id)
        self.runs = 0
        self.release = asyncio.Event()

    async def _save_once(self, session: Any, user: Any) -> dict[str, str]:
        self.runs += 1
        await self.release.wait()
        session.add(DashboardChatQuickPrompts(user_id=user.id, prompts=["saved"]))
        await session.flush()
        return {"saved": "once"}

    async def _send(
        self, key: str, body: bytes = BODY, operation: Any = None
    ) -> AsyncIterator[str]:
        response = await run_ai_operation(
            _stream_request(key, body), AsyncMock(), self.user, operation or self._save_once
        )
        return response.body_iterator

    async def _count(self, model: Any) -> int:
        async with self.database.sessions() as session:
            return int((await session.execute(select(func.count()).select_from(model))).scalar())

    async def _row(self, key: str) -> StreamedOperation:
        async with self.database.sessions() as session:
            found = await session.execute(
                select(StreamedOperation).where(StreamedOperation.idempotency_key == key)
            )
            return found.scalar_one()

    async def test_a_copy_sent_while_the_first_runs_waits_for_it(self) -> None:
        first = await self._send("retry-key-1")
        self.assertEqual(await anext(first), result_stream.HEARTBEAT)
        second = await self._send("retry-key-1")
        self.assertEqual(await anext(second), result_stream.HEARTBEAT)
        followed = asyncio.ensure_future(_until_event(second))
        await asyncio.sleep(0.1)
        self.assertFalse(followed.done())
        self.release.set()
        _, first_event = await asyncio.wait_for(_until_event(first), 5)
        beats, second_event = await asyncio.wait_for(followed, 5)

        self.assertEqual(first_event, {"type": "result", "result": {"saved": "once"}})
        self.assertEqual(second_event, first_event)
        self.assertGreaterEqual(beats, 1)
        self.assertEqual(self.runs, 1)
        self.assertEqual(await self._count(DashboardChatQuickPrompts), 1)
        row = await self._row("retry-key-1")
        self.assertEqual((row.status, row.result), ("done", first_event))

    async def test_a_dropped_connection_still_saves_and_the_retry_gets_that_answer(self) -> None:
        first = await self._send("retry-key-2")
        await anext(first)
        running = set(result_stream._RUNNING)
        await first.aclose()
        self.release.set()
        await asyncio.wait_for(asyncio.gather(*running), 5)
        self.assertEqual(await self._count(DashboardChatQuickPrompts), 1)

        beats, event = await asyncio.wait_for(_until_event(await self._send("retry-key-2")), 5)
        self.assertEqual(event, {"type": "result", "result": {"saved": "once"}})
        self.assertEqual(beats, 1)
        self.assertEqual(self.runs, 1)
        self.assertEqual(await self._count(DashboardChatQuickPrompts), 1)

    async def test_an_error_is_the_answer_for_its_copies_too(self) -> None:
        async def refuse(_session: Any, _user: Any) -> None:
            self.runs += 1
            raise HTTPException(422, "The model proposed no widgets.")

        expected = {"type": "error", "status": 422, "detail": "The model proposed no widgets."}
        for _ in range(2):
            _, event = await _until_event(await self._send("retry-key-3", operation=refuse))
            self.assertEqual(event, expected)
        self.assertEqual(self.runs, 1)

    async def test_a_key_reused_for_another_request_is_refused(self) -> None:
        self.release.set()
        await _until_event(await self._send("retry-key-4"))
        with self.assertRaises(HTTPException) as raised:
            await self._send("retry-key-4", body=b'{"text": "Something else."}')
        self.assertEqual((raised.exception.status_code, raised.exception.detail), (409, KEY_REUSED))
        self.assertEqual(self.runs, 1)

    async def test_a_run_that_stopped_heartbeating_fails_its_copies(self) -> None:
        async with self.database.sessions() as session:
            session.add(
                StreamedOperation(
                    user_id=self.user.id,
                    idempotency_key="retry-key-5",
                    fingerprint=request_fingerprint("POST", "/api/ai/thing", "", BODY),
                    status="running",
                    heartbeat_at=func.now() - timedelta(minutes=2),
                )
            )
            await session.commit()
        _, event = await asyncio.wait_for(_until_event(await self._send("retry-key-5")), 5)
        self.assertEqual(event, {"type": "error", "status": 503, "detail": STOPPED})
        self.assertEqual(self.runs, 0)

    async def test_a_long_run_moves_its_heartbeat_and_old_rows_are_removed(self) -> None:
        async with self.database.sessions() as session:
            session.add(
                StreamedOperation(
                    user_id=self.user.id,
                    idempotency_key="an-old-key",
                    fingerprint="0" * 64,
                    status="done",
                    result={"type": "result", "result": {}},
                    heartbeat_at=func.now() - timedelta(hours=2),
                )
            )
            await session.commit()
        events = await self._send("retry-key-6")
        await anext(events)
        started = (await self._row("retry-key-6")).heartbeat_at
        await asyncio.sleep(0.15)
        self.assertGreater((await self._row("retry-key-6")).heartbeat_at, started)
        self.release.set()
        await _until_event(events)
        async with self.database.sessions() as session:
            keys = (await session.execute(select(StreamedOperation.idempotency_key))).scalars()
            self.assertEqual(list(keys), ["retry-key-6"])


class AiRouteStreamTests(unittest.IsolatedAsyncioTestCase):
    """The two routes Work's Spaces and memory dialog depend on, through FastAPI."""

    async def asyncSetUp(self) -> None:
        self.user = SimpleNamespace(id=uuid.uuid4())
        self.db = AsyncMock()
        app = FastAPI()
        app.include_router(chats_api.router, prefix="/api/chats")
        app.include_router(agent_memory_api.router, prefix="/api/workflows")
        app.dependency_overrides[get_current_user] = lambda: self.user
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://h")
        self.addAsyncCleanup(self.client.aclose)
        self.sessions = _Sessions(self.user)
        for target, name, value in [
            (streamed_operations, "async_session_maker", self.sessions),
            (result_stream, "HEARTBEAT_SECONDS", 0.01),
        ]:
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _events(self, response: httpx.Response) -> tuple[int, dict[str, Any]]:
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith(SSE))
        self.assertEqual(response.headers["x-accel-buffering"], "no")
        frames = response.text.split("\n\n")[:-1]
        data = [json.loads(frame.removeprefix("data: ")) for frame in frames if frame[0] != ":"]
        self.assertEqual(len(data), 1)
        return sum(frame == ": heartbeat" for frame in frames), data[0]

    async def test_instructions_draft_streams_heartbeats_then_the_draft(self) -> None:
        trace_id = uuid.uuid4()

        async def slow_draft(*_args: Any) -> SimpleNamespace:
            await asyncio.sleep(0.1)
            return SimpleNamespace(instructions="Answer in one line.", trace_id=trace_id)

        body = {"credential_id": str(uuid.uuid4()), "model": "m", "title": "Sales"}
        credential = SimpleNamespace(type=CredentialType.openai)
        with (
            patch.object(
                chats_api, "get_accessible_credential", AsyncMock(return_value=credential)
            ),
            patch.object(chats_api, "draft_instructions", slow_draft),
        ):
            streamed = await self.client.post(
                "/api/chats/instructions/draft", json=body, headers={"Accept": SSE}
            )
            plain = await self.client.post("/api/chats/instructions/draft", json=body)

        beats, event = self._events(streamed)
        self.assertGreaterEqual(beats, 2)
        self.assertEqual(
            event,
            {
                "type": "result",
                "result": {"instructions": "Answer in one line.", "trace_id": str(trace_id)},
            },
        )
        self.assertEqual(plain.status_code, 200)
        self.assertEqual(plain.json(), event["result"])

    async def test_memory_ai_insert_streams_the_merged_graph_and_audits_once(self) -> None:
        workflow_id = uuid.uuid4()
        inserted = MemoryAiInsertResponse(
            graph=MemoryGraphResponse(nodes=[], edges=[]),
            entities_applied=2,
            relationships_applied=1,
        )
        audit = MagicMock()
        insert = AsyncMock(return_value=inserted)
        with (
            patch.object(agent_memory_api, "get_workflow_for_user", AsyncMock()),
            patch.object(agent_memory_api, "require_workflow_write", AsyncMock()),
            patch.object(agent_memory_api, "insert_memory_text", insert),
            patch.object(agent_memory_api, "audit", audit),
        ):
            response = await self.client.post(
                f"/api/workflows/{workflow_id}/nodes/agent-1/agent-memory/ai-insert",
                json={
                    "text": "Ada works for Acme.",
                    "credential_id": str(uuid.uuid4()),
                    "model": "m",
                },
                headers={"Accept": SSE},
            )

        _, event = self._events(response)
        self.assertEqual(event["result"]["entities_applied"], 2)
        session = self.sessions.opened[-1]
        self.assertIs(insert.await_args.args[0], session)
        session.commit.assert_awaited_once()
        audit.assert_called_once()

    async def test_memory_ai_insert_refusals_arrive_as_error_events(self) -> None:
        with patch.object(agent_memory_api, "get_workflow_for_user", AsyncMock(return_value=None)):
            response = await self.client.post(
                f"/api/workflows/{uuid.uuid4()}/nodes/agent-1/agent-memory/ai-insert",
                json={"text": "Ada", "credential_id": str(uuid.uuid4()), "model": "m"},
                headers={"Accept": SSE},
            )
        _, event = self._events(response)
        self.assertEqual(event, {"type": "error", "status": 404, "detail": "Workflow not found"})
