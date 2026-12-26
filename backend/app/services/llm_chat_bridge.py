"""Let Chat and the AI assistant call models that are served off Chat Completions.

Those surfaces build an OpenAI client and call ``chat.completions.create`` themselves, so the
transports ``LLMService`` picks per model never see them. ``completion_caller`` hands back
``client.chat.completions.create`` untouched for every credential and model that works there. Only
an OpenCode model served on Responses, Messages or generateContent, or Gemini on Google's Agent
Platform, goes through the matching transport, and its answer is reshaped into the Chat Completions
objects the callers already read.
OpenAI itself refuses some models, or their function tools, on Chat Completions; such a request is
retried on Responses, and later requests of the same shape go there directly. Agents get the same
through ``OpenAIChatTransport``.

Thinking blocks (Claude), thought signatures (Gemini) and reasoning items (GPT, Grok) must come back
verbatim on the next tool round, but the callers keep a plain OpenAI message list. Each answer's raw
items are remembered by tool call id and replayed when that call shows up in the history again.
Agent Platform signs plain text answers too; those are remembered per conversation.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlsplit

from app.services.google_endpoint import is_agent_platform_base_url
from app.services.llm_transport import (
    ChatCompletionsTransport,
    LLMTransport,
    ModelProtocolError,
    RequestOpts,
    ResponsesTransport,
    ResponsesTransportError,
    ToolCall,
    ToolResult,
    TurnResult,
    provider_detail,
)
from app.services.llm_transport_gemini import (
    GEMINI_SKIP_SIGNATURE,
    GeminiHistory,
    GeminiTransport,
)
from app.services.llm_transport_messages import AnthropicMessagesTransport
from app.services.openai_client import SESSION_ATTRIBUTE
from app.services.opencode_catalog import is_opencode_base_url, opencode_model_protocol

_TRANSPORTS: dict[str, Callable[[], LLMTransport]] = {
    "responses": ResponsesTransport,
    "messages": AnthropicMessagesTransport,
    "google": GeminiTransport,
}

_RAW_TURN_LIMIT = 512

OPENAI_HOSTNAME = "api.openai.com"

logger = logging.getLogger(__name__)


@dataclass
class _Function:
    name: str
    arguments: str


@dataclass
class _ToolCall:
    id: str
    function: _Function
    type: str = "function"


@dataclass
class _Message:
    content: str | None
    tool_calls: list[_ToolCall] | None = None
    role: str = "assistant"


@dataclass
class _Choice:
    message: _Message
    finish_reason: str | None = None
    index: int = 0


@dataclass
class _Usage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass
class _Completion:
    choices: list[_Choice]
    usage: _Usage
    model: str


@dataclass
class _ToolCallPart:
    index: int
    function: _Function
    id: str | None = None


@dataclass
class _Delta:
    content: str | None = None
    tool_calls: list[_ToolCallPart] | None = None


@dataclass
class _ChunkChoice:
    delta: _Delta
    finish_reason: str | None = None


@dataclass
class _Chunk:
    choices: list[_ChunkChoice]
    usage: _Usage | None = None


@dataclass(frozen=True)
class _RawTurn:
    protocol: str
    call_ids: frozenset[str]
    items: tuple[Any, ...]


_raw_turns: OrderedDict[str, _RawTurn] = OrderedDict()
# Signed text answers of Agent Platform, by conversation, model and text.
_signed_answers: OrderedDict[str, tuple[dict[str, Any], ...]] = OrderedDict()
_raw_lock = threading.Lock()

# (model, tools sent, reasoning_effort sent) requests OpenAI refused on Chat Completions here.
_openai_responses_routes: set[tuple[str, bool, bool]] = set()


def gateway_protocol(client: Any, model: str) -> str | None:
    """The non-Chat-Completions API the client's host serves ``model`` on, else None."""
    base_url = str(getattr(client, "base_url", "") or "")
    if is_agent_platform_base_url(base_url):
        return "google"
    try:
        if not is_opencode_base_url(base_url):
            return None
    except ValueError:
        return None
    protocol = opencode_model_protocol(model)
    return protocol if protocol in _TRANSPORTS else None


def is_native_openai(client: Any) -> bool:
    """True when the client talks to OpenAI's own API host (not a lookalike or a gateway)."""
    try:
        hostname = urlsplit(str(getattr(client, "base_url", "") or "")).hostname or ""
    except ValueError:
        return False
    return hostname.rstrip(".") == OPENAI_HOSTNAME


def needs_responses_api(exc: Exception) -> bool:
    """OpenAI's refusal that points a model, or its function tools, at /v1/responses."""
    return getattr(exc, "status_code", None) in (400, 404) and "v1/responses" in str(exc)


def completion_caller(client: Any, model: str) -> Callable[..., Any]:
    """``client.chat.completions.create``, or its stand-in for a model on another protocol."""
    protocol = gateway_protocol(client, model)
    if protocol is not None:
        return functools.partial(_complete, client, protocol)
    if is_native_openai(client):
        return functools.partial(_complete_on_openai, client)
    return client.chat.completions.create


def open_chat_round(client: Any, **kwargs: Any) -> Any:
    """A streamed Chat Completions answer, or the whole answer where the model cannot stream.

    Responses streams too: a whole workflow written in one silent answer outlasts the gateways
    and proxies on the way. Only the models served on Messages or generateContent answer in one
    piece. Tell the two apart with `is_completion`.
    """
    model = str(kwargs.get("model") or "")
    protocol = gateway_protocol(client, model)
    if protocol == "responses":
        return _open_responses_stream(client, **kwargs)
    if protocol is not None:
        return _complete(client, protocol, **{**kwargs, "stream": False})
    streamed = {**kwargs, "stream": True, "stream_options": {"include_usage": True}}
    if not is_native_openai(client):
        return client.chat.completions.create(**streamed)
    route = (model, bool(kwargs.get("tools")), bool(kwargs.get("reasoning_effort")))
    if route not in _openai_responses_routes:
        try:
            return client.chat.completions.create(**streamed)
        except Exception as exc:
            if not _learn_responses_route(route, exc):
                raise
    return _open_responses_stream(client, **kwargs)


def is_completion(response: Any) -> bool:
    """True for a whole answer; a stream of chunks has no `choices` of its own."""
    return getattr(response, "choices", None) is not None


def forget_openai_responses_routes() -> None:
    """Drop every learned Responses route; tests start from a clean slate."""
    _openai_responses_routes.clear()


async def skip_compression(
    messages: list[dict[str, Any]], **_kwargs: Any
) -> tuple[list[dict[str, Any]], None]:
    """Stand-in for the context compressor, which summarises over Chat Completions."""
    return messages, None


def _remember(protocol: str, turn: TurnResult) -> None:
    if not turn.tool_calls or not turn.raw_items:
        return
    record = _RawTurn(
        protocol=protocol,
        call_ids=frozenset(call.id for call in turn.tool_calls),
        items=tuple(turn.raw_items),
    )
    with _raw_lock:
        for call_id in record.call_ids:
            _raw_turns[call_id] = record
            _raw_turns.move_to_end(call_id)
        while len(_raw_turns) > _RAW_TURN_LIMIT:
            _raw_turns.popitem(last=False)


def _recall(protocol: str, call_ids: list[str]) -> list[Any] | None:
    if not call_ids:
        return None
    with _raw_lock:
        record = _raw_turns.get(call_ids[0])
    if record is None or record.protocol != protocol or record.call_ids != frozenset(call_ids):
        return None
    return list(record.items)


def forget_remembered_turns() -> None:
    """Drop every remembered turn; tests start from a clean slate."""
    with _raw_lock:
        _raw_turns.clear()
        _signed_answers.clear()


def _signed_answer_key(client: Any, model: str, text: str) -> str | None:
    """Names an answer within one conversation, so its signature never reaches another one."""
    session_id = getattr(client, SESSION_ATTRIBUTE, None)
    if not isinstance(session_id, str) or not is_agent_platform_base_url(client.base_url):
        return None
    scope = json.dumps([session_id, str(client.base_url), model, text.strip()])
    return hashlib.sha256(scope.encode()).hexdigest()


def _remember_signed_answer(client: Any, model: str, turn: TurnResult) -> None:
    if turn.tool_calls or not any("thoughtSignature" in part for part in turn.raw_items):
        return
    key = _signed_answer_key(client, model, turn.text)
    if key is None:
        return
    with _raw_lock:
        _signed_answers[key] = tuple(turn.raw_items)
        _signed_answers.move_to_end(key)
        while len(_signed_answers) > _RAW_TURN_LIMIT:
            _signed_answers.popitem(last=False)


def _restore_signed_answers(client: Any, model: str, history: GeminiHistory) -> None:
    """Put the signed parts of this conversation's earlier text answers back in place."""
    for content in history.contents:
        parts = content.get("parts") or []
        if content.get("role") != "model" or len(parts) != 1 or set(parts[0]) != {"text"}:
            continue
        key = _signed_answer_key(client, model, parts[0]["text"])
        with _raw_lock:
            signed = _signed_answers.get(key) if key else None
        if signed is not None:
            content["parts"] = copy.deepcopy(list(signed))


def _arguments(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _synthesized_items(protocol: str, text: str, calls: list[ToolCall]) -> list[Any]:
    """Provider items for an assistant turn whose raw answer was not kept."""
    if protocol == "messages":
        blocks: list[Any] = [{"type": "text", "text": text}] if text else []
        blocks.extend(
            {"type": "tool_use", "id": c.id, "name": c.name, "input": _arguments(c.arguments)}
            for c in calls
        )
        return blocks
    if protocol == "google":
        parts: list[Any] = [{"text": text}] if text else []
        parts.extend(
            {
                "functionCall": {"id": c.id, "name": c.name, "args": _arguments(c.arguments)},
                "thoughtSignature": GEMINI_SKIP_SIGNATURE,
            }
            for c in calls
        )
        return parts
    items: list[Any] = (
        [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text}],
            }
        ]
        if text
        else []
    )
    items.extend(
        {
            "type": "function_call",
            "call_id": c.id,
            "name": c.name,
            "arguments": c.arguments or "{}",
        }
        for c in calls
    )
    return items


def _flatten(content: Any) -> tuple[str, str | None]:
    """Text of a message body, and its first image; other part types are dropped."""
    if isinstance(content, str):
        return content, None
    if not isinstance(content, list):
        return "", None
    texts: list[str] = []
    image: str | None = None
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "text" and part.get("text"):
            texts.append(str(part["text"]))
        elif part.get("type") == "image_url" and image is None:
            target = part.get("image_url")
            image = target.get("url") if isinstance(target, dict) else target
    return "\n\n".join(texts), image


def _native_user_item(transport: LLMTransport, text: str, image: str) -> Any:
    seed = transport.start(
        system_instruction=None, conversation_history=None, user_message=text, image_input=image
    )
    return transport.dump(seed)[-1]


def _native_assistant_item(transport: LLMTransport, text: str) -> Any:
    seed = transport.start(
        system_instruction=None,
        conversation_history=[{"role": "assistant", "content": text}],
        user_message="",
        image_input=None,
    )
    return transport.dump(seed)[0]


def build_history(transport: LLMTransport, protocol: str, messages: list[dict[str, Any]]) -> Any:
    """Turn an OpenAI message list into the transport's own history."""
    system = "\n\n".join(
        text
        for message in messages
        if message.get("role") == "system"
        for text, _image in [_flatten(message.get("content"))]
        if text
    )
    history = transport.load([], system or None)
    pending: list[ToolResult] = []

    def flush() -> None:
        if pending:
            transport.append_tool_results(history, list(pending))
            pending.clear()

    for message in messages:
        role = message.get("role")
        if role == "system":
            continue
        if role == "tool":
            content = message.get("content")
            pending.append(
                ToolResult(
                    call_id=str(message.get("tool_call_id") or ""),
                    output=content if isinstance(content, str) else json.dumps(content),
                )
            )
            continue
        flush()
        text, image = _flatten(message.get("content"))
        if role == "user":
            if image:
                transport.dump(history).append(_native_user_item(transport, text, image))
            elif text:
                transport.append_user(history, text)
        elif role == "assistant":
            calls = [
                ToolCall(
                    id=str(call.get("id") or ""),
                    name=str((call.get("function") or {}).get("name") or ""),
                    arguments=str((call.get("function") or {}).get("arguments") or "{}"),
                )
                for call in message.get("tool_calls") or []
            ]
            if calls:
                raw = _recall(protocol, [call.id for call in calls])
                if raw is None:
                    raw = _synthesized_items(protocol, text, calls)
                transport.append_turn(
                    history, TurnResult(text=text, tool_calls=calls, raw_items=raw)
                )
            elif text:
                transport.dump(history).append(_native_assistant_item(transport, text))
    flush()
    return history


def _request_opts(kwargs: dict[str, Any]) -> RequestOpts:
    tool_choice = kwargs.get("tool_choice")
    return RequestOpts(
        temperature=kwargs.get("temperature"),
        tool_choice=tool_choice if isinstance(tool_choice, str) else None,
        reasoning_effort=kwargs.get("reasoning_effort"),
        max_tokens=kwargs.get("max_tokens") or kwargs.get("max_completion_tokens"),
        response_format=kwargs.get("response_format"),
    )


def _to_completion(model: str, turn: TurnResult) -> _Completion:
    tool_calls = [
        _ToolCall(id=call.id, function=_Function(name=call.name, arguments=call.arguments))
        for call in turn.tool_calls
    ]
    return _Completion(
        choices=[
            _Choice(
                message=_Message(content=turn.text or None, tool_calls=tool_calls or None),
                finish_reason=turn.finish_reason,
            )
        ],
        usage=_Usage(turn.prompt_tokens, turn.completion_tokens, turn.total_tokens),
        model=model,
    )


def _single_chunk_stream(completion: _Completion) -> Iterator[_Chunk]:
    """An answer that came without streaming, as one chunk."""
    text = completion.choices[0].message.content
    if text:
        yield _Chunk(choices=[_ChunkChoice(_Delta(content=text))])
    yield _Chunk(choices=[], usage=completion.usage)


def _refuses_stream(exc: Exception) -> bool:
    """A 400 about `stream`, e.g. OpenAI before it verified the organization."""
    return getattr(exc, "status_code", None) == 400 and "stream" in str(exc).lower()


def _open_responses_stream(client: Any, **kwargs: Any) -> Any:
    """A Responses answer as Chat Completions chunks, or whole where streaming is refused."""
    model = str(kwargs["model"])
    transport = ResponsesTransport()
    history = build_history(transport, "responses", kwargs.get("messages") or [])
    try:
        events = transport.stream(
            client=client,
            model=model,
            history=history,
            tools=kwargs.get("tools") or None,
            opts=_request_opts(kwargs),
        )
    except ResponsesTransportError as exc:
        raise _not_on_responses(model, exc) from exc
    except Exception as exc:
        if not _refuses_stream(exc):
            raise
        logger.info("%s cannot stream on the Responses API; asking for a whole answer", model)
        return _complete(client, "responses", **{**kwargs, "stream": False})
    return _responses_chunks(transport, events)


def _responses_chunks(transport: ResponsesTransport, events: Any) -> Iterator[_Chunk]:
    """Read a Responses event stream as the chunks Chat Completions would have sent.

    The answer's raw items are remembered at the end, like a whole answer's, so reasoning goes
    back verbatim on the next tool round.
    """
    items: list[Any] = []
    kind = ""
    try:
        for event in events:
            kind = getattr(event, "type", "")
            if kind == "response.output_text.delta":
                yield _Chunk(choices=[_ChunkChoice(_Delta(content=event.delta))])
            elif kind == "response.output_item.added" and event.item.type == "function_call":
                call = _Function(name=event.item.name, arguments="")
                part = _ToolCallPart(event.output_index, call, id=event.item.call_id)
                yield _Chunk(choices=[_ChunkChoice(_Delta(tool_calls=[part]))])
            elif kind == "response.function_call_arguments.delta":
                call = _Function(name="", arguments=event.delta)
                part = _ToolCallPart(event.output_index, call)
                yield _Chunk(choices=[_ChunkChoice(_Delta(tool_calls=[part]))])
            elif kind == "response.output_item.done":
                items.append(event.item)
            elif kind in ("response.completed", "response.incomplete"):
                turn = transport.to_turn(event.response)
                if not turn.raw_items and items:
                    # Some gateways leave the items out of the closing event.
                    turn = replace(
                        turn,
                        raw_items=items,
                        tool_calls=transport.to_turn(_ItemsOnly(items)).tool_calls,
                    )
                _remember("responses", turn)
                yield _Chunk(
                    choices=[_ChunkChoice(_Delta(), finish_reason=turn.finish_reason)],
                    usage=_Usage(turn.prompt_tokens, turn.completion_tokens, turn.total_tokens),
                )
                return
            elif kind in ("response.failed", "error"):
                raise RuntimeError(_stream_failure(event))
        if kind:
            raise RuntimeError("Streaming response failed: it ended before the model finished.")
        # No event at all: a gateway that ignores `stream` sent plain JSON, and callers ask again.
    finally:
        close = getattr(events, "close", None)
        if callable(close):
            close()


@dataclass(frozen=True)
class _ItemsOnly:
    """Output items shaped like the response that would have carried them."""

    output: list[Any]


def _stream_failure(event: Any) -> str:
    """The provider's reason in a `response.failed` or `error` event."""
    error = getattr(getattr(event, "response", None), "error", None) or event
    message = getattr(error, "message", None) or "the provider gave no reason"
    return f"Streaming response failed: {message}"


def _not_on_responses(model: str, exc: ResponsesTransportError) -> ModelProtocolError:
    return ModelProtocolError(
        f"The gateway did not accept {model} on the Responses API: "
        f"{provider_detail(exc.__cause__ or exc)}"
    )


def _streamed_or_whole(
    chunks: Iterator[_Chunk], client: Any, kwargs: dict[str, Any]
) -> Iterator[_Chunk]:
    """The streamed chunks, or the whole answer as one chunk when the stream carried nothing."""
    carried = False
    for chunk in chunks:
        carried = True
        yield chunk
    if not carried:
        yield from _single_chunk_stream(
            _complete(client, "responses", **{**kwargs, "stream": False})
        )


def _create_turn(
    protocol: str,
    *,
    client: Any,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    opts: RequestOpts,
) -> TurnResult:
    """Send an OpenAI message list to ``model`` on ``protocol``'s own API."""
    transport = _TRANSPORTS[protocol]()
    history = build_history(transport, protocol, messages)
    if protocol == "google":
        _restore_signed_answers(client, model, history)
    try:
        turn = transport.create(client=client, model=model, history=history, tools=tools, opts=opts)
    except ResponsesTransportError as exc:
        raise _not_on_responses(model, exc) from exc
    _remember(protocol, turn)
    if protocol == "google":
        _remember_signed_answer(client, model, turn)
    return turn


def _complete(client: Any, protocol: str, **kwargs: Any) -> Any:
    """Run one Chat Completions style request on ``protocol``'s transport.

    Request fields with no equivalent there (``stream_options``, ``extra_body``) are dropped.
    """
    if protocol == "responses" and kwargs.get("stream"):
        answer = _open_responses_stream(client, **kwargs)
        if is_completion(answer):
            return _single_chunk_stream(answer)
        return _streamed_or_whole(answer, client, kwargs)
    model = str(kwargs["model"])
    opts = _request_opts(kwargs)
    if (kwargs.get("extra_body") or {}).get("disable_reasoning") and is_agent_platform_base_url(
        client.base_url
    ):
        opts.reasoning_effort = opts.reasoning_effort or "none"
    turn = _create_turn(
        protocol,
        client=client,
        model=model,
        messages=kwargs.get("messages") or [],
        tools=kwargs.get("tools") or None,
        opts=opts,
    )
    completion = _to_completion(model, turn)
    if kwargs.get("stream"):
        return _single_chunk_stream(completion)
    return completion


def _complete_on_openai(client: Any, **kwargs: Any) -> Any:
    """Chat Completions on OpenAI, moved to Responses only for requests OpenAI refuses there.

    gpt-5.6 and gpt-6 refuse function tools on Chat Completions even without
    ``reasoning_effort`` and gpt-5.5 refuses them with one, while all of them still answer
    there without tools, so the route is learned per model and per request shape.
    """
    route = (
        str(kwargs.get("model") or ""),
        bool(kwargs.get("tools")),
        bool(kwargs.get("reasoning_effort")),
    )
    if route not in _openai_responses_routes:
        try:
            return client.chat.completions.create(**kwargs)
        except Exception as exc:
            if not _learn_responses_route(route, exc):
                raise
    return _complete(client, "responses", **kwargs)


def _learn_responses_route(route: tuple[str, bool, bool], exc: Exception) -> bool:
    """Remember a route OpenAI refused on Chat Completions; False for any other error."""
    if not needs_responses_api(exc):
        return False
    _openai_responses_routes.add(route)
    logger.info(
        "OpenAI refused %s on Chat Completions (tools=%s, reasoning_effort=%s); "
        "using the Responses API",
        *route,
    )
    return True


class BridgedChatTransport(ChatCompletionsTransport):
    """A Chat shaped history sent to a model on another API, for Model Router turns.

    A routed run can change model every turn, so its history stays a plain message list and
    each request is translated onto the chosen model's API. The trace stays Chat shaped for the
    Steps view; `gateway_protocol` names the API that answered.
    """

    def __init__(self, protocol: str) -> None:
        super().__init__()
        self.protocol = protocol
        # Whether the JSON contract rides in a request field is the native API's property.
        self.carries_response_format = _TRANSPORTS[protocol]().carries_response_format

    def create(
        self,
        *,
        client: Any,
        model: str,
        history: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        opts: RequestOpts,
    ) -> TurnResult:
        return _create_turn(
            self.protocol,
            client=client,
            model=model,
            messages=history,
            tools=tools,
            opts=opts,
        )

    def final_text(self, turn: TurnResult) -> str:
        return turn.text

    async def compress(
        self,
        history: list[dict[str, Any]],
        *,
        model: str,
        client: Any,
        context_limit_tokens: int,
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """The shared compressor summarises over Chat Completions, which these models refuse."""
        return history, None

    def trace_request(
        self, history: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> dict[str, Any]:
        return {**super().trace_request(history, tools), "gateway_protocol": self.protocol}


class OpenAIChatTransport(ChatCompletionsTransport):
    """Chat Completions, moved to Responses for the requests OpenAI's own API refuses there.

    Any other host gets the parent's behaviour untouched. The history stays a plain message
    list either way, so a paused agent resumes the same way wherever it runs.
    """

    def __init__(self) -> None:
        super().__init__()
        self.bridged = False

    def create(
        self,
        *,
        client: Any,
        model: str,
        history: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        opts: RequestOpts,
    ) -> TurnResult:
        if not is_native_openai(client):
            return super().create(
                client=client, model=model, history=history, tools=tools, opts=opts
            )
        route = (model, bool(tools), bool(opts.reasoning_effort))
        if route not in _openai_responses_routes:
            try:
                return super().create(
                    client=client, model=model, history=history, tools=tools, opts=opts
                )
            except Exception as exc:
                if not _learn_responses_route(route, exc):
                    raise
        self.bridged = True
        return _create_turn(
            "responses", client=client, model=model, messages=history, tools=tools, opts=opts
        )

    def final_text(self, turn: TurnResult) -> str:
        # A turn answered on Responses carries Responses items, not a chat completion.
        if turn.raw_items and not hasattr(turn.raw_items[0], "choices"):
            return turn.text
        return super().final_text(turn)

    def trace_request(
        self, history: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> dict[str, Any]:
        request = super().trace_request(history, tools)
        return {**request, "gateway_protocol": "responses"} if self.bridged else request
