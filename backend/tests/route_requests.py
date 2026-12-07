"""Requests for tests that call a route function directly."""

from types import SimpleNamespace
from typing import Any


def json_request() -> Any:
    """A request without `Accept: text/event-stream`, so the route answers JSON as before."""
    return SimpleNamespace(headers={})
