"""The browser's only way out of the sandbox (runs inside it, see ``driver``).

Chromium gets this proxy and nothing else. For every connection it resolves the host, refuses it
unless every address is public, and dials an address it checked, so a redirect, a subresource, a
page script or a DNS answer that changes cannot reach a private network.
"""

import asyncio
import contextlib
import ipaddress
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

PRIVATE = "private"
NOT_FOUND = "not_found"
UNREACHABLE = "unreachable"
_HEAD_LIMIT = 64 * 1024
_CONNECT_SECONDS = 6.0


class BlockedTargetError(Exception):
    """A host that resolves to an address the browser may not reach."""


class EgressProxy:
    """The browser's only way out: resolve, refuse private addresses, dial what was checked.

    Plain HTTP is answered one request per connection, because a browser reuses a proxy
    connection for other hosts and each of those needs its own check.
    """

    def __init__(self, is_public: Callable[[Any], bool], *, allow_private: bool = False) -> None:
        self._is_public = is_public
        self._allow_private = allow_private
        self._server: asyncio.Server | None = None
        # Why hosts could not be reached since the last ``forget``, oldest first.
        self._problems: dict[str, str] = {}
        # Bytes the browser may still receive while a download runs; None means no limit.
        self._budget: int | None = None

    async def start(self) -> int:
        """Listen on a free loopback port and return it."""
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0, limit=_HEAD_LIMIT)
        return self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()

    def forget(self) -> None:
        """Start a new page load: only problems after this count."""
        self._problems.clear()

    def problem(self, host: str | None = None) -> str:
        """Why ``host`` (or the last host that failed) could not be reached, or ""."""
        if host is not None:
            return self._problems.get(host.lower(), "")
        return next(reversed(self._problems.values()), "")

    def limit(self, size: int | None) -> bool:
        """Let at most ``size`` more bytes in, or lift the limit; True when it was exceeded."""
        exceeded = self._budget is not None and self._budget < 0
        self._budget = size
        return exceeded

    def _received(self, size: int) -> None:
        if self._budget is None:
            return
        self._budget -= size
        if self._budget < 0:
            raise ConnectionAbortedError("over the download limit")

    async def addresses(self, host: str, port: int) -> list[str]:
        """The addresses to dial, or ``BlockedTargetError`` when any of them is not public."""
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            self._problems[host.lower()] = NOT_FOUND
            raise
        found = list(dict.fromkeys(info[4][0].split("%", 1)[0] for info in infos))
        if not self._allow_private and not all(
            self._is_public(ipaddress.ip_address(address)) for address in found
        ):
            self._problems[host.lower()] = PRIVATE
            raise BlockedTargetError(host)
        return found

    async def _dial(self, host: str, port: int) -> tuple[Any, Any]:
        error: Exception | None = None
        for address in await self.addresses(host, port):
            try:
                return await asyncio.wait_for(
                    asyncio.open_connection(address, port, limit=_HEAD_LIMIT), _CONNECT_SECONDS
                )
            except (OSError, TimeoutError) as exc:
                error = exc
        self._problems[host.lower()] = UNREACHABLE
        raise error or OSError("no address")

    async def _serve(self, reader: Any, writer: Any) -> None:
        upstream: Any = None
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            method, target, version = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
            if method == "CONNECT":
                host, _, port = target.rpartition(":")
                source, upstream = await self._dial(host.strip("[]"), int(port))
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                await writer.drain()
                await asyncio.gather(
                    _pump(reader, upstream), _pump(source, writer, count=self._received)
                )
                return
            parts = urlsplit(target)
            if parts.scheme != "http" or not parts.hostname:
                raise ValueError("not an http request")
            source, upstream = await self._dial(parts.hostname, parts.port or 80)
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            upstream.write(_closing_head(f"{method} {path} {version}".encode("latin-1"), head))
            await upstream.drain()
            sending = asyncio.ensure_future(_send_body(reader, upstream, head))
            try:
                await _relay_answer(source, writer, self._received)
            finally:
                sending.cancel()
        except BlockedTargetError:
            await _refuse(writer, b"403 Forbidden")
        except (OSError, TimeoutError):
            await _refuse(writer, b"502 Bad Gateway")
        except (ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            await _refuse(writer, b"400 Bad Request")
        finally:
            for side in (upstream, writer):
                if side is not None:
                    with contextlib.suppress(Exception):
                        side.close()


def _headers(head: bytes) -> list[bytes]:
    return [line for line in head.split(b"\r\n")[1:] if line]


def _closing_head(first_line: bytes, head: bytes) -> bytes:
    """``head`` with a new first line, asking both sides to close after this exchange."""
    dropped = (b"connection:", b"proxy-connection:", b"keep-alive:", b"proxy-authorization:")
    kept = [line for line in _headers(head) if not line.lower().startswith(dropped)]
    return b"\r\n".join([first_line, *kept, b"Connection: close", b"", b""])


async def _send_body(reader: Any, upstream: Any, head: bytes) -> None:
    """Forward exactly this request's body, so nothing after it reaches the same server."""
    length = 0
    chunked = False
    for line in _headers(head):
        name, _, value = line.partition(b":")
        if name.lower() == b"content-length":
            length = int(value)
        elif name.lower() == b"transfer-encoding":
            chunked = b"chunked" in value.lower()
    if chunked:
        await _pump(reader, upstream, close=False)
        return
    while length > 0:
        data = await reader.read(min(length, 65_536))
        if not data:
            return
        length -= len(data)
        upstream.write(data)
        await upstream.drain()


async def _relay_answer(source: Any, writer: Any, count: Callable[[int], None]) -> None:
    while True:
        head = await source.readuntil(b"\r\n\r\n")
        first_line = head.split(b"\r\n", 1)[0]
        status = first_line.split(b" ", 2)[1:2]
        if status and status[0].startswith(b"1") and status[0] != b"101":
            continue
        writer.write(_closing_head(first_line, head))
        await writer.drain()
        await _pump(source, writer, count=count)
        return


async def _pump(
    reader: Any,
    writer: Any,
    *,
    close: bool = True,
    count: Callable[[int], None] | None = None,
) -> None:
    try:
        while data := await reader.read(65_536):
            if count is not None:
                count(len(data))
            writer.write(data)
            await writer.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        if close:
            with contextlib.suppress(Exception):
                writer.close()


async def _refuse(writer: Any, status: bytes) -> None:
    with contextlib.suppress(Exception):
        writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        await writer.drain()
