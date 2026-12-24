"""What a waiting run asks a person, and whether an answer fits.

An agent, a Slack step and an approval step all ask in the same shape, stored on the request.
Every place that shows a request can therefore ask it, and every answer is checked by the same
rules, wherever it comes from.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from datetime import date

KIND_APPROVAL = "approval"
KIND_CHOICE = "choice"
KIND_FORM = "form"

MAX_ANSWER_CHARS = 10_000
_SLACK_KINDS = {"buttons": KIND_CHOICE, "form": KIND_FORM}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ReviewAnswerError(ValueError):
    """An answer that does not fit the question; the text is for the person who answers."""


@dataclass(frozen=True)
class ReviewOption:
    """One answer a choice offers."""

    label: str
    value: str
    style: str = ""


@dataclass(frozen=True)
class ReviewField:
    """One thing a form asks for."""

    name: str
    label: str
    type: str = "text"
    required: bool = True
    placeholder: str = ""
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReviewQuestion:
    """The question of one request."""

    kind: str = KIND_APPROVAL
    message: str = ""
    options: tuple[ReviewOption, ...] = ()
    fields: tuple[ReviewField, ...] = ()
    submit_label: str = ""
    can_request_changes: bool = False
    can_edit: bool = False
    slack_channel: str = ""

    def stored(self) -> dict:
        """The JSON kept on the request."""
        return asdict(self)

    def asked(self) -> dict | None:
        """What a chat needs to put a choice or a form to the user; nothing for an approval."""
        if self.kind == KIND_APPROVAL:
            return None
        return {
            "kind": self.kind,
            "message": self.message,
            "options": [{"label": o.label, "value": o.value} for o in self.options],
            "fields": [
                {
                    "name": field.name,
                    "label": field.label,
                    "type": field.type,
                    "required": field.required,
                    "options": list(field.options),
                }
                for field in self.fields
            ],
        }


# An agent revises its draft by a note, and a person may still correct the draft themselves.
AGENT_QUESTION = ReviewQuestion(can_request_changes=True, can_edit=True)
# A review planted for a demo has no agent behind it that could revise anything.
SEEDED_QUESTION = ReviewQuestion(can_edit=True)


def _text(value: object) -> str:
    return "" if value is None else str(value)


def read_options(raw: object) -> tuple[ReviewOption, ...]:
    """The options of a stored question or of a Slack step's buttons."""
    return tuple(
        ReviewOption(
            label=_text(item.get("label")),
            value=_text(item.get("value")),
            style=_text(item.get("style")),
        )
        for item in (raw if isinstance(raw, list | tuple) else ())
        if isinstance(item, dict) and _text(item.get("label"))
    )


def read_fields(raw: object) -> tuple[ReviewField, ...]:
    """The fields of a stored question or of a Slack step's form."""
    return tuple(
        ReviewField(
            name=_text(item.get("name")),
            label=_text(item.get("label")) or _text(item.get("name")),
            type=_text(item.get("type")) or "text",
            required=bool(item.get("required", True)),
            placeholder=_text(item.get("placeholder")),
            options=tuple(_text(option) for option in item.get("options") or ()),
        )
        for item in (raw if isinstance(raw, list | tuple) else ())
        if isinstance(item, dict) and _text(item.get("name"))
    )


def slack_step_question(internals: dict, *, channel: str = "") -> ReviewQuestion:
    """What a Slack step that waits for an answer asks."""
    kind = _SLACK_KINDS.get(_text(internals.get("kind")), KIND_APPROVAL)
    return ReviewQuestion(
        kind=kind,
        message=_text(internals.get("message")),
        options=read_options(internals.get("buttons")) if kind == KIND_CHOICE else (),
        fields=read_fields(internals.get("fields")) if kind == KIND_FORM else (),
        submit_label=_text(internals.get("submitLabel")) if kind == KIND_FORM else "",
        can_request_changes=kind == KIND_APPROVAL,
        slack_channel=channel,
    )


def stored_question(raw: object, slack: object = None) -> ReviewQuestion:
    """The question of a request.

    Requests from before the column carry nothing, so a Slack step's own record or an agent's
    review says what was asked.
    """
    if not isinstance(raw, dict):
        return slack_step_question(slack) if isinstance(slack, dict) else AGENT_QUESTION
    return ReviewQuestion(
        kind=_text(raw.get("kind")) or KIND_APPROVAL,
        message=_text(raw.get("message")),
        options=read_options(raw.get("options")),
        fields=read_fields(raw.get("fields")),
        submit_label=_text(raw.get("submit_label")),
        can_request_changes=bool(raw.get("can_request_changes")),
        can_edit=bool(raw.get("can_edit")),
        slack_channel=_text(raw.get("slack_channel")),
    )


def question_of_pause(pending_review: dict) -> ReviewQuestion:
    """What a run that just paused asks."""
    raw = pending_review.get("question")
    if isinstance(raw, dict):
        return stored_question(raw)
    output = pending_review.get("original_agent_output")
    slack = output.get("_slack") if isinstance(output, dict) else None
    if isinstance(slack, dict):
        return slack_step_question(slack, channel=_text(slack.get("channelName")))
    return AGENT_QUESTION


def picked_option(question: ReviewQuestion, choice: str | None) -> ReviewOption:
    """The option somebody picked, by its value."""
    wanted = _text(choice).strip()
    for option in question.options:
        if option.value == wanted:
            return option
    raise ReviewAnswerError("Pick one of the answers.")


def _field_value(field: ReviewField, raw: object) -> str | None:
    value = _text(raw).strip()
    if not value:
        if field.required:
            raise ReviewAnswerError(f"Fill in {field.label}.")
        return None
    if len(value) > MAX_ANSWER_CHARS:
        raise ReviewAnswerError(f"{field.label} is too long.")
    if field.type == "number":
        try:
            fits = math.isfinite(float(value))
        except ValueError:
            fits = False
        if not fits:
            raise ReviewAnswerError(f"{field.label} must be a number.")
    elif field.type == "email" and not _EMAIL.match(value):
        raise ReviewAnswerError(f"{field.label} must be an email address.")
    elif field.type == "date":
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ReviewAnswerError(f"{field.label} must be a date.") from None
    elif field.type == "select" and field.options and value not in field.options:
        raise ReviewAnswerError(f"Pick one of the options for {field.label}.")
    return value


def form_values(question: ReviewQuestion, values: dict | None) -> dict[str, str | None]:
    """The checked value of every field by name; what the form does not ask for is dropped.

    Numbers stay text, as Slack sends them, so a flow reads the same from both places.
    """
    given = values if isinstance(values, dict) else {}
    return {field.name: _field_value(field, given.get(field.name)) for field in question.fields}
