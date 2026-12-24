"""An approval step's question in Slack: the request that waits in Heym, with its buttons."""

from __future__ import annotations

from collections.abc import Sequence

from app.db.models import CredentialType
from app.db.session import SessionLocal
from app.services import slack_service as slack
from app.services.credential_sign_in import noting_ended_slack_token
from app.services.encryption import decrypt_config
from app.services.node_execution.base import NodeExecutionContext
from app.services.review_deciders import Person
from app.services.review_question import KIND_APPROVAL, KIND_CHOICE, KIND_FORM

_SLACK_KINDS = {KIND_APPROVAL: "approval", KIND_CHOICE: "buttons", KIND_FORM: "form"}
_NOT_A_MEMBER = "users_not_found"


def _bot_token(ctx: NodeExecutionContext) -> tuple[str, str]:
    """The credential's id and its bot token."""
    credential_id = ctx.node_data.get("credentialId")
    if not credential_id:
        raise ValueError("Pick the Slack Bot credential to ask with, or clear the channel.")
    with SessionLocal() as db:
        credential = ctx.executor._get_accessible_credential(db, credential_id)
        if credential is None or credential.type != CredentialType.slack_bot:
            raise ValueError("Slack Bot credential not found or not accessible.")
        config = decrypt_config(credential.encrypted_config)
    return str(credential_id), slack.bot_config(config).bot_token


def _member_id(token: str, email: str) -> str:
    """The Slack member with this address, or nothing when the workspace has none."""
    try:
        return slack.resolve_user_id(token, email)
    except slack.SlackApiError as exc:
        if _NOT_A_MEMBER in str(exc):
            return ""
        raise


def _filled(ctx: NodeExecutionContext, key: str) -> str:
    template = str(ctx.node_data.get(key) or "")
    return ctx.executor.evaluate_nonempty_message_template(
        template, ctx.inputs, ctx.node_id
    ).strip()


def ask_in_slack(
    ctx: NodeExecutionContext,
    *,
    kind: str,
    message: str,
    draft: str,
    options: list[dict],
    fields: list[dict],
    people: Sequence[Person],
    files: Sequence[dict],
    can_request_changes: bool,
) -> tuple[dict, dict]:
    """Post the question. Returns where the message is, and what a click on it needs later.

    Somebody the step names who is not in the workspace answers in Heym. When none of them is,
    the message has no buttons.
    """
    credential_id, token = _bot_token(ctx)
    with noting_ended_slack_token(credential_id, token):
        target = _filled(ctx, "slackChannel")
        if not target:
            raise ValueError("The Slack channel came out empty.")
        channel = slack.resolve_target(token, target)

        members = [(person, _member_id(token, person.email)) for person in people]
        parts = [slack.to_slack_mrkdwn(message), slack.to_slack_mrkdwn(draft)]
        if files:
            names = ", ".join(slack.escape_text(str(file["filename"])) for file in files)
            parts.append(f"Files, to open in Heym: {names}")
        if members:
            named = (
                f"<@{member}>" if member else slack.escape_text(p.name) for p, member in members
            )
            parts.append(f"For {', '.join(named)}")

        internals: dict = {
            "kind": _SLACK_KINDS[kind],
            "credentialId": credential_id,
            "allowedUsers": [member for _person, member in members if member],
            "key": slack.new_action_key(),
            "message": "\n\n".join(part for part in parts if part),
            "channelName": slack.channel_name(token, target),
            "canRequestChanges": can_request_changes,
            "canDecline": kind != KIND_APPROVAL,
        }
        if members and not internals["allowedUsers"]:
            internals["onlyInHeym"] = True
        if kind == KIND_CHOICE:
            internals["buttons"] = options
        elif kind == KIND_FORM:
            internals.update(fields=fields, formTitle="Form", submitLabel="Send answer")
        posted = slack.post_message(
            token,
            channel,
            internals["message"],
            thread_ts=_filled(ctx, "slackThreadTs"),
            blocks=slack.question_blocks(internals),
        )
        return {key: posted[key] for key in ("channel", "ts", "threadTs")}, internals
