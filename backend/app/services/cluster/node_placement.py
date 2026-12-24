"""Where a run may execute in a multi-instance cluster.

Pure module: no database, no settings, no I/O. A node is MAIN_ONLY when it
reads or writes FILE_STORAGE_DIR, leaves state on local disk that a later run
reads back, or depends on something installed per instance. See the placement
rule in AGENTS.md before adding an entry.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum


class Placement(str, Enum):
    MAIN_ONLY = "main_only"
    ANYWHERE = "anywhere"


_MAIN = Placement.MAIN_ONLY
_ANY = Placement.ANYWHERE

# Every node type in node_execution/registry.py appears here. The coverage test
# in tests/test_cluster_node_placement.py fails the build if one is missing.
NODE_PLACEMENT: dict[str, Placement] = {
    "agent": _ANY,  # narrowed to MAIN_ONLY by _agent_placement when skills are attached
    "approval": _ANY,  # reads file names from the database, never a file
    "bigquery": _ANY,
    "chartOutput": _ANY,
    "clickhouse": _ANY,
    "code": _ANY,  # narrowed to MAIN_ONLY by _code_placement when codeFiles is set
    "codex": _MAIN,
    "condition": _ANY,
    "consoleLog": _ANY,
    "converter": _MAIN,
    "crawler": _ANY,
    "cron": _ANY,
    "dataTable": _ANY,
    "disableNode": _ANY,
    "discord": _ANY,
    "discordTrigger": _ANY,
    "drive": _MAIN,
    "enableNode": _ANY,
    "errorHandler": _ANY,
    "execute": _ANY,
    "fileUploadTrigger": _MAIN,
    "github": _ANY,
    "googleDrive": _MAIN,
    "googleMeet": _ANY,
    "gmailSend": _ANY,  # narrowed to MAIN_ONLY by _attachments_placement for Drive attachments
    "gmailTrigger": _ANY,  # narrowed to MAIN_ONLY by _gmail_placement when it saves attachments
    "outlookSend": _ANY,  # narrowed to MAIN_ONLY by _attachments_placement for Drive attachments
    "outlookTrigger": _ANY,  # narrowed to MAIN_ONLY by _outlook_placement for attachments
    "outlookCalendar": _ANY,
    "googleDriveTrigger": _ANY,  # polling runs on the leader; the run keeps no local state
    "googleSheets": _ANY,
    "googleSheetsTrigger": _ANY,  # polling runs on the leader; the run keeps no local state
    "grist": _ANY,
    "heym": _ANY,
    "heymTrigger": _ANY,
    "htmlOutputMapper": _ANY,
    "http": _ANY,
    "imapTrigger": _ANY,  # narrowed to MAIN_ONLY by _imap_placement when it saves attachments
    "jira": _ANY,
    "jsonOutputMapper": _ANY,
    "linear": _ANY,
    "decision": _ANY,  # one outbound HTTP call, no local state
    "llm": _ANY,
    "loop": _ANY,
    "mcpCall": _ANY,
    "merge": _ANY,
    "notion": _ANY,
    "opencodeGo": _MAIN,
    "output": _ANY,
    "playwright": _ANY,
    "plugin": _MAIN,
    "pluginTrigger": _MAIN,
    "rabbitmq": _ANY,
    "rag": _ANY,
    "redis": _ANY,
    "s3": _ANY,
    "sendEmail": _MAIN,
    "sentry": _ANY,
    "set": _ANY,
    "slack": _ANY,  # narrowed to MAIN_ONLY by _slack_placement for its Drive file operations
    "slackTrigger": _ANY,
    "sticky": _ANY,
    "supabase": _ANY,
    "switch": _ANY,
    "telegram": _ANY,
    "telegramTrigger": _ANY,
    "textInput": _ANY,
    "throwError": _ANY,
    "variable": _ANY,
    "wait": _ANY,
    "websocketSend": _ANY,
    "websocketTrigger": _ANY,
}


def _agent_placement(data: dict) -> Placement:
    """An agent pins the run only when a skill is attached.

    Skill code reads and writes Heym Drive through _load_skill_drive_files /
    _persist_skill_files in llm_service.py. Python tools, MCP tools and
    sub-workflow tools have no local file dependency. The file sandbox turns on
    only for a Drive file whose content is on this instance, and the nodes that
    put Drive files into a run (upload trigger, drive, googleDrive, converter,
    code with codeFiles, slack downloadFile, imap/gmail/outlook triggers saving attachments) already
    pin it to the main instance.
    """
    if data.get("skills"):
        return _MAIN
    return _ANY


def _code_placement(data: dict) -> Placement:
    """A Code node pins the run only when it reads Drive files (``codeFiles``)."""
    files = data.get("codeFiles")
    if isinstance(files, list):
        return _MAIN if files else _ANY
    return _MAIN if str(files or "").strip() else _ANY


# Slack node operations that read or write Heym Drive (see slack_files.py).
_SLACK_FILE_OPERATIONS = frozenset({"downloadFile", "sendFile"})


def _slack_placement(data: dict) -> Placement:
    """A Slack node pins the run only when it downloads files into Drive or sends Drive files."""
    return _MAIN if data.get("slackOperation") in _SLACK_FILE_OPERATIONS else _ANY


def _imap_placement(data: dict) -> Placement:
    """An IMAP Trigger pins the run only when it saves the email's attachments to Drive.

    The handler checks the same ``is True`` (see nodes/imap_trigger_node.py), so a run that saves
    files can never be placed on an instance without Drive storage.
    """
    return _MAIN if data.get("imapDownloadAttachments") is True else _ANY


def _gmail_placement(data: dict) -> Placement:
    """A Gmail Trigger pins the run only when it saves the email's attachments to Drive."""
    return _MAIN if data.get("gmailDownloadAttachments") is True else _ANY


def _outlook_placement(data: dict) -> Placement:
    """An Outlook Trigger pins the run only when it saves the email's attachments to Drive."""
    return _MAIN if data.get("outlookDownloadAttachments") is True else _ANY


def _heym_placement(data: dict) -> Placement:
    """A Heym node pins the run only when it sends a Heym Chat message.

    The chat turn runs in the main process's chat task map, so Chat tab Stop reaches it;
    its tools read and write Heym Drive files; and its build tools call ``audit()``, which
    must stay on the main instance. The read operations have none of that.
    """
    return _MAIN if data.get("heymOperation") == "sendChatMessage" else _ANY


def _attachments_placement(data: dict) -> Placement:
    """Gmail Send and Outlook Send pin the run only when they attach Drive files.

    Unlike SMTP (sendEmail), they call an HTTPS API that needs no fixed source address, so
    only reading the attachments from FILE_STORAGE_DIR ties them to the main instance. As an
    agent tool the agent may fill Attachments itself, which counts as attaching files.
    """
    if str(data.get("attachments") or "").strip():
        return _MAIN
    agent_fields = data.get("agentProvidedFields")
    if isinstance(agent_fields, list) and "attachments" in agent_fields:
        return _MAIN
    return _ANY


_CONDITIONAL: dict[str, Callable[[dict], Placement]] = {
    "agent": _agent_placement,
    "code": _code_placement,
    "gmailSend": _attachments_placement,
    "gmailTrigger": _gmail_placement,
    "heym": _heym_placement,
    "imapTrigger": _imap_placement,
    "outlookSend": _attachments_placement,
    "outlookTrigger": _outlook_placement,
    "slack": _slack_placement,
}


def node_placement(node: dict) -> Placement:
    """Where this single node may run. An unlisted type is MAIN_ONLY.

    Unlisted means a plugin-provided type, which is loaded per instance and
    therefore main-only anyway. Registry types can never be unlisted: the
    coverage test fails the build first.
    """
    node_type = str(node.get("type") or "")
    data = node.get("data") or {}
    conditional = _CONDITIONAL.get(node_type)
    if conditional is not None:
        return conditional(data)
    return NODE_PLACEMENT.get(node_type, _MAIN)


def _sub_workflow_ids(node: dict) -> list[str]:
    """Workflow ids this node can reach."""
    node_type = str(node.get("type") or "")
    data = node.get("data") or {}
    if node_type == "execute":
        target = str(data.get("executeWorkflowId") or "")
        return [target] if target else []
    if node_type == "agent":
        return [wid for wid in (data.get("subWorkflowIds") or []) if isinstance(wid, str)]
    return []


def workflow_placement(
    nodes: list[dict],
    *,
    resolve_workflow: Callable[[str], list[dict] | None],
    _seen: frozenset[str] = frozenset(),
) -> Placement:
    """Where a whole graph may run, following sub-workflows.

    One MAIN_ONLY node anywhere in the reachable graph pins the entire run. A
    target that cannot be resolved statically - an expression, or a workflow the
    caller could not load - also pins it, because its contents are unknown.
    """
    for node in nodes:
        if node_placement(node) is _MAIN:
            return _MAIN
        for wf_id in _sub_workflow_ids(node):
            if "$" in wf_id:
                return _MAIN
            if wf_id in _seen:
                continue
            sub_nodes = resolve_workflow(wf_id)
            if sub_nodes is None:
                return _MAIN
            if (
                workflow_placement(
                    sub_nodes, resolve_workflow=resolve_workflow, _seen=_seen | {wf_id}
                )
                is _MAIN
            ):
                return _MAIN
    return _ANY
