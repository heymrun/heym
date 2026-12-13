"""Chat's ``load_url`` refuses internal targets before any browser starts.

The model chooses the URL, and a page or a file can try to steer it at loopback, private,
link-local or cloud-metadata addresses. The URL the tool receives goes through the HTTP
node's SSRF guard; ``HEYM_HTTP_ALLOW_PRIVATE_URLS=true`` lifts the address block as it does
for the HTTP node. Redirects the browser follows afterwards are out of scope by decision
(2026-12-13), as for the Playwright node.
"""

import json
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from app.api import chat_files
from app.api.chat_files import ChatFileTools
from app.config import settings
from app.services.web_page_loader import WebPage

_INTERNAL = (
    "http://127.0.0.1:8080/admin",
    "localhost:3000/admin",
    "http://169.254.169.254/latest/meta-data/",
    "10.0.0.5/internal",
    "http://[::1]/",
    "http://0.0.0.0/",
    "http://100.100.100.200/latest/meta-data/",
    "file:///etc/passwd",
)


class LoadUrlPrivateTargetTests(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        patcher = patch("app.services.file_sandbox.workspace.sandbox_root", return_value=root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        user = SimpleNamespace(id=uuid.uuid4(), email="a@example.com")
        self.chat = ChatFileTools(user=user, conversation_id=uuid.uuid4())

    async def test_internal_targets_are_refused_and_audited_as_denied(self) -> None:
        for url in _INTERNAL:
            with (
                self.subTest(url=url),
                patch.object(settings, "http_allow_private_urls", False),
                patch.object(chat_files, "load_page") as load,
                patch.object(chat_files, "audit") as audit,
            ):
                outcome = await self.chat.call("load_url", {"url": url})
                self.assertEqual(outcome.status, "error")
                self.assertFalse(json.loads(outcome.result)["ok"])
                load.assert_not_called()
                self.assertEqual(audit.call_args.kwargs["outcome"], "denied")
                self.assertFalse(self.chat.workspace.web_pages())

    async def test_the_opt_out_flag_lets_an_internal_target_through(self) -> None:
        page = WebPage(
            url="http://127.0.0.1:8080/",
            final_url="http://127.0.0.1:8080/",
            title="",
            status=200,
            text="internal",
            total_chars=8,
        )
        with (
            patch.object(settings, "http_allow_private_urls", True),
            patch.object(chat_files, "load_page", return_value=page) as load,
            patch.object(chat_files, "audit"),
        ):
            outcome = await self.chat.call("load_url", {"url": "http://127.0.0.1:8080/"})
        self.assertEqual(outcome.status, "success")
        load.assert_called_once_with("http://127.0.0.1:8080/")

    async def test_the_scheme_check_still_applies_with_the_opt_out(self) -> None:
        with (
            patch.object(settings, "http_allow_private_urls", True),
            patch.object(chat_files, "load_page") as load,
            patch.object(chat_files, "audit"),
        ):
            outcome = await self.chat.call("load_url", {"url": "file:///etc/passwd"})
        self.assertEqual(outcome.status, "error")
        load.assert_not_called()
