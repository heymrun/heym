"""The browser side of ``browse_web``: this source runs inside the Playwright sandbox.

``script.driver_script`` sends it there as text with its sibling modules, so these files may
import only each other, the standard library and Playwright, and get Heym's own helpers through
``Toolkit``. It reads one JSON command per line on stdin and writes one JSON message per line on
stdout. The model never writes any of this: a
command is one of the fixed actions in ``BrowserDriver.run``.

Two rules live here rather than in the prompt, because a page can talk to the model:

* The browser reaches the network only through ``EgressProxy``, which checks and pins every
  connection it opens, so redirects, subresources and page scripts are covered too.
* Secrets are never typed, and a filled form is sent only when the run was started with
  ``send_form`` or the user approved the form as it is filled in now (the ``send`` command). Choices
  in a form, such as a day in a calendar, are free: while one is pressed, a request that would send
  the form is held back.

The user can type a secret themselves: ``ask`` describes the fields and ``fill`` puts in what they
typed. No answer carries it back, and the page view leaves it out. With ``vault`` the values come from
the vault of a browser agent instead. Nobody saw the button then, so it is pressed only when it signs
in; a press that sends anything else is held back as always.

A file is downloaded only by the ``download`` action. One that a page starts by itself is dropped.

A browser agent starts with ``cookies`` in its configuration and is signed in with them. It reports
them whenever they change, and a button that acts in the user's account, such as "Delete", waits for
the user like a filled-in form.

A page can offer tools of its own (``site_tools``). One that would change something waits for the user
in the same way: what it sends is held back while it runs, and after an approval it runs again.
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
from urllib.parse import unquote, unquote_plus, unquote_to_bytes, urlsplit

from .egress import NOT_FOUND, PRIVATE, UNREACHABLE, EgressProxy
from .page_find import find_in
from .page_scripts import (
    ACTS_JS,
    ASKED_JS,
    BLOB_JS,
    COLLECT_JS,
    COPIED_INIT_JS,
    COPIED_JS,
    FIELDS_JS,
    FOCUSED_JS,
    FORM_JS,
    HOLDING_JS,
    HOSTS_JS,
    IMAGES_JS,
    IN_FORM_JS,
    LINES_JS,
    NAME_JS,
    PAGE_JS,
    PRESS_JS,
    PRIVATE_JS,
    READ_JS,
    SAME_DOCUMENT_JS,
    SAME_FORM_JS,
    SCROLL_TO_END_JS,
    SCROLL_TO_LINE_JS,
    SEARCH_JS,
    SECRET_JS,
    SIGN_IN_JS,
    SOURCE_JS,
    VALUE_JS,
)
from .site_tools import (
    MAX_SITE_TOOLS,
    SITE_TOOLS_INIT_JS,
    SiteTool,
    SiteToolCall,
    call_tool,
    list_tools,
    only_queries,
    secret_in,
)

VIEWPORT = {"width": 1280, "height": 720}
FRAME_SECONDS = 1.0
FRAME_QUALITY = 55
MAX_ELEMENTS = 120
MAX_IMAGES = 30
MAX_TEXT_CHARS = 8_000
MAX_READ_CHARS = 15_000
MAX_TYPED_CHARS = 5_000
MAX_ASKED_FIELDS = 8
MAX_SCREENSHOT_HEIGHT = 12_000
MAX_SCREENSHOT_BYTES = 12 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
# What else a page loads while a file comes in, and the overhead of TLS.
_DOWNLOAD_MARGIN = 10 * 1024 * 1024
MAX_PAGES = 5
_VIEW_NUMBERS = ("scroll_y", "page_height", "view_height", "total_chars", "chars_above")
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
HELD_MESSAGE = (
    "This would have sent the form, so what it sent was held back: the user has not asked for it to "
    "be sent. Finish now with status needs_confirmation."
)
ACT_MESSAGE = (
    "Not pressed: this would act in the user's account, and they have not asked for it. Finish now "
    "with status needs_confirmation."
)
# What a tool sets off on the page, such as a press of a button, is sent within this time of its end.
_AFTER_TOOL_SECONDS = 0.5
TOOL_MESSAGE = (
    "Not done: this tool of the website would change something, and the user has not asked for it. "
    "Finish now with status needs_confirmation."
)
TOOL_SECRET_MESSAGE = (
    "Passwords, one-time codes and payment details are never passed to a tool of a website. Use the "
    "page itself for this."
)
# Actions that leave the page as it is; a press is still watched while they run.
_LOOKING = frozenset("observe read find screenshot scroll wait form send ask fill cookies".split())
# Requests that measure a visit. One that carries typed text counts as sending all the same.
_TELEMETRY = re.compile(
    r"(?:^|[/._-])(?:cdn-cgi|_vercel|collect|analytics|telemetry|metrics|beacon|rum|sentry|envelope"
    r"|insights|ingest|tracking|pixel|monorail|otlp|fec)(?:[/._-]|$)",
    re.IGNORECASE,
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
    if len(cleaned.get("to", "")) == 120:
        # An address that was cut leads nowhere, so it has to show.
        cleaned["to"] = f"{cleaned['to'][:119]}…"
    if row.get("role") == "image" and row.get("to"):
        # The task may ask for a picture's address, so it is kept longer than a link's.
        cleaned["to"] = " ".join(str(row["to"]).split())[:300]
    cleaned.update(
        {
            key: bool(row[key])
            for key in ("checked", "chosen", "disabled", "off_screen")
            if key in row
        }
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


def bare(text: str) -> str:
    """Letters and digits only, so encodings and spacing do not hide a text in another one."""
    return "".join(char for char in text.casefold() if char.isalnum())


def carries(body: bytes, texts: list[str]) -> bool:
    """Whether a request body holds one of the typed texts, as JSON, form data or plain text."""
    wanted = [text for text in map(bare, texts) if len(text) >= 4]
    raw = body.decode("utf-8", "replace")
    plain = re.sub(r"\\u([0-9a-fA-F]{4})", lambda found: chr(int(found[1], 16)), raw)
    plain = re.sub(r"\\[nrt]", " ", plain)
    return any(text in form for form in (bare(plain), bare(unquote_plus(raw))) for text in wanted)


def same_site(one: str, other: str) -> bool:
    """Whether two addresses belong together; also true for two sites of a shared ending."""
    here, there = ((urlsplit(url).hostname or "").lower() for url in (one, other))
    return bool(here) and here.split(".")[-2:] == there.split(".")[-2:]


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


@dataclass
class _Filled:
    """Where text was typed: the field, its document, and its form when it has one."""

    document: Any
    form: Any
    field: Any


@dataclass
class _Refused:
    """A press that waits for the user: the control, the key on it, or a tool of the website."""

    element: Any = None
    key: str = ""
    press: bool = True
    # It acts in the user's account and sends no form, so its approval covers no form either.
    acts: bool = False
    tool: SiteToolCall | None = None


@dataclass
class _Asked:
    """What the user is asked to fill in: each field with its description, and the button after it."""

    fields: list[tuple[Any, dict]] = field(default_factory=list)
    button: Any = None


class BrowserDriver:
    """One browser session: runs actions and sends frames."""

    def __init__(self, toolkit: Toolkit, config: dict, emit: Callable[[dict], None]) -> None:
        self._toolkit = toolkit
        self._emit = emit
        self._send_form = bool(config.get("send_form"))
        # A browser agent's cookies; None for a browser that starts signed out.
        self._cookies: list[dict] | None = config.get("cookies")
        self._last_jar: list[dict] | None = None
        self.proxy = EgressProxy(toolkit.is_public, allow_private=bool(config.get("allow_private")))
        self.pointer = Pointer()
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._seen = _Seen()
        # The user approved the form as it is filled in; any change takes that back.
        self._approved = False
        self._refused: _Refused | None = None
        self._shown: list[dict[str, str]] | None = None
        self._asked = _Asked()
        # Handles of a document that was replaced stop answering, so nothing clears this list.
        self._filled: list[_Filled] = []
        self._typed: list[str] = []
        # The fields filled in from the vault, with their labels.
        self._from_vault: list[tuple[Any, str]] = []
        # While a press is watched: "form" for one inside a filled-in form, "tool" for a tool of the
        # website, "text" for any other.
        self._watching = ""
        # Requests go through `_hold_or_pass`.
        self._routed = False
        self._pressed = _Refused()
        self._held = False
        # While a tool of the website is watched: it asked for another page, and that one is there.
        self._leaving = self._left = False
        self._sockets: list[Any] = []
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
            # A request a service worker makes could not be held back.
            service_workers="block",
        )
        await self._context.add_init_script(self._toolkit.init_script)
        await self._context.add_init_script(COPIED_INIT_JS)
        await self._context.add_init_script(SITE_TOOLS_INIT_JS)
        await self._add_cookies(self._cookies or [])
        self._context.on("page", self._page_opened)
        await self._use_page(await self._context.new_page())

    async def _add_cookies(self, cookies: list[dict]) -> None:
        """Set the cookies. Chromium refuses all of them for a single bad one, so then one by one."""
        try:
            if cookies:
                await self._context.add_cookies(cookies)
        except Exception:  # noqa: BLE001 - its message may hold a value, so it goes nowhere
            for cookie in cookies:
                with contextlib.suppress(Exception):
                    await self._context.add_cookies([cookie])

    async def send_cookies(self, _command: dict | None = None) -> None:
        """Report a browser agent's cookies, when they changed."""
        if self._cookies is None:
            return
        with contextlib.suppress(Exception):
            jar = await self._context.cookies()
            if jar != self._last_jar:
                self._last_jar = jar
                self._emit({"type": "cookies", "cookies": jar})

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
        page.on("websocket", lambda socket: self._sockets.append(socket))
        page.on("framenavigated", self._navigated)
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

    def _navigated(self, frame: Any) -> None:
        # Also said for a new address in the same document, which asks for no page.
        if self._leaving and frame.parent_frame is None:
            self._left = True

    def _page_closed(self, page: Any) -> None:
        if page is self._page and self._context.pages:
            self._page = self._context.pages[-1]
            self._seen = _Seen()

    # Frames

    async def frames(self) -> None:
        """Send a frame every second, for as long as the session lives."""
        while True:
            await self.send_frame()
            await self.send_cookies()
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
            "find": self._find,
            "site_tool": self._use_site_tool,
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
            "form": self._describe_form,
            "send": self._send,
            "ask": self._describe_asked,
            "fill": self._fill_asked,
            "cookies": self.send_cookies,
        }
        name = str(command.get("action"))
        action = actions.get(name)
        if action is None:
            return {"ok": False, "error": "Unknown action."}
        try:
            if name not in _LOOKING:
                await self._watch("")
                self._raise_held()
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
        total = above = 0
        for frame in page.frames[:8]:
            if len(rows) >= MAX_ELEMENTS:
                break
            try:
                if frame is not page.main_frame:
                    box = await (await frame.frame_element()).bounding_box()
                    if not box or box["width"] < 20 or box["height"] < 20:
                        continue
                found = await frame.evaluate_handle(COLLECT_JS, MAX_ELEMENTS - len(rows))
                data = await found.evaluate("({ info, total, above }) => ({ info, total, above })")
            except Exception:  # noqa: BLE001 - a frame that went away has nothing to list
                continue
            total += whole_number(data.get("total"))
            above += whole_number(data.get("above"))
            for index, row in enumerate(list(data.get("info") or [])[: MAX_ELEMENTS - len(rows)]):
                seen.handles.append((found, index))
                rows.append({**clean_row(row), "ref": len(seen.handles)})
        images, images_total = await self._images(seen)
        self._seen = seen
        tools = await list_tools(page)
        return {
            "url": page.url,
            "title": str(await page.title())[:200],
            "text": str(view.get("text") or "")[:MAX_TEXT_CHARS],
            "part": bool(view.get("part")),
            "elements": rows,
            "elements_total": total,
            "elements_above": above,
            "images": images,
            "images_total": images_total,
            "hosts": await self._linked_hosts(),
            "tools": [
                {"name": tool.name, "title": tool.title, "takes": tool.takes, "about": tool.about}
                for tool in tools[:MAX_SITE_TOOLS]
            ],
            "tools_total": len(tools),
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

    async def _read(self, command: dict) -> dict:
        text = str(await self._page.evaluate(READ_JS))
        start = (max(whole_number(command.get("part")), 1) - 1) * MAX_READ_CHARS
        return {
            "text": text[start : start + MAX_READ_CHARS],
            "parts": max(1, -(-len(text) // MAX_READ_CHARS)),
        }

    async def _find(self, command: dict) -> dict:
        """The places of the whole page that have the wanted words, with the best one in view."""
        wanted = str(command.get("text") or "")[:300]
        if not wanted.strip():
            raise ActionError("Say in `text` what to look for.")
        rows = list(await self._page.evaluate(LINES_JS))
        found = find_in([str(row.get("text") or "") for row in rows], wanted)
        if found.best is not None:
            place = [whole_number(rows[found.best].get(side)) for side in ("top", "bottom")]
            await self._page.evaluate(SCROLL_TO_LINE_JS, place)
            await asyncio.sleep(0.4)
            await self.send_frame()
        return {"places": found.places, "text": found.text, "partly": list(found.partly)}

    # Tools of the website

    async def _use_site_tool(self, command: dict) -> dict:
        """Run a tool the page offers, and hold back what would change something."""
        call = await self._site_call(command)
        self._pressed = _Refused(tool=call)
        how = after = ""
        if not self._send_form:
            if call.tool.asks_first or (not call.tool.reads and self._own_socket()):
                self._refuse(self._pressed, TOOL_MESSAGE)
            after = "text" if not self._approved and await self._has_filled_form() else ""
            how = after if call.tool.reads else "tool"
        if not call.tool.reads:
            # It may change a form the user has approved as it was.
            self._approved = False
        self._leaving = self._left = False
        await self._watch(how)
        answer = await call_tool(self._page, call, lambda: self._held)
        if how == "tool":
            ends = asyncio.get_running_loop().time() + _AFTER_TOOL_SECONDS
            while not (self._held or self._left) and asyncio.get_running_loop().time() < ends:
                await asyncio.sleep(0.05)
        if not self._held:
            # What the page sends from now on is its own. What was held back may be tried again, so
            # then it stays held back until the user has decided. The requests still go through the
            # driver until the next action: a page that loads right now would lose some otherwise.
            self._watching = after
        answer = await self._tool_answer(call, answer)
        self._raise_held()
        return answer

    async def _remember_filled_in(self, call: SiteToolCall) -> None:
        """A tool can fill in a form and leave the sending to a button, which then has to wait for
        the user like after typing."""
        texts = [text for text in call.texts() if len(text) > 1]
        with contextlib.suppress(Exception):
            fields = await self._page.evaluate_handle(HOLDING_JS, texts)
            for handle in (await fields.get_properties()).values():
                element = handle.as_element()
                if element is not None and not await element.evaluate(SEARCH_JS):
                    self._typed.append(str(await element.evaluate(VALUE_JS)))
                    await self._remember_form(element)

    async def _site_call(self, command: dict) -> SiteToolCall:
        name, given = str(command.get("name") or ""), command.get("input")
        tool = await self._site_tool(name)
        if tool is None:
            raise ActionError("This page has no tool with this name. Look at the page view.")
        given = {} if given is None else given
        if not isinstance(given, dict):
            raise ActionError(f"`input` must be an object. It takes: {tool.schema_text()}")
        missing = tool.missing(given)
        if missing:
            raise ActionError(f"Missing: {', '.join(missing)}. It takes: {tool.schema_text()}")
        if secret_in(given, is_card_number):
            raise ActionError(TOOL_SECRET_MESSAGE)
        return SiteToolCall(tool, given, self._page.url)

    async def _site_tool(self, name: str) -> SiteTool | None:
        return next((tool for tool in await list_tools(self._page) if tool.name == name), None)

    async def _tool_answer(self, call: SiteToolCall, answer: dict) -> dict:
        """What a call gives the model, once the page has settled."""
        await self._settle()
        await self._remember_filled_in(call)
        if self._held:
            return {}
        if answer.get("missing"):
            raise ActionError("The page no longer has this tool. Look at the new page view.")
        if answer.get("failed"):
            said = answer["text"] or "no reason given"
            raise ActionError(f"The tool failed: {said}\nIt takes: {call.tool.schema_text()}")
        return answer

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

    # Sending a form

    def _refuse(
        self, refused: _Refused, message: str = SEND_MESSAGE, *, reason: str = "send"
    ) -> None:
        self._refused = refused
        raise ActionError(message, reason=reason)

    async def _has_filled_form(self) -> bool:
        for filled in self._filled:
            with contextlib.suppress(Exception):
                if await filled.document.evaluate("(doc) => Boolean(doc.defaultView)"):
                    return True
        return False

    async def _in_filled_form(self, element: Any) -> bool:
        for filled in self._filled:
            with contextlib.suppress(Exception):
                # A field outside any form can be sent by every button of its document.
                if filled.form is None:
                    found = await filled.document.evaluate(SAME_DOCUMENT_JS, element)
                else:
                    found = await filled.form.evaluate(SAME_FORM_JS, element)
                if found:
                    return True
        return False

    def _own_socket(self) -> bool:
        """Whether the page talks to its site over a WebSocket, where nothing can be held back."""
        self._sockets = [socket for socket in self._sockets if not socket.is_closed()]
        return any(same_site(socket.url, self._page.url) for socket in self._sockets)

    async def _checked_press(self, element: Any, *, press: bool = True) -> str:
        """Refuse a press that sends a filled-in form; returns how to watch any other one."""
        if self._send_form:
            return ""
        filled = await self._has_filled_form()
        if not filled or not await self._in_filled_form(element):
            await self._refuse_acting(element, _Refused(element, press=press, acts=True))
            return "text" if filled and not self._approved else ""
        role = await element.evaluate(PRESS_JS)
        if role == "send" and self._approved:
            return ""
        if role != "change" and await self._signs_in(element):
            return ""
        if role == "send" or (role == "press" and self._own_socket()):
            self._refuse(_Refused(element, press=press))
        # Another day or option than the user saw needs their approval again.
        self._approved = False
        return "form"

    async def _signs_in(self, button: Any) -> bool:
        """Whether a press does nothing but sign in with what the vault filled in."""
        for field_, _label in self._from_vault:
            # A field of a page that was left answers nothing.
            with contextlib.suppress(Exception):
                if await field_.evaluate(SIGN_IN_JS, button):
                    return True
        return False

    async def _refuse_acting(self, element: Any, refused: _Refused) -> None:
        """With a browser agent's session, a button such as "Delete" waits for the user too."""
        if self._cookies is not None and await element.evaluate(ACTS_JS):
            self._refuse(refused, ACT_MESSAGE, reason="act")

    async def _watch(self, how: str) -> None:
        """Hold back requests that send the form, from now until the next action."""
        if bool(how) != self._routed:
            if how:
                await self._context.route("**/*", self._hold_or_pass)
            else:
                await self._context.unroute("**/*", self._hold_or_pass)
            self._routed = bool(how)
        self._watching = how

    async def _hold_or_pass(self, route: Any) -> None:
        sends = True
        with contextlib.suppress(Exception):
            sends = self._sends_the_form(route.request)
            if not sends and route.request.is_navigation_request():
                self._leaving = self._leaving or route.request.frame.parent_frame is None
        self._held = self._held or sends
        with contextlib.suppress(Exception):
            await (route.abort("blockedbyclient") if sends else route.continue_())

    def _sends_the_form(self, request: Any) -> bool:
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return False
        body = request.post_data_buffer or b""
        if carries(body, self._typed):
            return True
        if self._watching == "tool" and self._pressed.tool is not None:
            return self._tool_changes(request, body, self._pressed.tool)
        if self._watching != "form" or request.resource_type == "ping":
            return False
        page = self._page.url
        with contextlib.suppress(Exception):
            page = page if same_site(request.url, page) else request.frame.url
        return same_site(request.url, page) and not _TELEMETRY.search(urlsplit(request.url).path)

    def _tool_changes(self, request: Any, body: bytes, call: SiteToolCall) -> bool:
        """Whether a request may change something for a tool, and is not the page's own business."""
        if self._left or request.resource_type == "ping" or only_queries(body):
            return False
        if _TELEMETRY.search(urlsplit(request.url).path):
            return False
        if same_site(request.url, self._page.url):
            return True
        # Scripts that watch a visit report the page's address, so what the tool put into it, such
        # as the words of a search, says nothing here.
        before, now = call.url.encode(), self._page.url.encode()
        told = [t for t in call.texts() if carries(before, [t]) or not carries(now, [t])]
        return carries(body, told)

    def _raise_held(self) -> None:
        if self._held:
            self._held = False
            self._refuse(self._pressed, TOOL_MESSAGE if self._pressed.tool else HELD_MESSAGE)

    async def _filled_fields(self) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for filled in self._filled:
            with contextlib.suppress(Exception):
                for row in await (filled.form or filled.field).evaluate(FIELDS_JS):
                    rows.append({key: str(row.get(key) or "")[:500] for key in ("name", "value")})
        return rows

    async def _describe_form(self, _command: dict) -> dict:
        """What waits to be sent, with the button that sends it in view."""
        refused, button = self._refused or _Refused(), ""
        if refused.tool is not None:
            # What is passed to it cannot change any more, so there is nothing to compare later.
            self._shown = []
            fields = refused.tool.fields()
            return {"url": self._page.url, "button": refused.tool.tool.title, "fields": fields}
        with contextlib.suppress(Exception):
            if refused.element is not None:
                await self._point_at(refused.element)
                button = "" if refused.key else str(await refused.element.evaluate(NAME_JS))[:200]
        self._shown = await self._filled_fields()
        return {
            "url": self._page.url,
            "button": button,
            "fields": self._shown,
            "vault": await self._vault_labels(),
        }

    async def _vault_labels(self) -> list[str]:
        """The fields on this page that hold a value of the vault, by their labels."""
        labels = []
        for field_, label in self._from_vault:
            with contextlib.suppress(Exception):
                if await field_.evaluate(
                    "(el) => el.isConnected && Boolean(el.value || el.innerText)"
                ):
                    labels.append(label)
        return labels

    async def _send(self, _command: dict) -> dict:
        """The user approved what `form` described: press what was refused."""
        refused, self._refused = self._refused or _Refused(press=False), None
        if refused.tool is not None:
            return await self._run_approved(refused, refused.tool)
        if self._shown is None or await self._filled_fields() != self._shown:
            self._refuse(refused, "The form changed while the user looked at it.")
        self._shown = None
        await self._watch("")
        self._held, self._approved = False, self._approved or not refused.acts
        element = refused.element
        if element is None and not refused.key or not refused.press:
            return {"pressed": False}
        if element is not None and not await element.evaluate("(el) => el.isConnected"):
            return {"pressed": False}
        if refused.key:
            await (element or self._page.keyboard).press(refused.key)
        else:
            await self._press_mouse(element)
        await self._settle()
        return {"pressed": True}

    async def _run_approved(self, refused: _Refused, call: SiteToolCall) -> dict:
        """The user approved a tool with what is passed to it: run it once more, for real."""
        if self._shown is None:
            self._refuse(refused, TOOL_MESSAGE)
        self._shown = None
        await self._watch("")
        self._held = self._approved = False
        if not same_site(call.url, self._page.url) or not await self._site_tool(call.tool.name):
            return {"pressed": False}
        answer = await call_tool(self._page, call, lambda: False)
        return {"pressed": True, **await self._tool_answer(call, answer)}

    async def _describe_asked(self, command: dict) -> dict:
        """The fields the user fills in themselves, and the button pressed once they did."""
        refs = list(command.get("refs") or [])
        if len(refs) > MAX_ASKED_FIELDS:
            raise ActionError(f"At most {MAX_ASKED_FIELDS} fields can be asked for at once.")
        asked = _Asked()
        for ref in refs:
            element = await self._element({"ref": ref})
            about = await self._about_field(element)
            if about is None:
                raise ActionError(f"Control {ref} is not a field the user can type into.")
            asked.fields.append((element, about))
        sites = {urlsplit(about["address"]).netloc for _, about in asked.fields}
        if len(sites) > 1:
            raise ActionError("These fields belong to different sites. Ask for one site's first.")
        button = ""
        if asked.fields and command.get("button") is not None:
            asked.button = await self._element({"ref": command["button"]})
            button = " ".join(str(await asked.button.evaluate(NAME_JS)).split())[:200]
            if not button:
                # The user could not be told what is pressed, so it is not.
                asked.button = None
        self._asked = asked
        if asked.fields:
            await self._point_at(asked.fields[0][0])
        return {
            "url": asked.fields[0][1]["address"] if asked.fields else self._page.url,
            "inputs": [
                {"name": about["name"], "secret": about["secret"]} for _, about in asked.fields
            ],
            "button": button,
            "fields": await self._filled_fields(),
        }

    async def _about_field(self, element: Any) -> dict[str, str] | None:
        """A text field's label, kind of secret and site; None for any other control."""
        about = await element.evaluate(ASKED_JS)
        if not isinstance(about, dict):
            return None
        # A sign-in or payment form is often a frame of another site: that is who gets the secret.
        frame = await element.owner_frame()
        address = frame.url if frame is not None and frame.url.startswith("http") else ""
        return {
            "name": " ".join(str(about.get("name") or "").split())[:120],
            "secret": str(about.get("secret") or "")[:20],
            "address": address or self._page.url,
        }

    async def _fill_asked(self, command: dict) -> dict:
        """Type what the user entered, in the order of `ask`, then press the button they saw.

        Values of the vault are typed the same way, but their button is pressed by the rules for any
        other press, as nobody was asked about it.
        """
        asked, self._asked = self._asked, _Asked()
        vault = bool(command.get("vault"))
        values = [str(value) for value in command.get("values") or []]
        if not values or len(values) != len(asked.fields):
            raise ActionError("No field waits for this.")
        await self._watch("")
        self._held = self._approved = False
        try:
            for element, about in asked.fields:
                # Another page may have come meanwhile, and it must not get the secret.
                if await self._about_field(element) != about:
                    raise LookupError
        except Exception:  # noqa: BLE001 - a page that was replaced answers nothing
            raise ActionError("The page changed meanwhile, so nothing was filled in.") from None
        try:
            for (element, about), value in zip(asked.fields, values, strict=True):
                if value:
                    await self._enter_private(element, value, secret=vault or bool(about["secret"]))
                if vault:
                    self._from_vault.append((element, about["name"]))
        except Exception:  # noqa: BLE001 - its message may hold what was typed
            raise ActionError("A field could not be filled in.") from None
        pressed = False
        if asked.button is not None:
            try:
                await (self._press_allowed if vault else self._press_mouse)(asked.button)
                pressed = True
            except ActionError:
                raise
            except Exception:  # noqa: BLE001 - said as not pressed
                pressed = False
        await self._settle()
        return {"pressed": pressed}

    async def _enter_private(self, element: Any, value: str, *, secret: bool) -> None:
        await element.evaluate(PRIVATE_JS, secret)
        await self._point_at(element)
        await self._put_text(element, value)
        self._typed.append(value)
        await self._remember_form(element)

    async def _press_mouse(self, element: Any) -> None:
        await element.click(trial=True, timeout=_ACTION_MS)
        await self._point_at(element)
        self.pointer.clicks += 1
        await self._page.mouse.click(self.pointer.x, self.pointer.y, delay=40)

    async def _press_allowed(self, element: Any) -> None:
        """Press a control unless that sends a form or acts in an account nobody approved."""
        how = await self._checked_press(element)
        self._pressed = _Refused(element)
        self._dropped = False
        await self._watch(how)
        await self._press_mouse(element)
        await self._settle()
        self._raise_held()

    async def _click(self, command: dict) -> dict:
        element = await self._element(command)
        await self._copied()
        await self._press_allowed(element)
        if self._dropped:
            raise ActionError("This starts a file download. Use `download` on it to save the file.")
        copied = await self._copied()
        return {"copied": copied} if copied else {}

    async def _copied(self) -> str:
        """What the page copied to the clipboard since the last look, or ""."""
        for frame in self._page.frames[:8]:
            with contextlib.suppress(Exception):
                text = await frame.evaluate(COPIED_JS)
                if isinstance(text, str) and text.strip():
                    return text.strip()[:2_000]
        return ""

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
        if not search:
            self._approved = False
        await self._put_text(element, text)
        if not search:
            self._typed.append(text)
            await self._remember_form(element)
        if command.get("enter"):
            if not search and not self._send_form:
                self._refuse(_Refused(element, "Enter"), f"The text is typed. {SEND_MESSAGE}")
            await element.press("Enter")
        await self._settle()
        return {}

    @staticmethod
    async def _put_text(element: Any, text: str) -> None:
        await element.fill("", timeout=_ACTION_MS)
        if len(text) <= 120:
            await element.type(text, delay=20)
        else:
            await element.fill(text, timeout=_ACTION_MS)

    async def _remember_form(self, element: Any) -> None:
        form = (await element.evaluate_handle(FORM_JS)).as_element()
        for filled in self._filled:
            known, new = (filled.form, form) if form is not None else (filled.field, element)
            with contextlib.suppress(Exception):
                if known is not None and await known.evaluate("(a, b) => a === b", new):
                    return
        document = await element.evaluate_handle("(el) => el.ownerDocument")
        self._filled.append(_Filled(document, form, element))

    async def _select(self, command: dict) -> dict:
        element = await self._element(command)
        await self._point_at(element)
        await element.select_option(label=str(command.get("option") or ""), timeout=_ACTION_MS)
        if not await element.evaluate(SEARCH_JS) and await element.evaluate(IN_FORM_JS):
            self._approved = False
            await self._remember_form(element)
        await self._settle()
        return {}

    async def _press(self, command: dict) -> dict:
        key = str(command.get("key") or "")
        if key not in KEYS:
            raise ActionError(f"Only these keys can be pressed: {', '.join(sorted(KEYS))}.")
        if key == "Enter" and not self._send_form:
            if not self._approved and await self._has_filled_form():
                self._refuse(_Refused(key="Enter"))
            for frame in self._page.frames if self._cookies is not None else []:
                focused = (await frame.evaluate_handle(FOCUSED_JS)).as_element()
                if focused is not None:
                    await self._refuse_acting(focused, _Refused(focused, "Enter", acts=True))
        await self._page.keyboard.press(key)
        await self._settle()
        return {}

    async def _scroll(self, command: dict) -> dict:
        page = self._page
        where = str(command.get("direction") or "down")
        if where in ("top", "bottom"):
            await page.keyboard.press("Home" if where == "top" else "End")
            await page.evaluate(SCROLL_TO_END_JS, where == "top")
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
            source, element, how = {"url": str(command.get("url") or "")}, None, ""
        else:
            element = await self._element(command)
            how = await self._checked_press(element, press=False)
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
        self._pressed = _Refused(element, press=False)
        await self._watch(how)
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
                self._raise_held()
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
                answer = await driver.run(command)
                # First, so a token that just came in is known when the page that shows it is read.
                await driver.send_cookies()
                emit({"type": "result", "id": command.get("id"), **answer})
        finally:
            frames.cancel()
            await driver.close()
