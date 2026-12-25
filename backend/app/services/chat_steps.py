"""Steps a chat reply records between its tool calls that are not tool calls themselves."""

COMPRESSION_STEP = "_context_compression"
RESTART_STEP = "_restart_recovery"
INTERNAL_STEPS = frozenset({COMPRESSION_STEP, RESTART_STEP})
