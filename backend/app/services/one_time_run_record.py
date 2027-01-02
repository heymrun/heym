"""What stays of a one-time run in History, after its temporary workflow is gone.

Deleting a workflow deletes its runs, so a one-time run is kept as a `run_history` row with the
workflow's name and the result of every step. Heym Work imports this module through
`run_history_list`, so it imports no settings.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from app.db.models import RunHistory

# `workflows.kind` of a workflow that exists for one run only. No list shows it.
TEMPORARY_WORKFLOW_KIND = "temporary"
# `run_history.run_type`, and what History calls a run whose workflow's name is unknown.
ONE_TIME_RUN = "one_time_run"
ONE_TIME_RUN_NAME = "One-time run"

NAME_KEY = "workflow_name"
CONVERSATION_KEY = "conversation_id"
# In a stored step: running it again could do something a second time (`node_effects`).
ACTS_KEY = "acts"

_STEP_FIELDS = ("node_id", "node_label", "node_type", "status", "error")


def one_time_run(
    *,
    user_id: uuid.UUID,
    name: str,
    conversation_id: uuid.UUID | None,
    inputs: Any,
    outputs: Any,
    node_results: Sequence[Mapping[str, Any]],
    status: str,
    execution_time_ms: float,
    started_at: datetime,
    trigger_source: str | None,
) -> RunHistory:
    """The History row of one run of a temporary workflow."""
    return RunHistory(
        id=uuid.uuid4(),
        user_id=user_id,
        run_type=ONE_TIME_RUN,
        workflow_id=None,
        trigger_source=trigger_source,
        inputs={
            NAME_KEY: name,
            **({CONVERSATION_KEY: str(conversation_id)} if conversation_id else {}),
            "body": inputs,
        },
        outputs=outputs if isinstance(outputs, dict) else {"result": outputs},
        steps=[dict(result) for result in node_results],
        status=status,
        execution_time_ms=execution_time_ms,
        started_at=started_at,
    )


def one_time_run_name(inputs: Any) -> str:
    """The name of the workflow that ran."""
    name = inputs.get(NAME_KEY) if isinstance(inputs, Mapping) else None
    return str(name) if name else ONE_TIME_RUN_NAME


def one_time_node_results(steps: Any) -> list[dict[str, Any]]:
    """The stored steps as the run detail shows a workflow's node results."""
    results: list[dict[str, Any]] = []
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, Mapping):
            continue
        output = step.get("output")
        metadata = step.get("metadata")
        results.append(
            {
                **{field: step.get(field) for field in _STEP_FIELDS},
                "output": output
                if isinstance(output, dict)
                else {}
                if output is None
                else {"result": output},
                "execution_time_ms": float(step.get("execution_time_ms") or 0),
                "metadata": metadata if isinstance(metadata, dict) else {},
            }
        )
    return results
