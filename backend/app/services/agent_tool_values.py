"""What an agent writes into a node tool's fields is text, never an expression.

While a node runs as an agent's tool, only the expressions in the owner's saved fields run.
The question asked is "did the owner write this?", not "did the agent write this?": a handler
takes a field apart before it resolves it (curl tokens, parsed JSON, where ``\\u0024`` becomes
``$``), so the agent's text cannot be recognised by its shape, and whatever is not the
owner's stays the text it is.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from types import TracebackType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.services.workflow_executor import WorkflowExecutor

# What handlers use for a field that was never saved. A tool runs without inputs, so neither
# reads any data.
_HANDLER_DEFAULTS = frozenset({"$input", "$input.text"})
# The expression goes on here, so what was found is only the start of a longer one:
# `$credentials` in the owner's `$credentials.Stripe`.
_GOES_ON = re.compile(r"\w|\.\w|[(\[]")
_ESCAPED_QUOTE = re.compile(r"\\([\"'\\])")
_JSON_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")
# More JSON inside JSON than any handler takes apart.
_JSON_LAYERS = 4
_QUOTING = re.compile(r"[\\'\"\s]")


def _strings(value: object) -> Iterator[str]:
    """Every string in a saved field, and the strings inside one that holds JSON."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str) and "$" in value:
        yield value
        if value.lstrip()[:1] in ("{", "["):
            try:
                parsed = json.loads(value)
            except ValueError:
                return
            yield from _strings(parsed)


def _plain(text: str) -> str:
    """The text without what a curl or JSON parser takes out of it."""
    for _ in range(_JSON_LAYERS):
        text = _JSON_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text)
    return _QUOTING.sub("", text)


def _expressions(executor: WorkflowExecutor, text: str) -> Iterator[str]:
    """The expressions in a text, and those nested in them."""
    for _start, _end, expression in executor._find_expressions(text):
        yield expression
        yield from _expressions(executor, expression[1:])


@dataclass(frozen=True)
class _ToolCall:
    """One run of a node as an agent's tool, with the text its owner saved."""

    executor: WorkflowExecutor
    node_id: str
    owner_text: str

    def owner_wrote(self, expression: str) -> bool:
        # Compared as it will be evaluated: `$input.` is not `$input`, it reads everything.
        wanted = expression.strip()
        if wanted in _HANDLER_DEFAULTS:
            return True
        found = self.owner_text.find(wanted)
        while found >= 0:
            if not _GOES_ON.match(self.owner_text, found + len(wanted)):
                return True
            found = self.owner_text.find(wanted, found + 1)
        return False


_current_call: ContextVar[_ToolCall | None] = ContextVar("agent_tool_call", default=None)


def is_agent_text(executor: WorkflowExecutor, expression: str, node_id: str | None) -> bool:
    """Whether this ``$…`` came from the agent, so it is text and must not be evaluated."""
    call = _current_call.get()
    if call is None or call.executor is not executor or (node_id and node_id != call.node_id):
        return False
    return not call.owner_wrote(expression)


class ToolArguments:
    """The arguments of one node tool call, merged into the node's saved fields.

    Used as a context manager around the node's run. ``error`` is set, and the node must not
    run, when an argument repeats an expression the owner uses in the same node: the two
    cannot be told apart once the handler resolves them.
    """

    def __init__(
        self, executor: WorkflowExecutor, node_id: str, saved: dict[str, Any], args: dict[str, Any]
    ) -> None:
        fields = [f for f in saved.get("agentProvidedFields") or [] if f in args]
        self.node_data: dict[str, Any] = {**saved, **{field: args[field] for field in fields}}
        self.error: str | None = None
        self._call: _ToolCall | None = None
        if not fields:
            return
        kept = list(_strings({key: value for key, value in saved.items() if key not in fields}))
        owned = {found for text in kept for found in _expressions(executor, text)}
        for field in fields:
            value = args[field]
            written = _plain(value if isinstance(value, str) else json.dumps(value))
            for expression in owned:
                if _plain(expression) in written and self._has_value(executor, node_id, expression):
                    self.error = (
                        f"The value for '{field}' contains '{expression}', an expression this "
                        "node is configured with. Call the tool again without it."
                    )
                    return
        # As saved, and as a curl or JSON parser hands it on, with its quotes unescaped.
        unescaped = [_ESCAPED_QUOTE.sub(r"\1", text) for text in kept]
        self._call = _ToolCall(executor, node_id, "\n\0\n".join([*kept, *unescaped]))

    @staticmethod
    def _has_value(executor: WorkflowExecutor, node_id: str, expression: str) -> bool:
        """False for a ``$`` word that is only text, such as the ``$US`` in "10 $US"."""
        try:
            return (
                executor.resolve_expression(expression, {}, node_id, preserve_type=True) is not None
            )
        except Exception:
            return True

    def __enter__(self) -> ToolArguments:
        # Without arguments every field is the owner's. None also ends the hold of an outer
        # call, when an agent that is itself a tool calls this one.
        self._token = _current_call.set(self._call)
        return self

    def __exit__(
        self,
        _type: type[BaseException] | None,
        _error: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        _current_call.reset(self._token)
