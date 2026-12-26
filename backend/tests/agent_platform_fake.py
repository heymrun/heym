"""A stand-in for Google's model APIs that records each request the real SDK client sends."""

from __future__ import annotations

import json
import unittest
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import openai

from app.db.models import CredentialType
from app.services.llm_chat_bridge import forget_remembered_turns

KEY = "test-agent-platform-key"
PROJECT = "demo-project"
CONFIG = {"api_key": KEY, "project_id": PROJECT, "location": "global"}
BASE = (
    "https://aiplatform.googleapis.com/v1/projects/demo-project/locations/global/publishers/google"
)
MODEL = "gemini-helium"
MODEL_URL = f"{BASE}/models/{MODEL}:generateContent"
AI_STUDIO_CHAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"


def signed_text(text: str, signature: str = "sig-text") -> dict[str, Any]:
    """A text part as Agent Platform answers it."""
    return {"text": text, "thoughtSignature": signature}


def answer(*parts: dict[str, Any]) -> dict[str, Any]:
    """A generateContent answer with the usage of the request this feature was built from."""
    return {
        "candidates": [
            {"content": {"role": "model", "parts": list(parts)}, "finishReason": "STOP"}
        ],
        "usageMetadata": {
            "promptTokenCount": 36,
            "candidatesTokenCount": 10,
            "thoughtsTokenCount": 16,
            "totalTokenCount": 62,
        },
        "modelVersion": MODEL,
    }


def chat_answer(text: str) -> dict[str, Any]:
    """A Chat Completions answer, as AI Studio's OpenAI-compatible endpoint sends it."""
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 0,
        "model": "gemini-2.5-flash",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": text},
            }
        ],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
    }


def google_credential(config: dict[str, Any] | None = None) -> SimpleNamespace:
    """A Google credential row whose stored config is readable without decryption."""
    return SimpleNamespace(
        id=uuid.uuid4(),
        name="Gemini on Google Cloud",
        type=CredentialType.google,
        encrypted_config=dict(config or CONFIG),
    )


class FakeGoogle:
    """Answers each request with the next queued body, then keeps repeating the last one."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answers: list[tuple[int, dict[str, Any]]] = []

    def will_answer(self, *bodies: dict[str, Any], status: int = 200) -> None:
        self.answers.extend((status, body) for body in bodies)

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return httpx.Response(status, json=body)

    @property
    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]

    def body(self, index: int = -1) -> dict[str, Any]:
        return json.loads(self.requests[index].content)


class FakeGoogleCase(unittest.IsolatedAsyncioTestCase):
    """Every OpenAI client built in the test talks to `self.google` instead of the network."""

    def setUp(self) -> None:
        self.google = FakeGoogle()
        forget_remembered_turns()
        self.addCleanup(forget_remembered_turns)

        def client(**kwargs: Any) -> openai.OpenAI:
            http_client = httpx.Client(transport=httpx.MockTransport(self.google.respond))
            self.addCleanup(http_client.close)
            return openai.OpenAI(**{**kwargs, "http_client": http_client, "max_retries": 0})

        patcher = patch("app.services.openai_client.OpenAI", side_effect=client)
        patcher.start()
        self.addCleanup(patcher.stop)

    def patch(self, target: str, *args: Any, **kwargs: Any) -> Any:
        """Patch `target` until the test ends."""
        patcher = patch(target, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def assert_agent_platform_request(self, request: httpx.Request, url: str = MODEL_URL) -> None:
        """The URL is the model's, and the key travels only as `x-goog-api-key`."""
        self.assertEqual(str(request.url), url)
        self.assertEqual(request.headers.get("x-goog-api-key"), KEY)
        self.assertNotIn("authorization", request.headers)
        self.assertNotIn(KEY, str(request.url))
        self.assertNotIn(KEY, request.content.decode())
