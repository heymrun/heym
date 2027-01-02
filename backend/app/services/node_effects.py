"""Whether a workflow step changes something outside the run, such as sending a message.

A one-time run in Chat may be tried again after an error, and what an earlier attempt already sent
must not be sent twice. So every node type says here whether it acts or only reads and computes.
``tests/test_node_effects.py`` fails when a node type of the registry is missing; at run time an
unknown type counts as acting, because a step that was wrongly called harmless would run twice.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

# They compute, shape the run or read a page. Triggers only start a run.
COMPUTING_NODES = frozenset(
    {
        "approval",
        "chartOutput",
        "condition",
        "consoleLog",
        "converter",
        "crawler",
        "cron",
        "decision",
        "disableNode",
        "discordTrigger",
        "enableNode",
        "errorHandler",
        "fileUploadTrigger",
        "gmailTrigger",
        "googleDriveTrigger",
        "googleSheetsTrigger",
        "heymTrigger",
        "htmlOutputMapper",
        "imapTrigger",
        "jsonOutputMapper",
        "llm",
        "loop",
        "merge",
        "outlookTrigger",
        "output",
        "pluginTrigger",
        "set",
        "slackTrigger",
        "sticky",
        "switch",
        "telegramTrigger",
        "textInput",
        "throwError",
        "wait",
        "websocketTrigger",
    }
)

# They always act, or may do anything: a sub-workflow, a plugin, a coding agent, an MCP tool.
ACTING_NODES = frozenset(
    {
        "codex",
        "discord",
        "execute",
        "gmailSend",
        "mcpCall",
        "opencodeGo",
        "outlookSend",
        "plugin",
        "sendEmail",
        "telegram",
        "websocketSend",
    }
)

# The field with the operation, and the operation an empty field means.
OPERATION_FIELDS: dict[str, tuple[str, str]] = {
    "bigquery": ("bqOperation", ""),
    "clickhouse": ("clickhouseOperation", ""),
    "dataTable": ("dataTableOperation", ""),
    "drive": ("driveOperation", ""),
    "github": ("githubOperation", "getRepository"),
    "googleDrive": ("gdOperation", ""),
    "googleMeet": ("gmOperation", "read"),
    "googleSheets": ("gsOperation", ""),
    "grist": ("gristOperation", ""),
    "heym": ("heymOperation", "listWorkflows"),
    "jira": ("jiraOperation", "searchIssues"),
    "linear": ("linearOperation", "listIssues"),
    "notion": ("notionOperation", ""),
    "outlookCalendar": ("ocOperation", "read"),
    "rabbitmq": ("rabbitmqOperation", "send"),
    "rag": ("ragOperation", "search"),
    "redis": ("redisOperation", ""),
    "s3": ("s3Operation", "putObject"),
    "sentry": ("sentryOperation", "listIssues"),
    "slack": ("slackOperation", "sendMessage"),
    "supabase": ("supabaseOperation", ""),
}

_READING = re.compile(
    r"^(count|download|find|get|has|list|query|read|receive|retrieve|search|select)(?![a-z])"
)
# Their name sounds like reading, but they store something.
_STORING = frozenset({("drive", "downloadUrl")})
_SQL_FIELDS = {"bigquery": "bqQuery", "clickhouse": "clickhouseQuery"}
_READING_SQL = re.compile(r"^\s*(select|with|show|describe|desc|explain)\b", re.IGNORECASE)
# A second statement, or a WITH that ends in a write.
_WRITING_SQL = re.compile(
    r";\s*\S|^\s*with\b.*\b(insert|update|delete|merge|create|drop|alter|truncate)\b",
    re.IGNORECASE | re.DOTALL,
)
_READING_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# Uploads, which Heym's curl parser does not read.
_CURL_UPLOAD = re.compile(r"(?:^|\s)(?:-\w*[FT]|--form|--upload-file)")
# Addresses that do something on a plain GET: /sendMessage, /chat.postMessage, /webhook/abc.
_ACTING_ADDRESS = re.compile(
    r"/(?:[a-z]+\.)?(?:send|post|publish|trigger|notify|create|update|delete)[A-Z]"
    r"|/(?:send|publish|trigger|notify|hooks?|webhooks?)(?:[/?]|$)"
)
# What an agent can act with.
_AGENT_TOOL_FIELDS = (
    "tools",
    "mcpConnections",
    "skills",
    "subWorkflowIds",
    "subWorkflowNames",
    "subAgentLabels",
)
# Browser steps that only open and read a page.
_READING_PAGE_STEPS = frozenset(
    {"navigate", "refresh", "wait", "screenshot", "scrollDown", "scrollUp", "hover"}
)
# One step that does many things. When it fails, some of them may have happened.
_MANY_ACTIONS = frozenset(
    {"agent", "code", "codex", "execute", "mcpCall", "opencodeGo", "playwright", "plugin"}
)
# The other side may have done the job, only its answer never arrived.
_LOST_ANSWER = re.compile(
    r"tim(?:ed?|ing)[ -]?out"
    r"|connection (?:was |is )?(?:reset|closed|aborted|lost|unexpectedly)"
    r"|disconnected|broken pipe|incomplete ?read|unexpected eof",
    re.IGNORECASE,
)


def _operation_acts(node_type: str, data: Mapping[str, Any]) -> bool:
    field, default = OPERATION_FIELDS[node_type]
    operation = str(data.get(field) or default)
    if operation == "query" and node_type in _SQL_FIELDS:
        sql = str(data.get(_SQL_FIELDS[node_type]) or "")
        return _READING_SQL.match(sql) is None or _WRITING_SQL.search(sql) is not None
    return (node_type, operation) in _STORING or _READING.match(operation) is None


def _http_acts(data: Mapping[str, Any]) -> bool:
    """Whether the curl command sends anything but a plain read request.

    Read by the parser the HTTP node uses, so both see the same method: of several `-X` the last
    one counts, and `-sXPOST` is a POST.
    """
    from app.services.workflow_executor import WorkflowExecutor

    curl = str(data.get("curl") or "")
    try:
        method, url, *_ = WorkflowExecutor(nodes=[], edges=[]).parse_curl(curl)
    except ValueError:
        return True
    return (
        method not in _READING_METHODS
        or _CURL_UPLOAD.search(curl) is not None
        or _ACTING_ADDRESS.search(url) is not None
    )


def _agent_acts(data: Mapping[str, Any]) -> bool:
    return any(data.get(field) for field in _AGENT_TOOL_FIELDS)


def _browser_acts(data: Mapping[str, Any]) -> bool:
    steps = data.get("playwrightSteps")
    if not isinstance(steps, list) or data.get("playwrightMode") == "code":
        return True
    actions = [
        str(step.get("action") or "")
        for step in steps
        if isinstance(step, Mapping) and step.get("disabled") is not True
    ]
    return any(
        action not in _READING_PAGE_STEPS and not action.startswith("get") for action in actions
    )


_RULES: dict[str, Callable[[Mapping[str, Any]], bool]] = {
    "agent": _agent_acts,
    "code": lambda data: bool(data.get("codeAllowNetwork")),
    "http": _http_acts,
    "playwright": _browser_acts,
    "variable": lambda data: bool(data.get("isGlobal")),
}

CLASSIFIED_NODES = COMPUTING_NODES | ACTING_NODES | OPERATION_FIELDS.keys() | _RULES.keys()


def step_acts(node: Mapping[str, Any], *, has_node_tools: bool = False) -> bool:
    """Whether running this node again could do something a second time.

    ``has_node_tools``: other nodes are connected to this agent as tools.
    """
    node_type = str(node.get("type") or "")
    data = node.get("data") if isinstance(node.get("data"), Mapping) else {}
    if node_type in COMPUTING_NODES:
        return False
    if node_type in OPERATION_FIELDS:
        return _operation_acts(node_type, data)
    rule = _RULES.get(node_type)
    return rule(data) or has_node_tools if rule is not None else True


def may_have_acted(node_type: str, error: str) -> bool:
    """Whether an acting step that failed may still have done its job, or a part of it."""
    return node_type in _MANY_ACTIONS or _LOST_ANSWER.search(error) is not None
