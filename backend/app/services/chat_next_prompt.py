"""Predict the next request a user is likely to send in a chat, for the composer to offer.

After a reply finishes, the Chat composer asks for one suggestion and shows it as grey text in
the empty message field. Tab takes it, Escape dismisses it; nothing is sent until the user
presses Enter. The model reads only the last few messages and writes the suggestion in the
language the user writes in, so an English interface still gets a Turkish suggestion when the
user writes Turkish.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Sequence
from typing import Protocol

from app.db.models import Credential
from app.services.chat_title import strip_mode_prefixes, strip_reasoning, visible_text
from app.services.encryption import decrypt_config
from app.services.google_endpoint import llm_base_url
from app.services.llm_provider import is_reasoning_model
from app.services.llm_service import execute_llm
from app.services.llm_trace import LLMTraceContext
from app.services.model_router import build_router_for_credential

logger = logging.getLogger(__name__)

NEXT_PROMPT_SOURCE = "chat_next_prompt"
NEXT_PROMPT_LABEL = "Chat Suggestion"
NEXT_PROMPT_MAX_CHARS = 150
NEXT_PROMPT_TEMPERATURE = 0.2
# The model needs the latest exchange, not the whole conversation.
CONTEXT_MESSAGES = 6
_USER_CHARS = 1000
_ASSISTANT_HEAD_CHARS = 600
_ASSISTANT_TAIL_CHARS = 1400
_TIMEOUT_SECONDS = 30.0
_NONE = "NONE"
_CLARIFY_FENCE = "```heym-clarify"
_QUOTES = "\"'`“”‘’«»"
_LABEL = re.compile(r"^\s*(?:next message|suggestion|user)\s*:\s*", re.IGNORECASE)
_TAGGED = re.compile(r"<next_message>(.*?)(?:</next_message>|$)", re.IGNORECASE | re.DOTALL)
# A line that talks about the conversation instead of continuing it: a model's own notes.
_COMMENTARY = re.compile(
    r"^(?:the (?:user|assistant|likely|next|conversation)|user'?s\b|assistant\b|likely\b|"
    r"next user message|i think|here is|this (?:user|conversation))",
    re.IGNORECASE,
)

SYSTEM_PROMPT = "\n".join(
    [
        "You predict the next message a user will send to Heym's assistant in a chat.",
        "Read the conversation and write the single most likely next request: a natural",
        "follow-up that moves the user's task forward, based on what the assistant just said.",
        "Rules:",
        "- Write it as the user would type it to the assistant: a request or a question.",
        "- Write in the language of the user's own messages, never in another language.",
        f"- At most {NEXT_PROMPT_MAX_CHARS} characters, one line. No quotes, no emoji, no",
        "  markdown, no preface.",
        "- Be specific to this conversation. Never suggest thanks, greetings or 'tell me more'.",
        "- Do not ask to repeat something the assistant has already done.",
        "- When the assistant offered a next step, the suggestion may accept it.",
        "- Never describe the user, the assistant or the conversation; write only the message.",
        "Answer in exactly this form and nothing else:",
        "<next_message>the message the user would send</next_message>",
        f"When no follow-up is likely, answer <next_message>{_NONE}</next_message>.",
    ]
)


class StoredMessage(Protocol):
    """The fields of a stored chat message the suggestion reads."""

    id: uuid.UUID
    role: str
    content: str


def _assistant_text(content: str) -> str:
    text = visible_text(content.split(_CLARIFY_FENCE)[0])
    if len(text) <= _ASSISTANT_HEAD_CHARS + _ASSISTANT_TAIL_CHARS:
        return text
    return f"{text[:_ASSISTANT_HEAD_CHARS]}\n[...]\n{text[-_ASSISTANT_TAIL_CHARS:]}"


def suggestion_context(messages: Sequence[StoredMessage]) -> str | None:
    """The latest exchange as the model reads it; None when no suggestion fits.

    A suggestion follows a finished answer: the last message must be the assistant's, with
    text, and not a questions block the user answers in a card.
    """
    if not messages or messages[-1].role != "assistant":
        return None
    last = messages[-1].content or ""
    if _CLARIFY_FENCE in last or not _assistant_text(last):
        return None
    if not any(message.role == "user" for message in messages):
        return None
    lines: list[str] = []
    for message in messages[-CONTEXT_MESSAGES:]:
        if message.role == "user":
            text = strip_mode_prefixes(visible_text(message.content or ""))[:_USER_CHARS]
            speaker = "User"
        elif message.role == "assistant":
            text = _assistant_text(message.content or "")
            speaker = "Assistant"
        else:
            continue
        if text:
            lines.append(f"{speaker}:\n{text}")
    return "\n\n".join(lines) if lines else None


def clean_suggestion(answer: str) -> str | None:
    """The model's suggestion on one line, unquoted and capped; None for NONE or nothing.

    The model answers inside <next_message> tags. An answer without them counts only when its
    first line is a message, not the model's own notes about the conversation.
    """
    answer = strip_reasoning(answer)
    tagged = _TAGGED.search(answer)
    text = tagged.group(1) if tagged else answer
    line = next((part for part in text.splitlines() if part.strip()), "")
    line = _LABEL.sub("", line.replace("**", "").strip())
    if not tagged and _COMMENTARY.match(line):
        return None
    line = " ".join(line.split()).strip(_QUOTES).strip()
    if not line or line.rstrip(".").upper() == _NONE:
        return None
    if len(line) > NEXT_PROMPT_MAX_CHARS:
        cut = line[: NEXT_PROMPT_MAX_CHARS + 1]
        boundary = cut.rfind(" ")
        line = (cut[:boundary] if boundary > 0 else cut[:NEXT_PROMPT_MAX_CHARS]).rstrip(",;: ")
    return line or None


async def generate_next_prompt(
    credential: Credential,
    user_id: uuid.UUID,
    model: str,
    context: str,
    session_id: str,
) -> str | None:
    """Ask the model once for the next request.

    Returns the suggestion, "" when the model sees no likely follow-up (worth remembering), or
    None when the call failed (worth asking again later).

    `session_id` is the conversation id, so an OpenCode provider caches per conversation and
    Traces groups the call with the conversation's turns.
    """
    config = decrypt_config(credential.encrypted_config)
    base_url = llm_base_url(credential.type, config)
    try:
        result = await execute_llm(
            credential_type=credential.type.value,
            api_key=str(config.get("api_key") or ""),
            base_url=base_url,
            model=model,
            system_instruction=SYSTEM_PROMPT,
            user_message=f"Conversation:\n{context}\n\nWrite the user's next message.",
            temperature=None if is_reasoning_model(model) else NEXT_PROMPT_TEMPERATURE,
            extra_body={"disable_reasoning": True},
            trace_context=LLMTraceContext(
                user_id=user_id,
                credential_id=credential.id,
                source=NEXT_PROMPT_SOURCE,
                node_label=NEXT_PROMPT_LABEL,
                session_id=session_id,
            ),
            content_only=True,
            request_timeout=_TIMEOUT_SECONDS,
            router=build_router_for_credential(
                credential_id=str(credential.id),
                credential_name=credential.name,
                credential_type=credential.type.value,
                config=config,
            ),
        )
    except Exception:  # noqa: BLE001 - a suggestion never breaks the chat
        logger.warning("Next prompt suggestion failed for session %s", session_id, exc_info=True)
        return None
    return clean_suggestion(str(result.get("text") or "")) or ""
