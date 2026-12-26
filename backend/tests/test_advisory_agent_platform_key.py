"""An Agent Platform API key travels in one request header and shows up nowhere else."""

import json
import logging
import unittest
import uuid
from unittest.mock import MagicMock, patch

import httpx

from app.api.credentials import get_masked_value, get_public_credential_fields
from app.db.models import CredentialType
from app.services.google_endpoint import is_agent_platform_base_url
from app.services.llm_service import LLMService
from app.services.llm_trace import LLMTraceContext
from app.services.openai_client import create_google_client
from tests.agent_platform_fake import (
    BASE,
    CONFIG,
    KEY,
    MODEL,
    FakeGoogleCase,
    answer,
    signed_text,
)

INSPECT = {"name": "inspect", "parameters": {"type": "object", "properties": {}}}


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.text: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.text.append(self.format(record))


class TestAgentPlatformKeyStaysPrivate(FakeGoogleCase):
    def setUp(self) -> None:
        super().setUp()
        self.trace = self.patch("app.services.llm_service.record_llm_trace")
        self.records = _Records()
        root = logging.getLogger()
        levels = {name: logging.getLogger(name).level for name in ("", "openai", "httpx", "app")}
        root.addHandler(self.records)
        self.addCleanup(root.removeHandler, self.records)
        for name, level in levels.items():
            logging.getLogger(name).setLevel(logging.DEBUG)
            self.addCleanup(logging.getLogger(name).setLevel, level)

    def _service(self) -> LLMService:
        return LLMService(
            CredentialType.google,
            KEY,
            BASE,
            trace_context=LLMTraceContext(user_id=uuid.uuid4(), credential_id=uuid.uuid4()),
        )

    def _assert_private(self, *values: object) -> None:
        self.assertTrue(self.records.text, "nothing was logged, so this proves nothing")
        self.assertNotIn(KEY, "\n".join(self.records.text))
        self.assertTrue(self.trace.call_args_list)
        self.assertNotIn(KEY, repr(self.trace.call_args_list))
        for value in values:
            self.assertNotIn(KEY, repr(value))

    async def test_a_tool_run(self) -> None:
        call = {"functionCall": {"name": "inspect", "args": {}}, "thoughtSignature": "sig"}
        self.google.will_answer(answer(call), answer(signed_text("Done")))

        result = await self._service().execute_with_tools(
            MODEL, None, "inspect", [INSPECT], MagicMock(return_value={"ok": True})
        )

        for request in self.google.requests:
            self.assert_agent_platform_request(request)
        self._assert_private(result)

    async def test_a_refused_request(self) -> None:
        self.google.will_answer(
            {"error": {"code": 403, "message": "IP address restriction."}}, status=403
        )

        with self.assertRaises(Exception) as raised:
            await self._service().execute(MODEL, None, "hi")

        self.assertIn("IP address restriction.", str(raised.exception))
        self._assert_private(raised.exception, raised.exception.__cause__)

    async def test_a_refused_image_request(self) -> None:
        real_client = httpx.AsyncClient

        def refuse(request: httpx.Request) -> httpx.Response:
            self.assertNotIn(KEY, str(request.url))
            return httpx.Response(403, json={"error": {"message": "IP address restriction."}})

        with patch(
            "app.services.llm_service.httpx.AsyncClient",
            side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(refuse), **kwargs
            ),
        ):
            result = await self._service().execute_image_generation(MODEL, "a cat")

        self.assertIn("IP address restriction.", result["error"])
        self._assert_private(result)

    def test_the_client_never_holds_the_key_as_a_bearer_token(self) -> None:
        client = create_google_client(api_key=KEY, base_url=BASE)

        self.assertNotEqual(client.api_key, KEY)
        self.assertNotIn(KEY, repr(client.auth_headers))

    def test_the_api_answers_show_a_mask_only(self) -> None:
        shown = json.dumps(
            [
                get_masked_value(CredentialType.google, CONFIG),
                get_public_credential_fields(CredentialType.google, CONFIG),
            ]
        )
        self.assertNotIn(KEY, shown)

    def test_a_key_is_never_sent_to_a_host_a_config_names(self) -> None:
        self.google.will_answer(answer(signed_text("Hi!")))
        lookalike = BASE.replace("googleapis.com", "googleapis.com.evil.example")
        self.assertFalse(is_agent_platform_base_url(lookalike))

        client = create_google_client(api_key=KEY, base_url=lookalike)

        self.assertEqual(client.base_url.host, "generativelanguage.googleapis.com")


if __name__ == "__main__":
    unittest.main()
