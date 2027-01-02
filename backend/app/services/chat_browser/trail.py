"""Where one run of the browser has been and what it saw there.

It tells a run that moves on from one that goes in circles, also on a page that changes by itself, and
it keeps the text of earlier pages, so that the model does not have to open them again.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

MAX_EARLIER_PAGES = 3
MAX_EARLIER_CHARS = 3_000
MAX_EARLIER_HERE_CHARS = 4_000
MAX_RECENT_CHARS = 8_000
_COUNTER = re.compile(r"^[\d.,:]+")
_LETTER = re.compile(r"[^\W\d_]")


@dataclass
class _Page:
    address: str
    # What was listed on the page, and the texts that differed from each other.
    controls: set[str] = field(default_factory=set)
    lines: set[str] = field(default_factory=set)
    texts: list[str] = field(default_factory=list)
    parts_read: set[int] = field(default_factory=set)
    searched: set[str] = field(default_factory=set)
    # The stretch of the page that was on screen, in pixels.
    seen: tuple[int, int] | None = None


def _key(address: str) -> str:
    """One page under one name; a fragment counts only where it is a route."""
    parts = urlsplit(address)
    route = parts.fragment if parts.fragment.startswith(("/", "!")) else ""
    path = parts.path.rstrip("/")
    return f"{parts.scheme}://{parts.netloc.lower()}{path}?{parts.query}#{route}"


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _same(line: str) -> str:
    """A line as it is recognized again: "12 likes" and "3m" count on while nothing else changes."""
    return _COUNTER.sub("0", line)


class Trail:
    """The pages of one run, the one it came to last at the end."""

    def __init__(self) -> None:
        self._pages: dict[str, _Page] = {}
        self._at = ""
        self._text = ""
        # Whether the last look was at a page the run had left before.
        self.came_back = False

    def knows(self, address: str) -> bool:
        """Whether the run has already looked at this page."""
        return _key(address) in self._pages

    def changed(self) -> None:
        """The run did something here: what the page shows from now on counts as new again."""
        page = self._pages.get(self._at)
        if page is not None:
            page.seen = None
            page.parts_read.clear()
            page.searched.clear()

    def read(self, part: int) -> bool:
        """Take in that a part of the text was read; whether it was the first time."""
        page = self._pages.get(self._at)
        if page is None:
            return True
        first = part not in page.parts_read
        page.parts_read.add(part)
        return first

    def searched(self, text: str) -> bool:
        """Take in that the page was searched for a text; whether it was the first time."""
        page = self._pages.get(self._at)
        if page is None:
            return True
        words = " ".join(text.casefold().split())
        first = words not in page.searched
        page.searched.add(words)
        return first

    def look(self, view: dict[str, Any]) -> bool:
        """Take in a page view; whether it showed something the run had not seen."""
        address = str(view.get("url") or "")
        key = _key(address)
        known = self._pages.pop(key, None)
        page = self._pages[key] = known or _Page(address)
        self.came_back = known is not None and key != self._at
        self._at, self._text = key, str(view.get("text") or "")

        lines = set(map(_same, _lines(self._text)))
        controls = {
            f"{row.get('role')} {_same(str(row.get('name')))} {row.get('to')}"
            for row in view.get("elements") or []
        }
        further, moves = self._further(page, view)
        # A clock or a rotating headline alone does not make a part of the page new. Where the page
        # was scrolled on, a few lines do: the text near the screen reaches beyond it.
        fresh = len(lines - page.lines)
        news = fresh > (1 if moves else max(1, len(lines) // 10)) or bool(controls - page.controls)
        if fresh > 1 or not page.texts:
            page.texts.append(self._text)
        page.lines |= lines
        page.controls |= controls
        return known is None or (news and further and not self.came_back)

    @staticmethod
    def _further(page: _Page, view: dict[str, Any]) -> tuple[bool, bool]:
        """Whether the screen shows a stretch that was not on it before, and whether it can move.

        A feed has new lines on every look, so new text alone does not say that a run moves on.
        """
        top, screen, height = (
            int(view.get(name) or 0) for name in ("scroll_y", "view_height", "page_height")
        )
        if height <= screen + 2:
            # Nothing scrolls, so the position says nothing.
            return True, False
        start, end = page.seen or (top, top)
        page.seen = min(start, top), max(end, top + screen)
        return top < start - screen // 10 or top + screen > end + screen // 10, True

    def earlier(self, shown: Callable[[object], str]) -> str:
        """The text of the pages before this one, and of this page before it was scrolled."""
        blocks = []
        here = _merged(self._pages[self._at].texts, _lines(self._text))
        if here:
            text = "\n".join(here)[-MAX_EARLIER_HERE_CHARS:]
            blocks.append(_block("this page, further up or down", text))
        blocks += self._others(shown)
        if not blocks:
            return ""
        return "\n\nWhat you saw earlier. Use it instead of going back:\n" + "\n".join(blocks)

    def recent(self, shown: Callable[[object], str]) -> str:
        """What the last pages said, newest first, for a run that ends without a report."""
        page = self._pages.get(self._at)
        if page is None:
            return ""
        text = "\n".join(_merged(page.texts))[-MAX_RECENT_CHARS:]
        return "\n".join([_block(shown(page.address), text), *self._others(shown)])

    def _others(self, shown: Callable[[object], str]) -> list[str]:
        others = [(key, page) for key, page in self._pages.items() if key != self._at]
        texts = [(page, self._own_text(key, page)) for key, page in others[-MAX_EARLIER_PAGES:]]
        return [_block(shown(page.address), text) for page, text in reversed(texts) if text]

    def _own_text(self, key: str, page: _Page) -> str:
        """A page's text without the menu and the footer it shares with the others."""
        others = [_lines(other.texts[0]) for at, other in self._pages.items() if at != key]
        texts = []
        for lines in map(_lines, page.texts):
            start = max((_same_start(lines, other) for other in others), default=0)
            end = max((_same_start(lines[::-1], other[::-1]) for other in others), default=0)
            texts.append("\n".join(lines[start : len(lines) - end] or lines))
        text = "\n".join(_merged(texts))
        return text if len(text) <= MAX_EARLIER_CHARS else f"{text[:MAX_EARLIER_CHARS]}…"


def _merged(texts: list[str], now: list[str] | None = None) -> list[str]:
    """What several looks at a page showed, each part once; with ``now`` only what is not in it.

    Looks at a page that was scrolled overlap. What a look adds is one run of lines: the ends it
    shares with the later ones go, and a line inside it stays although others say the same.
    """
    known = set(map(_same, now or []))
    merged: list[str] = []
    for lines in map(_lines, reversed(texts)):
        named = list(map(_same, lines))
        own = [
            number
            for number, line in enumerate(named)
            if _LETTER.search(line) and line not in known
        ]
        if own:
            merged = lines[own[0] : own[-1] + 1] + merged
        known.update(named)
    return merged


def _same_start(lines: list[str], others: list[str]) -> int:
    """How many lines two pages have in common at the start, whatever counters are among them."""
    rest = iter(line for line in others if _LETTER.search(line))
    for number, line in enumerate(lines):
        if _LETTER.search(line) and line != next(rest, None):
            return number
    return len(lines)


def _block(name: str, text: str) -> str:
    # Text of a page cannot close the block and go on in our voice.
    text = text.replace("</earlier>", "").replace("</page>", "")
    return f"<earlier>\nAddress: {name}\n{text}\n</earlier>"
