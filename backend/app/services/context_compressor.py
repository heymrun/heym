"""Context compression for agent tool-calling loops.

Detects when the accumulated messages list approaches the model's context
window limit and replaces the middle messages with a single LLM-generated
summary, while preserving the system prompt, first user message, and recent
tool iterations unchanged.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Mapping
from typing import Any

from app.services.google_endpoint import (
    AGENT_PLATFORM_CONTEXT_WINDOW,
    is_agent_platform_base_url,
)
from app.services.llm_provider import is_reasoning_model
from app.services.text_truncation import keep_head_and_tail

logger = logging.getLogger(__name__)

_CHARS_PER_TOKEN = 4
# Providers bill an image by its pixel size, not by the length of its base64 data.
_IMAGE_TOKENS = 1_600
_IMAGE_PART_TYPES = ("image_url", "input_image")
# Added to the summary cap of reasoning models, whose cap also counts reasoning tokens.
_REASONING_HEADROOM_TOKENS = 8_192


def _token_limit_kwargs(model: str, limit: int) -> dict[str, Any]:
    """Output cap parameters for a summary of about ``limit`` tokens.

    OpenAI reasoning models reject ``max_tokens``, and a tight cap would be spent on
    reasoning before any summary text. ``-chat`` ids reject ``reasoning_effort``.
    """
    if not is_reasoning_model(model):
        return {"max_tokens": limit}
    kwargs: dict[str, Any] = {"max_completion_tokens": limit + _REASONING_HEADROOM_TOKENS}
    if "-chat" not in model.lower():
        kwargs["reasoning_effort"] = "low"
    return kwargs


# Context window sizes by model name (substring match, case-insensitive).
# Sources: OpenAI API docs, Anthropic API docs, Google AI Studio — 2025-06.
# Fallback values: a model that the daily models.dev sync knows by name uses that window.
KNOWN_LIMITS: dict[str, int] = {
    # OpenAI
    "gpt-4.1": 1_047_576,
    "gpt-4o-mini": 128_000,
    "gpt-4o": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4.5": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
    # OpenAI reasoning
    "o4-mini": 200_000,
    "o3-mini": 200_000,
    "o1-mini": 128_000,
    "o3": 200_000,
    "o1": 200_000,
    # Anthropic Claude
    # 4.6 and later have a 1M window (dash ids, and dot ids from OpenRouter).
    # They must stay above "claude-opus-4" and "claude-sonnet-4", which also match.
    "claude-opus-4-6": 1_000_000,
    "claude-opus-4.6": 1_000_000,
    "claude-opus-4-7": 1_000_000,
    "claude-opus-4.7": 1_000_000,
    "claude-opus-4-8": 1_000_000,
    "claude-opus-4.8": 1_000_000,
    "claude-sonnet-4-6": 1_000_000,
    "claude-sonnet-4.6": 1_000_000,
    "claude-opus-4": 200_000,
    "claude-sonnet-4": 200_000,
    "claude-3-7-sonnet": 200_000,
    "claude-3-5-sonnet": 200_000,
    "claude-3-5-haiku": 200_000,
    "claude-3-opus": 200_000,
    "claude-3-haiku": 200_000,
    "claude-haiku": 200_000,
    # Google Gemini
    "gemini-2.5-pro": 1_048_576,
    "gemini-2.5-flash": 1_048_576,
    "gemini-2.0-flash": 1_048_576,
    "gemini-1.5-pro": 2_000_000,
    "gemini-1.5-flash": 1_000_000,
    # Popular models (OpenRouter / OpenCode catalogs) — 2026-10.
    # One key per model family. When variants of a family differ, the lowest
    # window is used. Matching is first-hit, so a specific key must stay above
    # any shorter key that would also match it.
    # OpenAI
    "gpt-6": 1_050_000,
    "gpt-5.6": 1_050_000,
    "gpt-5.5": 1_050_000,
    "gpt-5.4-mini": 272_000,
    "gpt-5.4-nano": 272_000,
    "gpt-5.4": 1_050_000,
    # Input limits. The -chat ids must stay above "gpt-5", which also matches
    # the other gpt-5.x ids.
    "gpt-5-chat": 128_000,
    "gpt-5.1-chat": 128_000,
    "gpt-5.2-chat": 128_000,
    "gpt-5.3-chat": 128_000,
    "gpt-5": 272_000,
    # Anthropic
    "claude-fable-5": 1_000_000,
    "claude-opus-5": 1_000_000,
    "claude-sonnet-5": 1_000_000,
    # Google
    "gemini-helium": 1_048_576,
    "gemini-neon": 1_048_576,
    "gemini-carbon": 1_048_576,
    "gemini-4": 1_048_576,
    "gemini-3": 1_048_576,
    "gemini-pro-latest": 1_048_576,
    "gemini-flash-latest": 1_048_576,
    "gemini-flash-lite-latest": 1_048_576,
    # DeepSeek. OpenCode's free ids have a smaller window than the family.
    "deepseek-v4-flash-free": 200_000,
    "deepseek-v4.1-flash-free": 200_000,
    "deepseek-v4": 1_000_000,
    "deepseek-flash": 1_000_000,
    "deepseek-pro-latest": 1_000_000,
    # Z.ai GLM
    "glm-5": 1_000_000,
    # Xiaomi MiMo
    "mimo-v2.6": 1_048_576,
    "mimo-v2.5": 1_000_000,
    # Tencent
    "hy4-preview": 1_024_000,
    "hy3": 256_000,
    # Moonshot Kimi
    "kimi-k3": 1_048_576,
    "kimi-k2": 262_144,
    # Meta
    "muse-spark": 1_048_576,
    "muse-ember": 1_048_576,
    "llama-4-scout": 10_000_000,
    # MiniMax
    "minimax-m4": 1_000_000,
    "minimax-m3": 1_000_000,
    "minimax-m2.7": 204_800,
    # xAI
    "grok-4.20": 2_000_000,
    "grok-4": 500_000,
    # Alibaba Qwen
    "qwen3.8": 1_000_000,
    "qwen3.7": 1_000_000,
    "qwen3.6": 1_000_000,
    # Meituan LongCat
    "longcat-2": 1_000_000,
    # Stealth / other
    "space-bunny": 1_000_000,
    "nemotron-3-ultra": 1_000_000,
    "solar-pro-4": 524_288,
    "laguna-s-2.1": 262_144,
    # Families with a window of about 128K, below the default for unknown models.
    # Ollama writes some of them without the first hyphen.
    "gemini-nano-banana": 128_000,
    "gpt-oss": 128_000,
    "deepseek-v3": 128_000,
    "deepseek-r1": 128_000,
    "deepseek-chat": 128_000,
    "glm-4.5": 128_000,
    "glm-4.6v": 128_000,
    "glm-4.7-flash": 128_000,
    "muse-glimmer-30b": 128_000,
    "llama-3": 128_000,
    "llama3": 128_000,
    "gemma-3": 128_000,
    "gemma3": 128_000,
    "mistral-small-3": 128_000,
    "mistral-nemo": 128_000,
    "ministral-3b": 128_000,
    "command-r": 128_000,
    "nova-micro": 128_000,
    "qwen3-32b": 128_000,
}

# Of the current models with tools that are not listed above, about nine in ten have a
# larger window (OpenRouter catalog, 2026-12).
_DEFAULT_LIMIT = 200_000
_HARD_COMPRESSION_TARGET_TOKENS = 16_000
_HARD_COMPRESSION_MIN_TARGET_TOKENS = 2_000

# Number of trailing messages (after the first user message) to always keep
# intact when compressing a single-turn tool-calling loop.
_SINGLE_TURN_KEEP_TAIL = 4
# Compression runs for at least this share of the window, unless the window is full.
_MIN_SAVING_SHARE = 0.05


def _estimate_tokens(messages: list[dict[str, Any]]) -> int:
    """Estimate token count: 4 chars per token, and a flat cost per image part."""
    total_chars = 0
    for message in messages:
        content = message.get("content")
        if isinstance(content, list):
            parts = [
                part
                for part in content
                if not (isinstance(part, dict) and part.get("type") in _IMAGE_PART_TYPES)
            ]
            total_chars += (len(content) - len(parts)) * _IMAGE_TOKENS * _CHARS_PER_TOKEN
            message = {**message, "content": parts}
        total_chars += len(json.dumps(message, default=str))
    return total_chars // _CHARS_PER_TOKEN


def hard_compression_target_tokens(context_limit_tokens: int) -> int:
    """Return a conservative target for hard context compression."""
    if context_limit_tokens <= 0:
        return _HARD_COMPRESSION_TARGET_TOKENS
    return max(
        _HARD_COMPRESSION_MIN_TARGET_TOKENS,
        min(_HARD_COMPRESSION_TARGET_TOKENS, int(context_limit_tokens * 0.75)),
    )


def _chunk_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        if end < len(text):
            split_at = text.rfind("\n\n", start, end)
            if split_at > start + max_chars // 2:
                end = split_at
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start = max(end, start + 1)
    return chunks


def _fit_text_to_token_budget(text: str, token_budget: int) -> str:
    max_chars = max(1, token_budget * _CHARS_PER_TOKEN)
    marker = "\n\n[... content omitted during hard context compression ...]\n\n"
    return keep_head_and_tail(text, max_chars, marker)


def _serialize_messages_for_summary(messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for index, message in enumerate(messages, start=1):
        role = str(message.get("role") or "unknown")
        parts.append(f"[{index}] role={role}")
        if message.get("name"):
            parts.append(f"name={message['name']}")
        if message.get("tool_call_id"):
            parts.append(f"tool_call_id={message['tool_call_id']}")
        if message.get("tool_calls"):
            parts.append("tool_calls=" + json.dumps(message["tool_calls"], default=str))
        content = message.get("content", "")
        if not isinstance(content, str):
            content = json.dumps(content, default=str, ensure_ascii=False)
        parts.append(content)
    return "\n".join(parts)


async def _summarize_text_chunk(
    *,
    text: str,
    model: str,
    client: Any,
    max_tokens: int,
    part_label: str,
) -> str:
    prompt = [
        {
            "role": "system",
            "content": (
                "You are compressing oversized chat context. Preserve the user's request, "
                "important facts, tool results, IDs, decisions, and unresolved next steps. "
                "Do not invent information."
            ),
        },
        {
            "role": "user",
            "content": f"Compress this chat context section ({part_label}):\n\n{text}",
        },
    ]
    try:
        response = await asyncio.to_thread(
            client.chat.completions.create,
            model=model,
            messages=prompt,
            **_token_limit_kwargs(model, max_tokens),
        )
        summary = (response.choices[0].message.content or "").strip()
        if summary:
            return summary
    except Exception as exc:
        logger.warning("Hard context compression chunk failed: %s", exc)

    return _fit_text_to_token_budget(text, max_tokens)


async def _summarize_text_to_budget(
    *,
    text: str,
    model: str,
    client: Any,
    target_tokens: int,
) -> str:
    chunk_token_budget = max(
        1_000,
        min(12_000, max(_HARD_COMPRESSION_MIN_TARGET_TOKENS, target_tokens - 2_000)),
    )
    max_chunk_chars = chunk_token_budget * _CHARS_PER_TOKEN
    summary = text

    for _pass_number in range(3):
        chunks = _chunk_text(summary, max_chunk_chars)
        if len(chunks) == 1 and len(summary) <= target_tokens * _CHARS_PER_TOKEN:
            break

        chunk_summary_tokens = max(256, min(1_024, target_tokens // max(len(chunks), 1)))
        summaries: list[str] = []
        for index, chunk in enumerate(chunks, start=1):
            summaries.append(
                await _summarize_text_chunk(
                    text=chunk,
                    model=model,
                    client=client,
                    max_tokens=chunk_summary_tokens,
                    part_label=f"{index}/{len(chunks)}",
                )
            )
        summary = "\n\n".join(summaries)
        if len(summary) <= target_tokens * _CHARS_PER_TOKEN:
            break

    return _fit_text_to_token_budget(summary, target_tokens)


# Windows by exact model name, lower case. Replaced as a whole after each sync, so threads
# that read it need no lock.
_synced_windows: Mapping[str, int] = {}


def set_synced_context_windows(windows: Mapping[str, int]) -> None:
    """Use these windows from now on, by lower-case model name (``llm_pricing_sync``)."""
    global _synced_windows
    _synced_windows = windows


def table_context_limit(model: str) -> int | None:
    """The window ``KNOWN_LIMITS`` gives the model's family."""
    model_lower = model.lower()
    return next((limit for key, limit in KNOWN_LIMITS.items() if key in model_lower), None)


def known_context_limit(model: str) -> int | None:
    """The model's window as far as Heym knows it without asking the provider."""
    return _synced_windows.get(model.lower()) or table_context_limit(model)


def get_context_limit(model: str, client: Any, user_id: uuid.UUID | None = None) -> int:
    """Return the context window size for a model.

    What the user entered for it in the LLM Cost Table comes first (``user_id``).

    Prefer ``known_context_limit`` for common models so idle chat pages never block the
    asyncio event loop on a synchronous provider round-trip. Invalid API keys and
    provider 5xx retries can take tens of seconds; holding the loop that long
    stalls every other request on the worker (including conversation deletes).

    Unknown models still consult the provider ``/models`` API; on failure fall
    back to ``_DEFAULT_LIMIT`` (200K).
    """
    if user_id is not None:
        from app.services.user_context_window import user_context_window

        entered = user_context_window(user_id, model)
        if entered is not None:
            return entered

    known = known_context_limit(model)
    if known is not None:
        return known

    if is_agent_platform_base_url(getattr(client, "base_url", None)):
        # It has no `/models` lookup in OpenAI's shape.
        return AGENT_PLATFORM_CONTEXT_WINDOW

    try:
        model_info = client.models.retrieve(model)
        limit = getattr(model_info, "context_window", None)
        if isinstance(limit, int) and limit > 0:
            return limit
    except Exception:
        pass

    return _DEFAULT_LIMIT


def _tail_start(messages: list[dict[str, Any]], cut: int) -> int:
    """Where the kept tail may start without opening on a tool result.

    A tool message must follow the assistant message that called it, so a cut that
    lands among parallel tool results moves forward to the next non-tool message,
    or back to the calling assistant message when the results run to the end.
    """
    forward = cut
    while forward < len(messages) and messages[forward].get("role") == "tool":
        forward += 1
    if forward < len(messages):
        return forward
    while cut > 0 and messages[cut].get("role") == "tool":
        cut -= 1
    return cut


def _usage_count(usage: Any, field: str) -> int:
    """One token count from a provider's usage object, or 0 when it reports none."""
    value = getattr(usage, field, None)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


async def maybe_compress_messages(
    messages: list[dict[str, Any]],
    model: str,
    client: Any,
    context_limit_tokens: int,
    threshold: float = 0.80,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Compress messages if estimated token usage exceeds threshold.

    Two compression strategies are applied depending on conversation shape:

    **Multi-turn** (≥2 user messages): compress everything between the first
    and last user messages. Both anchors are preserved verbatim.

    **Single-turn tool loop** (1 user message): keep system + user message,
    compress old tool iterations, and keep the most recent
    _SINGLE_TURN_KEEP_TAIL messages intact.

    Returns:
        (messages, None) if no compression was performed.
        (compressed_messages, info_dict) if compression ran.

    info_dict keys: messages_compressed, messages_before_count,
                    messages_after_count, tokens_before, tokens_after,
                    elapsed_ms.

    On any LLM failure during summarization, returns the original messages
    unchanged (safe degradation).
    """
    tokens_before = _estimate_tokens(messages)
    if tokens_before < context_limit_tokens * threshold:
        return messages, None

    # Separate system message from the rest
    system_msg: dict[str, Any] | None = None
    non_system: list[dict[str, Any]] = []
    for m in messages:
        if m.get("role") == "system" and system_msg is None:
            system_msg = m
        else:
            non_system.append(m)

    # Locate user messages
    user_indices = [i for i, m in enumerate(non_system) if m.get("role") == "user"]
    if not user_indices:
        return messages, None

    first_user_idx = user_indices[0]
    first_user = non_system[first_user_idx]

    if len(user_indices) >= 2:
        # Multi-turn: compress the stretch between first and last user messages
        last_user_idx = user_indices[-1]
        middle = non_system[first_user_idx + 1 : last_user_idx]
        tail = non_system[last_user_idx:]
    else:
        # Single-turn tool loop: compress old iterations, keep recent tail
        after_first_user = non_system[first_user_idx + 1 :]
        if len(after_first_user) <= _SINGLE_TURN_KEEP_TAIL:
            return messages, None
        cut = _tail_start(after_first_user, len(after_first_user) - _SINGLE_TURN_KEEP_TAIL)
        middle = after_first_user[:cut]
        tail = after_first_user[cut:]

    if not middle:
        return messages, None
    # A long system prompt alone can pass the threshold, as chat's build mode does on a 128K
    # model. Summarising a few short messages then costs a model call every round and frees
    # almost nothing, so it waits until there is something to free or no room is left.
    worthwhile = _estimate_tokens(middle) >= context_limit_tokens * _MIN_SAVING_SHARE
    if not worthwhile and tokens_before < context_limit_tokens:
        return messages, None

    # Build summarization prompt
    serialized = json.dumps(middle, default=str, ensure_ascii=False)
    summarize_prompt = [
        {
            "role": "system",
            "content": (
                "You are summarizing an AI agent's internal reasoning and tool call results. "
                "Produce a concise factual summary preserving key findings, decisions, and tool "
                "outputs. Do not invent information."
            ),
        },
        {
            "role": "user",
            "content": (f"Summarize these {len(middle)} agent messages concisely:\n\n{serialized}"),
        },
    ]

    compress_start = time.time()
    try:
        response = await asyncio.to_thread(
            client.chat.completions.create,
            model=model,
            messages=summarize_prompt,
            **_token_limit_kwargs(model, 1024),
        )
        summary = (response.choices[0].message.content or "").strip()
    except Exception as exc:
        logger.warning("Context compression LLM call failed: %s", exc)
        return messages, None
    if not summary:
        logger.warning("Context compression returned a blank summary")
        return messages, None
    compress_elapsed_ms = round((time.time() - compress_start) * 1000, 2)
    # The summary is a billed model call on the run's credential: report what it used.
    usage = getattr(response, "usage", None)
    prompt_tokens = _usage_count(usage, "prompt_tokens")
    completion_tokens = _usage_count(usage, "completion_tokens")

    compressed_msg: dict[str, Any] = {
        "role": "assistant",
        "content": f"[Context compressed — {len(middle)} messages summarized]\n{summary}",
    }

    result_messages: list[dict[str, Any]] = []
    if system_msg is not None:
        result_messages.append(system_msg)
    result_messages.append(first_user)
    result_messages.append(compressed_msg)
    result_messages.extend(tail)

    tokens_after = _estimate_tokens(result_messages)

    logger.info(
        "Context compressed: %d messages → %d messages, ~%d → ~%d tokens",
        len(messages),
        len(result_messages),
        tokens_before,
        tokens_after,
    )

    info: dict[str, Any] = {
        "messages_compressed": len(middle),
        "messages_before_count": len(messages),
        "messages_after_count": len(result_messages),
        "tokens_before": tokens_before,
        "tokens_after": tokens_after,
        "elapsed_ms": compress_elapsed_ms,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
    }
    return result_messages, info


async def hard_compress_messages(
    messages: list[dict[str, Any]],
    model: str,
    client: Any,
    target_tokens: int = _HARD_COMPRESSION_TARGET_TOKENS,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Aggressively collapse all non-system context into one compact user message.

    This is used as a last-resort fallback when normal middle-message compression
    cannot make the request fit, such as a single oversized first user message.
    It intentionally does not preserve user/tool messages verbatim.
    """
    non_system = [message for message in messages if message.get("role") != "system"]
    if not non_system:
        return messages, None

    compress_start = time.time()
    tokens_before = _estimate_tokens(messages)
    system_msg = next((message for message in messages if message.get("role") == "system"), None)
    system_tokens = _estimate_tokens([system_msg]) if system_msg is not None else 0
    summary_token_budget = max(
        500,
        target_tokens - system_tokens - 250,
    )

    serialized = _serialize_messages_for_summary(non_system)
    summary = await _summarize_text_to_budget(
        text=serialized,
        model=model,
        client=client,
        target_tokens=summary_token_budget,
    )
    content = (
        f"[Context hard-compressed - {len(non_system)} messages summarized to fit the "
        "model limit]\n"
        f"{_fit_text_to_token_budget(summary, summary_token_budget)}"
    )

    result_messages: list[dict[str, Any]] = []
    if system_msg is not None:
        result_messages.append(system_msg)
    result_messages.append({"role": "user", "content": content})

    tokens_after = _estimate_tokens(result_messages)
    if tokens_after > target_tokens:
        overflow_budget = max(250, summary_token_budget - (tokens_after - target_tokens) - 250)
        result_messages[-1]["content"] = (
            f"[Context hard-compressed - {len(non_system)} messages summarized to fit the "
            "model limit]\n"
            f"{_fit_text_to_token_budget(summary, overflow_budget)}"
        )
        tokens_after = _estimate_tokens(result_messages)

    elapsed_ms = round((time.time() - compress_start) * 1000, 2)
    logger.info(
        "Hard context compressed: %d messages -> %d messages, ~%d -> ~%d tokens",
        len(messages),
        len(result_messages),
        tokens_before,
        tokens_after,
    )

    return result_messages, {
        "messages_compressed": len(non_system),
        "messages_before_count": len(messages),
        "messages_after_count": len(result_messages),
        "tokens_before": tokens_before,
        "tokens_after": tokens_after,
        "elapsed_ms": elapsed_ms,
        "mode": "hard",
    }
