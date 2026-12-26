"""Draft a team conversation's standing instructions with the caller's model.

Heym Work's Space dialog asks for this while a Space is set up: from its name, description and
team, the model writes the instructions every turn of the shared conversation reads. The call is
traced like any other model request, under `DRAFT_SOURCE`, so it shows in Traces.
"""

import re
import uuid
from dataclasses import dataclass

from fastapi import HTTPException, status

from app.db.models import Credential
from app.services.encryption import decrypt_config
from app.services.google_endpoint import llm_base_url
from app.services.llm_provider import is_reasoning_model
from app.services.llm_service import execute_llm
from app.services.llm_trace import LLMTraceContext
from app.services.model_router import build_router_for_credential

DRAFT_SOURCE = "chat_instructions"
DRAFT_LABEL = "AI Instructions"
DRAFT_FAILED = "The model could not write instructions: {error}"
EMPTY_DRAFT = "The model answered without instructions. Try again or pick another model."
SYSTEM_PROMPT = "\n".join(
    [
        "You write the standing instructions for an AI agent a team shares in one group chat.",
        "Every member's message reaches the agent together with these instructions.",
        "Write 4 to 8 short lines in plain text, each one imperative sentence.",
        "No heading, no markdown, no numbering, no quotes.",
        "Cover what the agent helps the team with, the tone and language of its replies, what it",
        "checks before answering (the team's linked tables, files and workflows), and when it",
        "asks a member before acting.",
        "When current instructions are given, improve them and keep everything they ask for.",
        "Answer with the instructions only.",
    ]
)
_FENCE = re.compile(r"^```[a-zA-Z]*\n?|\n?```$")


@dataclass(frozen=True)
class InstructionsDraft:
    """Instructions the model wrote, and the trace of the call that wrote them."""

    instructions: str
    trace_id: uuid.UUID | None


def draft_prompt(title: str, description: str, team_name: str, current: str) -> str:
    """What the model is told about the conversation the instructions are for."""
    lines = [f"Name: {title.strip()}"]
    if description.strip():
        lines.append(f"Purpose: {description.strip()}")
    if team_name.strip():
        lines.append(f"Team: {team_name.strip()}")
    if current.strip():
        lines += ["Current instructions:", current.strip()]
    return "\n".join(lines)


def clean_draft(text: str, max_chars: int) -> str:
    """The model's answer without a code fence, cut at a line end to fit `max_chars`."""
    cleaned = _FENCE.sub("", text.strip()).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars]
    return (cut.rsplit("\n", 1)[0] if "\n" in cut else cut).strip()


async def draft_instructions(
    credential: Credential,
    user_id: uuid.UUID,
    model: str,
    prompt: str,
    max_chars: int,
    session_id: str,
) -> InstructionsDraft:
    """Ask the model once; `session_id` keeps an OpenCode provider's prompt cache per dialog."""
    config = decrypt_config(credential.encrypted_config)
    base_url = llm_base_url(credential.type, config)
    trace_context = LLMTraceContext(
        user_id=user_id,
        credential_id=credential.id,
        source=DRAFT_SOURCE,
        node_label=DRAFT_LABEL,
        session_id=session_id,
    )
    try:
        result = await execute_llm(
            credential_type=credential.type.value,
            api_key=str(config.get("api_key") or ""),
            base_url=base_url,
            model=model,
            system_instruction=SYSTEM_PROMPT,
            user_message=prompt,
            temperature=None if is_reasoning_model(model) else 0.4,
            extra_body={"disable_reasoning": True},
            trace_context=trace_context,
            content_only=True,
            router=build_router_for_credential(
                credential_id=str(credential.id),
                credential_name=credential.name,
                credential_type=credential.type.value,
                config=config,
            ),
        )
    except Exception as exc:  # noqa: BLE001 - any provider failure becomes one readable answer
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=DRAFT_FAILED.format(error=exc)
        ) from exc
    instructions = clean_draft(str(result.get("text") or ""), max_chars)
    if not instructions:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=EMPTY_DRAFT)
    trace_id = trace_context.trace_ids[-1] if trace_context.trace_ids else None
    return InstructionsDraft(instructions=instructions, trace_id=trace_id)
