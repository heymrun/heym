"""The proxy that is the browser's only way out of its sandbox."""

import asyncio
import contextlib
import socket
from typing import Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from app.services.chat_browser.egress import (
    NOT_FOUND,
    PRIVATE,
    UNREACHABLE,
    BlockedTargetError,
    EgressProxy,
)
from app.services.ssrf_guard import _is_public_address


async def _ask(port: int, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    await writer.drain()
    answer = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    return answer


class EgressProxyTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.received: list[bytes] = []
        server = await asyncio.start_server(self._origin, "127.0.0.1", 0)
        self.addAsyncCleanup(self._close, server)
        self.origin_port = server.sockets[0].getsockname()[1]

    @staticmethod
    async def _close(server: asyncio.Server) -> None:
        server.close()

    async def _origin(self, reader: Any, writer: Any) -> None:
        """A keep-alive server: it answers and leaves the connection open."""
        with contextlib.suppress(asyncio.IncompleteReadError, ConnectionError):
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                self.received.append(head)
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nok"
                )
                await writer.drain()
                if b"Connection: close" in head:
                    writer.close()
                    return

    async def _proxy(self, **options: Any) -> tuple[EgressProxy, int]:
        proxy = EgressProxy(_is_public_address, **options)
        port = await proxy.start()
        self.addAsyncCleanup(proxy.stop)
        return proxy, port

    async def test_private_targets_are_refused_on_both_paths(self) -> None:
        proxy, port = await self._proxy()
        for host in ("127.0.0.1", "localhost", "[::1]", "169.254.169.254", "10.0.0.5"):
            target = f"{host}:{self.origin_port}".encode()
            with self.subTest(host=host):
                plain = await _ask(port, b"GET http://" + target + b"/ HTTP/1.1\r\n\r\n")
                tunnel = await _ask(port, b"CONNECT " + target + b" HTTP/1.1\r\n\r\n")
                self.assertIn(b"403", plain.split(b"\r\n")[0])
                self.assertIn(b"403", tunnel.split(b"\r\n")[0])
        self.assertEqual(self.received, [])
        self.assertEqual(proxy.problem("10.0.0.5"), PRIVATE)
        proxy.forget()
        self.assertEqual(proxy.problem("10.0.0.5"), "")

    async def test_one_private_answer_refuses_the_host(self) -> None:
        proxy, _port = await self._proxy()
        answers = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 80)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.4", 80)),
        ]
        with patch("socket.getaddrinfo", return_value=answers):
            with self.assertRaises(BlockedTargetError):
                await proxy.addresses("rebind.example", 80)

    async def test_the_checked_address_is_the_one_dialed(self) -> None:
        proxy, _port = await self._proxy()
        dialed: list[str] = []

        async def connect(address: str, *_args: Any, **_options: Any) -> None:
            dialed.append(address)
            raise OSError("refused")

        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]
        with (
            patch("socket.getaddrinfo", return_value=public),
            patch("asyncio.open_connection", connect),
        ):
            with self.assertRaises(OSError):
                await proxy._dial("site.example", 443)
        self.assertEqual(dialed, ["93.184.215.14"])
        self.assertEqual(proxy.problem(), UNREACHABLE)

    async def test_each_connection_carries_one_request(self) -> None:
        """A browser reuses a proxy connection for other hosts; those need their own check."""
        _proxy, port = await self._proxy(allow_private=True)
        target = f"127.0.0.1:{self.origin_port}".encode()
        first = (
            b"GET http://" + target + b"/a?b=1 HTTP/1.1\r\nHost: x\r\n"
            b"Proxy-Connection: keep-alive\r\n\r\n"
        )
        second = b"GET http://internal.example/secret HTTP/1.1\r\nHost: internal.example\r\n\r\n"
        answer = await _ask(port, first + second)
        self.assertEqual(answer.count(b"HTTP/1.1 200"), 1)
        self.assertIn(b"Connection: close", answer)
        self.assertNotIn(b"keep-alive", answer)
        self.assertEqual(len(self.received), 1)
        self.assertTrue(self.received[0].startswith(b"GET /a?b=1 HTTP/1.1\r\nHost: x\r\n"))
        self.assertNotIn(b"Proxy-Connection", self.received[0])

    async def test_a_tunnel_passes_bytes_both_ways(self) -> None:
        _proxy, port = await self._proxy(allow_private=True)
        target = f"127.0.0.1:{self.origin_port}".encode()
        answer = await _ask(
            port,
            b"CONNECT "
            + target
            + b" HTTP/1.1\r\n\r\n"
            + b"GET / HTTP/1.1\r\nConnection: close\r\n\r\n",
        )
        self.assertIn(b"200 Connection established", answer)
        self.assertTrue(answer.endswith(b"ok"))

    async def test_a_download_limit_counts_what_comes_in_and_is_lifted_again(self) -> None:
        proxy, port = await self._proxy(allow_private=True)
        target = f"127.0.0.1:{self.origin_port}".encode()
        plain = b"GET http://" + target + b"/ HTTP/1.1\r\nHost: x\r\n\r\n"
        tunnel = b"CONNECT " + target + b" HTTP/1.1\r\n\r\nGET / HTTP/1.1\r\n\r\n"
        for request in (plain, tunnel):
            with self.subTest(request=request[:7]):
                proxy.limit(1)
                self.assertFalse((await _ask(port, request)).endswith(b"ok"))
                self.assertTrue(proxy.limit(10_000))
        self.assertTrue((await _ask(port, plain)).endswith(b"ok"))
        self.assertFalse(proxy.limit(None))
        self.assertTrue((await _ask(port, plain)).endswith(b"ok"))

    async def test_an_unknown_host_and_a_broken_request(self) -> None:
        proxy, port = await self._proxy()
        with patch("socket.getaddrinfo", side_effect=socket.gaierror("unknown")):
            answer = await _ask(port, b"CONNECT nope.example:443 HTTP/1.1\r\n\r\n")
        self.assertIn(b"502", answer.split(b"\r\n")[0])
        self.assertEqual(proxy.problem("nope.example"), NOT_FOUND)
        self.assertIn(b"400", (await _ask(port, b"nonsense\r\n\r\n")).split(b"\r\n")[0])
