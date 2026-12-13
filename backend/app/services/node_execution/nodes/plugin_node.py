from __future__ import annotations

from app.models.plugin_schemas import PluginNodeDef
from app.services import plugin_loader, plugin_store
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.leading_dollar import resolve_leading_dollar_value


def _expression_field_keys(node_def: PluginNodeDef | None) -> set[str]:
    """Return config keys rendered as expression inputs in the editor."""
    if node_def is None:
        return set()
    return {field.key for field in node_def.fields if field.type == "string" and not field.secret}


def _resolve_config(ctx: NodeExecutionContext, node_def: PluginNodeDef | None = None) -> dict:
    raw_config = ctx.node_data.get("config", {}) or {}
    if node_def is None and ctx.node_data.get("pluginId"):
        expected_kind = "trigger" if ctx.node_type == "pluginTrigger" else "action"
        node_def = resolve_node_definition(ctx, expected_kind)
    expression_keys = _expression_field_keys(node_def)

    resolved: dict = {}
    for key, value in raw_config.items():
        if not isinstance(value, str):
            resolved[key] = value
        elif key in expression_keys:
            if value.startswith("$"):
                resolved[key] = resolve_leading_dollar_value(
                    ctx.executor, value, ctx.inputs, ctx.node_id
                )
            elif "$" in value:
                resolved[key] = ctx.executor.evaluate_message_template(
                    value, ctx.inputs, ctx.node_id
                )
            else:
                resolved[key] = value
        elif value.startswith("$"):
            resolved[key] = ctx.executor.resolve_expression(
                value, ctx.inputs, ctx.node_id, preserve_type=True
            )
        else:
            resolved[key] = value
    return resolved


def _safe_ctx(ctx: NodeExecutionContext) -> dict:
    return {"node_id": ctx.node_id, "node_label": ctx.node_label}


def resolve_node_definition(ctx: NodeExecutionContext, expected_kind: str) -> PluginNodeDef:
    """Find the manifest definition for the plugin node referenced by this node.

    Uses `pluginNodeKey` when present; otherwise falls back to the first node of
    the expected kind in the package manifest.
    """
    plugin_id = ctx.node_data.get("pluginId")
    if not plugin_id:
        raise ValueError("Plugin node is missing pluginId")
    manifest = plugin_loader.load_manifest(plugin_id, plugin_store.plugins_root())
    node_key = ctx.node_data.get("pluginNodeKey")
    node_def = manifest.get_node(node_key) if node_key else None
    if node_def is None:
        node_def = next((n for n in manifest.resolved_nodes() if n.kind == expected_kind), None)
    if node_def is None:
        raise ValueError(f"Plugin '{plugin_id}' has no '{expected_kind}' node")
    return node_def


def resolve_node_function(ctx: NodeExecutionContext, expected_kind: str) -> str:
    """Find the handler function for the plugin node referenced by this node."""
    return resolve_node_definition(ctx, expected_kind).function


def execute(ctx: NodeExecutionContext) -> object:
    """Execute a `plugin` (action) node by calling its handler function."""
    plugin_id = ctx.node_data.get("pluginId")
    if not plugin_id:
        raise ValueError("Plugin node is missing pluginId")
    node_def = resolve_node_definition(ctx, "action")
    config = _resolve_config(ctx, node_def=node_def)
    result = plugin_loader.call_handler(
        plugin_id,
        plugin_store.plugins_root(),
        node_def.function,
        {"inputs": ctx.inputs, "config": config, "ctx": _safe_ctx(ctx)},
    )
    return result if isinstance(result, dict) else {"value": result}
