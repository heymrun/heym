import re

_LEADING_BLANK_LINES = re.compile(r"\A(?:[ \t]*(?:\r\n|\r|\n))+")


def strip_leading_blank_lines(text: str) -> str:
    """Drop whole blank lines before the CSV header.

    ``csv.DictReader`` takes the first record as the header even when it is
    blank. Only whole blank lines are removed, so a header may still start
    with a space.
    """
    return _LEADING_BLANK_LINES.sub("", text)


def dedupe_headers(header: list[str]) -> list[str]:
    """Make duplicate header names unique (``a, a`` -> ``a, a_2``).

    A generated suffix is bumped until the candidate is free — not already used
    and not another original column name elsewhere in the header — so a real
    column such as ``a_2`` is never overwritten and no value is dropped.
    """
    originals = set(header)
    used: set[str] = set()
    next_index: dict[str, int] = {}
    result: list[str] = []
    for name in header:
        candidate = name
        if candidate in used:
            index = next_index.get(name, 2)
            candidate = f"{name}_{index}"
            while candidate in used or candidate in originals:
                index += 1
                candidate = f"{name}_{index}"
            next_index[name] = index + 1
        used.add(candidate)
        result.append(candidate)
    return result
