"""How the database engines write and read JSON.

A string cut in the middle of an emoji holds half of a surrogate pair. PostgreSQL stores it
in a JSON column, but then refuses to read that row with ->>, and it cannot be sent as UTF-8.
So it is stored, and read from older rows, as the replacement character.
"""

import json
import re
from typing import Any

# One JSON escape at a time, so an escaped backslash never pairs with the text after it.
_JSON_ESCAPE = re.compile(
    r"\\(?:ud[89ab][0-9a-f]{2}\\ud[c-f][0-9a-f]{2}|(?P<lone>ud[89a-f][0-9a-f]{2})|.)",
    re.IGNORECASE,
)


def _repair_escapes(text: str) -> str:
    if "\\ud" not in text and "\\uD" not in text:
        return text
    return _JSON_ESCAPE.sub(lambda match: r"\ufffd" if match["lone"] else match[0], text)


def dump_json(value: Any) -> str:
    """Serialize a value for a JSON column, without lone surrogates."""
    return _repair_escapes(json.dumps(value))


def load_json(text: str) -> Any:
    """Parse a JSON column, also one stored with lone surrogates."""
    return json.loads(_repair_escapes(text))


def replace_lone_surrogates(text: str) -> str:
    """The text as a JSON column stores it, to compare it with stored values."""
    return load_json(json.dumps(text))
