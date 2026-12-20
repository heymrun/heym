"""Load installed plugin manifests and dynamically import their handlers."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

from app.config import settings
from app.models.plugin_schemas import PluginManifest, is_valid_plugin_id


class PluginRuntimeError(Exception):
    """Raised when a plugin cannot be loaded or executed."""


_MODULE_CACHE: dict[str, ModuleType] = {}


def clear_cache() -> None:
    _MODULE_CACHE.clear()


def _package_dir(plugin_id: str, plugins_dir: Path) -> Path:
    """Return the installed package folder for ``plugin_id``.

    A node's ``pluginId`` is workflow data any author can write, so it must name
    a folder directly under the plugins root, and only while plugins are enabled.
    """
    if not settings.plugins_enabled:
        raise PluginRuntimeError("Plugins are disabled on this instance")
    if not is_valid_plugin_id(plugin_id):
        raise PluginRuntimeError(f"Plugin '{plugin_id}' is not installed")
    return plugins_dir / plugin_id


def load_manifest(plugin_id: str, plugins_dir: Path) -> PluginManifest:
    manifest_path = _package_dir(plugin_id, plugins_dir) / "plugin.json"
    if not manifest_path.exists():
        raise PluginRuntimeError(f"Plugin '{plugin_id}' is not installed")
    try:
        return PluginManifest.model_validate(json.loads(manifest_path.read_text()))
    except Exception as exc:
        raise PluginRuntimeError(f"Invalid manifest for '{plugin_id}': {exc}") from exc


def _load_module(plugin_id: str, plugins_dir: Path) -> ModuleType:
    manifest = load_manifest(plugin_id, plugins_dir)
    package_dir = _package_dir(plugin_id, plugins_dir).resolve()
    handler_path = (package_dir / manifest.entry).resolve()
    if not handler_path.is_relative_to(package_dir):
        raise PluginRuntimeError(f"Handler '{manifest.entry}' is outside plugin '{plugin_id}'")
    cache_key = f"{plugin_id}:{manifest.version}"
    cached = _MODULE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if not handler_path.exists():
        raise PluginRuntimeError(f"Handler '{manifest.entry}' missing for '{plugin_id}'")
    spec = importlib.util.spec_from_file_location(f"heym_plugin_{plugin_id}", handler_path)
    if spec is None or spec.loader is None:
        raise PluginRuntimeError(f"Cannot load handler for '{plugin_id}'")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise PluginRuntimeError(f"Error importing '{plugin_id}': {exc}") from exc
    _MODULE_CACHE[cache_key] = module
    return module


def call_handler(plugin_id: str, plugins_dir: Path, function_name: str, kwargs: dict) -> object:
    module = _load_module(plugin_id, plugins_dir)
    fn = getattr(module, function_name, None)
    if not callable(fn):
        raise PluginRuntimeError(f"Plugin '{plugin_id}' has no '{function_name}' function")
    try:
        return fn(**kwargs)
    except Exception as exc:
        raise PluginRuntimeError(f"Plugin '{plugin_id}' {function_name} failed: {exc}") from exc
