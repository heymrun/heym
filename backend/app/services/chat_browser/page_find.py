"""Finds the places of a page that have some wanted words (runs inside the sandbox, see ``driver``).

A page says "return policy" as "Returns & refunds", and a price stands a line below its product. So a
place counts by how many of the words it and its neighbours have, and the best places win.
"""

import re
import unicodedata
from dataclasses import dataclass

MAX_FOUND_CHARS = 6_000
_AROUND = 2
_MAX_LINE_CHARS = 600


@dataclass(frozen=True)
class Found:
    """The passages in the order of the page, and the number of the best line, or None."""

    places: int = 0
    text: str = ""
    best: int | None = None
    # The wanted words that the places have, when they do not have all of them.
    partly: tuple[str, ...] = ()


def plain(text: str) -> str:
    """A text as it is compared: without case, accents and repeated spaces."""
    parts = unicodedata.normalize("NFKD", text.casefold().replace("\u0131", "i"))
    return " ".join("".join(char for char in parts if not unicodedata.combining(char)).split())


def find_in(lines: list[str], wanted: str) -> Found:
    """The places among ``lines`` that fit ``wanted`` best."""
    phrase = plain(wanted)
    words = {word for word in re.findall(r"\w+", phrase) if len(word) > 1} or {phrase}
    if not phrase:
        return Found()
    texts = [plain(line) for line in lines]
    have = [{word for word in words if word in text} for text in texts]
    near = [
        set().union(*have[max(number - 1, 0) : number + 2]) if own else set()
        for number, own in enumerate(have)
    ]
    most = max(map(len, near), default=0)
    if not most:
        return Found()
    hits = [number for number, found in enumerate(near) if len(found) == most]
    # The phrase itself comes first, then the lines that have the most words themselves.
    hits.sort(key=lambda number: (phrase not in texts[number], -len(have[number]), number))
    chosen, size = set(), 0
    for hit in hits:
        around = range(max(hit - _AROUND, 0), min(hit + _AROUND + 1, len(lines)))
        added = [number for number in around if number not in chosen]
        size += sum(len(_shown(lines[number], phrase, words)) + 1 for number in added)
        if chosen and size > MAX_FOUND_CHARS:
            break
        chosen.update(added)
    passages, before = [], None
    for number in sorted(chosen):
        if before is not None and number > before + 1:
            passages.append("…")
        passages.append(_shown(lines[number], phrase, words))
        before = number
    partly = near[hits[0]]
    return Found(
        places=len(hits),
        text="\n".join(passages)[:MAX_FOUND_CHARS],
        best=hits[0],
        partly=tuple(sorted(partly)) if partly != words else (),
    )


def _shown(line: str, phrase: str, words: set[str]) -> str:
    """A line, or of a very long one the part with the wanted words."""
    if len(line) <= _MAX_LINE_CHARS:
        return line
    folded = line.casefold()
    spots = [folded.find(word) for word in (phrase, *words)]
    at = next((spot for spot in spots if spot >= 0), 0)
    start = max(at - _MAX_LINE_CHARS // 3, 0)
    part = line[start : start + _MAX_LINE_CHARS]
    return f"{'…' if start else ''}{part}{'…' if start + _MAX_LINE_CHARS < len(line) else ''}"
