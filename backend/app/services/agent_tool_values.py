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

from app.db.json_codec import replace_lone_surrogates

if TYPE_CHECKING:
    from app.services.node_execution.base import NodeExecutionContext
    from app.services.workflow_executor import WorkflowExecutor

# What handlers use for a field that was never saved. A tool runs without inputs, so neither
# reads any data.
_HANDLER_DEFAULTS = frozenset({"$input", "$input.text"})
_ESCAPED_QUOTE = re.compile(r"\\([\"'\\])")
_JSON_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")
# A line break or a tab in JSON. A curl command may mean the letter itself.
_JSON_SPACE = re.compile(r"(?<=\\)[nrtf]")
# More JSON inside JSON than any handler takes apart.
_JSON_LAYERS = 4
_LETTER = re.compile(r"[^\W\d_]")
_QUOTING = re.compile(r"[\\'\"\s]")
# These nodes work on the value itself, so a list stays a list.
_KEEPS_THE_VALUE = {"loop": "arrayExpression", "output": "message", "variable": "variableValue"}
# Fields that hold a list or an object. Every other field holds text.
_NOT_TEXT = frozenset(
    "approvalFields approvalOptions bqMappings cases clickhouseMappings codeFiles config connection "
    "converterColumns crawlerSelectors executeInputMappings guardrailsCategories images mappings "
    "outputSchema playwrightAuthFallbackSteps playwrightSteps questions toolArguments".split()
)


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


def _plain(text: str, *, as_json: bool) -> str:
    """The text without what a curl or JSON parser takes out of it."""
    for _ in range(_JSON_LAYERS):
        text = _JSON_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text)
    if as_json:
        text = _JSON_SPACE.sub("", text)
    # JSON may write an emoji as two halves. This puts them together.
    return replace_lone_surrogates(_QUOTING.sub("", text))


def _argument(node_type: str, saved: dict[str, Any], field: str, value: object) -> object:
    """The agent's value as the node's field takes it.

    The tool asks for text, but a model may send any JSON value. A handler reads a list or an
    object written as JSON, and a number as text where the saved field is text. Empty values
    and ``false`` stay as they are, because handlers read them as "none". Raises
    ``ValueError`` for a curl command that is not text: its JSON would be another command.
    """
    if isinstance(value, str) or field in _NOT_TEXT or _KEEPS_THE_VALUE.get(node_type) == field:
        return value
    if node_type == "http" and field == "curl":
        raise ValueError("The value for 'curl' must be one curl command as text.")
    if not value:
        return value
    if node_type == "llm" and field == "userMessage" and saved.get("batchModeEnabled"):
        # One prompt for each item.
        return value
    if isinstance(value, (list, dict)) or isinstance(saved.get(field), str):
        return replace_lone_surrogates(json.dumps(value, ensure_ascii=False))
    return value


def _expressions(executor: WorkflowExecutor, text: str) -> Iterator[str]:
    """The expressions in a text, and those nested in them.

    Handlers evaluate a text that starts with ``$`` as a whole, such as ``$(global.a)``.
    """
    whole = text.strip()
    if whole.startswith("$") and _LETTER.search(whole):
        yield whole
    for _start, _end, expression in executor._find_expressions(text):
        yield expression
        yield from _expressions(executor, expression[1:])


@dataclass(frozen=True)
class _ToolCall:
    """One run of a node as an agent's tool, with the text its owner saved."""

    executor: WorkflowExecutor
    node_id: str
    # The expressions in the owner's fields, and the whole text of each field.
    owned: frozenset[str]
    # The fields the agent filled with a value that is not text.
    values: frozenset[str]

    def owner_wrote(self, expression: str) -> bool:
        # Compared as it will be evaluated: `$input.` is not `$input`, it reads everything.
        wanted = expression.strip()
        return wanted in _HANDLER_DEFAULTS or wanted in self.owned


_current_call: ContextVar[_ToolCall | None] = ContextVar("agent_tool_call", default=None)


def is_agent_text(executor: WorkflowExecutor, expression: str, node_id: str | None) -> bool:
    """Whether this ``$…`` came from the agent, so it is text and must not be evaluated."""
    call = _current_call.get()
    if call is None or call.executor is not executor or (node_id and node_id != call.node_id):
        return False
    return not call.owner_wrote(expression)


def is_agent_value(ctx: NodeExecutionContext, field: str) -> bool:
    """Whether the agent filled this field with a list, a number or the like in this call.

    That is the value itself, not a template, so a handler uses it without resolving it.
    """
    call = _current_call.get()
    if call is None or call.executor is not ctx.executor or call.node_id != ctx.node_id:
        return False
    return field in call.values


class ToolArguments:
    """The arguments of one node tool call, merged into the node's saved fields.

    Used as a context manager around the node's run. ``error`` is set, and the node must not
    run, when a field cannot take the agent's value, or when an argument repeats an expression
    the owner uses in the same node: the two cannot be told apart once the handler resolves
    them.
    """

    def __init__(
        self, executor: WorkflowExecutor, node_id: str, saved: dict[str, Any], args: dict[str, Any]
    ) -> None:
        fields = [f for f in saved.get("agentProvidedFields") or [] if f in args]
        self.node_data: dict[str, Any] = dict(saved)
        self.error: str | None = None
        self._call: _ToolCall | None = None
        if not fields:
            return
        node_type = str(executor.nodes[node_id].get("type") or "")
        try:
            for field in fields:
                self.node_data[field] = _argument(node_type, saved, field, args[field])
        except ValueError as exc:
            self.error = str(exc)
            return
        kept = list(_strings({key: value for key, value in saved.items() if key not in fields}))
        # As saved, and as a curl or JSON parser hands it on, with its quotes unescaped.
        kept += [_ESCAPED_QUOTE.sub(r"\1", text) for text in kept]
        owned = {found.strip() for text in kept for found in _expressions(executor, text)}
        for field in fields:
            value = self.node_data[field]
            text = value if isinstance(value, str) else json.dumps(value)
            written = {as_json: _plain(text, as_json=as_json) for as_json in (False, True)}
            for expression in owned:
                repeated = any(
                    _plain(expression, as_json=as_json) in plain
                    for as_json, plain in written.items()
                )
                if repeated and self._has_value(executor, node_id, expression):
                    self.error = (
                        f"The value for '{field}' contains '{expression}', an expression this "
                        "node is configured with. Call the tool again without it."
                    )
                    return
        owned |= {text.strip() for text in kept}
        values = frozenset(f for f in fields if not isinstance(self.node_data[f], str))
        self._call = _ToolCall(executor, node_id, frozenset(owned), values)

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
