"""Transport-aware parsing and expression resolution for MCP connection configs."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from app.services.expression_evaluator import should_resolve_embedded_dollar_refs_arithmetically

if TYPE_CHECKING:
    from app.services.workflow_executor import WorkflowExecutor


def _expected_type_label(expected_type: type[dict[str, Any]] | type[list[Any]]) -> str:
    return "JSON array" if expected_type is list else "JSON object"


def _mask_unquoted_json_expressions(
    text: str,
    find_expressions: Callable[[str], list[tuple[int, int, str]]],
) -> tuple[str, dict[str, str]]:
    """Mask unquoted ``$...`` spans outside JSON string literals with unique placeholders."""
    marker = "__HEYM_MCP_EXPR_"
    while marker in text:
        marker += "X_"

    placeholders: dict[str, str] = {}
    out: list[str] = []
    index = 0
    length = len(text)

    while index < length:
        ch = text[index]
        if ch == '"':
            start = index
            index += 1
            while index < length:
                if text[index] == "\\":
                    index += 2
                    continue
                if text[index] == '"':
                    index += 1
                    break
                index += 1
            out.append(text[start : min(index, length)])
            continue

        if ch == "$":
            spans = find_expressions(text[index:])
            if spans and spans[0][0] == 0:
                _span_start, end_offset, expr_text = spans[0]
                token = f"{marker}{len(placeholders)}__"
                placeholders[token] = expr_text
                out.append(json.dumps(token))
                index += end_offset
                continue

        out.append(ch)
        index += 1

    return "".join(out), placeholders


def _resolve_masked_json_values(
    executor: WorkflowExecutor,
    value: object,
    placeholders: dict[str, str],
    inputs: dict[str, Any],
    node_id: str,
    field_name: str,
) -> object:
    """Resolve expressions in parsed JSON, restoring unquoted expression placeholders per value."""
    if isinstance(value, dict):
        resolved_dict: dict[str, object] = {}
        for key, item in value.items():
            if isinstance(key, str) and key in placeholders:
                raise ValueError(f"MCP connection '{field_name}' must be valid JSON")
            resolved_dict[key] = _resolve_masked_json_values(
                executor, item, placeholders, inputs, node_id, field_name
            )
        return resolved_dict
    if isinstance(value, list):
        return [
            _resolve_masked_json_values(executor, item, placeholders, inputs, node_id, field_name)
            for item in value
        ]
    if isinstance(value, str) and value in placeholders:
        return executor._resolve_mcp_config_value(placeholders[value], inputs, node_id)
    return executor._resolve_mcp_config_value(value, inputs, node_id)


def _resolve_standalone_expression(
    executor: WorkflowExecutor,
    trimmed: str,
    expected_type: type[dict[str, Any]] | type[list[Any]],
    field_name: str,
    inputs: dict[str, Any],
    node_id: str,
) -> object:
    """Evaluate a standalone ``$...`` expression and validate it produces ``expected_type``."""
    expected_label = _expected_type_label(expected_type)
    if "$" not in trimmed:
        raise ValueError(f"MCP connection '{field_name}' must be valid JSON")

    if executor._is_single_dollar_expression(trimmed) or executor._is_top_level_ternary_expression(
        trimmed
    ):
        resolved = executor.resolve_expression(trimmed, inputs, node_id, preserve_type=True)
    elif should_resolve_embedded_dollar_refs_arithmetically(trimmed, executor):
        resolved = executor._unwrap_value(
            executor.resolve_arithmetic_expression(trimmed, inputs, node_id, preserve_type=True)
        )
    else:
        raise ValueError(f"MCP connection '{field_name}' must be valid JSON")

    if isinstance(resolved, str):
        try:
            resolved = json.loads(resolved)
        except json.JSONDecodeError as exc:
            raise ValueError(f"MCP connection '{field_name}' must be valid JSON") from exc

    if not isinstance(resolved, expected_type):
        raise ValueError(f"MCP connection '{field_name}' must be a {expected_label}")
    return resolved


def _resolve_json_connection_field(
    executor: WorkflowExecutor,
    raw: object,
    expected_type: type[dict[str, Any]] | type[list[Any]],
    field_name: str,
    inputs: dict[str, Any],
    node_id: str,
) -> object:
    """Parse and resolve an MCP connection ``env``, ``headers``, or ``args`` field."""
    if raw is None:
        return None
    if isinstance(raw, str) and not raw.strip():
        return raw

    expected_label = _expected_type_label(expected_type)
    if isinstance(raw, (dict, list)):
        if not isinstance(raw, expected_type):
            raise ValueError(f"MCP connection '{field_name}' must be a {expected_label}")
        return executor._resolve_mcp_config_value(raw, inputs, node_id)

    if not isinstance(raw, str):
        raise ValueError(f"MCP connection '{field_name}' must be a {expected_label}")

    trimmed = raw.strip()
    if trimmed.startswith(("{", "[")):
        try:
            parsed = json.loads(trimmed)
        except json.JSONDecodeError:
            if "$" not in trimmed:
                raise ValueError(f"MCP connection '{field_name}' must be valid JSON") from None
            masked_text, placeholders = _mask_unquoted_json_expressions(
                trimmed, executor._find_expressions
            )
            if not placeholders:
                raise ValueError(f"MCP connection '{field_name}' must be valid JSON") from None
            try:
                parsed = json.loads(masked_text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"MCP connection '{field_name}' must be valid JSON") from exc
            if not isinstance(parsed, expected_type):
                raise ValueError(f"MCP connection '{field_name}' must be a {expected_label}")
            return _resolve_masked_json_values(
                executor, parsed, placeholders, inputs, node_id, field_name
            )

        if not isinstance(parsed, expected_type):
            raise ValueError(f"MCP connection '{field_name}' must be a {expected_label}")
        return executor._resolve_mcp_config_value(parsed, inputs, node_id)

    return _resolve_standalone_expression(
        executor, trimmed, expected_type, field_name, inputs, node_id
    )


def resolve_mcp_connection(
    executor: WorkflowExecutor,
    conn: dict[str, Any],
    inputs: dict[str, Any],
    node_id: str | None,
) -> dict[str, Any]:
    """Resolve expression DSL in transport-relevant MCP connection fields."""
    nid = node_id or ""
    resolved = dict(conn)
    transport = resolved.get("transport")

    resolve_stdio = transport == "stdio" or transport is None
    resolve_http = transport in ("sse", "streamable_http") or transport is None

    if resolve_stdio:
        env = _resolve_json_connection_field(
            executor, resolved.get("env"), dict, "env", inputs, nid
        )
        if env is not None:
            resolved["env"] = env
        args = _resolve_json_connection_field(
            executor, resolved.get("args"), list, "args", inputs, nid
        )
        if args is not None:
            resolved["args"] = args

    if resolve_http:
        url = resolved.get("url")
        if url is not None and not isinstance(url, str):
            raise ValueError("MCP connection 'url' must be a string")
        if isinstance(url, str) and "$" in url:
            resolved["url"] = executor._resolve_template(url, inputs, nid)
        headers = _resolve_json_connection_field(
            executor, resolved.get("headers"), dict, "headers", inputs, nid
        )
        if headers is not None:
            resolved["headers"] = headers

    return resolved
