"""Steps that ask a person only when nothing else in the run is going on any more.

A question stops the run until somebody answers. A branch that runs beside it at that moment would
be cut off, so these steps wait for their turn and ask one after the other.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.services.node_execution.registry import asks_last


class HeldSteps:
    """The steps of one run that are ready to ask, in the order they became ready."""

    def __init__(self, nodes: dict[str, dict], waiting: Iterable[str] = ()) -> None:
        self._nodes = nodes
        self._waiting = [node_id for node_id in waiting if node_id in nodes]

    def __bool__(self) -> bool:
        return bool(self._waiting)

    def hold(self, node_id: str) -> bool:
        """Keep a ready step for its turn. False when it may start right away."""
        if not asks_last(self._nodes.get(node_id, {})):
            return False
        if node_id not in self._waiting:
            self._waiting.append(node_id)
        return True

    def next(self) -> str:
        """Take out the step whose turn it is."""
        return self._waiting.pop(0)

    def drop(self, node_ids: Iterable[str]) -> None:
        """Forget steps that become ready again later."""
        dropped = set(node_ids)
        self._waiting = [node_id for node_id in self._waiting if node_id not in dropped]

    def among(self, node_ids: set[str]) -> bool:
        """Whether one of these steps still waits for its turn."""
        return not node_ids.isdisjoint(self._waiting)

    def ids(self) -> list[str]:
        """The waiting steps, for a snapshot."""
        return list(self._waiting)
