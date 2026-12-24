"""How an agent goes on after a person decided about what it asked."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from dataclasses import dataclass, field

CHANGES_REQUESTED = "changes_requested"


@dataclass(frozen=True)
class ResumeTexts:
    """The decision in the four places an agent may read it."""

    # The next message of a tool loop that goes on.
    follow_up: str
    # Added to the system instruction.
    context: str
    # The task of a run that starts over.
    user_message: str
    # Added to the conversation history of a run that starts over.
    exchange: list[dict] = field(default_factory=list)


def decision_history(resolution: dict, decision: str) -> list[dict]:
    """The decisions so far, as the request kept them; an old request knows only this one."""
    kept = resolution.get("hitlHistory")
    if isinstance(kept, list):
        return [copy.deepcopy(entry) for entry in kept if isinstance(entry, dict)]
    if decision not in {"accepted", "edited", "refused", CHANGES_REQUESTED}:
        return []
    entry = {
        "decision": decision,
        **{
            key: str(resolution.get(key) or "").strip()
            for key in ("summary", "originalDraft", "reviewText", "requestId")
        },
    }
    for key in ("editedText", "refusalReason", "changeNote"):
        if resolution.get(key) is not None:
            entry[key] = resolution[key]
    return [entry]


def decided_output(resolution: dict, decision: str) -> dict:
    """The agent's output when it has nothing left to do: a refusal, or an approved answer."""
    output = {
        key: copy.deepcopy(value)
        for key, value in resolution.items()
        if not str(key).startswith("_")
    }
    if decision != "refused":
        output["approvedMarkdown"] = output.get("text")
    output["_skip_source_handles"] = ["hitl"]
    return output


def approval_texts(
    *, decision: str, summary: str, approved_markdown: str, task: str, single_review: bool
) -> ResumeTexts:
    """An approved or edited draft: carry it out."""
    edited_checkpoint_note = ""
    if decision == "edited":
        edited_checkpoint_note = (
            "The human edited this checkpoint. The edited Markdown replaces the original "
            "plan for this step. Do not ask for human review again for the same "
            "checkpoint; carry out the edited instructions directly."
        )
    edited_checkpoint_block = f"{edited_checkpoint_note}\n\n" if edited_checkpoint_note else ""
    # When the policy allows only one review, the resume prompt must not invite the model
    # to ask again; otherwise it contradicts the "ask only once / never again" guideline.
    if single_review:
        resume_followup_clause = (
            "Do not request human review again for the rest of this run; the guidelines "
            "allow only one review. Continue and produce the final answer directly using "
            "the approved content."
        )
        review_context_followup = (
            "Do not request human review again; the guidelines allow only one review. "
            "Continue the task from here and finish without asking again."
        )
        task_followup_clause = (
            "Do not request another human review; only one review is allowed. Finish the "
            "task now using the approved plan."
        )
    else:
        resume_followup_clause = (
            "If a different later step also requires human review, you may request another "
            "one at that point."
        )
        review_context_followup = (
            "If a later, different action still requires human review, you may request it "
            "again when needed."
        )
        task_followup_clause = (
            "You may ask for another human review later only if a different step genuinely "
            "requires it."
        )
    follow_up = (
        "Human review decision received for a previous approval checkpoint.\n"
        f"Decision: {decision}\n"
        f"Summary: {summary}\n\n"
        "Approved Markdown:\n"
        f"{approved_markdown}\n\n"
        f"{edited_checkpoint_block}"
    ) + (
        "Continue from this approved checkpoint. Do not repeat the same approval request "
        f"unless the approved plan materially changes. {resume_followup_clause}"
    )
    context = (
        "A human reviewer has already reviewed a prior checkpoint in this agent run.\n"
        f"Decision: {decision}\n"
        "Treat the approved Markdown below as the source of truth for that checkpoint.\n"
        f"Continue the task from there. {review_context_followup}\n\n"
        f"{approved_markdown}"
    ).strip()
    if edited_checkpoint_note:
        context = f"{context}\n\n{edited_checkpoint_note}"
    user_message = (
        "Continue the original task after human review.\n\n"
        "Original task:\n"
        f"{task}\n\n"
        "Human-approved Markdown plan:\n"
        f"{approved_markdown}\n\n"
        f"{edited_checkpoint_block}"
    ) + (
        "Execute the approved plan now. Use tools, sub-agents, or sub-workflows only as "
        f"needed to carry it out. Do not repeat the exact same approval request. "
        f"{task_followup_clause}"
    )
    return ResumeTexts(
        follow_up=follow_up.strip(),
        context=context,
        user_message=user_message.strip(),
        exchange=[
            {"role": "assistant", "content": approved_markdown},
            {
                "role": "user",
                "content": (
                    "This plan has been reviewed by a human. Continue from it and execute it now."
                ),
            },
        ],
    )


_ASK_AGAIN = (
    "Nothing you proposed was approved and none of it was carried out. Revise it as the reviewer "
    "asks. Then call `request_human_review` again with the complete new version as "
    "`review_markdown`, not only the difference, and wait for the decision before you act on it "
    "or finish. This question does not count against a limit on the number of reviews."
)


def change_texts(*, summary: str, draft: str, note: str, task: str) -> ResumeTexts:
    """A draft that was sent back with a note: revise it and ask again."""
    request = (
        "A human reviewer looked at what you asked to approve and wants changes.\n"
        f"Decision: {CHANGES_REQUESTED}\n"
        f"Summary: {summary}\n\n"
        "What you asked to approve (not approved):\n"
        f"{draft}\n\n"
        "What the reviewer wants changed:\n"
        f"{note}\n\n"
        f"{_ASK_AGAIN}"
    )
    return ResumeTexts(
        follow_up=request,
        context=(
            "A human reviewer sent a prior checkpoint in this agent run back with changes. "
            f"{_ASK_AGAIN}"
        ),
        user_message=f"{task}\n\n{request}".strip(),
        exchange=[],
    )


NO_NEW_VERSION = "The agent gave no new version after changes were requested."


def hold_final_answer(result: dict, *, summary: str) -> None:
    """Make a revised version that came as the final answer the next question.

    The reviewer asked for changes, so nothing may leave the agent before somebody saw them.
    """
    history = result.pop("_final_history", None)
    text = str(result.get("text") or "")
    if not isinstance(history, dict) or not text.strip():
        result["error"] = NO_NEW_VERSION
        return
    usage = result.get("usage") or {}
    result["_hitl_pending"] = {
        "review_mode": "final_answer",
        "resume_mode": "continue_agent",
        "summary": summary,
        "draft_text": text,
        "agent_state": {
            **history,
            "tool_calls": copy.deepcopy(result.get("tool_calls") or []),
            "elapsed_ms": result.get("elapsed_ms") or 0.0,
            "prompt_tokens": usage.get("prompt_tokens") or 0,
            "completion_tokens": usage.get("completion_tokens") or 0,
            "final_answer": True,
        },
    }


def revision_task(*, task: str, draft: str, note: str, earlier: Sequence[str] = ()) -> str:
    """The task of an AI step whose result a later approval step was asked to change."""
    asked_before = ""
    if earlier:
        listed = "\n".join(f"- {wanted}" for wanted in earlier)
        asked_before = f"Changes that were asked for before; keep them:\n{listed}\n\n"
    return (
        f"{task}\n\n"
        "You already did this once. Your previous version:\n"
        f"{draft}\n\n"
        f"{asked_before}"
        "A human reviewer wants changes:\n"
        f"{note}\n\n"
        "Write the complete new version, not only the difference. A person reviews it again."
    ).strip()
