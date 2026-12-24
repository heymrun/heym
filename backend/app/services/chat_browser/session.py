"""One browser session in the Playwright sandbox, driven over stdin and stdout.

``HEYM_PLAYWRIGHT_SANDBOX`` decides where it runs, as for ``load_url``: a hardened container or
pod, or a child process with a scrubbed environment for native development. The session is an async
context manager, and leaving it always removes the sandbox, also when the turn is cancelled.

What the sandbox prints is untrusted: a page shares it with the driver. Frames must be small JPEGs
and pointer positions are clamped before anything else sees them.

A browser agent's cookies go in with the configuration on stdin. The driver reports them whenever
they change, so ``jar`` is current also when the run is stopped or the sandbox dies. What a page shows
of a session's hidden cookies is replaced here, before the model or the chat sees it. The same goes for
the secrets a user typed into the page themselves (``hide``).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import logging
import os
import signal
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from types import TracebackType
from typing import Any
from urllib.parse import quote, quote_plus

from app.config import settings
from app.services import playwright_sandbox
from app.services.chat_browser.cookies import secret_values
from app.services.chat_browser.driver import MAX_DOWNLOAD_BYTES, VIEWPORT
from app.services.chat_browser.script import BOOTSTRAP, opening_lines
from app.services.sandbox import get_sandbox_manager
from app.services.sandbox.errors import SandboxConfigError

logger = logging.getLogger(__name__)

START_SECONDS = 60.0
COMMAND_SECONDS = 60.0
# How long a closing browser may take to say which cookies it has.
_LAST_COOKIES_SECONDS = 4.0
HIDDEN = "[hidden]"
# Anything shorter, such as a card's check digits, is in every other text by chance.
_MIN_TYPED_SECRET_CHARS = 4
# Answers whose text is the bytes of a file.
_FILE_KEYS = frozenset({"file", "image"})
MAX_FRAME_BYTES = 1024 * 1024
# A screenshot or a downloaded file is one line of base64.
_MAX_LINE_BYTES = MAX_DOWNLOAD_BYTES * 4 // 3 + 1024 * 1024
_STDERR_TAIL = 4_000


class BrowserUnavailableError(RuntimeError):
    """No browser could be started on this instance."""


class BrowserStoppedError(RuntimeError):
    """The browser went away or stopped answering during the run."""


@dataclass(frozen=True)
class BrowserFrame:
    """What the browser shows now; ``jpeg`` is None when only the pointer moved."""

    number: int
    url: str
    x: int
    y: int
    clicks: int
    jpeg: bytes | None


def _clamped(value: Any, limit: int) -> int:
    try:
        return min(max(int(value), 0), limit)
    except (TypeError, ValueError, OverflowError):
        return 0


def parse_frame(message: dict[str, Any]) -> BrowserFrame | None:
    """A frame the sandbox sent, or None when it is not one."""
    pointer = message.get("pointer")
    if not isinstance(pointer, dict):
        return None
    jpeg: bytes | None = None
    encoded = message.get("jpeg")
    if encoded is not None:
        if not isinstance(encoded, str) or len(encoded) > MAX_FRAME_BYTES * 4 // 3 + 4:
            return None
        try:
            jpeg = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            return None
        if not jpeg.startswith(b"\xff\xd8\xff"):
            return None
    return BrowserFrame(
        number=_clamped(message.get("number"), 1_000_000),
        url=str(message.get("url") or "")[:300],
        x=_clamped(pointer.get("x"), VIEWPORT["width"]),
        y=_clamped(pointer.get("y"), VIEWPORT["height"]),
        clicks=_clamped(pointer.get("clicks"), 1_000_000),
        jpeg=jpeg,
    )


class BrowserSession:
    """A running browser; ``run`` sends it one command at a time."""

    def __init__(
        self,
        *,
        send_form: bool,
        deadline_seconds: float,
        on_frame: Callable[[BrowserFrame], None] | None = None,
        cookies: list[dict[str, Any]] | None = None,
    ) -> None:
        self._config = {
            "send_form": send_form,
            "allow_private": settings.http_allow_private_urls,
            "deadline_seconds": deadline_seconds,
            # Set for a browser agent only: the driver then reports the cookies it has.
            "cookies": cookies,
        }
        self._keeps_cookies = cookies is not None
        self._secrets = secret_values(cookies)
        # The browser's cookies as last reported, or None while it has not said.
        self.jar: list[Any] | None = None
        self._on_frame = on_frame
        self._process: asyncio.subprocess.Process | None = None
        self._sandbox_name: str | None = None
        self._reader: asyncio.Task[None] | None = None
        self._stderr: asyncio.Task[None] | None = None
        self._stderr_tail = b""
        self._ready: asyncio.Future[None] | None = None
        self._waiting: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._last_id = 0

    async def __aenter__(self) -> BrowserSession:
        try:
            await self._start()
        except BaseException:
            await asyncio.shield(self._stop())
            raise
        return self

    async def __aexit__(
        self,
        _type: type[BaseException] | None,
        _value: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        # Shielded: a second cancel must not leave the sandbox running.
        await asyncio.shield(self._close())

    async def _close(self) -> None:
        try:
            if self._keeps_cookies:
                with contextlib.suppress(TimeoutError, BrowserStoppedError):
                    await asyncio.wait_for(self.run("cookies"), _LAST_COOKIES_SECONDS)
        finally:
            await self._stop()

    def hide(self, typed: list[str]) -> None:
        """Keep secrets the user is about to type out of every answer from now on."""
        for secret in typed:
            if len(secret) >= _MIN_TYPED_SECRET_CHARS:
                self._secrets |= {secret, quote(secret, safe=""), quote_plus(secret)}

    async def run(self, action: str, **arguments: Any) -> dict[str, Any]:
        """Run one action and return the driver's answer."""
        process = self._process
        if process is None or process.stdin is None or self._reader is None or self._reader.done():
            raise BrowserStoppedError("The browser stopped.")
        self._last_id += 1
        number = self._last_id
        answer: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._waiting[number] = answer
        try:
            line = json.dumps({"id": number, "action": action, **arguments})
            process.stdin.write(f"{line}\n".encode())
            await process.stdin.drain()
            return self._without_secrets(await asyncio.wait_for(answer, COMMAND_SECONDS))
        except (TimeoutError, ConnectionError) as exc:
            raise BrowserStoppedError("The browser stopped answering.") from exc
        finally:
            self._waiting.pop(number, None)

    async def _start(self) -> None:
        argv, env = await asyncio.to_thread(self._command)
        self._process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            limit=_MAX_LINE_BYTES,
            start_new_session=os.name != "nt",
        )
        self._ready = asyncio.get_running_loop().create_future()
        self._reader = asyncio.create_task(self._read())
        self._stderr = asyncio.create_task(self._keep_stderr())
        assert self._process.stdin is not None
        try:
            self._process.stdin.write(opening_lines(self._config))
            await self._process.stdin.drain()
            await asyncio.wait_for(self._ready, START_SECONDS)
        except (TimeoutError, ConnectionError, BrowserStoppedError) as exc:
            tail = self._stderr_tail.decode("utf-8", errors="replace").strip()
            logger.warning("browse_web could not start a browser: %s", tail[-500:] or exc)
            raise BrowserUnavailableError("The browser could not be started.") from exc

    def _command(self) -> tuple[list[str], dict[str, str]]:
        """The process to spawn: the sandbox's client, or a child process in native development."""
        if playwright_sandbox.sandbox_mode() == "subprocess":
            return (
                [sys.executable, "-u", "-c", BOOTSTRAP],
                playwright_sandbox.scrubbed_subprocess_env(),
            )
        try:
            image = playwright_sandbox.require_image()
            name = f"heym-pw-{uuid.uuid4().hex}"
            spec = replace(
                playwright_sandbox._playwright_spec(image, name), args=("-u", "-c", BOOTSTRAP)
            )
            command = get_sandbox_manager().process_command(spec)
        except (playwright_sandbox.PlaywrightSandboxUnavailableError, SandboxConfigError) as exc:
            logger.warning("browse_web has no sandbox: %s", exc)
            raise BrowserUnavailableError(
                "Browsing needs the browser sandbox, which this Heym instance does not have running."
            ) from exc
        self._sandbox_name = command.name
        return command.argv, {**os.environ, **command.env}

    async def _read(self) -> None:
        """Hand answers to whoever waits for them, and frames to the viewer."""
        assert self._process is not None and self._process.stdout is not None
        # Kept here: `_stop` drops the process while this still reads its last lines.
        output = self._process.stdout
        try:
            while line := await output.readline():
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict):
                    self._receive(message)
        except (ValueError, ConnectionError) as exc:
            # readline raises ValueError for a line over the limit.
            logger.warning("browse_web output could not be read: %s", exc)
        finally:
            self._fail_waiting()

    def _receive(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "ready":
            if self._ready is not None and not self._ready.done():
                self._ready.set_result(None)
        elif kind == "result":
            answer = self._waiting.get(message.get("id") or 0)
            if answer is not None and not answer.done():
                answer.set_result(message)
        elif kind == "cookies" and self._keeps_cookies:
            if isinstance(message.get("cookies"), list):
                self.jar = message["cookies"]
                self._secrets |= secret_values(self.jar)
        elif kind == "frame" and self._on_frame is not None:
            frame = parse_frame({**message, "url": self._without_secrets(message.get("url"))})
            if frame is not None:
                try:
                    self._on_frame(frame)
                except Exception:
                    logger.warning("browse_web frame could not be shown", exc_info=True)

    def _without_secrets(self, value: Any) -> Any:
        """The same answer without the session's hidden cookies and the secrets the user typed."""
        if not self._secrets:
            return value
        if isinstance(value, str):
            # The longest first, so a secret inside another one does not leave its rest behind.
            for secret in sorted(self._secrets, key=len, reverse=True):
                value = value.replace(secret, HIDDEN)
            return value
        if isinstance(value, dict):
            return {
                key: item if key in _FILE_KEYS else self._without_secrets(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self._without_secrets(item) for item in value]
        return value

    def _fail_waiting(self) -> None:
        for future in (self._ready, *self._waiting.values()):
            if future is not None and not future.done():
                future.set_exception(BrowserStoppedError("The browser stopped."))
                # Nobody may be waiting any more; do not warn about it then.
                future.exception()

    async def _keep_stderr(self) -> None:
        assert self._process is not None and self._process.stderr is not None
        errors = self._process.stderr
        with contextlib.suppress(ValueError, ConnectionError):
            while data := await errors.read(4_096):
                self._stderr_tail = (self._stderr_tail + data)[-_STDERR_TAIL:]

    async def _stop(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            if process.stdin is not None:
                with contextlib.suppress(Exception):
                    process.stdin.close()
            if self._sandbox_name is None:
                # The browser closes itself when stdin does; what is left goes with its group.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(process.wait(), 3)
                self._kill_group(process)
            elif process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), 5)
        if self._sandbox_name is not None:
            await asyncio.to_thread(get_sandbox_manager().force_remove, self._sandbox_name)
        for task in (self._reader, self._stderr):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    @staticmethod
    def _kill_group(process: asyncio.subprocess.Process) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
