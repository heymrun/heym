"""Gemini generateContent transport for hosts that serve Gemini on Google's own API only.

Google's Agent Platform takes an API key on this API alone. OpenCode Go answers 400
`ModelProtocolUnsupported` for Gemini on Chat Completions, Responses and Messages; the model lives
at `.../google/v1beta/models/<id>:generateContent`. The request goes through the OpenAI client's
generic `post`, so the guarded HTTP client, the Heym User-Agent and the `x-opencode-session` header
apply as they do on every other path.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
import mimetypes
import re
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx
from openai import APIStatusError

from app.services.google_endpoint import (
    agent_platform_model_url,
    agent_platform_thinking_level,
    is_agent_platform_base_url,
)
from app.services.image_input import load_image_bytes
from app.services.json_output import json_instruction, unwrap_json_fence
from app.services.llm_transport import (
    ModelProtocolError,
    RequestOpts,
    ToolCall,
    ToolResult,
    TurnResult,
    is_protocol_unsupported,
)

logger = logging.getLogger(__name__)

# The gateway path for Google's API; the credential's own base URL points at /v1.
GOOGLE_PATH = "/inference/go/google/v1beta/models"
# Google's documented opt-out for a function call whose signature was not kept.
GEMINI_SKIP_SIGNATURE = "skip_thought_signature_validator"
_DATA_URI = re.compile(r"^data:([^;,]+);base64,(.*)$", re.DOTALL)
_TOOL_MODES = {"auto": "AUTO", "none": "NONE", "required": "ANY"}
# Declarations are an OpenAPI subset; the rest of JSON Schema is answered with 400.
_UNSUPPORTED_SCHEMA_KEYS = frozenset(
    {"additionalProperties", "$schema", "default", "examples", "title", "$defs", "definitions"}
)


@dataclass
class GeminiHistory:
    """`system` is a request field on this API, so it stays out of the contents."""

    system: str | None = None
    contents: list[dict[str, Any]] = field(default_factory=list)


def _clean_schema(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if key in _UNSUPPORTED_SCHEMA_KEYS:
                continue
            if key == "properties" and isinstance(item, dict):
                # These keys are parameter names, which may spell a schema keyword.
                cleaned[key] = {name: _clean_schema(schema) for name, schema in item.items()}
            else:
                cleaned[key] = _clean_schema(item)
        return cleaned
    if isinstance(value, list):
        return [_clean_schema(item) for item in value]
    return value


def _resolve_ref(root: dict[str, Any], ref: str) -> dict[str, Any] | None:
    if not ref.startswith("#/"):
        return None
    node: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, dict) else None


def _inline_refs(value: Any, root: dict[str, Any], expanding: frozenset[str] = frozenset()) -> Any:
    """Put the schema each local `$ref` names in its place; declarations cannot point.

    A reference that names nothing, or one back into a schema it is inside, is dropped.
    """
    if isinstance(value, list):
        return [_inline_refs(item, root, expanding) for item in value]
    if not isinstance(value, dict):
        return value
    ref = value.get("$ref")
    if not isinstance(ref, str):
        return {key: _inline_refs(item, root, expanding) for key, item in value.items()}
    siblings = {key: item for key, item in value.items() if key != "$ref"}
    target = None if ref in expanding else _resolve_ref(root, ref)
    if target is None:
        return _inline_refs(siblings, root, expanding)
    return _inline_refs({**target, **siblings}, root, expanding | {ref})


def _declaration_schema(parameters: dict[str, Any]) -> Any:
    return _clean_schema(_inline_refs(parameters, parameters))


def _image_part(image: str) -> dict[str, Any]:
    match = _DATA_URI.match(image)
    if match:
        return {"inlineData": {"mimeType": match.group(1), "data": match.group(2)}}
    mime = mimetypes.guess_type(urlsplit(image).path)[0] or "image/jpeg"
    return {"fileData": {"mimeType": mime, "fileUri": image}}


def _inline_linked_images(contents: list[dict[str, Any]]) -> None:
    """Put linked images into the request, because Google does not fetch every public address.

    It refuses a page whose robots.txt keeps crawlers out. What cannot be loaded here stays a
    link, so Google says what is wrong with it.
    """
    for content in contents:
        for part in content.get("parts") or []:
            uri = str((part.get("fileData") or {}).get("fileUri") or "")
            if not uri.startswith(("http://", "https://")):
                continue
            try:
                data, mime_type = load_image_bytes(uri, subject="Image input")
            except Exception as exc:
                logger.info("Leaving a linked image to Google: %s", type(exc).__name__)
                continue
            if mime_type.startswith("image/"):
                del part["fileData"]
                part["inlineData"] = {
                    "mimeType": mime_type,
                    "data": base64.b64encode(data).decode("ascii"),
                }


def _redact_images(contents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    redacted = copy.deepcopy(contents)
    for content in redacted:
        for part in content.get("parts") or []:
            inline = part.get("inlineData") if isinstance(part, dict) else None
            if isinstance(inline, dict):
                inline["data"] = "[base64]"
    return redacted


def _response_object(output: str) -> dict[str, Any]:
    """A function response must be a JSON object; a JSON object result passes through."""
    try:
        parsed = json.loads(output)
    except (json.JSONDecodeError, TypeError):
        parsed = None
    return parsed if isinstance(parsed, dict) else {"result": output}


def _in_googles_words(exc: APIStatusError) -> APIStatusError:
    """The same error with Google's message as its text, not the whole error body.

    The message is what helps: which IP address a key refused, which API it may not call, or which
    quota ran out. The body stays on the error for code that reads it.
    """
    body = exc.body if isinstance(exc.body, dict) else {}
    nested = body.get("error") if isinstance(body.get("error"), dict) else body
    message = nested.get("message")
    if not isinstance(message, str) or not message.strip():
        return exc
    return type(exc)(
        f"Error code: {exc.status_code} - {message.strip()}", response=exc.response, body=exc.body
    )


def without_thought_signatures(contents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A stored history another Gemini model can continue.

    A thought signature can only be validated by the model that wrote it. Function calls must
    carry one, so they get Google's documented opt-out; other parts lose theirs.
    """
    contents = copy.deepcopy(contents)
    for content in contents:
        for part in content.get("parts") or []:
            if "thoughtSignature" not in part:
                continue
            if "functionCall" in part:
                part["thoughtSignature"] = GEMINI_SKIP_SIGNATURE
            else:
                del part["thoughtSignature"]
    return contents


class GeminiTransport:
    """POST generateContent. Stateless: the full conversation goes out every turn."""

    name = "generateContent"
    carries_response_format = False

    def __init__(self, *, agent_platform: bool = False) -> None:
        self.agent_platform = agent_platform

    def new_history(self) -> GeminiHistory:
        return GeminiHistory()

    def start(
        self,
        *,
        system_instruction: str | None,
        conversation_history: list[dict[str, str]] | None,
        user_message: str,
        image_input: str | None,
    ) -> GeminiHistory:
        history = GeminiHistory(system=system_instruction or None)
        for msg in conversation_history or []:
            if not msg.get("content"):
                continue
            role = "model" if msg["role"] == "assistant" else "user"
            history.contents.append({"role": role, "parts": [{"text": msg["content"]}]})
        parts: list[dict[str, Any]] = [{"text": user_message}]
        if image_input:
            parts.append(_image_part(image_input))
        history.contents.append({"role": "user", "parts": parts})
        return history

    def load(self, raw: list[dict[str, Any]], system_instruction: str | None) -> GeminiHistory:
        return GeminiHistory(system=system_instruction or None, contents=copy.deepcopy(raw))

    def dump(self, history: GeminiHistory) -> list[dict[str, Any]]:
        return history.contents

    @staticmethod
    def _translate_tool(tool: dict[str, Any]) -> dict[str, Any]:
        fn = tool.get("function") or {}
        return {
            "name": fn.get("name", ""),
            "description": fn.get("description", ""),
            "parameters": _declaration_schema(
                fn.get("parameters") or {"type": "object", "properties": {}}
            ),
        }

    def build_kwargs(
        self,
        *,
        model: str,
        history: GeminiHistory,
        tools: list[dict[str, Any]] | None,
        opts: RequestOpts,
    ) -> dict[str, Any]:
        system = history.system
        instruction = json_instruction(opts.response_format)
        if instruction:
            system = f"{system}\n\n{instruction}" if system else instruction
        body: dict[str, Any] = {"contents": history.contents}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [self._translate_tool(t) for t in tools]}]
            mode = _TOOL_MODES.get(opts.tool_choice or "auto", "AUTO")
            body["toolConfig"] = {"functionCallingConfig": {"mode": mode}}
        generation: dict[str, Any] = {}
        if opts.temperature is not None:
            generation["temperature"] = min(max(opts.temperature, 0.0), 2.0)
        if opts.max_tokens:
            generation["maxOutputTokens"] = opts.max_tokens
        if generation:
            body["generationConfig"] = generation
        if opts.extra_body is not None:
            body.update(copy.deepcopy(opts.extra_body))
        if self.agent_platform:
            self._set_thinking(body, model, opts)
        return body

    @staticmethod
    def _set_thinking(body: dict[str, Any], model: str, opts: RequestOpts) -> None:
        """Turn the reasoning effort into Google's thinking level, unless extra params set one.

        `disable_reasoning` is Heym's own hint, which Google refuses as an unknown field. These
        models always think, so it asks for the lowest level.
        """
        quick = body.pop("disable_reasoning", None)
        level = agent_platform_thinking_level(
            model, opts.reasoning_effort or ("none" if quick else None)
        )
        generation = body.get("generationConfig") or {}
        if level and isinstance(generation, dict) and "thinkingConfig" not in generation:
            body["generationConfig"] = {**generation, "thinkingConfig": {"thinkingLevel": level}}

    @staticmethod
    def _endpoint(client: Any, model: str) -> str:
        if is_agent_platform_base_url(client.base_url):
            return agent_platform_model_url(client.base_url, model)
        base = httpx.URL(str(client.base_url))
        return f"{base.scheme}://{base.netloc.decode()}{GOOGLE_PATH}/{model}:generateContent"

    def create(
        self,
        *,
        client: Any,
        model: str,
        history: GeminiHistory,
        tools: list[dict[str, Any]] | None,
        opts: RequestOpts,
    ) -> TurnResult:
        self.agent_platform = is_agent_platform_base_url(client.base_url)
        if self.agent_platform:
            _inline_linked_images(history.contents)
        body = self.build_kwargs(model=model, history=history, tools=tools, opts=opts)
        try:
            response = client.post(self._endpoint(client, model), cast_to=httpx.Response, body=body)
        except Exception as exc:
            if is_protocol_unsupported(exc):
                raise ModelProtocolError(
                    f"The gateway does not serve {model} over Google's generateContent API. "
                    f"Pick a model it serves over Chat Completions or the Responses API."
                ) from exc
            if isinstance(exc, APIStatusError) and self.agent_platform:
                raise _in_googles_words(exc) from exc
            raise
        turn = self.to_turn(response.json())
        if json_instruction(opts.response_format):
            turn.text = unwrap_json_fence(turn.text)
        return turn

    def to_turn(self, payload: dict[str, Any]) -> TurnResult:
        candidates = payload.get("candidates") or []
        if not candidates:
            reason = (payload.get("promptFeedback") or {}).get("blockReason") or "no candidates"
            raise ValueError(f"Gemini returned no answer ({reason}).")
        candidate = candidates[0]
        parts = list((candidate.get("content") or {}).get("parts") or [])
        text = "".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought"))
        tool_calls: list[ToolCall] = []
        for part in parts:
            call = part.get("functionCall")
            if not isinstance(call, dict):
                continue
            # The id goes back into the stored part so the result can name its function.
            call.setdefault("id", f"call_{uuid.uuid4().hex[:12]}")
            tool_calls.append(
                ToolCall(
                    id=call["id"],
                    name=call.get("name", ""),
                    arguments=json.dumps(call.get("args") or {}),
                )
            )
        usage = payload.get("usageMetadata") or {}
        prompt_tokens = usage.get("promptTokenCount") or 0
        completion_tokens = (usage.get("candidatesTokenCount") or 0) + (
            usage.get("thoughtsTokenCount") or 0
        )
        return TurnResult(
            text=text,
            tool_calls=tool_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            finish_reason=candidate.get("finishReason"),
            raw_items=parts,
        )

    def final_text(self, turn: TurnResult) -> str:
        return turn.text

    def last_item_is_tool_result(self, history: GeminiHistory) -> bool:
        if not history.contents:
            return False
        last = history.contents[-1]
        return last.get("role") == "user" and any(
            "functionResponse" in part for part in last.get("parts") or []
        )

    def append_turn(self, history: GeminiHistory, turn: TurnResult) -> None:
        """Parts go back verbatim: Gemini rejects a function call that lost its thought signature."""
        if turn.raw_items:
            history.contents.append({"role": "model", "parts": copy.deepcopy(turn.raw_items)})

    def _function_name(self, history: GeminiHistory, call_id: str) -> str:
        for content in reversed(history.contents):
            for part in content.get("parts") or []:
                call = part.get("functionCall")
                if isinstance(call, dict) and call.get("id") == call_id:
                    return str(call.get("name", ""))
        return ""

    def append_tool_results(self, history: GeminiHistory, results: list[ToolResult]) -> None:
        """Results for one model turn must share one user content."""
        parts = [
            {
                "functionResponse": {
                    "id": r.call_id,
                    "name": self._function_name(history, r.call_id),
                    "response": _response_object(r.output),
                }
            }
            for r in results
        ]
        if self.last_item_is_tool_result(history):
            history.contents[-1]["parts"].extend(parts)
        else:
            history.contents.append({"role": "user", "parts": parts})

    def append_user(self, history: GeminiHistory, text: str) -> None:
        history.contents.append({"role": "user", "parts": [{"text": text}]})

    async def compress(
        self, history: GeminiHistory, *, model: str, client: Any, context_limit_tokens: int
    ) -> tuple[GeminiHistory, dict[str, Any] | None]:
        """The shared compressor summarises over Chat Completions, which this model refuses."""
        return history, None

    def trace_request(
        self, history: GeminiHistory, tools: list[dict[str, Any]] | None
    ) -> dict[str, Any]:
        return {
            "system": history.system,
            "contents": _redact_images(history.contents),
            "tools": [self._translate_tool(t) for t in tools or []],
        }
