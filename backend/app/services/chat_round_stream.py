"""One model round of a chat turn, streamed so the turn shows what the model is writing.

Chat used to wait for each round's whole answer, so a turn showed only "Thinking" until the
model had finished, which in a build turn means a whole workflow. A round now streams: text
comes out as `RoundDraft`s and a tool call being written as `RoundProgress` lines, both
throttled. It still ends with one answer shaped like a non-streaming completion, so the tool
loop reads it as before. Models that cannot stream there answer in one piece, as before.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from threading import Event
from types import SimpleNamespace
from typing import Any

import httpx
from openai import APIError, APITimeoutError

from app.services.chat_progress import tool_draft_message
from app.services.google_endpoint import is_agent_platform_base_url
from app.services.llm_chat_bridge import completion_caller, is_completion, open_chat_round

logger = logging.getLogger(__name__)

DRAFT_FLUSH_SECONDS = 0.25
PROGRESS_REFRESH_SECONDS = 0.3
# A rejected model stream or HTTP call is tried again in the background. The turn
# stays on "Thinking" until one attempt answers, or all ten have failed.
MODEL_ROUND_ATTEMPTS = 10
MODEL_ROUND_RETRY_SECONDS = 3
# A request that ran out of time already waited for minutes, and the same request takes as
# long again: one more try, not ten.
TIMED_OUT_ROUND_ATTEMPTS = 2
# Request timeout, gateway timeout, and Cloudflare's 522 and 524.
_TIMEOUT_STATUS_CODES = frozenset({408, 504, 522, 524})


@dataclass(frozen=True)
class RoundDraft:
    """Text the model wrote since the previous draft."""

    text: str


@dataclass(frozen=True)
class RoundProgress:
    """What the tool call being written will do, e.g. the workflow and its nodes so far."""

    message: str


@dataclass(frozen=True)
class RoundAnswer:
    """The whole answer, shaped like a non-streaming completion; None when the turn stopped."""

    completion: Any


@dataclass
class _DraftCall:
    id: str = ""
    name: str = ""
    arguments: str = ""


class _RoundAccumulator:
    """Builds the round's answer from its chunks."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.text: list[str] = []
        self.calls: list[_DraftCall] = []
        self._by_index: dict[int, _DraftCall] = {}
        self.usage: Any = None
        self.finish_reason: str | None = None
        self.saw_choice = False

    def add(self, chunk: Any) -> str:
        """Take one chunk in; returns the text it adds."""
        usage = getattr(chunk, "usage", None)
        if usage is not None:
            self.usage = usage
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            return ""
        self.saw_choice = True
        choice = choices[0]
        self.finish_reason = getattr(choice, "finish_reason", None) or self.finish_reason
        delta = getattr(choice, "delta", None)
        if delta is None:
            return ""
        for part in getattr(delta, "tool_calls", None) or []:
            self._add_call_part(part)
        text = getattr(delta, "content", None)
        if isinstance(text, str) and text:
            self.text.append(text)
            return text
        return ""

    def _call_for(self, index: Any, call_id: str) -> _DraftCall:
        # Some gateways reuse one index, or send none, for every call; a new id is a new call.
        if isinstance(index, int):
            call = self._by_index.get(index)
            if call is not None and not (call_id and call.id and call_id != call.id):
                return call
        elif self.calls and call_id in ("", self.calls[-1].id):
            return self.calls[-1]
        call = _DraftCall()
        self.calls.append(call)
        if isinstance(index, int):
            self._by_index[index] = call
        return call

    def _add_call_part(self, part: Any) -> None:
        call_id = getattr(part, "id", None) or ""
        call = self._call_for(getattr(part, "index", None), call_id)
        function = getattr(part, "function", None)
        if call_id and not call.id:
            call.id = call_id
        name = getattr(function, "name", None) if function is not None else None
        if name and not call.name:
            call.name = name
        arguments = getattr(function, "arguments", None) if function is not None else None
        if arguments:
            call.arguments += arguments

    def drafting_message(self) -> str | None:
        """The progress line for the tool call being written now, if it has one."""
        if not self.calls or not self.calls[-1].name:
            return None
        call = self.calls[-1]
        return tool_draft_message(call.name, call.arguments)

    def completion(self) -> SimpleNamespace:
        tool_calls = [
            SimpleNamespace(
                id=call.id or f"call_{uuid.uuid4().hex[:24]}",
                type="function",
                function=SimpleNamespace(name=call.name, arguments=call.arguments or "{}"),
            )
            for call in self.calls
            if call.name
        ]
        message = SimpleNamespace(
            role="assistant", content="".join(self.text) or None, tool_calls=tool_calls or None
        )
        choices = (
            [SimpleNamespace(message=message, finish_reason=self.finish_reason, index=0)]
            if self.saw_choice
            else []
        )
        return SimpleNamespace(choices=choices, usage=self.usage, model=self.model)


def is_context_overflow_error(exc: Exception) -> bool:
    """Return true for provider errors that indicate context/token overflow."""
    code = str(getattr(exc, "code", "") or "").lower()
    if "context_length" in code or "context" in code and "exceed" in code:
        return True

    message = str(exc).lower()
    has_context_signal = any(
        fragment in message
        for fragment in (
            "context",
            "token",
            "input length",
            "maximum length",
            "too long",
        )
    )
    has_overflow_signal = any(
        fragment in message
        for fragment in (
            "exceed",
            "exceeded",
            "maximum",
            "too many",
            "too large",
            "length",
            "limit",
        )
    )
    return has_context_signal and has_overflow_signal


def _retryable_model_error(exc: BaseException) -> bool:
    """A model stream failure or an HTTP failure, before any text has been sent.

    Context overflow is left to the chat turn, which compresses and asks once more.
    Retrying it here would only delay that.
    """
    if not isinstance(exc, Exception) or is_context_overflow_error(exc):
        return False
    if isinstance(exc, (APIError, httpx.HTTPError)):
        return True
    if isinstance(getattr(exc, "status_code", None), int):
        return True
    message = str(exc).lower()
    return "streaming response failed" in message or "error occurred during streaming" in message


def _refused_by_agent_platform(client: Any, exc: BaseException) -> bool:
    """Google refused the key itself: its restrictions, its project or its rights.

    Asking again cannot change that, and Google's message is what the user has to read.
    """
    return getattr(exc, "status_code", None) in (401, 403) and is_agent_platform_base_url(
        getattr(client, "base_url", None)
    )


def _ran_out_of_time(exc: BaseException) -> bool:
    """The model or a gateway on the way took too long; a refused connection is not that."""
    if getattr(exc, "status_code", None) in _TIMEOUT_STATUS_CODES:
        return True
    cause = exc.__cause__ if isinstance(exc, APITimeoutError) else exc
    if isinstance(cause, httpx.TimeoutException):
        return not isinstance(cause, httpx.ConnectTimeout | httpx.PoolTimeout)
    return isinstance(exc, APITimeoutError)


def _attempts_for(exc: BaseException) -> int:
    return TIMED_OUT_ROUND_ATTEMPTS if _ran_out_of_time(exc) else MODEL_ROUND_ATTEMPTS


def retry_step_message(step: int, attempts: int = MODEL_ROUND_ATTEMPTS) -> str:
    """The status line under the chat while a failed model call is tried again."""
    return f"Retrying, step {step} of {attempts}"


def _pause_for_retry(stop: Event, cancel_event: Event | None) -> bool:
    """Wait between attempts. True when the turn was cancelled or the consumer left."""
    if stop.is_set() or (cancel_event is not None and cancel_event.is_set()):
        return True
    waited = 0.0
    while waited < MODEL_ROUND_RETRY_SECONDS:
        if stop.is_set() or (cancel_event is not None and cancel_event.is_set()):
            return True
        step = min(0.05, MODEL_ROUND_RETRY_SECONDS - waited)
        time.sleep(step)
        waited += step
    return stop.is_set() or (cancel_event is not None and cancel_event.is_set())


async def stream_round(
    client: Any, cancel_event: Event | None, *, throttle_drafts: bool = True, **kwargs: Any
) -> AsyncIterator[RoundDraft | RoundProgress | RoundAnswer]:
    """Run one model request, yielding drafts and progress as it streams, then its answer.

    Consumers that append each delta directly can disable draft batching.
    A model stream error or an HTTP error before any text is sent is tried again, up to
    ten times, three seconds apart; one that ran out of time is tried once more, and a key that
    Agent Platform refuses is not tried again. Text already on its way to the turn is not replayed.
    """
    if cancel_event is not None and cancel_event.is_set():
        yield RoundAnswer(None)
        return
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    stop = threading.Event()

    def stopped() -> bool:
        return stop.is_set() or (cancel_event is not None and cancel_event.is_set())

    def put(kind: str, value: Any) -> None:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, (kind, value))
        except RuntimeError:
            pass

    def produce() -> None:
        for attempt in range(1, MODEL_ROUND_ATTEMPTS + 1):
            if stopped():
                put("end", None)
                return
            forwarded = False
            try:
                response = open_chat_round(client, **kwargs)
                if is_completion(response):
                    put("answer", response)
                    return
                try:
                    for chunk in response:
                        if stopped():
                            break
                        forwarded = True
                        put("chunk", chunk)
                finally:
                    close = getattr(response, "close", None)
                    if callable(close):
                        close()
                if stopped():
                    put("end", None)
                    return
                if not forwarded:
                    # A gateway that ignores `stream` sends plain JSON, which reads as no events.
                    model = str(kwargs.get("model") or "")
                    put("answer", completion_caller(client, model)(**{**kwargs, "stream": False}))
                    return
                put("end", None)
                return
            except BaseException as exc:  # noqa: BLE001 - re-raised on the event loop
                if stopped():
                    put("end", None)
                    return
                attempts = _attempts_for(exc)
                if (
                    forwarded
                    or attempt >= attempts
                    or not _retryable_model_error(exc)
                    or _refused_by_agent_platform(client, exc)
                ):
                    put("error", exc)
                    return
                logger.warning(
                    "Chat model request failed (%s/%s); retrying in %ss: %s",
                    attempt,
                    attempts,
                    MODEL_ROUND_RETRY_SECONDS,
                    exc,
                )
                put("retry", retry_step_message(attempt + 1, attempts))
                if _pause_for_retry(stop, cancel_event):
                    put("end", None)
                    return

    threading.Thread(target=produce, daemon=True).start()

    answer = _RoundAccumulator(str(kwargs.get("model") or ""))
    unsent: list[str] = []
    flushed_at = time.monotonic()
    refreshed_at = 0.0
    shown_progress: str | None = None
    clear_retry_line = False
    try:
        while True:
            kind, value = await queue.get()
            if kind == "error":
                raise value
            if kind == "retry":
                clear_retry_line = True
                yield RoundProgress(str(value))
                continue
            if kind == "answer":
                if clear_retry_line and value is not None:
                    yield RoundProgress("")
                yield RoundAnswer(None if stopped() else value)
                return
            if kind == "end":
                if stopped():
                    yield RoundAnswer(None)
                    return
                if unsent:
                    yield RoundDraft("".join(unsent))
                yield RoundAnswer(answer.completion())
                return
            if clear_retry_line:
                clear_retry_line = False
                yield RoundProgress("")
            text = answer.add(value)
            now = time.monotonic()
            if text:
                unsent.append(text)
            if unsent and (not throttle_drafts or now - flushed_at >= DRAFT_FLUSH_SECONDS):
                yield RoundDraft("".join(unsent))
                unsent.clear()
                flushed_at = now
            if answer.calls and now - refreshed_at >= PROGRESS_REFRESH_SECONDS:
                refreshed_at = now
                message = answer.drafting_message()
                if message and message != shown_progress:
                    shown_progress = message
                    yield RoundProgress(message)
    finally:
        stop.set()


async def complete_round(
    client: Any,
    cancel_event: Event | None,
    *,
    on_text: Callable[[str], None] | None = None,
    **kwargs: Any,
) -> Any | None:
    """One streamed round's whole answer; `on_text` sees the text written so far."""
    written: list[str] = []
    async for event in stream_round(client, cancel_event, **kwargs):
        if isinstance(event, RoundDraft):
            written.append(event.text)
            if on_text is not None:
                on_text("".join(written))
        elif isinstance(event, RoundAnswer):
            return event.completion
    return None
