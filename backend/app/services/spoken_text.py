"""Prepares written text for the speech model: words only, numbers spelled out.

Workflow text mostly comes from an LLM, so it carries Markdown, amounts and symbols. The
model reads small numbers, times and dates well, but swallows digits of larger ones
("1250 Euro" comes out as "52 Euro"), so those are written as words first.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Collection
from decimal import Decimal

# Below this the detector guesses ("Alles klar." is Turkish to it). The model reads text
# of an unknown language about as well as text of a named one, so doubt costs little.
_MIN_DETECT_LETTERS = 20
_MIN_DETECT_CONFIDENCE = 0.9
# langdetect loads its profiles on first use and is not safe to call while it does.
_detector_lock = threading.Lock()

_CODE_BLOCK_RE = re.compile(
    r"^[ \t]*(?P<fence>```|~~~).*?^[ \t]*(?P=fence)[ \t]*$", re.MULTILINE | re.DOTALL
)
_CODE_FENCE_RE = re.compile(r"^[ \t]*(?:```|~~~).*$", re.MULTILINE)
_RULE_RE = re.compile(r"^[ \t]*(?:[-*_][ \t]*){3,}$", re.MULTILINE)
_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_LINE_MARK_RE = re.compile(r"^[ \t]*(?:#{1,6}|>|[-*+•])[ \t]+", re.MULTILINE)
_EMPHASIS_RE = re.compile(r"\*+|~~|`+|(?<!\w)_+|_+(?!\w)")

# An integer, grouped or not, with up to two decimals. Times, dates, versions, ranges and
# codes such as "A100" do not match: something other than a space touches their digits.
_NUMBER = (
    r"(?<![0-9A-Za-z_.,:/\-])"
    r"(?P<whole>\d{1,3}(?:[., \u00a0\u202f]\d{3})+|\d+)(?:(?P<mark>[.,])(?P<cents>\d{1,2}))?"
    r"(?![0-9A-Za-z_]|[.,:/\-]\d)"
)
_NUMBER_RE = re.compile(_NUMBER)
_CURRENCY_BEFORE_RE = re.compile(rf"(?P<sign>[€$£₺])[ \u00a0]?(?P<amount>{_NUMBER})")
# Turkish writes "%20" and says "yüzde yirmi".
_PERCENT_BEFORE_RE = re.compile(r"%[ \u00a0]?(?=\d)")
_POINT_LANGUAGES = frozenset(("ar", "en", "hi", "ja", "ko"))
# "12 500" is one number in these languages and two in the others.
_SPACED_LANGUAGES = frozenset("bg cs et fi fr hu lt lv pl ru sk sv uk".split())
_FIRST_SPELLED = 100
# Longer digit runs and ones with a leading zero are phone numbers and codes.
_MAX_SPELLED_DIGITS = 9

_CURRENCY_WORDS = {"€": "euro", "$": "dollar", "£": "pound", "₺": "lira"}
_CURRENCY_WORDS_BY_LANGUAGE = {
    "en": {"€": "euros", "$": "dollars", "£": "pounds"},
    "tr": {"$": "dolar", "£": "sterlin"},
}


def plain_text(text: str) -> str:
    """Drop code blocks and Markdown marks, so only the words are spoken."""
    prose = _CODE_BLOCK_RE.sub("", text)
    # A reply that is one code block from start to end is still the text to speak.
    text = prose if prose.strip() else _CODE_FENCE_RE.sub("", text)
    text = _RULE_RE.sub("", text)
    text = _LINK_RE.sub(r"\1", text)
    text = _LINE_MARK_RE.sub("", text)
    return _EMPHASIS_RE.sub("", text).strip()


def detect_language(text: str, supported: Collection[str]) -> str:
    """Return the code of the language ``text`` is written in, or "" when unsure."""
    from langdetect import DetectorFactory, LangDetectException, detect_langs

    if sum(char.isalpha() for char in text) < _MIN_DETECT_LETTERS:
        return ""
    with _detector_lock:
        DetectorFactory.seed = 0
        try:
            best = detect_langs(text)[0]
        except LangDetectException:
            return ""
    return best.lang if best.prob >= _MIN_DETECT_CONFIDENCE and best.lang in supported else ""


def _spell_number(match: re.Match[str], language: str) -> str:
    """Return one number in words, or as it was when digits are read right or it is unclear."""
    from num2words import num2words

    raw, whole, mark, cents = match.group(0, "whole", "mark", "cents")
    groups = {char for char in whole if not char.isdigit()}
    digits = "".join(char for char in whole if char.isdigit())
    if not groups and (len(digits) > _MAX_SPELLED_DIGITS or (len(digits) > 1 and digits[0] == "0")):
        return raw if cents else " ".join(digits)

    decimal_mark = "." if language in _POINT_LANGUAGES else ","
    if decimal_mark in groups or len(groups) > 1 or (mark and mark in groups):
        return raw
    if " " in groups and language not in _SPACED_LANGUAGES:
        return " ".join(
            _NUMBER_RE.sub(lambda part: _spell_number(part, language), number)
            for number in raw.split(" ")
        )
    if cents and not int(cents):
        cents = None
    if not cents and int(digits) < _FIRST_SPELLED:
        return raw

    value = Decimal(f"{digits}.{cents}") if cents else int(digits)
    is_year = not groups and not cents and 1900 <= value <= 2099
    try:
        words = num2words(value, lang=language, to="year" if is_year else "cardinal")
    except (NotImplementedError, ArithmeticError, LookupError, TypeError, ValueError):
        return raw
    return words.replace(",", "")


def spell_out(text: str, language: str) -> str:
    """Write amounts and larger numbers as words of ``language``."""
    words = {**_CURRENCY_WORDS, **_CURRENCY_WORDS_BY_LANGUAGE.get(language, {})}
    if language == "tr":
        text = _PERCENT_BEFORE_RE.sub("yüzde ", text)
    text = _CURRENCY_BEFORE_RE.sub(r"\g<amount> \g<sign>", text)
    text = _NUMBER_RE.sub(lambda match: _spell_number(match, language), text)
    for sign, word in words.items():
        text = text.replace(sign, f" {word} ")
    return re.sub(r"[ \t]+(?=[ \t.,;:!?\n]|$)", "", text)
