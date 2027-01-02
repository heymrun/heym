"""`run_once` and `offer_to_send`: one-time jobs of a chat turn.

They are part of a build turn without a target workflow (`ChatBuildSession`), and MCP `tools/list`
never shows them. The rules, and how Heym knows that the user agreed, are in
`app/services/chat_run_once.py`; the temporary workflow is in `app/services/temporary_workflows.py`.
The run is the same in-process run as `run_workflow_test`, as the person the turn runs for.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.ai_assistant import (
    _CREDENTIAL_CHOICES_SCHEMA,
    _DATA_TABLE_CHOICES_SCHEMA,
    _extract_generated_workflow_config,
)
from app.api.chat_leftovers import leftovers_of_run
from app.db.models import User, Workflow
from app.services.audit_log import OUTCOME_FAILURE, OUTCOME_SUCCESS, audit
from app.services.chat_build_mode import BuildToolOutcome, build_run_report, tool_error
from app.services.chat_cleanup import PENDING, has_question
from app.services.chat_progress import ToolProgress
from app.services.chat_run_once import (
    ACCOUNT_QUESTION,
    DETAILS_QUESTION,
    MAX_ATTEMPTS,
    OFFER_TO_SEND_TOOL,
    ONE_TIME_TOOL_NAMES,
    RUN_ONCE_QUESTION,
    RUN_ONCE_TOOL,
    Agreement,
    Consent,
    DoneStep,
    EarlierAttempts,
    OneTimeState,
    RunOutcome,
    acting_nodes,
    done_steps,
    failed_steps,
    for_one_run,
    marked_results,
    offer_block,
    one_time_instructions,
    repeated_steps,
    run_outcome,
    send_offer,
    unclear_steps,
)
from app.services.chat_turns import ACTION_INTERRUPTED, TurnProgress
from app.services.one_time_run_record import one_time_run
from app.services.temporary_workflows import (
    delete_temporary_workflow,
    earlier_attempts,
    new_temporary_workflow,
)
from app.services.workflow_lifecycle import has_unfinished_workflow_executions
from app.services.workflow_status import TRIGGER_NODE_TYPES

logger = logging.getLogger(__name__)

RUN_TRIGGER_SOURCE = "dashboard_chat"

ALREADY_RUN = (
    "The one-time job of this turn is over, so nothing ran. Tell the user what it did. Another "
    "job needs their agreement first."
)
ATTEMPTS_SPENT = (
    f"Nothing ran: {MAX_ATTEMPTS} attempts are used up in this turn. Tell the user what the last "
    "one showed, what was already sent, and what they can change."
)
ASK_FIRST = (
    "Nothing ran, because the user was not asked yet. Say in one or two sentences what will be "
    "sent or changed, where and to whom. Then ask in one heym-clarify block and stop: question id "
    f"`{RUN_ONCE_QUESTION}` (single, first option runs it once in a temporary workflow, second "
    f"option builds a workflow to keep), `{ACCOUNT_QUESTION}` for the credential and "
    f"`{DETAILS_QUESTION}` for what is missing. Call run_once again after the answers."
)
CHOSE_OTHERWISE = (
    "Nothing ran: the user did not choose the one-time run. Build a workflow with save_workflow "
    "when that is what they picked, otherwise ask what they want."
)
CUT_OFF = (
    "Nothing ran: an earlier run of this job was cut off, so it may have been sent already. Tell "
    "the user that and ask them to look. Ask with one heym-clarify question, id "
    f"`{RUN_ONCE_QUESTION}`, whether to run it again, and stop."
)
MAYBE_DONE = (
    "Nothing ran: a step of the last attempt failed, but it may have done its job, or a part of "
    "it, before that. Tell the user what may have been sent and ask them to look. Ask with one "
    f"heym-clarify question, id `{RUN_ONCE_QUESTION}`, whether to run it again, and stop."
)
NO_TRIGGERS = "A one-time run starts right away. Use a textInput node instead of: "
NOTHING_TO_RUN = "Pass the workflow as an object with name, nodes and edges."
OFFER_REFUSED = "The user already said no to sending a result in this chat. Do not offer it again."
OFFER_INCOMPLETE = "Pass question, options (the ways to send it) and decline (the no)."
_NEXT_STEP = {
    RunOutcome.DONE: (
        "Done. The temporary workflow is deleted and run_once is off for this turn. Say in one "
        "sentence what was done."
    ),
    RunOutcome.WAITING: (
        "It waits for a person and goes on by itself after their answer. Say what it asks, give "
        "its reviewUrl and stop."
    ),
    RunOutcome.NOTHING_DONE: (
        "The run had no error, but the step that does the job was skipped, so nothing was sent. "
        "Fix the workflow and call run_once again."
    ),
    RunOutcome.FAILED: (
        "Fix what the report shows and call run_once again without the steps in already_done. "
        "When only the user can fix it, such as a wrong credential, ask them."
    ),
}
_UNCLEAR_NEXT_STEP = (
    "The steps in maybe_done failed, but they may have done their job, or a part of it, before "
    "that, so run_once is off until the user decides. Tell them what may have been sent and ask "
    f"them to look. Ask with one heym-clarify question, id `{RUN_ONCE_QUESTION}`, whether to run "
    "it again, and stop."
)
_PARTLY_NEXT_STEP = " The steps in failed_steps did not work: say so as well."

RUN_ONCE_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": RUN_ONCE_TOOL,
        "description": (
            "Do a one-time job, such as sending one message or email: run the workflow you pass "
            "once in a temporary place and delete it. Runs are real. The user must have agreed "
            "in their answer to your question."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "workflow": {
                    "type": "object",
                    "description": "The whole job in the Workflow DSL format, without a trigger.",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "The job in a few words; History shows it.",
                        },
                        "nodes": {"type": "array", "items": {"type": "object"}},
                        "edges": {"type": "array", "items": {"type": "object"}},
                    },
                    "required": ["name", "nodes", "edges"],
                },
                "inputs": {
                    "type": "object",
                    "description": "The values for the textInput node, keyed by its input fields.",
                },
                "expect": {
                    "type": "string",
                    "description": "One sentence describing what a successful run does.",
                },
                "credential_choices": _CREDENTIAL_CHOICES_SCHEMA,
                "data_table_choices": _DATA_TABLE_CHOICES_SCHEMA,
            },
            "required": ["workflow", "inputs", "expect"],
        },
    },
}

OFFER_TO_SEND_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": OFFER_TO_SEND_TOOL,
        "description": (
            "Offer to send the file or report this reply made. It sends nothing: Heym asks the "
            "question below your reply."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "One short question in the user's language that names the file.",
                },
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 3,
                    "description": (
                        "Ways to send it, in the user's language, such as by email or to Slack."
                    ),
                },
                "decline": {
                    "type": "string",
                    "description": "The option for no, in the user's language.",
                },
            },
            "required": ["question", "options", "decline"],
        },
    },
}


@dataclass(frozen=True)
class WorkflowRun:
    """One in-process run of a workflow a chat turn started."""

    raw: str
    result: dict[str, Any]
    inputs: dict[str, Any]
    expect: str

    @property
    def status(self) -> str:
        return str(self.result.get("status") or "error")


CheckNodes = Callable[
    [dict[str, Any], list[dict[str, Any]]],
    Awaitable["list[dict[str, Any]] | BuildToolOutcome"],
]
RunWorkflow = Callable[
    [Workflow, dict[str, Any], "ToolProgress | None"], Awaitable["WorkflowRun | BuildToolOutcome"]
]


def _triggers(nodes: Sequence[dict[str, Any]]) -> list[str]:
    found = []
    for node in nodes:
        kind = str(node.get("type") or "")
        data = node.get("data") if isinstance(node.get("data"), dict) else {}
        if kind in TRIGGER_NODE_TYPES and not (
            kind == "rabbitmq" and data.get("rabbitmqOperation") != "receive"
        ):
            found.append(kind)
    return found


def _run_was_cut_off(progress: TurnProgress) -> bool:
    """Whether a restart cut a `run_once` call of this turn off."""
    calls = {
        call.get("id")
        for message in progress.messages
        for call in message.get("tool_calls") or ()
        if (call.get("function") or {}).get("name") == RUN_ONCE_TOOL
    }
    return any(
        message.get("tool_call_id") in calls and message.get("content") == ACTION_INTERRUPTED
        for message in progress.messages
    )


class ChatRunOnceTool:
    """The one-time tools of one chat turn, acting as the person the turn runs for."""

    def __init__(
        self,
        *,
        db: AsyncSession,
        user: User,
        conversation_id: uuid.UUID | None,
        check_nodes: CheckNodes,
        run_workflow: RunWorkflow,
        agreement: Agreement | None = None,
        may_offer: bool = True,
        asks: bool = True,
    ) -> None:
        self.db = db
        self.user = user
        self.conversation_id = conversation_id
        self.check_nodes = check_nodes
        self.run_workflow = run_workflow
        self.agreement = agreement or Agreement()
        self.may_offer = may_offer
        # Off for A2A and the Heym node: nobody is there to answer, and the message is the order.
        self.asks = asks
        self.state = OneTimeState()
        self._started = datetime.now(timezone.utc)
        self._done: list[DoneStep] = []
        self._cut_off = False

    @staticmethod
    def handles(name: str) -> bool:
        return name in ONE_TIME_TOOL_NAMES

    def schemas(self) -> list[dict[str, Any]]:
        return [RUN_ONCE_TOOL_SCHEMA, *([OFFER_TO_SEND_TOOL_SCHEMA] if self.asks else [])]

    def instructions(self) -> str:
        return one_time_instructions(asks=self.asks)

    def take_up(self, state: dict[str, Any] | None, progress: TurnProgress) -> None:
        """Go on after a restart with what this turn did before it."""
        if state:
            self.state = OneTimeState.from_state(state)
        self._cut_off = _run_was_cut_off(progress)

    def step_label(self, name: str) -> str:
        if name == OFFER_TO_SEND_TOOL:
            return "Offering to send the result..."
        if self._refusal() is not None:
            return "Preparing the one-time run..."
        return f"Running once · attempt {self.state.attempts + 1}/{MAX_ATTEMPTS}..."

    @staticmethod
    def display_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Arguments for the step row and the stored message, without the whole DSL."""
        if name == OFFER_TO_SEND_TOOL:
            return {"question": args.get("question"), "options": args.get("options")}
        workflow = args.get("workflow") if isinstance(args.get("workflow"), dict) else {}
        nodes = workflow.get("nodes")
        return {
            "name": workflow.get("name"),
            "nodes": len(nodes) if isinstance(nodes, list) else 0,
            "inputs": args.get("inputs"),
        }

    async def call(
        self, name: str, args: dict[str, Any], *, progress: ToolProgress | None = None
    ) -> BuildToolOutcome:
        if name == OFFER_TO_SEND_TOOL:
            return self._offer(args)
        return self._refusal() or await self._run_once(args, progress)

    def closing_question(self, reply_text: str) -> str:
        """The send offer Heym adds below the reply; never beside another question."""
        if self.state.offer is None or has_question(reply_text):
            return ""
        return offer_block(self.state.offer)

    def _offer(self, args: dict[str, Any]) -> BuildToolOutcome:
        if not self.asks:
            return tool_error("This chat cannot ask the user.")
        if not self.may_offer:
            return tool_error(OFFER_REFUSED)
        offer = send_offer(args)
        if offer is None:
            return tool_error(OFFER_INCOMPLETE)
        self.state.offer = offer
        return BuildToolOutcome(
            result=json.dumps(
                {
                    "status": "offered",
                    "next_step": "Heym asks below your reply. Do not write the question yourself.",
                }
            ),
            summary="Asking whether to send it",
            status="success",
        )

    def _refusal(self) -> BuildToolOutcome | None:
        """Why nothing may run now, or None when it may."""
        if self.state.closed:
            return tool_error(ALREADY_RUN)
        if self.state.attempts >= MAX_ATTEMPTS:
            return tool_error(ATTEMPTS_SPENT)
        consent = self.agreement.consent
        if self._cut_off or consent is Consent.UNKNOWN_RUN:
            return _ask(CUT_OFF, "Asking before running it again")
        if self.state.unclear:
            return _ask(MAYBE_DONE, "Asking before running it again")
        if not self.asks or consent is Consent.AGREED:
            return None
        if consent is Consent.DECLINED:
            return tool_error(CHOSE_OTHERWISE)
        return _ask(ASK_FIRST, "Asking before running it")

    async def _run_once(
        self, args: dict[str, Any], progress: ToolProgress | None
    ) -> BuildToolOutcome:
        if not isinstance(args.get("workflow"), dict):
            return tool_error(NOTHING_TO_RUN)
        try:
            config = _extract_generated_workflow_config(
                json.dumps(args["workflow"]), "One-time run"
            )
        except ValueError as exc:
            return tool_error(str(exc))
        if not config["nodes"]:
            return tool_error(NOTHING_TO_RUN)
        triggers = _triggers(config["nodes"])
        if triggers:
            return tool_error(NO_TRIGGERS + ", ".join(triggers))
        nodes = await self.check_nodes(args, config["nodes"])
        if isinstance(nodes, BuildToolOutcome):
            return nodes
        acting = acting_nodes(nodes, config["edges"])
        nodes = for_one_run(nodes, acting)
        earlier = await self._earlier_attempts()
        if earlier.unclear:
            return _ask(MAYBE_DONE, "Asking before running it again")
        repeated = repeated_steps(nodes, acting, earlier.done)
        if repeated:
            return tool_error(
                f"Nothing ran: an earlier attempt already did {_quoted(repeated)}. Leave it out "
                "and put what it returned in inputs. Only for something that was not sent yet, "
                "such as the rest of a list, use a new step with another id and label."
            )
        return await self._run({**config, "nodes": nodes}, acting, args, progress)

    async def _earlier_attempts(self) -> EarlierAttempts:
        """What was tried for this job, in this turn and in the ones before."""
        if self.conversation_id is None:
            return EarlierAttempts(self._done)
        stored = await earlier_attempts(
            self.db,
            self.user.id,
            self.conversation_id,
            since=self.agreement.since or self._started,
            agreed_at=self.agreement.agreed_at or self._started,
        )
        return EarlierAttempts([*stored.done, *self._done], stored.unclear)

    async def _run(
        self,
        config: dict[str, Any],
        acting: set[str],
        args: dict[str, Any],
        progress: ToolProgress | None,
    ) -> BuildToolOutcome:
        started = datetime.now(timezone.utc)
        workflow = new_temporary_workflow(self.user.id, config)
        self.db.add(workflow)
        await self.db.commit()
        self.state.attempts += 1
        attempt = self.state.attempts
        run = await self.run_workflow(workflow, args, progress)
        if isinstance(run, BuildToolOutcome):
            # It did not start, for example because a named file is missing.
            await delete_temporary_workflow(self.db, workflow)
            await self.db.commit()
            return run
        # The run with its workflow is stored first: a review must outlive this process, and a
        # failure while tidying up must lose nothing.
        await self.db.commit()
        found = run.result.get("node_results")
        results = marked_results(found if isinstance(found, list) else [], acting)
        outcome = run_outcome(run.status, results, acts=bool(acting))
        done = done_steps(results)
        self._done += done
        failed = failed_steps(results)
        unclear = unclear_steps(results) if outcome is RunOutcome.FAILED else []
        self.state.unclear = bool(unclear)
        if outcome is RunOutcome.WAITING or (outcome is RunOutcome.DONE and acting):
            self.state.closed = True
        # The workflow's id and name are read before its row goes.
        audit(
            action="chat.run_once",
            actor=self.user,
            outcome=OUTCOME_FAILURE if outcome is RunOutcome.FAILED else OUTCOME_SUCCESS,
            target_type="workflow",
            target_id=workflow.id,
            target_name=workflow.name,
            conversation_id=self.conversation_id,
            run=outcome.value,
            attempt=attempt,
            node_types=",".join(sorted({str(node.get("type")) for node in config["nodes"]})),
        )
        if outcome is not RunOutcome.WAITING:
            await self._settle(workflow, run, results, started)
        if run.status == "cancelled":
            return BuildToolOutcome(result=run.raw, summary="Cancelled", status="cancelled")
        report = build_run_report(run.result, attempt=attempt, inputs=run.inputs, expect=run.expect)
        report["outcome"] = outcome.value
        report["attempts_left"] = 0 if self.state.closed else MAX_ATTEMPTS - attempt
        # The run itself stays in History; its workflow's own entry went with the workflow.
        report.pop("execution_history_id", None)
        if done and outcome is not RunOutcome.DONE:
            report["already_done"] = list(dict.fromkeys(step.label for step in done))
        if unclear:
            report["maybe_done"] = unclear
        if outcome is RunOutcome.DONE and not acting:
            report["next_step"] = "This run only read. Use what it returned and go on."
        else:
            report["next_step"] = _UNCLEAR_NEXT_STEP if unclear else _NEXT_STEP[outcome]
        if failed and outcome is RunOutcome.DONE:
            report["failed_steps"] = failed
            report["next_step"] += _PARTLY_NEXT_STEP
        if outcome is RunOutcome.DONE and acting and self.asks:
            report["leftovers"] = await leftovers_of_run(
                self.db, self.user, self.conversation_id, config["nodes"], started
            )
        return BuildToolOutcome(
            result=json.dumps(report, default=str),
            summary=_summary(outcome, attempt, run, done),
            status="success" if outcome in (RunOutcome.DONE, RunOutcome.WAITING) else "error",
        )

    async def _settle(
        self,
        workflow: Workflow,
        run: WorkflowRun,
        results: list[dict[str, Any]],
        started: datetime,
    ) -> None:
        """Keep the run in History and delete its workflow, both or neither.

        When that fails, the workflow is left to `clean_up_temporary_workflows`: the job itself
        is done, so its result must still reach the user.
        """
        if await has_unfinished_workflow_executions(self.db, workflow.id):
            return
        try:
            # A savepoint: a rollback of the whole session would expire the turn's user as well.
            async with self.db.begin_nested():
                self.db.add(
                    one_time_run(
                        user_id=self.user.id,
                        name=workflow.name,
                        conversation_id=self.conversation_id,
                        inputs=run.inputs,
                        outputs=run.result.get("outputs") or {},
                        node_results=json.loads(json.dumps(results, default=str)),
                        status=run.status,
                        execution_time_ms=float(run.result.get("execution_time_ms") or 0),
                        started_at=started,
                        trigger_source=RUN_TRIGGER_SOURCE,
                    )
                )
                await delete_temporary_workflow(self.db, workflow)
        except Exception:
            logger.exception("Could not delete the temporary workflow of a one-time run")
        await self.db.commit()


def _ask(message: str, summary: str) -> BuildToolOutcome:
    return BuildToolOutcome(
        result=json.dumps({"status": PENDING, "requires_confirmation": True, "next_step": message}),
        summary=summary,
        status=PENDING,
    )


def _quoted(labels: Sequence[str]) -> str:
    return ", ".join(f'"{label}"' for label in labels)


def _summary(outcome: RunOutcome, attempt: int, run: WorkflowRun, done: Sequence[DoneStep]) -> str:
    seconds = run.result.get("execution_time_ms")
    duration = f" in {float(seconds) / 1000:.1f}s" if isinstance(seconds, int | float) else ""
    if outcome is RunOutcome.DONE:
        return f"Done{duration}"
    if outcome is RunOutcome.WAITING:
        return "Waiting for a review"
    labels = list(dict.fromkeys(step.label for step in done))
    sent = f" · already done: {_quoted(labels)}" if labels else ""
    what = "nothing was done" if outcome is RunOutcome.NOTHING_DONE else "error"
    return f"Attempt {attempt}/{MAX_ATTEMPTS} · {what}{duration}{sent}"[:300]
