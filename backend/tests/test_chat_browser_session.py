"""The browser session's process, its untrusted output, the frame file and the slots."""

import asyncio
import base64
import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from app.services.chat_browser import driver, frames, session
from app.services.chat_browser.script import driver_script
from app.services.chat_browser.session import (
    BrowserFrame,
    BrowserSession,
    BrowserStoppedError,
    BrowserUnavailableError,
    parse_frame,
)
from app.services.playwright_sandbox import PlaywrightSandboxUnavailableError

_JPEG = b"\xff\xd8\xff" + b"x" * 20
_POINTER = {"x": 10, "y": 20, "clicks": 1}

# Stands in for the driver: same lines on stdio, no browser.
_FAKE_DRIVER = """
import base64, json, sys, time
sys.stdin.readline()
def emit(message): print(json.dumps(message), flush=True)
print("a line that is not JSON", flush=True)
emit({"type": "ready"})
emit({"type": "frame", "number": 1, "url": "https://example.com", "pointer": {"x": 1, "y": 2,
      "clicks": 0}, "jpeg": base64.b64encode(b"\\xff\\xd8\\xffx").decode()})
for line in sys.stdin:
    command = json.loads(line)
    if command["action"] == "die": sys.exit(1)
    if command["action"] == "hang": time.sleep(60)
    emit({"type": "result", "id": command["id"], "ok": True, "echo": command})
"""


def _fake_session(**options: object) -> BrowserSession:
    return BrowserSession(send_form=False, deadline_seconds=30, **options)


class FakeDriverMixin:
    def setUp(self) -> None:
        for patcher in (
            patch.dict(os.environ, {"HEYM_PLAYWRIGHT_SANDBOX": "subprocess"}),
            patch.object(
                session,
                "opening_lines",
                lambda config: f"{json.dumps(_FAKE_DRIVER)}\n{json.dumps(config)}\n".encode(),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)


class SessionTests(FakeDriverMixin, IsolatedAsyncioTestCase):
    async def test_commands_get_their_answers_and_frames_reach_the_viewer(self) -> None:
        seen: list[BrowserFrame] = []
        async with _fake_session(on_frame=seen.append) as browser:
            answer = await browser.run("click", ref=3)
        self.assertEqual(answer["echo"], {"id": 1, "action": "click", "ref": 3})
        self.assertEqual([(frame.number, frame.x, frame.y) for frame in seen], [(1, 1, 2)])

    async def test_pictures_that_come_while_it_closes_do_not_break_the_run(self) -> None:
        """A page that keeps moving sends one a second, also in the moment the task is done."""
        closing = """
for number in (2, 3):
    emit({"type": "frame", "number": number, "url": "https://example.com", "pointer": {"x": 1,
          "y": 2, "clicks": 0}, "jpeg": base64.b64encode(b"\\xff\\xd8\\xffx").decode()})
    print("closing", file=sys.stderr, flush=True)
    time.sleep(0.1)
"""
        script = json.dumps(_FAKE_DRIVER + closing)
        with patch.object(session, "opening_lines", lambda _config: f"{script}\n{{}}\n".encode()):
            async with _fake_session() as browser:
                self.assertTrue((await browser.run("scroll"))["ok"])

    async def test_a_browser_that_dies_ends_the_run(self) -> None:
        async with _fake_session() as browser:
            with self.assertRaises(BrowserStoppedError):
                await browser.run("die")
            with self.assertRaises(BrowserStoppedError):
                await browser.run("click", ref=1)

    async def test_a_cancelled_turn_leaves_no_process(self) -> None:
        started: list[int] = []

        async def turn() -> None:
            async with _fake_session() as browser:
                assert browser._process is not None
                started.append(browser._process.pid)
                await browser.run("hang")

        task = asyncio.create_task(turn())
        while not started:
            await asyncio.sleep(0.02)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        with self.assertRaises(ProcessLookupError):
            os.kill(started[0], 0)

    async def test_no_backend_secret_reaches_the_child_process(self) -> None:
        with patch.dict(os.environ, {"SECRET_KEY": "do-not-leak"}):
            _argv, env = _fake_session()._command()
        self.assertNotIn("SECRET_KEY", env)


class SandboxTests(IsolatedAsyncioTestCase):
    async def test_a_missing_sandbox_fails_closed(self) -> None:
        with (
            patch.dict(os.environ, {"HEYM_PLAYWRIGHT_SANDBOX": "auto"}),
            patch.object(
                session.playwright_sandbox,
                "require_image",
                side_effect=PlaywrightSandboxUnavailableError("no docker"),
            ),
            patch.object(asyncio, "create_subprocess_exec") as spawn,
        ):
            with self.assertRaises(BrowserUnavailableError):
                await _fake_session().__aenter__()
        spawn.assert_not_called()

    def test_the_container_keeps_the_playwright_hardening(self) -> None:
        with (
            patch.dict(os.environ, {"HEYM_PLAYWRIGHT_SANDBOX": "docker"}),
            patch.object(session.playwright_sandbox, "require_image", return_value="heym:test"),
            patch.object(session, "get_sandbox_manager") as manager,
        ):
            manager.return_value.process_command.return_value.env = {}
            _fake_session()._command()
        spec = manager.return_value.process_command.call_args.args[0]
        self.assertTrue(spec.cap_drop_all)
        self.assertTrue(spec.no_new_privileges)
        self.assertEqual(spec.workspace_mounts, ())
        self.assertNotIn("SECRET", " ".join(spec.env))

    def test_the_sandbox_script_is_complete_python(self) -> None:
        compile(driver_script(), "driver", "exec")


class ParseFrameTests(TestCase):
    def test_values_from_the_sandbox_are_clamped(self) -> None:
        frame = parse_frame(
            {
                "number": 4,
                "url": "u" * 900,
                "pointer": {"x": 99_999, "y": -5, "clicks": "2"},
                "jpeg": base64.b64encode(_JPEG).decode(),
            }
        )
        assert frame is not None
        self.assertEqual((frame.x, frame.y, frame.clicks), (1280, 0, 2))
        self.assertEqual(len(frame.url), 300)
        self.assertEqual(frame.jpeg, _JPEG)

    def test_a_download_tells_another_site_only_where_it_came_from(self) -> None:
        page = "https://shop.example/list?token=abc#top"
        for target, expected in (
            ("https://shop.example/a.pdf", "https://shop.example/list?token=abc"),
            ("https://cdn.example/a.pdf", "https://shop.example/"),
            ("http://shop.example/a.pdf", None),
        ):
            with self.subTest(target=target):
                self.assertEqual(driver.referer(page, target).get("Referer"), expected)
        self.assertEqual(driver.referer("about:blank", "https://cdn.example/a.pdf"), {})

    def test_what_is_not_a_small_jpeg_is_dropped(self) -> None:
        html = base64.b64encode(b"<script>alert(1)</script>").decode()
        for jpeg in (html, "not base64!", 7, "A" * (2 * 1024 * 1024)):
            with self.subTest(jpeg=str(jpeg)[:20]):
                self.assertIsNone(parse_frame({"number": 1, "pointer": _POINTER, "jpeg": jpeg}))
        self.assertIsNone(parse_frame({"number": 1, "pointer": None}))


class FrameFileTests(TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = patch("app.services.file_sandbox.workspace.sandbox_root", return_value=self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_only_the_newest_picture_exists_and_goes_with_the_run(self) -> None:
        conversation, run = uuid.uuid4(), uuid.uuid4()
        picture = frames.FrameFile(conversation, run)
        picture.write(_JPEG)
        picture.write(_JPEG + b"2")
        self.assertEqual(frames.read_frame(conversation, run), _JPEG + b"2")
        self.assertIsNone(frames.read_frame(uuid.uuid4(), run))
        picture.delete()
        self.assertIsNone(frames.read_frame(conversation, run))
        self.assertEqual(list((self.root / "browser" / "frames").iterdir()), [])

    def test_pictures_of_a_dead_process_are_swept(self) -> None:
        conversation, run = uuid.uuid4(), uuid.uuid4()
        frames.FrameFile(conversation, run).write(_JPEG)
        frames.sweep_stale_frames()
        self.assertIsNotNone(frames.read_frame(conversation, run))
        frames.sweep_stale_frames(now=time.time() + 3_600)
        self.assertIsNone(frames.read_frame(conversation, run))

    def test_slots_limit_the_browsers_and_come_back(self) -> None:
        with patch.dict(os.environ, {"HEYM_CHAT_BROWSER_MAX_SESSIONS": "2"}):
            with frames.session_slot() as one, frames.session_slot() as two:
                with frames.session_slot() as three:
                    self.assertEqual((one, two, three), (True, True, False))
            with frames.session_slot() as again:
                self.assertTrue(again)
        for raw, limit in (("", 4), ("nope", 4), ("0", 1)):
            with patch.dict(os.environ, {"HEYM_CHAT_BROWSER_MAX_SESSIONS": raw}):
                self.assertEqual(frames.max_sessions(), limit)
