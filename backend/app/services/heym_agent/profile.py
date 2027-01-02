"""What the Heym Agent says about itself, written once for MCP and A2A.

`heym_chat`'s tool description and the A2A Agent Card's description and skills are built
from here, so a new capability is described in one place.
"""

from __future__ import annotations

from dataclasses import dataclass

AGENT_NAME = "Heym Agent"

AGENT_CAPABILITIES = (
    "list, inspect and run workflows; create, rename, move and delete workflow folders and put "
    "workflows in them (deleting a folder with workflows inside is confirmed first); build a new "
    "workflow or change one it built earlier in "
    "the conversation, test-run it with sample inputs (at most 5 test runs per message) and "
    "fix it until a run passes; do a one-time job, such as sending one email or Slack message, in "
    "a temporary workflow that is deleted afterwards; create, edit and run prompt and agent eval suites, including "
    "an agent's baseline; insert knowledge into an agent's persistent memory graph, turning "
    "the memory on when it is off and asking for the text when the request has none; report "
    "analytics, where workflows fail and why they are slow (by "
    "workflow and by node type), LLM calls, tokens and USD spend as the Traces page shows them "
    "(for a time range, by model, source, credential or workflow), recent executions, the run "
    "history of one "
    "workflow (how many times it ran, statuses, when, and the details of a single run), and "
    "which executions are running right now (with elapsed time, current node, and a link to "
    "each live run); report the edit history of a "
    "workflow (who changed it, when, how many times, and the comments users wrote on its "
    "versions); read and resolve human-in-the-loop reviews; manage kanban boards and "
    "their columns; create, edit, assign, prioritize, schedule, move, reorder, comment on "
    "and delete tasks, and find them by assignee, column, priority, due date, label or "
    "review state; "
    "list dashboards (Heym Work's pages) with the widgets "
    "on each and which dashboard a workflow is on, create a dashboard, rename a dashboard, build several new "
    "widgets on a dashboard at once, change several widgets in one go, add a new widget to a "
    "dashboard and build its workflow, or put an existing workflow on a dashboard as a widget, "
    "rename or delete a widget and tidy a dashboard's layout; inspect data tables, add or "
    "remove columns, read, "
    "insert, update and delete rows on tables the user owns or has write access to; "
    "list the user's knowledge bases and the documents in each, and search their content to "
    "answer questions with the source documents; "
    "open Heym Drive files, read images with OCR and, when the selected model supports images, by "
    "looking at them; draw or change pictures when the selected model is an image model; "
    "when Heym Work is linked, answer from it for Work members: the world's corners and "
    "their data tables, flows, skills with counts and details, Discover searches and "
    "results, start a new Discover search, create, rename, move and delete Drive folders and "
    "put files in them, and search Work's documentation; "
    "read schedules, teams and global variables; search "
    "the Heym documentation; and create or update the user's credentials on a secure Heym "
    "page the user opens in their browser, so keys and tokens never pass through the client."
)

_INTRO = (
    "Talk to the Heym Agent in natural language and let it act on the user's Heym account. "
    "It is the same engine that powers the Heym Chat tab, so it can do everything that tab "
    "can: "
)

MCP_TOOL_DESCRIPTION = (
    _INTRO
    + AGENT_CAPABILITIES
    + " Never put a secret in `message`. New Heym capabilities become available here "
    "automatically. Send one natural-language instruction or question as `message` and read "
    "the reply. Every call is recorded in the user's Chat tab history. To continue an "
    "earlier exchange instead of starting a new thread, pass the `conversation_id` returned "
    "by a previous call."
)

A2A_DESCRIPTION = (
    _INTRO
    + AGENT_CAPABILITIES
    + " Never put a secret in a message. Every task is recorded in the user's Chat tab "
    "history. Send follow-ups with the contextId of an earlier task to continue its "
    "conversation."
)


@dataclass(frozen=True)
class AgentSkillInfo:
    """One capability family, as an A2A skill."""

    id: str
    name: str
    description: str
    tags: tuple[str, ...]
    examples: tuple[str, ...]


AGENT_SKILLS: tuple[AgentSkillInfo, ...] = (
    AgentSkillInfo(
        "workflows",
        "Workflows",
        "List, inspect and run the user's workflows.",
        ("workflows", "automation"),
        ("Run the invoice parser on this PDF link.", "Which workflows post to Slack?"),
    ),
    AgentSkillInfo(
        "folders",
        "Workflow folders",
        "Create, rename, move and delete workflow folders, and put workflows in them. Deleting a "
        "folder with workflows inside is confirmed first.",
        ("workflows", "folders"),
        ("Create an Invoices folder and move my invoice workflows into it.",),
    ),
    AgentSkillInfo(
        "build-workflows",
        "Build workflows",
        "Build or change a workflow, test-run it and fix it until a run passes.",
        ("build", "workflows", "testing"),
        ("Build a workflow that posts new Google Sheets rows to Slack.",),
    ),
    AgentSkillInfo(
        "one-time-jobs",
        "One-time jobs",
        "Send an email or a message, or add a record, once: run a temporary workflow and delete it.",
        ("one-time", "email", "messaging"),
        ("Post this summary to #sales in Slack.",),
    ),
    AgentSkillInfo(
        "evals",
        "Eval suites",
        "Create, edit and run prompt and agent eval suites, including an agent's baseline.",
        ("evals", "testing"),
        ("Create an eval suite for the support triage prompt.",),
    ),
    AgentSkillInfo(
        "agent-memory",
        "Agent memory",
        "Insert knowledge into an agent's persistent memory graph, turning the memory on when "
        "it is off and asking for the text when the request has none.",
        ("memory", "knowledge-graph", "agents"),
        ("Add these product facts to the support agent's memory.",),
    ),
    AgentSkillInfo(
        "observability",
        "Runs and analytics",
        "Report analytics, where workflows fail and why they are slow (by workflow and node "
        "type), LLM calls, tokens and USD spend, recent executions, a workflow's run history, "
        "who edited a workflow and when, and the runs in progress.",
        ("analytics", "executions", "observability", "cost"),
        (
            "How many times did the lead scorer fail this week?",
            "How much did our LLM calls cost in the last 24 hours, by model?",
            "Why are my workflows slow today?",
            "Who changed the invoice workflow last, and what did they write about it?",
        ),
    ),
    AgentSkillInfo(
        "human-review",
        "Human review",
        "Read and resolve human-in-the-loop reviews.",
        ("hitl", "approvals"),
        ("Show the reviews waiting for me.",),
    ),
    AgentSkillInfo(
        "boards",
        "Kanban boards",
        "Manage kanban boards, columns and tasks: assign, prioritize, schedule, move, comment on "
        "and filter tasks.",
        ("kanban", "boards", "tasks"),
        ("Move the onboarding card to Done.", "Show my overdue tasks on the Legal board."),
    ),
    AgentSkillInfo(
        "dashboards",
        "Dashboards",
        "List, create and rename dashboards, build or change several widgets at once, add, rename or "
        "delete widgets and tidy a layout.",
        ("dashboards", "widgets"),
        (
            "Add a widget for weekly signups to the sales dashboard.",
            "Create a support dashboard with open tickets by priority and weekly volume.",
        ),
    ),
    AgentSkillInfo(
        "data-tables",
        "Data tables",
        "Inspect tables and rows, add or remove columns, and insert, update or delete rows "
        "with the user's write access.",
        ("data-tables", "rows", "columns"),
        ("Add name and surname columns to my names table.",),
    ),
    AgentSkillInfo(
        "knowledge-bases",
        "Knowledge bases",
        "List the user's knowledge bases and their documents, and answer questions from their "
        "content, naming the source documents.",
        ("knowledge-bases", "rag", "search"),
        (
            "What does our refund policy say about digital goods?",
            "Which documents are in the HR knowledge base?",
        ),
    ),
    AgentSkillInfo(
        "pictures",
        "Pictures",
        "Look at images in the user's Drive when the selected model supports images, and draw or "
        "change pictures when it is an image model such as Gemini Nano Banana or GPT Image.",
        ("images", "drive", "generation"),
        ("Draw a logo for the coffee workflow project.", "What does photo.jpg in my Drive show?"),
    ),
    AgentSkillInfo(
        "docs",
        "Heym documentation",
        "Search the Heym documentation.",
        ("docs", "help"),
        ("How do I schedule a workflow?",),
    ),
    AgentSkillInfo(
        "credentials",
        "Credentials",
        "Create or update credentials on a secure Heym page the user opens in a browser.",
        ("credentials", "security"),
        ("Set up my OpenAI credential.",),
    ),
)
