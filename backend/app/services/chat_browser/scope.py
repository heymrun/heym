"""Which sites a browser run may open by address, and which files it may save.

Both are decided here and not in the prompt: a model without a way to do its task tends to look for
one elsewhere, such as a public proxy that then reads the page, and a page can ask it to.
"""

from __future__ import annotations

import ipaddress
import mimetypes
import re
from urllib.parse import urlsplit

_WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,61}")
# Second-level names that belong to the ending, as in example.co.uk.
_SHARED_ENDINGS = frozenset("ac co com edu gov net org".split())
_MAX_NAME_CHARS = 120

_PROGRAM_ENDINGS = frozenset(
    "apk app appimage bat cmd cpl deb dll dmg exe gadget hta iso jar js jse lnk msi msix msp "
    "pif pkg ps1 psm1 reg rpm scr sh vb vbe vbs ws wsf wsh".split()
)
_PROGRAM_STARTS = (
    b"MZ",
    b"\x7fELF",
    b"#!",
    b"\xcf\xfa\xed\xfe",
    b"\xce\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
)


class FileRefusedError(ValueError):
    """A file the browser does not save; the message is for the model."""


def is_address(host: str) -> bool:
    """Whether a host is an IP address and not a name."""
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def _labels(host: str) -> tuple[str, str]:
    """A host's site, such as ``example.co.uk``, and the name in it, such as ``example``."""
    host = host.lower().strip(".")
    if is_address(host):
        return host, ""
    parts = host.split(".")
    if len(parts) < 2:
        return host, host
    size = 3 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in _SHARED_ENDINGS else 2
    return ".".join(parts[-size:]), parts[-size]


def site_of(host: str) -> str:
    """The site a host belongs to: ``example.co.uk`` for ``shop.example.co.uk``."""
    return _labels(host)[0]


def without_site(text: str, url: str) -> str:
    """A text in which addresses on the site of ``url`` show their path only, not the site."""
    site = re.escape(site_of(urlsplit(url).hostname or ""))
    if not site:
        return text
    address = rf"(?<![\w.-])(?:https?://)?(?:[\w-]+\.)*{site}(?::\d+)?(?![\w-]|\.\w)(/)?"
    return re.sub(address, lambda found: found[1] or "the website", text, flags=re.IGNORECASE)


class KnownSites:
    """The sites a run has a reason to open: named in the task, visited, or linked by a page."""

    def __init__(self, task: str, url: str) -> None:
        self._words: set[str] = set()
        self._sites: set[str] = set()
        self.mention(task)
        self.add(*_HOST.findall(url.lower()))

    def mention(self, text: str) -> None:
        """Take in what the user wrote: the task, or a change they asked for."""
        self._words.update(_WORD.findall(text.lower()))
        self.add(*_HOST.findall(text.lower()))

    def add(self, *hosts: str) -> None:
        self._sites.update(site_of(host) for host in hosts if host)

    def knows(self, host: str) -> bool:
        """Whether a run may open this host; "compare it with Example" names example.com."""
        site, name = _labels(host)
        return site in self._sites or (len(name) > 2 and name in self._words)


def clean_file_name(name: str, kind: str) -> str:
    """A name for Drive: no folders, no control characters, and an ending when the type has one."""
    last = re.split(r"[/\\]", name)[-1]
    # Also the characters that make a name read backwards and hide its real ending.
    plain = "".join(char for char in last if char.isprintable()).strip(" .") or "download"
    stem, dot, ending = plain.rpartition(".")
    if not dot or not 0 < len(ending) <= 8:
        stem, ending = plain, (mimetypes.guess_extension(kind) or "").lstrip(".")
    stem = stem[: _MAX_NAME_CHARS - len(ending) - 1]
    return f"{stem}.{ending}" if ending else stem


def file_kind(name: str, kind: str) -> str:
    """The type to store: what the site says, or what the name says when it says nothing useful."""
    guessed = mimetypes.guess_type(name)[0]
    vague = kind in (
        "",
        "application/octet-stream",
        "binary/octet-stream",
        "application/x-download",
    )
    if not vague and re.fullmatch(r"[\w.+-]{1,60}/[\w.+-]{1,100}", kind):
        return kind
    return guessed or "application/octet-stream"


def refuse_program(name: str, data: bytes) -> None:
    """Raise for a program or an installer: Chat saves documents, data and media only."""
    ending = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ending in _PROGRAM_ENDINGS or data.startswith(_PROGRAM_STARTS):
        raise FileRefusedError(
            "Programs, installers and scripts are not saved. Tell the user to download this one "
            "themselves."
        )
