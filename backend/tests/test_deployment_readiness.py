"""Readiness is bounded and does not change the process health check."""

import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient

from app import main


class ReadinessTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.enterContext(patch.object(main, "_readiness_result", (0.0, False)))
        self.enterContext(patch.object(main, "_readiness_lock", asyncio.Lock()))
        self.factory = self.enterContext(patch.object(main, "async_session_maker"))
        self.execute = AsyncMock()
        self.factory.return_value.__aenter__.return_value = MagicMock(execute=self.execute)
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=main.app), base_url="http://localhost")
        )

    async def test_health_does_not_contact_postgres(self) -> None:
        response = await self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "healthy")
        self.factory.assert_not_called()

    async def test_simultaneous_requests_share_one_probe(self) -> None:
        async def query(*args):
            await asyncio.sleep(0.01)

        self.execute.side_effect = query
        responses = await asyncio.gather(
            *(self.client.get("/api/health?check=ready") for _ in range(10))
        )
        self.assertEqual([r.status_code for r in responses], [200] * 10)
        self.assertEqual(responses[0].headers["cache-control"], "no-store")
        self.execute.assert_awaited_once()

    async def test_failure_is_sanitized_and_rechecked_after_expiry(self) -> None:
        self.execute.side_effect = [OSError("private connection details"), None]
        for _ in range(2):
            response = await self.client.get("/api/health?check=ready")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json(), {"status": "unavailable"})
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.execute.assert_awaited_once()
        main._readiness_result = (0.0, False)
        result = await self.client.get("/api/health?check=ready")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.execute.await_count, 2)

    async def test_stalled_query_times_out(self) -> None:
        async def stall(*args):
            await asyncio.Event().wait()

        self.execute.side_effect = stall
        async with asyncio.timeout(4):
            response = await self.client.get("/api/health?check=ready")
        self.assertEqual(response.status_code, 503)
