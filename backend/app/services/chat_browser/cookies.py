"""The cookies of a browser agent: reading what a user pasted, and what to keep after a run.

Every cookie export has its own spelling (Playwright, Puppeteer, Selenium, the browser extensions),
so all of them are brought to the one Playwright reads. What comes back from a run went through a
sandbox that a web page shares, so it passes the same checks.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from app.services.chat_browser.scope import is_address, site_of

MAX_COOKIES = 500
# What Chromium takes for a name and its value together.
_MAX_COOKIE_CHARS = 4_096
_MAX_PATH_CHARS = 1_024
# Milliseconds since 1970 instead of seconds, as some exports write it.
_MILLISECONDS = 100_000_000_000
_NAME = re.compile(r"[^\x00-\x20\x7f=;,]+")
_NOT_IN_VALUE = re.compile(r"[\x00-\x1f\x7f;]")
_DOMAIN = re.compile(r"\.?(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)*[a-z0-9][a-z0-9-]{0,61}")
_SAME_SITE = {"lax": "Lax", "strict": "Strict", "none": "None", "no_restriction": "None"}
# Long enough to be a session and not a setting such as "dark".
_MIN_SECRET_CHARS = 16


class BrowserSessionError(ValueError):
    """The address or the cookies cannot be used; the message is for the person who entered them."""


def session_address(raw: object) -> str:
    """The address a browser agent starts at, with ``https://`` added when it has no scheme."""
    url = str(raw or "").strip()
    if url and "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host, _port = parts.hostname, parts.port
    except ValueError:
        parts, host = None, None
    if parts is None or parts.scheme.lower() not in ("http", "https") or not host:
        raise BrowserSessionError("Enter the address of the website, such as https://example.com.")
    if parts.username or parts.password:
        raise BrowserSessionError("Leave the user name and password out of the address.")
    return url


def parse_cookies(raw: object, address: str) -> list[dict[str, Any]]:
    """The usable cookies of an export, as Playwright takes them.

    A cookie without a name or a value is left out. One without a domain belongs to ``address``.
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError:
            raise BrowserSessionError("The cookies are not valid JSON.") from None
    if isinstance(raw, dict):
        raw = raw.get("cookies")
    if not isinstance(raw, list):
        raise BrowserSessionError("The cookies have to be a JSON array.")
    host = (urlsplit(address).hostname or "").lower()
    found: dict[tuple[str, ...], dict[str, Any]] = {}
    for item in raw:
        cookie = _cookie(item, host) if isinstance(item, dict) else None
        if cookie is not None:
            key = (cookie["name"], cookie["domain"], cookie["path"], cookie.get("partitionKey", ""))
            found[key] = cookie
    if len(found) > MAX_COOKIES:
        raise BrowserSessionError(f"At most {MAX_COOKIES} cookies can be saved.")
    return list(found.values())


def session_config(config: dict[str, Any]) -> dict[str, Any]:
    """A checked ``browser_session`` config: its address and its usable cookies."""
    address = session_address(config.get("base_url"))
    cookies = parse_cookies(config.get("cookies"), address)
    if not cookies:
        raise BrowserSessionError(
            "None of these cookies can be used: each needs a name and a value."
        )
    return {"base_url": address, "cookies": cookies}


def cookies_to_keep(
    jar: object, address: str, saved: Iterable[dict[str, Any]]
) -> list[dict[str, Any]]:
    """What a closed browser leaves for the next run: the cookies of the agent's own sites.

    Those are the site of its address and every site it had a cookie for, such as a sign-in
    service. What other sites set on the way, such as trackers, is dropped.
    """
    own = {site_of(urlsplit(address).hostname or "")}
    own.update(site_of(str(cookie.get("domain") or "")) for cookie in saved)
    try:
        cookies = parse_cookies(jar, address)
    except BrowserSessionError:
        return []
    return [cookie for cookie in cookies if site_of(cookie["domain"]) in own]


def secret_values(cookies: object) -> set[str]:
    """The values nobody may read: long ones the site hides from its own scripts too."""
    return {
        cookie["value"]
        for cookie in (cookies if isinstance(cookies, list) else [])
        if isinstance(cookie, dict)
        and cookie.get("httpOnly") is True
        and isinstance(cookie.get("value"), str)
        and len(cookie["value"]) >= _MIN_SECRET_CHARS
    }


def _cookie(item: dict[str, Any], host: str) -> dict[str, Any] | None:
    name, value = item.get("name"), item.get("value")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        return None
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        return None
    value = str(value)
    if not value.strip() or _NOT_IN_VALUE.search(value):
        return None
    if len(name) + len(value) > _MAX_COOKIE_CHARS:
        return None
    domain = _domain(item, host)
    path = str(item.get("path") or "/")
    if not domain or not path.startswith("/") or len(path) > _MAX_PATH_CHARS or ";" in path:
        return None
    # The two prefixes promise this, and Chromium refuses the cookie without it.
    secure = item.get("secure") is True or name.startswith(("__Secure-", "__Host-"))
    cookie: dict[str, Any] = {
        "name": name,
        "value": value,
        "domain": domain.lstrip(".") if name.startswith("__Host-") else domain,
        "path": "/" if name.startswith("__Host-") else path,
        "secure": secure,
        "httpOnly": item.get("httpOnly") is True,
    }
    expires = _expires(item)
    if expires is not None:
        cookie["expires"] = expires
    same_site = _SAME_SITE.get(str(item.get("sameSite") or "").lower())
    # Chromium drops a cookie for every site that is not secure.
    if same_site and (same_site != "None" or secure):
        cookie["sameSite"] = same_site
    partition = item.get("partitionKey")
    if isinstance(partition, dict):
        partition = partition.get("topLevelSite")
    if isinstance(partition, str) and partition.startswith(("http://", "https://")):
        cookie["partitionKey"] = partition[:300]
    return cookie


def _domain(item: dict[str, Any], host: str) -> str:
    """The cookie's domain; with a leading dot it also covers the names below it."""
    domain = str(item.get("domain") or "").strip().lower()
    if not domain:
        given = item.get("url")
        domain = (urlsplit(given).hostname or "" if isinstance(given, str) else "") or host
    if is_address(domain):
        return domain
    if item.get("hostOnly") is True:
        domain = domain.lstrip(".")
    elif item.get("hostOnly") is False and not domain.startswith("."):
        domain = f".{domain}"
    return domain if _DOMAIN.fullmatch(domain) and len(domain) <= 254 else ""


def _expires(item: dict[str, Any]) -> float | None:
    """When the cookie ends, in seconds since 1970; None for one that ends with the browser."""
    for key in ("expires", "expirationDate", "expiry"):
        raw = item.get(key)
        if isinstance(raw, str):
            try:
                raw = float(raw)
            except ValueError:
                try:
                    raw = datetime.fromisoformat(raw).timestamp()
                except (ValueError, OverflowError):
                    continue
        if isinstance(raw, int | float) and not isinstance(raw, bool) and 0 < raw < 1e15:
            return raw / 1000 if raw > _MILLISECONDS else float(raw)
    return None
