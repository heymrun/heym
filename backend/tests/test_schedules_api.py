import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from app.api.schedules import _get_schedule_events, fetch_schedule_events_for_user
from app.models.schemas import ScheduleEvent
from app.services.schedule_events import cron_occurrences


class _WorkflowQueryResult:
    """Minimal async execute() result: result.scalars().all()."""

    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def scalars(self) -> "_WorkflowQueryResult":
        return self

    def all(self) -> list[object]:
        return self._rows


def _make_workflow(nodes: list[dict], name: str = "Test WF") -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), name=name, nodes=nodes)


def _cron_node(expr: str, active: bool = True) -> dict:
    return {
        "type": "cron",
        "id": str(uuid.uuid4()),
        "data": {"cronExpression": expr, "active": active},
    }


class TestGetScheduleEvents(unittest.IsolatedAsyncioTestCase):
    async def test_active_cron_returns_occurrences(self) -> None:
        start = datetime(2026, 4, 17, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 4, 17, 23, 59, 59, tzinfo=timezone.utc)
        workflows = [_make_workflow([_cron_node("0 * * * *")])]
        events = await _get_schedule_events(workflows, start, end)
        self.assertEqual(len(events), 24)  # hours 00:00..23:00 inclusive (start boundary included)
        self.assertIsInstance(events[0], ScheduleEvent)

    async def test_naive_range_uses_configured_timezone(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        workflows = [_make_workflow([_cron_node("0 3 * * *")])]
        events = cron_occurrences(
            workflows, datetime(2026, 10, 20, 0, 0), datetime(2026, 10, 21, 0, 0), tz
        )
        self.assertEqual(events[0].scheduled_at, datetime(2026, 10, 19, 18, 0, tzinfo=timezone.utc))

    async def test_the_repeated_hour_lists_what_the_scheduler_runs(self) -> None:
        # 2026-10-25 in Berlin: 02:00-03:00 happens twice. The scheduler runs a fixed-time job
        # once, at the first 02:30, and keeps wildcard-hour jobs in real time.
        tz = ZoneInfo("Europe/Berlin")
        start = datetime(2026, 10, 24, 22, 0, tzinfo=timezone.utc)
        end = datetime(2026, 10, 25, 4, 0, tzinfo=timezone.utc)

        def utc_times(expr: str) -> list[str]:
            events = cron_occurrences([_make_workflow([_cron_node(expr)])], start, end, tz)
            return [event.scheduled_at.strftime("%H:%M") for event in events]

        self.assertEqual(utc_times("30 2 * * *"), ["00:30"])
        self.assertEqual(utc_times("0 2 * * *"), ["00:00"])
        self.assertEqual(
            utc_times("30 * * * *"), ["22:30", "23:30", "00:30", "01:30", "02:30", "03:30"]
        )
        self.assertEqual(utc_times("*/30 2 * * *"), ["00:00", "00:30", "01:00", "01:30"])

    async def test_dst_fall_back_and_spring_forward_bounds(self) -> None:
        tz = ZoneInfo("America/New_York")
        wf = _make_workflow([_cron_node("*/15 * * * *")])

        fall_back = cron_occurrences(
            [wf],
            datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc),
            datetime(2026, 11, 1, 6, 15, tzinfo=timezone.utc),
            tz,
        )
        self.assertEqual(
            [event.scheduled_at for event in fall_back],
            [
                datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc),
                datetime(2026, 11, 1, 5, 45, tzinfo=timezone.utc),
                datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc),
                datetime(2026, 11, 1, 6, 15, tzinfo=timezone.utc),
            ],
        )

        spring_forward = cron_occurrences(
            [wf],
            datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc),
            datetime(2026, 3, 8, 7, 45, tzinfo=timezone.utc),
            tz,
        )
        self.assertEqual(
            [event.scheduled_at for event in spring_forward],
            [
                datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc),
                datetime(2026, 3, 8, 7, 15, tzinfo=timezone.utc),
                datetime(2026, 3, 8, 7, 30, tzinfo=timezone.utc),
                datetime(2026, 3, 8, 7, 45, tzinfo=timezone.utc),
            ],
        )

    async def test_inactive_cron_filtered_out(self) -> None:
        start = datetime(2026, 4, 17, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 4, 17, 23, 59, 59, tzinfo=timezone.utc)
        workflows = [_make_workflow([_cron_node("0 * * * *", active=False)])]
        events = await _get_schedule_events(workflows, start, end)
        self.assertEqual(len(events), 0)

    async def test_no_cron_node_filtered_out(self) -> None:
        start = datetime(2026, 4, 17, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 4, 17, 23, 59, 59, tzinfo=timezone.utc)
        workflows = [_make_workflow([{"type": "llm", "id": "n1", "data": {}}])]
        events = await _get_schedule_events(workflows, start, end)
        self.assertEqual(len(events), 0)

    async def test_multiple_workflows_merged(self) -> None:
        start = datetime(2026, 4, 17, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 4, 17, 23, 59, 59, tzinfo=timezone.utc)
        workflows = [
            _make_workflow([_cron_node("0 6 * * *")], name="Morning"),
            _make_workflow([_cron_node("0 18 * * *")], name="Evening"),
        ]
        events = await _get_schedule_events(workflows, start, end)
        names = {e.workflow_name for e in events}
        self.assertEqual(names, {"Morning", "Evening"})
        self.assertEqual(len(events), 2)

    async def test_hourly_cron_day_range_returns_correct_count(self) -> None:
        # start=00:00, end=23:59:59 → hits at 00:00 .. 23:00 = 24 hits (start boundary included)
        start = datetime(2026, 4, 17, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 4, 17, 23, 59, 59, tzinfo=timezone.utc)
        workflows = [_make_workflow([_cron_node("0 * * * *")])]
        events = await _get_schedule_events(workflows, start, end)
        self.assertEqual(len(events), 24)

    async def test_weekly_cron_week_range(self) -> None:
        # "0 9 * * 1" = every Monday at 09:00
        # 2026-04-20 is a Monday
        start = datetime(2026, 4, 17, 0, 0, 0, tzinfo=timezone.utc)  # Friday
        end = datetime(2026, 4, 24, 0, 0, 0, tzinfo=timezone.utc)  # next Friday
        workflows = [_make_workflow([_cron_node("0 9 * * 1")])]
        events = await _get_schedule_events(workflows, start, end)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].scheduled_at.weekday(), 0)  # Monday


class TestFetchScheduleEventsForUser(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_end_before_start(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        db = AsyncMock()
        start = datetime(2026, 4, 20, tzinfo=timezone.utc)
        end = datetime(2026, 4, 19, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            await fetch_schedule_events_for_user(db, user, start, end, True)

    async def test_rejects_span_over_62_days(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        db = AsyncMock()
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        end = datetime(2026, 4, 1, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            await fetch_schedule_events_for_user(db, user, start, end, True)

    async def test_mixed_naive_and_aware_bounds(self) -> None:
        db = AsyncMock()
        db.execute = AsyncMock(return_value=_WorkflowQueryResult(rows=[]))
        user = MagicMock()
        user.id = uuid.uuid4()
        start = datetime(2026, 4, 17, 0, 0, 0)
        end = datetime(2026, 4, 18, 0, 0, 0, tzinfo=timezone.utc)
        resp = await fetch_schedule_events_for_user(db, user, start, end, include_shared=False)
        self.assertEqual(resp.total, 0)

    async def test_exact_62_days_across_dst_in_configured_timezone(self) -> None:
        db = AsyncMock()
        db.execute = AsyncMock(return_value=_WorkflowQueryResult(rows=[]))
        user = MagicMock()
        user.id = uuid.uuid4()
        start = datetime(2026, 3, 1, tzinfo=timezone.utc)
        end = datetime(2026, 5, 2, tzinfo=timezone.utc)
        with patch(
            "app.api.schedules.get_configured_timezone", return_value=ZoneInfo("Europe/Berlin")
        ):
            resp = await fetch_schedule_events_for_user(db, user, start, end, include_shared=False)
        self.assertEqual(resp.total, 0)

    async def test_rejects_partial_day_over_62_days(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        db = AsyncMock()
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        end = start + timedelta(days=62, hours=1)
        with self.assertRaises(ValueError):
            await fetch_schedule_events_for_user(db, user, start, end, True)

    async def test_returns_events_for_mock_workflow(self) -> None:
        wf = MagicMock()
        wf.id = uuid.uuid4()
        wf.name = "Cron WF"
        wf.description = None
        wf.nodes = [_cron_node("0 6 * * *")]
        db = AsyncMock()
        db.execute = AsyncMock(return_value=_WorkflowQueryResult(rows=[wf]))
        user = MagicMock()
        user.id = uuid.uuid4()
        start = datetime(2026, 4, 17, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 4, 17, 23, 59, 59, tzinfo=timezone.utc)
        resp = await fetch_schedule_events_for_user(db, user, start, end, include_shared=False)
        self.assertEqual(resp.total, 1)
        self.assertEqual(len(resp.events), 1)
        self.assertEqual(resp.events[0].workflow_name, "Cron WF")

    async def test_execute_not_called_when_range_invalid(self) -> None:
        user = MagicMock()
        user.id = uuid.uuid4()
        db = AsyncMock()
        start = datetime(2026, 4, 20, tzinfo=timezone.utc)
        end = start - timedelta(seconds=1)
        with self.assertRaises(ValueError):
            await fetch_schedule_events_for_user(db, user, start, end, True)
        db.execute.assert_not_called()

    async def test_dst_fall_back_ordering(self) -> None:
        tz = ZoneInfo("America/New_York")
        wf = _make_workflow([_cron_node("*/15 * * * *")])
        db = AsyncMock()
        db.execute = AsyncMock(return_value=_WorkflowQueryResult(rows=[wf]))
        user = MagicMock()
        user.id = uuid.uuid4()
        start = datetime.fromisoformat("2026-11-01T01:30:00-04:00")
        end = datetime.fromisoformat("2026-11-01T01:15:00-05:00")
        with patch("app.api.schedules.get_configured_timezone", return_value=tz):
            resp = await fetch_schedule_events_for_user(db, user, start, end, include_shared=False)
            self.assertEqual(
                [event.scheduled_at for event in resp.events],
                [
                    datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc),
                    datetime(2026, 11, 1, 5, 45, tzinfo=timezone.utc),
                    datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc),
                    datetime(2026, 11, 1, 6, 15, tzinfo=timezone.utc),
                ],
            )
            with self.assertRaises(ValueError):
                await fetch_schedule_events_for_user(db, user, end, start, include_shared=False)


if __name__ == "__main__":
    unittest.main()
