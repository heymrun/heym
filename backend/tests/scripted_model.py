"""A model at the HTTP transport that answers a test's turns in order, in each provider's format."""

import json
import socket
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.db.models import CredentialType
from app.services.encryption import encrypt_config
from app.services.workflow_executor import WorkflowExecutor

# A turn is a text, or the tool the model calls and its arguments.
Turn = str | tuple[str, dict]


def _credential(credential_type: CredentialType, **config: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        type=credential_type,
        name="Scripted model",
        encrypted_config=encrypt_config({"api_key": "sk-test", **config}),
    )


_OPENAI = _credential(CredentialType.openai)
_OPENCODE = _credential(CredentialType.custom, base_url="https://opencode.ai/zen/go/v1")
_CREDENTIALS = {str(credential.id): credential for credential in (_OPENAI, _OPENCODE)}

# What an agent step sets to talk to each kind of API.
PROVIDERS: dict[str, dict] = {
    "chat": {"credentialId": str(_OPENAI.id), "model": "gpt-4o"},
    "responses": {"credentialId": str(_OPENAI.id), "model": "gpt-4o", "responsesApiEnabled": True},
    "messages": {"credentialId": str(_OPENCODE.id), "model": "claude-haiku-4-5"},
    "gemini": {"credentialId": str(_OPENCODE.id), "model": "gemini-3-flash"},
}

_real_getaddrinfo = socket.getaddrinfo
_real_credential = WorkflowExecutor._get_accessible_credential


def _getaddrinfo(host: str, *args: object, **kwargs: object) -> list:
    if host in ("api.openai.com", "opencode.ai"):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.2.161", 443))]
    return _real_getaddrinfo(host, *args, **kwargs)


def _find_credential(executor: WorkflowExecutor, db: object, credential_id: object) -> object:
    scripted = _CREDENTIALS.get(str(credential_id))
    return scripted or _real_credential(executor, db, credential_id)


def _chat(turn: Turn, call_id: str) -> dict:
    message: dict = {"role": "assistant", "content": turn if isinstance(turn, str) else None}
    if not isinstance(turn, str):
        function = {"name": turn[0], "arguments": json.dumps(turn[1])}
        message["tool_calls"] = [{"id": call_id, "type": "function", "function": function}]
    reason = "stop" if isinstance(turn, str) else "tool_calls"
    return {
        "id": "chat-1",
        "object": "chat.completion",
        "created": 0,
        "model": "scripted",
        "choices": [{"index": 0, "message": message, "finish_reason": reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
    }


def _responses(turn: Turn, call_id: str) -> dict:
    if isinstance(turn, str):
        text = {"type": "output_text", "text": turn, "annotations": []}
        item = {
            "type": "message",
            "id": f"msg_{call_id}",
            "role": "assistant",
            "status": "completed",
            "content": [text],
        }
    else:
        item = {
            "type": "function_call",
            "id": f"fc_{call_id}",
            "call_id": call_id,
            "name": turn[0],
            "arguments": json.dumps(turn[1]),
            "status": "completed",
        }
    return {
        "id": "resp-1",
        "object": "response",
        "created_at": 0,
        "model": "scripted",
        "status": "completed",
        "output": [item],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
    }


def _messages(turn: Turn, call_id: str) -> dict:
    block = (
        {"type": "text", "text": turn}
        if isinstance(turn, str)
        else {"type": "tool_use", "id": call_id, "name": turn[0], "input": turn[1]}
    )
    return {
        "id": "msg-1",
        "type": "message",
        "role": "assistant",
        "model": "scripted",
        "content": [block],
        "stop_reason": "end_turn" if isinstance(turn, str) else "tool_use",
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 2},
    }


def _gemini(turn: Turn, _call_id: str) -> dict:
    part = (
        {"text": turn}
        if isinstance(turn, str)
        else {"functionCall": {"name": turn[0], "args": turn[1]}}
    )
    content = {"role": "model", "parts": [part]}
    return {
        "candidates": [{"content": content, "finishReason": "STOP", "index": 0}],
        "usageMetadata": {
            "promptTokenCount": 10,
            "candidatesTokenCount": 2,
            "totalTokenCount": 12,
        },
        "modelVersion": "scripted",
    }


class ScriptedModel:
    """Give it the turns, use it as a context manager, read ``sent`` afterwards."""

    def __init__(self, *turns: Turn) -> None:
        self.turns = list(turns)
        self.sent: list[dict] = []
        self._patches = (
            patch("socket.getaddrinfo", _getaddrinfo),
            patch("httpx.HTTPTransport.handle_request", lambda _transport, req: self._answer(req)),
            patch.object(WorkflowExecutor, "_get_accessible_credential", _find_credential),
            patch("app.services.llm_service.record_llm_trace"),
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(json.loads(request.content))
        if not self.turns:
            raise AssertionError("The model was asked once more than the test expects")
        turn = self.turns.pop(0)
        path = request.url.path
        for ending, encode in (
            ("/chat/completions", _chat),
            ("/responses", _responses),
            ("/messages", _messages),
            (":generateContent", _gemini),
        ):
            if path.endswith(ending):
                body = encode(turn, f"call_{len(self.sent)}")
                return httpx.Response(200, json=body, request=request)
        raise AssertionError(f"Unknown model address {path}")

    def last_request(self) -> str:
        return json.dumps(self.sent[-1], ensure_ascii=False)

    def __enter__(self) -> "ScriptedModel":
        for patcher in self._patches:
            patcher.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        for patcher in reversed(self._patches):
            patcher.stop()
