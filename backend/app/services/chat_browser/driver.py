"""The browser side of ``browse_web``: this source runs inside the Playwright sandbox.

``script.driver_script`` sends it there as text with its two sibling modules, so these files may
import only each other, the standard library and Playwright, and get Heym's own helpers through
``Toolkit``. It reads one JSON command per line on stdin and writes one JSON message per line on
stdout. The model never writes any of this: a
command is one of the fixed actions in ``BrowserDriver.run``.

Two rules live here rather than in the prompt, because a page can talk to the model:

* The browser reaches the network only through ``EgressProxy``, which checks and pins every
  connection it opens, so redirects, subresources and page scripts are covered too.
* Secrets are never typed, and a filled form is sent only when the run was started with
  ``send_form``.

A file is downloaded only by the ``download`` action. One that a page starts by itself is dropped.
"""

import asyncio
import base64
import binascii
import contextlib
import json
import os
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, unquote_to_bytes, urlsplit

from .egress import NOT_FOUND, PRIVATE, UNREACHABLE, EgressProxy
from .page_scripts import (
    BLOB_JS,
    BUTTON_JS,
    COLLECT_JS,
    FORM_JS,
    HOSTS_JS,
    IMAGES_JS,
    IN_FORM_JS,
    PAGE_JS,
    SAME_DOCUMENT_JS,
    SAME_FORM_JS,
    SEARCH_JS,
    SECRET_JS,
    SOURCE_JS,
)

VIEWPORT = {"width": 1280, "height": 720}
FRAME_SECONDS = 1.0
FRAME_QUALITY = 55
MAX_ELEMENTS = 120
MAX_IMAGES = 30
MAX_TEXT_CHARS = 6_000
MAX_READ_CHARS = 15_000
MAX_TYPED_CHARS = 5_000
MAX_SCREENSHOT_HEIGHT = 12_000
MAX_SCREENSHOT_BYTES = 12 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
# What else a page loads while a file comes in, and the overhead of TLS.
_DOWNLOAD_MARGIN = 10 * 1024 * 1024
MAX_PAGES = 5
_VIEW_NUMBERS = ("scroll_y", "page_height", "view_height", "total_chars")
KEYS = frozenset(
    "Enter Tab Escape Backspace ArrowUp ArrowDown ArrowLeft ArrowRight PageUp PageDown Home End".split()
)
_ACTION_MS = 5_000
_NAVIGATION_MS = 30_000
_DOWNLOAD_START_SECONDS = 15
_DOWNLOAD_SECONDS = 40

SECRET_MESSAGES = {
    "password": "This is a password field. Passwords are never typed here; tell the user to sign in "
    "themselves.",
    "code": "This field takes a one-time code. Codes are never typed here.",
    "payment": "This field takes payment details. They are never typed here.",
}
SEND_MESSAGE = (
    "Not pressed: this would send the form, and the user has not asked for it to be sent. "
    "Finish now with status needs_confirmation."
)
TOO_LARGE = (
    f"The file is larger than {MAX_DOWNLOAD_BYTES // 1024 // 1024} MB, the most that can be saved."
)
IS_A_FILE = "This address is a file, not a page. Use `download` with it."
_FILE_KINDS = ("application/pdf", "application/zip", "application/octet-stream", "audio/", "video/")
PROBLEM_MESSAGES = {
    PRIVATE: "This address is on a private network, which the browser may not open.",
    NOT_FOUND: "The address could not be found. Check the spelling.",
    UNREACHABLE: "The site could not be reached.",
}


class ActionError(Exception):
    """An action that did not happen; the message is for the model."""

    def __init__(self, message: str, *, reason: str = "") -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Toolkit:
    """Heym's helpers, handed in by the generated script."""

    is_public: Callable[[Any], bool]
    launch_kwargs: Callable[[object], dict]
    user_agent: Callable[[object], str]
    apply_user_agent: Callable[[object, object], None]
    init_script: str


def whole_number(value: Any) -> int:
    """A number a page script returned, or 0."""
    return int(value) if isinstance(value, int | float) and abs(value) < 1e9 else 0


def clean_row(row: Any) -> dict[str, Any]:
    """One control as listed for the model. A page can tamper with its scripts, so only the
    expected fields pass, as short text."""
    row = row if isinstance(row, dict) else {}
    cleaned: dict[str, Any] = {
        key: " ".join(str(row[key]).split())[:120]
        for key in ("role", "name", "type", "value", "to", "size", "area")
        if row.get(key)
    }
    if row.get("role") == "image" and row.get("to"):
        # The task may ask for a picture's address, so it is kept longer than a link's.
        cleaned["to"] = " ".join(str(row["to"]).split())[:300]
    cleaned.update(
        {key: bool(row[key]) for key in ("checked", "disabled", "off_screen") if key in row}
    )
    if isinstance(row.get("options"), list):
        cleaned["options"] = [str(option)[:60] for option in row["options"][:30]]
    return cleaned


def referer(page: str, target: str) -> dict[str, str]:
    """What a browser tells by default: the page to its own site, only the origin to another."""
    here, there = urlsplit(page), urlsplit(target)
    if here.scheme not in ("http", "https") or (here.scheme, there.scheme) == ("https", "http"):
        return {}
    origin = f"{here.scheme}://{here.netloc}"
    same = (here.scheme, here.netloc) == (there.scheme, there.netloc)
    return {"Referer": page.split("#")[0] if same else f"{origin}/"}


def name_in_header(disposition: str) -> str:
    """The file name a Content-Disposition header gives, or ""."""
    encoded = re.search(r"filename\*\s*=\s*[\w-]+'[^']*'([^;]+)", disposition, re.IGNORECASE)
    if encoded:
        return unquote(encoded.group(1).strip())
    plain = re.search(r'filename\s*=\s*("([^"]+)"|[^;]+)', disposition, re.IGNORECASE)
    return (plain.group(2) or plain.group(1)).strip() if plain else ""


def data_url_content(url: str) -> tuple[str, bytes]:
    """The type and the bytes of a ``data:`` address."""
    head, _, body = url.partition(",")
    raw = unquote_to_bytes(body)
    if head.lower().endswith(";base64"):
        raw = base64.b64decode(raw)
    return head[5:].split(";")[0].lower() or "text/plain", raw


def is_card_number(text: str) -> bool:
    """Whether the text holds a payment card number (13 to 19 digits that pass the check digit)."""
    digits = [int(char) for char in text if char.isdigit()]
    if not 13 <= len(digits) <= 19 or any(char.isalpha() for char in text):
        return False
    total = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


class _Recorder:
    """Stands in for a sync page, so the shared user agent helper can be used as it is."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.context = self

    def new_cdp_session(self, _page: object) -> "_Recorder":
        return self

    def send(self, method: str, params: dict) -> None:
        self.calls.append((method, params))


@dataclass
class Pointer:
    """Where the mouse is, and how often it was pressed."""

    x: int = VIEWPORT["width"] // 2
    y: int = VIEWPORT["height"] // 2
    clicks: int = 0


@dataclass
class _Seen:
    """The controls of the last page view, by number."""

    handles: list[tuple[Any, int]] = field(default_factory=list)


class BrowserDriver:
    """One browser session: runs actions and sends frames."""

    def __init__(self, toolkit: Toolkit, config: dict, emit: Callable[[dict], None]) -> None:
        self._toolkit = toolkit
        self._emit = emit
        self._send_form = bool(config.get("send_form"))
        self.proxy = EgressProxy(toolkit.is_public, allow_private=bool(config.get("allow_private")))
        self.pointer = Pointer()
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._seen = _Seen()
        # Where text was typed: the field's document, and its form when it has one. Handles of a
        # document that was replaced stop answering, so nothing has to clear this list.
        self._filled: list[tuple[Any, Any]] = []
        self._frame_number = 0
        self._last_frame: bytes | None = None
        self._last_pointer: tuple[int, int, int] | None = None
        self._frame_lock = asyncio.Lock()
        # Set while a `download` action waits for the file its click starts.
        self._wanted: asyncio.Future[Any] | None = None
        self._dropped = False

    async def start(self, playwright: Any) -> None:
        port = await self.proxy.start()
        launch = self._toolkit.launch_kwargs(True)
        self._browser = await playwright.chromium.launch(
            **launch,
            # Chromium skips a proxy for loopback unless told not to.
            proxy={"server": f"http://127.0.0.1:{port}", "bypass": "<-loopback>"},
        )
        self._context = await self._browser.new_context(
            user_agent=self._toolkit.user_agent(self._browser),
            locale="en-US",
            viewport=VIEWPORT,
            accept_downloads=True,
        )
        await self._context.add_init_script(self._toolkit.init_script)
        self._context.on("page", self._page_opened)
        await self._use_page(await self._context.new_page())

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self._browser.close()
        await self.proxy.stop()

    def _page_opened(self, page: Any) -> None:
        page.on("download", self._download_started)
        if self._page is not None and page is not self._page:
            asyncio.ensure_future(self._use_page(page))

    async def _use_page(self, page: Any) -> None:
        self._page = page
        page.on("close", lambda _page: self._page_closed(page))
        recorder = _Recorder()
        self._toolkit.apply_user_agent(recorder, self._browser)
        with contextlib.suppress(Exception):
            cdp = await self._context.new_cdp_session(page)
            for method, params in recorder.calls:
                await cdp.send(method, params)
        for extra in self._context.pages[1:-MAX_PAGES]:
            with contextlib.suppress(Exception):
                await extra.close()

    def _download_started(self, download: Any) -> None:
        if self._wanted is not None and not self._wanted.done():
            self._wanted.set_result(download)
        else:
            self._dropped = True
            asyncio.ensure_future(_drop(download))

    def _page_closed(self, page: Any) -> None:
        if page is self._page and self._context.pages:
            self._page = self._context.pages[-1]
            self._seen = _Seen()

    # Frames

    async def frames(self) -> None:
        """Send a frame every second, for as long as the session lives."""
        while True:
            await self.send_frame()
            await asyncio.sleep(FRAME_SECONDS)

    async def send_frame(self) -> None:
        """Send the page as it looks now, unless neither it nor the pointer changed."""
        async with self._frame_lock:
            page = self._page
            try:
                picture = await page.screenshot(type="jpeg", quality=FRAME_QUALITY, timeout=3_000)
            except Exception:  # noqa: BLE001 - a page being replaced has no picture yet
                return
            pointer = (self.pointer.x, self.pointer.y, self.pointer.clicks)
            changed = picture != self._last_frame
            if not changed and pointer == self._last_pointer:
                return
            message: dict[str, Any] = {
                "type": "frame",
                "url": page.url,
                "pointer": {"x": pointer[0], "y": pointer[1], "clicks": pointer[2]},
            }
            if changed:
                self._frame_number += 1
                message["jpeg"] = base64.b64encode(picture).decode("ascii")
            message["number"] = self._frame_number
            self._last_frame, self._last_pointer = picture, pointer
            self._emit(message)

    # Actions

    async def run(self, command: dict) -> dict:
        """Run one command; the answer says what happened, never raises."""
        actions: dict[str, Callable[[dict], Any]] = {
            "observe": self._observe,
            "read": self._read,
            "open": self._open,
            "click": self._click,
            "type": self._type,
            "select": self._select,
            "press": self._press,
            "scroll": self._scroll,
            "back": self._back,
            "wait": self._wait,
            "download": self._download,
            "screenshot": self._screenshot,
        }
        action = actions.get(str(command.get("action")))
        if action is None:
            return {"ok": False, "error": "Unknown action."}
        try:
            return {"ok": True, **(await action(command) or {})}
        except ActionError as exc:
            return {"ok": False, "error": str(exc), "reason": exc.reason}
        except Exception as exc:  # noqa: BLE001 - reported to the model as a failed action
            return {"ok": False, "error": _first_line(exc)}

    async def _observe(self, _command: dict) -> dict:
        page = self._page
        view = await page.evaluate(PAGE_JS, MAX_TEXT_CHARS)
        seen = _Seen()
        rows: list[dict] = []
        total = 0
        for frame in page.frames[:8]:
            if len(rows) >= MAX_ELEMENTS:
                break
            try:
                if frame is not page.main_frame:
                    box = await (await frame.frame_element()).bounding_box()
                    if not box or box["width"] < 20 or box["height"] < 20:
                        continue
                found = await frame.evaluate_handle(COLLECT_JS, MAX_ELEMENTS - len(rows))
                data = await found.evaluate("(r) => ({ info: r.info, total: r.total })")
            except Exception:  # noqa: BLE001 - a frame that went away has nothing to list
                continue
            total += whole_number(data.get("total"))
            for index, row in enumerate(list(data.get("info") or [])[: MAX_ELEMENTS - len(rows)]):
                seen.handles.append((found, index))
                rows.append({**clean_row(row), "ref": len(seen.handles)})
        images, images_total = await self._images(seen)
        self._seen = seen
        return {
            "url": page.url,
            "title": str(await page.title())[:200],
            "text": str(view.get("text") or "")[:MAX_TEXT_CHARS],
            "part": bool(view.get("part")),
            "elements": rows,
            "elements_total": total,
            "images": images,
            "images_total": images_total,
            "hosts": await self._linked_hosts(),
            **{key: whole_number(view.get(key)) for key in _VIEW_NUMBERS},
        }

    async def _images(self, seen: _Seen) -> tuple[list[dict], int]:
        """The page's pictures in its own order, numbered on from its controls."""
        rows: list[dict] = []
        try:
            found = await self._page.evaluate_handle(IMAGES_JS, MAX_IMAGES)
            data = await found.evaluate("(r) => ({ info: r.info, total: r.total })")
        except Exception:  # noqa: BLE001 - a page without a list of pictures is still a page
            return rows, 0
        for index, row in enumerate(list(data.get("info") or [])[:MAX_IMAGES]):
            seen.handles.append((found, index))
            rows.append({**clean_row(row), "ref": len(seen.handles)})
        return rows, whole_number(data.get("total"))

    async def _linked_hosts(self) -> list[str]:
        with contextlib.suppress(Exception):
            return [str(host)[:255].lower() for host in (await self._page.evaluate(HOSTS_JS))[:400]]
        return []

    async def _read(self, _command: dict) -> dict:
        text = str(await self._page.evaluate("() => document.body ? document.body.innerText : ''"))
        return {"text": text[:MAX_READ_CHARS], "total_chars": len(text)}

    async def _open(self, command: dict) -> dict:
        url = str(command.get("url") or "")
        if urlsplit(url).scheme.lower() not in ("http", "https"):
            raise ActionError("Only http and https pages can be opened.")
        self.proxy.forget()
        try:
            answer = await self._page.goto(
                url, wait_until="domcontentloaded", timeout=_NAVIGATION_MS
            )
        except Exception as exc:  # noqa: BLE001 - told apart below
            if "Download is starting" in str(exc):
                raise ActionError(IS_A_FILE, reason="file") from exc
            self._raise_problem(self.proxy.problem())
            raise ActionError(_first_line(exc), reason="navigation") from exc
        # Over plain http the proxy's own answer arrives as a page.
        if answer is not None and answer.status in (403, 502):
            self._raise_problem(self.proxy.problem(urlsplit(self._page.url).hostname or ""))
        if answer is not None and answer.headers.get("content-type", "").startswith(_FILE_KINDS):
            raise ActionError(IS_A_FILE, reason="file")
        await self._settle()
        return {"status": answer.status if answer is not None else 0}

    @staticmethod
    def _raise_problem(problem: str) -> None:
        if problem:
            raise ActionError(PROBLEM_MESSAGES[problem], reason=problem)

    async def _element(self, command: dict) -> Any:
        try:
            number = int(command.get("ref"))
            found, index = self._seen.handles[number - 1] if number > 0 else (None, 0)
        except (TypeError, ValueError, IndexError):
            found, index = None, 0
        if found is None:
            raise ActionError("No control has this number in the last page view.", reason="ref")
        try:
            element = (await found.evaluate_handle("(r, i) => r.els[i]", index)).as_element()
            if element is None or not await element.evaluate("(el) => el.isConnected"):
                raise ActionError("", reason="ref")
        except Exception as exc:  # noqa: BLE001 - the page it belonged to is gone
            raise ActionError(
                "The page changed and this control is gone. Look at the new page view.",
                reason="ref",
            ) from exc
        return element

    async def _point_at(self, element: Any) -> None:
        """Move the mouse onto the element, so people watching see what comes next."""
        await element.scroll_into_view_if_needed(timeout=_ACTION_MS)
        box = await element.bounding_box()
        if not box:
            raise ActionError("This control is not visible.")
        x = min(max(box["x"] + box["width"] / 2, 1), VIEWPORT["width"] - 1)
        y = min(max(box["y"] + min(box["height"], 400) / 2, 1), VIEWPORT["height"] - 1)
        self.pointer.x, self.pointer.y = round(x), round(y)
        await self._page.mouse.move(x, y, steps=12)
        await self.send_frame()
        await asyncio.sleep(0.35)

    async def _would_send(self, element: Any) -> bool:
        """Whether pressing this control sends a form that text was typed into."""
        if self._send_form or not self._filled or not await element.evaluate(BUTTON_JS):
            return False
        for document, form in self._filled:
            # A field outside any form can be sent by every button of its document.
            script, scope = (SAME_DOCUMENT_JS, document) if form is None else (SAME_FORM_JS, form)
            with contextlib.suppress(Exception):
                if await scope.evaluate(script, element):
                    return True
        return False

    async def _has_filled_form(self) -> bool:
        for document, _form in self._filled:
            with contextlib.suppress(Exception):
                if await document.evaluate("(doc) => Boolean(doc.defaultView)"):
                    return True
        return False

    async def _click(self, command: dict) -> dict:
        element = await self._element(command)
        if await self._would_send(element):
            raise ActionError(SEND_MESSAGE, reason="send")
        await element.click(trial=True, timeout=_ACTION_MS)
        await self._point_at(element)
        self._dropped = False
        self.pointer.clicks += 1
        await self._page.mouse.click(self.pointer.x, self.pointer.y, delay=40)
        await self._settle()
        if self._dropped:
            raise ActionError("This starts a file download. Use `download` on it to save the file.")
        return {}

    async def _type(self, command: dict) -> dict:
        element = await self._element(command)
        text = str(command.get("text") or "")
        if len(text) > MAX_TYPED_CHARS:
            raise ActionError(f"At most {MAX_TYPED_CHARS:,} characters can be typed at once.")
        secret = await element.evaluate(SECRET_JS)
        if not secret and is_card_number(text):
            secret = "payment"
        if secret:
            raise ActionError(SECRET_MESSAGES[secret], reason="secret")
        search = await element.evaluate(SEARCH_JS)
        await self._point_at(element)
        await element.fill("", timeout=_ACTION_MS)
        if len(text) <= 120:
            await element.type(text, delay=20)
        else:
            await element.fill(text, timeout=_ACTION_MS)
        if not search:
            await self._remember_form(element)
        if command.get("enter"):
            if not search and not self._send_form:
                raise ActionError(f"The text is typed. {SEND_MESSAGE}", reason="send")
            await element.press("Enter")
        await self._settle()
        return {}

    async def _remember_form(self, element: Any) -> None:
        document = await element.evaluate_handle("(el) => el.ownerDocument")
        form = (await element.evaluate_handle(FORM_JS)).as_element()
        self._filled.append((document, form))

    async def _select(self, command: dict) -> dict:
        element = await self._element(command)
        await self._point_at(element)
        await element.select_option(label=str(command.get("option") or ""), timeout=_ACTION_MS)
        if not await element.evaluate(SEARCH_JS) and await element.evaluate(IN_FORM_JS):
            await self._remember_form(element)
        await self._settle()
        return {}

    async def _press(self, command: dict) -> dict:
        key = str(command.get("key") or "")
        if key not in KEYS:
            raise ActionError(f"Only these keys can be pressed: {', '.join(sorted(KEYS))}.")
        if key == "Enter" and not self._send_form and await self._has_filled_form():
            raise ActionError(SEND_MESSAGE, reason="send")
        await self._page.keyboard.press(key)
        await self._settle()
        return {}

    async def _scroll(self, command: dict) -> dict:
        page = self._page
        where = str(command.get("direction") or "down")
        if where in ("top", "bottom"):
            await page.keyboard.press("Home" if where == "top" else "End")
            await page.evaluate(
                "(top) => scrollTo({ top: top ? 0 : document.documentElement.scrollHeight })",
                where == "top",
            )
        else:
            screens = min(max(float(command.get("screens") or 1), 0.2), 10)
            distance = screens * VIEWPORT["height"] * 0.85 * (-1 if where == "up" else 1)
            await page.mouse.move(self.pointer.x, self.pointer.y)
            for _ in range(6):
                await page.mouse.wheel(0, distance / 6)
                await asyncio.sleep(0.06)
        await asyncio.sleep(0.4)
        await self.send_frame()
        return {}

    async def _back(self, _command: dict) -> dict:
        page = self._page
        before = page.url
        answer = None
        with contextlib.suppress(Exception):
            answer = await page.go_back(wait_until="domcontentloaded", timeout=_NAVIGATION_MS)
        # Going back within one document, such as from #plans, has no response either.
        if answer is None and page.url == before:
            if len(self._context.pages) < 2:
                raise ActionError("There is no page to go back to.")
            # A page a link opened in a new tab: back means the page that link was on.
            await page.close()
        await self._settle()
        return {}

    async def _wait(self, command: dict) -> dict:
        await asyncio.sleep(min(max(float(command.get("seconds") or 1), 0.2), 5))
        return {}

    async def _download(self, command: dict) -> dict:
        """Get one file: a picture's or a link's address, or what a button starts."""
        self.proxy.forget()
        self.proxy.limit(MAX_DOWNLOAD_BYTES + _DOWNLOAD_MARGIN)
        try:
            async with asyncio.timeout(_DOWNLOAD_SECONDS):
                name, kind, data, url = await self._fetched(command)
        except ActionError:
            raise
        except TimeoutError as exc:
            raise ActionError("The file did not arrive in time.") from exc
        except Exception as exc:  # noqa: BLE001 - told apart below
            if self.proxy.limit(None):
                raise ActionError(TOO_LARGE) from exc
            self._raise_problem(self.proxy.problem())
            raise ActionError(f"The file could not be downloaded: {_first_line(exc)}") from exc
        finally:
            self.proxy.limit(None)
        if len(data) > MAX_DOWNLOAD_BYTES:
            raise ActionError(TOO_LARGE)
        if not data:
            raise ActionError("The file is empty.")
        return {
            "file": base64.b64encode(data).decode("ascii"),
            "name": name[:300],
            "kind": kind[:100],
            "url": url[:2_000],
        }

    async def _fetched(self, command: dict) -> tuple[str, str, bytes, str]:
        """The file's name, type, bytes and address."""
        if command.get("ref") is None:
            source, element = {"url": str(command.get("url") or "")}, None
        else:
            element = await self._element(command)
            if await self._would_send(element):
                raise ActionError(SEND_MESSAGE, reason="send")
            source = dict(await element.evaluate(SOURCE_JS))
            await self._point_at(element)
        url, name = str(source.get("url") or ""), str(source.get("name") or "")
        scheme = urlsplit(url).scheme.lower()
        if scheme in ("http", "https"):
            return await self._fetched_address(url, name, page_is_file=bool(source.get("named")))
        if scheme in ("data", "blob") and element is not None:
            if scheme == "blob":
                url = str(await self._page.evaluate(BLOB_JS, [url, MAX_DOWNLOAD_BYTES]))
            try:
                kind, data = data_url_content(url)
            except (binascii.Error, ValueError) as exc:
                raise ActionError("The file could not be read.") from exc
            return name, kind, data, self._page.url
        if element is None:
            raise ActionError("Only http and https addresses can be downloaded.")
        return await self._fetched_by_click()

    async def _fetched_address(
        self, url: str, name: str, *, page_is_file: bool
    ) -> tuple[str, str, bytes, str]:
        # With the page's cookies, and through the same proxy as everything else.
        answer = await self._context.request.get(
            url,
            headers=referer(self._page.url, url),
            timeout=_DOWNLOAD_SECONDS * 1_000,
            max_redirects=5,
        )
        try:
            if not answer.ok:
                self._raise_problem(self.proxy.problem(urlsplit(url).hostname or ""))
                raise ActionError(f"The site answered with status {answer.status}.")
            headers = answer.headers
            kind = headers.get("content-type", "").split(";")[0].strip().lower()
            named = name_in_header(headers.get("content-disposition", ""))
            if kind in ("text/html", "application/xhtml+xml") and not (named or page_is_file):
                raise ActionError("This address is a web page, not a file. Open it instead.")
            last = unquote(urlsplit(answer.url).path.rsplit("/", 1)[-1])
            return named or name or last, kind, await answer.body(), answer.url
        finally:
            with contextlib.suppress(Exception):
                await answer.dispose()

    async def _fetched_by_click(self) -> tuple[str, str, bytes, str]:
        """Press the button the pointer is on, and keep the file it starts."""
        self._wanted = asyncio.get_running_loop().create_future()
        try:
            self.pointer.clicks += 1
            await self._page.mouse.click(self.pointer.x, self.pointer.y, delay=40)
            await self.send_frame()
            try:
                download = await asyncio.wait_for(self._wanted, _DOWNLOAD_START_SECONDS)
            except TimeoutError as exc:
                raise ActionError("Pressing this did not start a download.") from exc
        finally:
            self._wanted = None
        try:
            path = await download.path()
            if os.path.getsize(path) > MAX_DOWNLOAD_BYTES:
                raise ActionError(TOO_LARGE)
            with open(path, "rb") as file:
                return str(download.suggested_filename or ""), "", file.read(), str(download.url)
        finally:
            await _drop(download)

    async def _screenshot(self, command: dict) -> dict:
        page = self._page
        options: dict[str, Any] = {"scale": "css", "timeout": 15_000}
        if command.get("full_page"):
            height = await page.evaluate("() => document.documentElement.scrollHeight")
            options["full_page"] = True
            if height > MAX_SCREENSHOT_HEIGHT:
                width = VIEWPORT["width"]
                options["clip"] = {"x": 0, "y": 0, "width": width, "height": MAX_SCREENSHOT_HEIGHT}
        picture = await page.screenshot(type="png", **options)
        kind = "png"
        if len(picture) > MAX_SCREENSHOT_BYTES:
            picture, kind = await page.screenshot(type="jpeg", quality=80, **options), "jpeg"
        return {"image": base64.b64encode(picture).decode("ascii"), "kind": kind, "url": page.url}

    async def _settle(self) -> None:
        """Give the page a moment to react, then show it."""
        await asyncio.sleep(0.3)
        for state, limit in (("domcontentloaded", 10_000), ("networkidle", 2_500)):
            with contextlib.suppress(Exception):
                await self._page.wait_for_load_state(state, timeout=limit)
        await self.send_frame()


async def _drop(download: Any) -> None:
    """Stop a download and remove what came of it."""
    with contextlib.suppress(Exception):
        await download.cancel()
    with contextlib.suppress(Exception):
        await download.delete()


def _first_line(exc: Exception) -> str:
    return (str(exc).strip().splitlines() or [type(exc).__name__])[0][:300]


async def serve(toolkit: Toolkit, config: dict) -> None:
    """Answer commands from stdin until it closes."""
    from playwright.async_api import async_playwright

    def emit(message: dict) -> None:
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()

    # The backend normally ends the session; this ends it when the backend cannot.
    deadline = threading.Timer(float(config.get("deadline_seconds") or 300), os._exit, (3,))
    deadline.daemon = True
    deadline.start()
    loop = asyncio.get_running_loop()
    async with async_playwright() as playwright:
        driver = BrowserDriver(toolkit, config, emit)
        await driver.start(playwright)
        emit({"type": "ready"})
        frames = asyncio.ensure_future(driver.frames())
        try:
            while line := await loop.run_in_executor(None, sys.stdin.readline):
                command = json.loads(line)
                emit({"type": "result", "id": command.get("id"), **await driver.run(command)})
        finally:
            frames.cancel()
            await driver.close()
