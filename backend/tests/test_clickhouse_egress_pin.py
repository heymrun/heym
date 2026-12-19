"""ClickHouse connections dial only addresses the egress guard accepts, at every hop."""

import ipaddress
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from app.services import clickhouse_pool, ssrf_guard
from app.services.clickhouse_service import ClickHouseService
from app.services.ssrf_guard import GuardedPoolManager, SsrfBlockedError

# Stand-ins for public ClickHouse hosts: the guard sees a public address, the socket reaches
# the local test server. Every other name and address goes through the real guard.
_PUBLIC_NAMES = frozenset({"clickhouse.example.test", "clickhouse-2.example.test"})
_REAL_RESOLVE = ssrf_guard._resolve_host_addresses
_REAL_PINNED = ssrf_guard._resolve_pinned_addresses


def _resolve(host: str, *args: Any) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    if host in _PUBLIC_NAMES:
        return [ipaddress.ip_address("93.184.216.34")]
    return _REAL_RESOLVE(host, *args)


def _pinned(host: str, *args: Any) -> list[tuple[socket.AddressFamily, str]]:
    if host in _PUBLIC_NAMES:
        return [(socket.AF_INET, "127.0.0.1")]
    return _REAL_PINNED(host, *args)


class _Server(ThreadingHTTPServer):
    def __init__(self, handler: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(("127.0.0.1", 0), handler)
        self.hits: list[str] = []
        self.redirect_status = 303
        self.redirect_location = ""

    @property
    def port(self) -> int:
        return int(self.server_address[1])


class _Handler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _server(self) -> _Server:
        assert isinstance(self.server, _Server)
        return self.server

    def log_message(self, *_args: Any) -> None:
        return None


class _InternalHandler(_Handler):
    """A loopback service the backend must never reach."""

    def _respond(self) -> None:
        self._server().hits.append(f"{self.command} {self.path}")
        self._reply(200, b"internal\n")

    def do_GET(self) -> None:  # noqa: N802
        self._respond()

    def do_POST(self) -> None:  # noqa: N802
        self._respond()


class _FakeClickHouseHandler(_Handler):
    """Answers clickhouse-connect's start-up queries, then the statement or a redirect."""

    def _respond(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode(errors="replace") if length else ""
        sql = parse_qs(urlparse(self.path).query).get("query", [""])[0] + " " + body
        server = self._server()
        server.hits.append(sql.strip())
        if "version()" in sql:
            self._reply(200, b"19.0\tUTC\n")
        elif "system.settings" in sql:
            self._reply(200, b"")
        elif server.redirect_location:
            self._reply(server.redirect_status, b"", {"Location": server.redirect_location})
        else:
            self._reply(200, b"ok\n")

    def do_GET(self) -> None:  # noqa: N802
        self._respond()

    def do_POST(self) -> None:  # noqa: N802
        self._respond()


class ClickHouseDialPinTests(unittest.TestCase):
    def setUp(self) -> None:
        for patcher in (
            patch.object(ssrf_guard.settings, "http_allow_private_urls", False),
            patch.object(ssrf_guard, "_resolve_host_addresses", _resolve),
            patch.object(ssrf_guard, "_resolve_pinned_addresses", _pinned),
            patch.object(clickhouse_pool, "_guarded_pool_manager", None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        clickhouse_pool.close_all_clients()
        self.addCleanup(clickhouse_pool.close_all_clients)
        self.internal = self._serve(_InternalHandler)
        self.clickhouse = self._serve(_FakeClickHouseHandler)

    def _serve(self, handler: type[BaseHTTPRequestHandler]) -> _Server:
        server = _Server(handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def _service(self, host: str = "clickhouse.example.test", port: int | None = None) -> Any:
        return ClickHouseService(
            {
                "host": host,
                "port": port or self.clickhouse.port,
                "username": "u",
                "password": "p",
            }
        )

    def test_statement_runs_through_the_pinned_transport(self) -> None:
        result = self._service().query("OPTIMIZE TABLE t")

        self.assertEqual(result, {"result": "ok", "success": True})
        (client,) = clickhouse_pool._clients.values()
        self.assertIsInstance(client.http, GuardedPoolManager)

    def test_redirect_to_a_loopback_address_is_refused(self) -> None:
        self.clickhouse.redirect_location = f"http://127.0.0.1:{self.internal.port}/admin"
        for status in (303, 307):
            with self.subTest(status=status):
                self.clickhouse.redirect_status = status
                clickhouse_pool.close_all_clients()

                with self.assertRaises(SsrfBlockedError):
                    self._service().query("OPTIMIZE TABLE t")
                with self.assertRaisesRegex(ValueError, "is not allowed"):
                    self._service().test_connection()

        self.assertEqual(self.internal.hits, [])

    def test_redirect_between_public_hosts_still_works(self) -> None:
        second = self._serve(_FakeClickHouseHandler)
        self.clickhouse.redirect_status = 307
        self.clickhouse.redirect_location = f"http://clickhouse-2.example.test:{second.port}/"

        result = self._service().query("OPTIMIZE TABLE t")

        self.assertEqual(result, {"result": "ok", "success": True})
        self.assertIn("OPTIMIZE TABLE t", second.hits)

    def test_host_parsed_differently_by_the_transport_cannot_reach_loopback(self) -> None:
        service = self._service(host=f"127.0.0.1:{self.internal.port}\\@8.8.8.8", port=8123)

        with self.assertRaisesRegex(ValueError, "is not allowed"):
            service.test_connection()

        self.assertEqual(self.internal.hits, [])

    def test_https_dial_is_pinned_too(self) -> None:
        manager = GuardedPoolManager()
        self.addCleanup(manager.clear)

        with self.assertRaises(SsrfBlockedError):
            manager.request("GET", f"https://127.0.0.1:{self.internal.port}/", retries=False)

        self.assertEqual(self.internal.hits, [])


class ClickHouseTransportSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch.object(clickhouse_pool, "_guarded_pool_manager", None)
        patcher.start()
        self.addCleanup(patcher.stop)
        clickhouse_pool.close_all_clients()
        self.addCleanup(clickhouse_pool.close_all_clients)

    def _client_kwargs(self, *, allow_private_urls: bool) -> dict[str, Any]:
        get_client = MagicMock()
        with (
            patch.object(ssrf_guard.settings, "http_allow_private_urls", allow_private_urls),
            patch.object(clickhouse_pool.clickhouse_connect, "get_client", get_client),
        ):
            clickhouse_pool.get_clickhouse_client(
                host="clickhouse.example.test",
                port=8123,
                username="u",
                password="p",
                database="default",
                secure=False,
            )
        return get_client.call_args.kwargs

    def test_guard_on_uses_the_pinned_pool_manager(self) -> None:
        kwargs = self._client_kwargs(allow_private_urls=False)

        self.assertIsInstance(kwargs["pool_mgr"], GuardedPoolManager)

    def test_opt_out_keeps_the_library_transport(self) -> None:
        kwargs = self._client_kwargs(allow_private_urls=True)

        self.assertNotIn("pool_mgr", kwargs)


if __name__ == "__main__":
    unittest.main()
