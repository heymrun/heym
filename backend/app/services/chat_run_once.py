"""One-time jobs in Chat: the rules, without database or model access.

"Send this to Slack" needs no workflow that stays. `run_once` saves the workflow the model writes
in a temporary place, runs it and deletes it. Two promises are kept here and not by the prompt:

- It asks first. `read_agreement` reads the stored replies back: the run is allowed only when Heym
  Chat asked about this job and the user answered, in an unbroken line up to their last message.
- It never does a thing twice. A run that worked uses the agreement up, what a failed attempt
  already sent is refused in the next one (`repeated_steps`), and a step that may have sent
  something before it failed needs a new yes (`unclear_steps`).

`offer_to_send` is the other direction: when a reply made a file or a report, Chat may offer once
to send it, and after a "no" never again in that conversation.

`app/api/chat_run_once.py` runs the tools.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from enum import Enum
from typing import Any, Protocol

from app.services.chat_build_mode import MAX_BUILD_TEST_RUNS
from app.services.heym_chat_node import split_clarify_questions
from app.services.node_effects import may_have_acted, step_acts
from app.services.one_time_run_record import ACTS_KEY

RUN_ONCE_TOOL = "run_once"
OFFER_TO_SEND_TOOL = "offer_to_send"
ONE_TIME_TOOL_NAMES = frozenset({RUN_ONCE_TOOL, OFFER_TO_SEND_TOOL})

# Question ids. The first is the question itself; ids that start like the second and third
# belong to the same job.
RUN_ONCE_QUESTION = "run_once"
ACCOUNT_QUESTION = "run_once_account"
DETAILS_QUESTION = "run_once_details"
SEND_QUESTION = "send_result"
_JOB_QUESTIONS = (ACCOUNT_QUESTION, DETAILS_QUESTION)

MAX_ATTEMPTS = MAX_BUILD_TEST_RUNS
MAX_SEND_OPTIONS = 3
MAX_OPTION_CHARS = 80
MAX_OFFER_CHARS = 300

_CLARIFY_FENCE = "```heym-clarify"
_ARROW = " → "
_NO_ANSWERS = frozenset({"(skipped)", "(no answer)"})
_TOOL_HANDLE = "tool-input"
_WRITES_TEXT = "Other: "


class StoredMessage(Protocol):
    """The fields of a stored chat message this module reads."""

    role: str
    content: str
    tool_calls: Any
    author_user_id: uuid.UUID | None
    created_at: datetime


class Consent(str, Enum):
    AGREED = "agreed"
    NOT_ASKED = "not_asked"
    # The user wants a workflow that stays, or left the question open.
    DECLINED = "declined"
    # A run was cut off, so nobody knows what it did.
    UNKNOWN_RUN = "unknown_run"


@dataclass(frozen=True)
class Agreement:
    """Whether the user agreed to the one-time job, when, and since when it has been going on."""

    consent: Consent = Consent.NOT_ASKED
    since: datetime | None = None
    agreed_at: datetime | None = None


@dataclass(frozen=True)
class DoneStep:
    """A step that already did something outside the run."""

    node_id: str
    node_type: str
    label: str


@dataclass(frozen=True)
class EarlierAttempts:
    """What the attempts before this one came to."""

    done: list[DoneStep]
    # A step may have done its job before it failed, and the user has not been asked since.
    unclear: bool = False


@dataclass
class SendOffer:
    question: str
    options: list[str]
    decline: str


@dataclass
class OneTimeState:
    """What one turn has done with the one-time tools."""

    attempts: int = 0
    # Set by a run that worked or that waits for a person: this turn runs nothing more.
    closed: bool = False
    # A step failed after it may have done its job: only the user can say whether to run it again.
    unclear: bool = False
    offer: SendOffer | None = None

    def state(self) -> dict[str, Any]:
        """The state as JSON, for a turn that continues after a restart."""
        return asdict(self)

    @classmethod
    def from_state(cls, state: Mapping[str, Any]) -> OneTimeState:
        known = {item.name for item in fields(cls)}
        values = {name: value for name, value in state.items() if name in known}
        if values.get("offer"):
            values["offer"] = SendOffer(**values["offer"])
        return cls(**values)


class RunOutcome(str, Enum):
    DONE = "done"
    WAITING = "waiting_for_review"
    # The run passed without an error, but the step that does the job was skipped.
    NOTHING_DONE = "nothing_done"
    FAILED = "failed"


def _questions(reply: StoredMessage) -> dict[str, dict[str, Any]]:
    _, questions = split_clarify_questions(reply.content or "")
    return {str(question.get("id")): question for question in questions}


def _labels(question: Mapping[str, Any]) -> list[str]:
    options = question.get("options")
    found: list[str] = []
    for option in options if isinstance(options, list) else []:
        label = option.get("label") if isinstance(option, Mapping) else option
        found.append(" ".join(str(label or "").split()))
    return found


def _answer(question: Mapping[str, Any], message: str) -> str | None:
    """What the question card sent for this question; None when the user wrote text instead."""
    lead = f"- {' '.join(str(question.get('text') or '').split())}{_ARROW}"
    for line in message.splitlines():
        text = " ".join(line.split())
        if text.startswith(lead):
            return text[len(lead) :]
    return None


def _picked(answer: str, label: str) -> bool:
    return bool(label) and (answer == label or answer.startswith((f"{label}, ", f"{label} (")))


def _agrees(question: Mapping[str, Any], message: str) -> bool:
    """Whether the answer lets the job run once.

    Text in the user's own words counts: the model reads it, as with every other question.
    """
    answer = _answer(question, message)
    if answer is None or answer.startswith(_WRITES_TEXT):
        return True
    if answer in _NO_ANSWERS:
        return False
    labels = _labels(question)
    refusals = labels[-1:] if question.get("id") == SEND_QUESTION else labels[1:]
    return not any(_picked(answer, label) for label in refusals)


def _exchanges(
    messages: Sequence[StoredMessage],
) -> Iterator[tuple[StoredMessage | None, StoredMessage, StoredMessage]]:
    """What the user said before a reply, the reply, and what they answered, newest first."""
    for index in range(len(messages) - 1, 0, -1):
        if messages[index].role != "user" or messages[index - 1].role != "assistant":
            continue
        before = next((m for m in reversed(messages[: index - 1]) if m.role == "user"), None)
        yield before, messages[index - 1], messages[index]


def _run_steps(reply: StoredMessage) -> list[str]:
    """The status of every `run_once` call of a reply."""
    return [
        str(call.get("status") or "")
        for call in reply.tool_calls or ()
        if isinstance(call, Mapping) and call.get("name") == RUN_ONCE_TOOL
    ]


def _consent_in(questions: Mapping[str, Any], runs: Sequence[str], answer: str) -> Consent | None:
    """What one reply and its answer say about the job; None when the question is older."""
    asked = questions.get(RUN_ONCE_QUESTION) or questions.get(SEND_QUESTION)
    if asked is not None:
        return Consent.AGREED if _agrees(asked, answer) else Consent.DECLINED
    if "cancelled" in runs:
        return Consent.UNKNOWN_RUN
    return None


def read_agreement(messages: Sequence[StoredMessage]) -> Agreement:
    """Whether the user's latest message still belongs to a one-time job they agreed to.

    Walks back over the replies as long as each one asked something or tried the job. Only the
    person who wrote the latest message can have agreed: in a team's conversation the run uses
    that person's credentials.

    `since` is where that line begins, also when the user was asked again on the way: what an
    attempt before the second question sent was still sent.
    """
    since: datetime | None = None
    agreed_at: datetime | None = None
    consent: Consent | None = None
    asked_details = False
    author = next((m.author_user_id for m in reversed(messages) if m.role == "user"), None)
    for before, reply, message in _exchanges(messages):
        questions = _questions(reply)
        runs = _run_steps(reply)
        if message.author_user_id != author or not (questions or runs):
            break
        if consent is None:
            consent = _consent_in(questions, runs, message.content)
            if consent is Consent.AGREED:
                agreed_at = message.created_at
        if consent is None:
            if any(question_id.startswith(_JOB_QUESTIONS) for question_id in questions):
                asked_details, agreed_at = True, message.created_at
            if "success" in runs:
                consent = Consent.AGREED if asked_details else Consent.NOT_ASKED
        if runs and runs[-1] == "success":
            since = since or message.created_at
            break
        since = (before or message).created_at
    if consent is None:
        consent = Consent.AGREED if asked_details else Consent.NOT_ASKED
    return Agreement(consent, since, agreed_at) if consent is Consent.AGREED else Agreement(consent)


def may_offer_to_send(messages: Sequence[StoredMessage]) -> bool:
    """False once an offer in this conversation was declined or left without an answer."""
    for _, reply, message in _exchanges(messages):
        question = _questions(reply).get(SEND_QUESTION)
        if question is None:
            continue
        answer = _answer(question, message.content)
        if answer is None or not _agrees(question, message.content):
            return False
    return True


def acting_nodes(nodes: Sequence[Mapping[str, Any]], edges: Sequence[Any]) -> set[str]:
    """The ids of the steps that do something outside the run."""
    with_tools = {
        str(edge.get("target"))
        for edge in edges
        if isinstance(edge, Mapping) and edge.get("targetHandle") == _TOOL_HANDLE
    }
    return {
        str(node.get("id"))
        for node in nodes
        if step_acts(node, has_node_tools=str(node.get("id")) in with_tools)
    }


def _took_error_branch(result: Mapping[str, Any]) -> bool:
    output = result.get("output")
    return isinstance(output, Mapping) and bool(output.get("_errorBranch"))


def marked_results(
    node_results: Iterable[Mapping[str, Any]], acting: set[str]
) -> list[dict[str, Any]]:
    """The step results for History, each with whether its step acts.

    The executor calls a step with an error branch a success also when it failed. A message that
    was not sent must not count as sent, so an acting step is marked with its error here.
    """
    marked = []
    for result in node_results:
        if result.get("status") == "skipped":
            continue
        acts = str(result.get("node_id")) in acting
        failed = {}
        if acts and _took_error_branch(result):
            failed = {"status": "error", "error": str(result["output"].get("error") or "Failed")}
        marked.append({**result, **failed, ACTS_KEY: acts})
    return marked


def done_steps(results: Iterable[Mapping[str, Any]]) -> list[DoneStep]:
    """The acting steps among stored results that finished."""
    return [
        DoneStep(
            str(result.get("node_id")),
            str(result.get("node_type")),
            str(result.get("node_label")),
        )
        for result in results
        if result.get(ACTS_KEY) and result.get("status") == "success"
    ]


def failed_steps(results: Iterable[Mapping[str, Any]]) -> list[str]:
    """The labels of acting steps among marked results that failed."""
    failed = (r for r in results if r.get(ACTS_KEY) and r.get("status") == "error")
    return list(dict.fromkeys(str(result.get("node_label")) for result in failed))


def unclear_steps(results: Iterable[Mapping[str, Any]]) -> list[str]:
    """The labels of failed steps that may have done their job, or a part of it, before."""
    return failed_steps(
        result
        for result in results
        if may_have_acted(str(result.get("node_type")), str(result.get("error") or ""))
    )


def for_one_run(nodes: Sequence[dict[str, Any]], acting: set[str]) -> list[dict[str, Any]]:
    """The nodes as a one-time run uses them.

    A step that acts is not repeated by Heym itself: after an error nobody has looked at, the
    message may already be out. Output nodes answer at the end, because steps after an early
    answer would outlive the workflow.
    """
    found = []
    for node in nodes:
        data = node.get("data")
        if isinstance(data, dict):
            if str(node.get("id")) in acting and data.get("retryEnabled"):
                data = {**data, "retryEnabled": False}
            if node.get("type") == "output":
                data = {**data, "allowDownstream": False}
            node = {**node, "data": data}
        found.append(node)
    return found


def _label(node: Mapping[str, Any]) -> str:
    data = node.get("data")
    return str((data.get("label") if isinstance(data, Mapping) else "") or "")


def repeated_steps(
    nodes: Sequence[Mapping[str, Any]], acting: set[str], done: Sequence[DoneStep]
) -> list[str]:
    """The labels of steps in this workflow that an earlier attempt already did."""
    labels = {step.label.casefold() for step in done}
    ids = {(step.node_id, step.node_type) for step in done}
    return [
        _label(node) or str(node.get("id"))
        for node in nodes
        if str(node.get("id")) in acting
        and (
            _label(node).casefold() in labels or (str(node.get("id")), str(node.get("type"))) in ids
        )
    ]


def run_outcome(status: str, results: Sequence[Mapping[str, Any]], *, acts: bool) -> RunOutcome:
    """What a run came to. `acts`: the workflow has a step that does something.

    A run may pass although a step failed, when the workflow went on with its error branch. When
    that branch did the job another way, the job is done.
    """
    if status == "pending":
        return RunOutcome.WAITING
    if status != "success":
        return RunOutcome.FAILED
    if acts and not done_steps(results):
        return RunOutcome.FAILED if failed_steps(results) else RunOutcome.NOTHING_DONE
    return RunOutcome.DONE


def send_offer(args: Mapping[str, Any]) -> SendOffer | None:
    """The offer of a tool call; None when it lacks a question, a way to send or a "no"."""

    def line(raw: object, limit: int) -> str:
        return " ".join(str(raw or "").split())[:limit]

    raw_options = args.get("options") if isinstance(args.get("options"), list) else []
    options = list(dict.fromkeys(filter(None, (line(o, MAX_OPTION_CHARS) for o in raw_options))))
    decline = line(args.get("decline"), MAX_OPTION_CHARS)
    question = line(args.get("question"), MAX_OFFER_CHARS)
    options = [option for option in options if option != decline][:MAX_SEND_OPTIONS]
    return SendOffer(question, options, decline) if question and options and decline else None


def offer_block(offer: SendOffer) -> str:
    """The `heym-clarify` block under the reply; the last option is the "no"."""
    question = {
        "id": SEND_QUESTION,
        "text": offer.question,
        "type": "single",
        "options": [*offer.options, offer.decline],
    }
    # A backtick would end the fenced block early.
    body = json.dumps({"questions": [question]}, ensure_ascii=False).replace("`", "\\u0060")
    return f"\n\n{_CLARIFY_FENCE}\n{body}\n```"


_RULES = f"""
## One-time jobs

- "Send this to Slack", "email me the report" or "add this row once" asks for one action, not for \
a workflow that stays. When none of your own tools and no workflow of the user does it, use \
`{RUN_ONCE_TOOL}`: it runs the workflow you write once in a temporary place and deletes it. Do not \
use save_workflow, run_workflow_test or finish for such a job.
- A job that repeats, runs on a schedule, waits for an event, or that the user wants to keep or \
open later is a workflow: use save_workflow.
- Call {RUN_ONCE_TOOL} with the whole job in one workflow that starts with a textInput node and has \
no other trigger. Put the user's text, addresses and names in `inputs` and read them with \
expressions, so a `$` in them is never evaluated. Put the attached or made file's Drive id into \
the mail node's `attachments`; for a Slack file put a drive `get` node before sendFile.
- On an error, fix the workflow and call it again, at most {MAX_ATTEMPTS} times in a turn. Leave \
out every step the result lists in `already_done`: it was sent and must not be sent twice. What \
such a step returned is in the run report; put it in `inputs`. When a credential is wrong or only \
the user can fix it, ask. A step in `maybe_done` may have been sent before it failed: say so and ask \
before it runs again.
- Once it worked, the job is over: never run it again, do not save a workflow for it, and say in \
one sentence what was done. When it waits for a review, say so with its reviewUrl and stop.
"""

_ASK_RULES = f"""\
- Always ask before the first run, in one heym-clarify block, and stop. Say above it in one or two \
sentences what will be sent or changed, where and to whom. Use exactly these question ids:
  - `{RUN_ONCE_QUESTION}` (single): whether to do it once in a temporary workflow. The first option \
runs it once, the second builds a workflow they can keep. Leave this question out only when the \
user's own words already say it is for one time.
  - `{ACCOUNT_QUESTION}` (single): which credential to use, with the options the credential rules \
describe, one of them to create a new one. Ask it also when only one credential fits.
  - `{DETAILS_QUESTION}` (text): only for what is missing, such as the recipient, the channel or \
the text. Add a number to the id for a second one.
- After the answers call {RUN_ONCE_TOOL} right away. When they pick the workflow they can keep, \
build it with save_workflow instead.
- After it worked, look at `leftovers` in the result: what was set up during this conversation for \
it. When something there served only this job or a test, call `delete_leftovers` once with those \
ids and `suggested` true. Leave out what the user asked you to make or wants to keep.
"""

_DIRECT_RULES = f"""\
- Call {RUN_ONCE_TOOL} right away when the message says what to do and with which account; ask only \
for what is missing.
"""

_OFFER_RULES = f"""\
- Offer to send a result: when this reply made something people send on, such as a PDF, a report, a \
spreadsheet or a picture, and the user did not say what to do with it, call `{OFFER_TO_SEND_TOOL}` \
once, after the work is done and before finish. Heym puts the question below your reply, so do not \
write it yourself. Not for an answer in plain text, not for a file that was only an intermediate \
step, and never again after the user said no.
- When they pick a way to send it, that is their agreement to a one-time job: ask only for the \
account and what is missing, with the ids above, then call {RUN_ONCE_TOOL}.
"""


def one_time_instructions(*, asks: bool) -> str:
    """The one-time tools' rules; the same on every turn of a surface, so they cache."""
    return _RULES + (_ASK_RULES + _OFFER_RULES if asks else _DIRECT_RULES)
