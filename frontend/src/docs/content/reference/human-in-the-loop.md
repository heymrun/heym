# Human-in-the-Loop

Human-in-the-loop (HITL) pauses a run until a person decides, then continues it from the same execution snapshot.

## Three Ways to Ask

| Node | Asks | Use it when |
|------|------|-------------|
| [Approval](../nodes/approval-node.md) | At its place in the workflow, every time | Somebody has to approve, choose, or fill in something before the next step |
| [Agent](../nodes/agent-node.md) with human review | When the agent decides that it needs approval | The agent should judge which of its actions need a person |
| [Slack](../nodes/slack-node.md) **Request approval**, **Send message with buttons**, **Send form** | In a Slack message | The answer comes from Slack and the workflow branches on it itself |

Every question waits in Heym, whichever node asks. The first answer counts, and the question closes everywhere.

## What a Reviewer Can Do

| Button | What happens |
|--------|--------------|
| **Approve** | The run goes on with the text as it is |
| **Request changes** | The reviewer writes what should be different. The agent, or the AI node before an Approval node, writes the text again and Heym asks once more. |
| **Edit** | The reviewer corrects the text and approves their own version |
| **Reject** | The run goes on without the action. An agent stops acting, and an Approval node takes its `rejected` way out. |

A question with answers shows them as buttons, with **None of these**. A form shows its fields, with **I don't know**. Approval nodes offer **Request changes** when an AI node before them wrote the text. On a Slack approval, **Request changes** hands the note to the workflow as `comment`.

## Who Can Answer

A review link works for everyone who has it, without a login, and everyone who can open the workflow can answer in Heym.

To limit that, name people under **Who decides** on the Approval node (`approvalDeciders`) or on the agent (`hitlDeciders`), as email addresses of Heym users. Then:

- the review link asks for a sign-in, and only the named people can answer
- in Slack only the named people's buttons work
- everybody else who can open the workflow sees who decides, without buttons

Heym checks this on the server for every way to answer, Chat and MCP included. An address without a Heym account fails the node.

## Agent Configuration

Enable HITL in the agent properties panel.

| Setting | Description |
|---------|-------------|
| `hitlEnabled` | Turns on human review for this agent |
| `hitlSummary` | Approval guidelines for when the agent should request human review |
| `hitlDeciders` | Who decides: email addresses of Heym users, comma separated |

HITL adds a `request_human_review` tool to the agent. Use the system prompt and `hitlSummary`
guidelines to tell the agent which actions need approval. When the agent decides a checkpoint
needs review, it sends a single Markdown review text to the human. The reviewer-facing summary is
generated from the agent's request at runtime; if the agent omits it, Heym derives one from the
Markdown body. In v1, HITL supports text-mode agent outputs only, so it cannot be combined with
`jsonOutputEnabled`.

For MCP tools, Heym asks the model to interpret the written HITL instructions into one of three
approval scopes:

- `always` for phrases like "always", "on each", or "for each"
- `once` for phrases like "once" or "only one time"
- `never` for phrases like "never", "do not ask", or "already approved"

That interpretation controls whether repeated MCP calls pause again, stay approved once, or skip
human review entirely.

When HITL is enabled, the agent also exposes a second canvas output handle labeled `review`. Use that branch to send the pending review URL and summary to Slack, email, logging, or any other notification flow while the main execution waits for a person.

## Review Flow

1. The run reaches an [Approval](../nodes/approval-node.md) node, or an agent calls `request_human_review`
2. Heym creates a review request and returns a review URL
3. Any nodes connected to the agent's `review` handle, or to the Approval node's `hitl` handle, run immediately with the pending HITL payload
4. The workflow execution moves to `pending`
5. A person answers: on `/review/{token}`, in a [dashboard widget](../tabs/dashboard-tab.md#hitl-widgets), in the editor's run panel, in Chat, in Slack, or in [Heym Work](./heym-work.md)
6. Heym resumes the workflow from the stored snapshot with the answer
7. If a later step also requires approval, or the reviewer asked for changes, another question waits in the same run with its own review link

While a run waits, the header of the editor's **Execution Log** shows a hand icon next to `PENDING`. Click it to open the review page in a new browser tab. It works for agents with human review, Approval nodes and Slack approvals, buttons and forms, and it also opens the answer page of a [Codex](../nodes/codex-node.md) question.

## If Nobody Answers

A question ends after 168 hours (seven days). Its link and its Slack buttons stop working, and the run ends as `cancelled` with the reason in [Execution History](./execution-history.md).

The Approval node sets its own time under **End the run after**, and reminds once before that. Agents and Slack nodes do not remind.

## Public Review Page

The public review page shows:

- The workflow name and the node that asks
- The question, or a summary of the agent's review request
- The text to review, as formatted Markdown
- The buttons, answers or fields of the question
- An edit box with a live preview after **Edit**

Once a decision is submitted, the token is locked and cannot be reused.

## Outputs and Execution State

While waiting for review, the node's output contains a pending payload:

```json
{
  "decision": null,
  "summary": "Review the customer-ready reply before it is sent.",
  "draftText": "# Goal\n...\n\n# Planned Tool Calls / Actions\n- ...",
  "reviewUrl": "https://example.com/review/abc123",
  "requestId": "uuid",
  "expiresAt": "2026-03-29T10:00:00Z",
  "shareMarkdown": "Review the customer-ready reply before it is sent.\n\n[Open review page](https://example.com/review/abc123)"
}
```

It also has `deciders`, the addresses of the named people, when the node names any.

After the reviewer responds and the workflow resumes, the final agent output includes the decision metadata:

```json
{
  "text": "Final agent output after approval and execution",
  "decision": "accepted",
  "summary": "Review the customer-ready reply before it is sent.",
  "originalDraft": "# Goal\n...\n\n# Planned Tool Calls / Actions\n- ...",
  "requestId": "uuid"
}
```

`decision` is `accepted`, `edited` or `refused`. Use `$agentLabel.decision` in downstream nodes to branch on it. `hitlHistory` lists every round, a change request as `changes_requested` with its `changeNote`. What an answered Approval node hands on is on [its page](../nodes/approval-node.md#output).

## Canvas Review Branch

The `review` output handle is available only when `hitlEnabled` is turned on for an agent. An Approval node always has one, labeled `hitl`.

- It runs before the human decision arrives
- It receives the pending HITL payload, including `summary`, `draftText`, `reviewUrl`, `deciders`, `shareText`, and `shareMarkdown`
- It is intended for notification or handoff steps such as Slack, email, or audit logging
- It runs when a step asks for the first time, and again for a text revised after a change request. An Approval node also runs it for its reminder, with `reminder` set to `true`
- It does not run after the reviewer responds; only the normal output path continues on resume

## Where It Appears

- [Execution History](./execution-history.md) shows `pending` runs immediately and stores the review URL in node results
- [Portal](./portal.md) chat responses show the human review link instead of an empty answer
- The Debug panel shows the waiting question with its buttons, and the history dialogs every decision and its text
- The review output handle can notify external channels even when the workflow was triggered by cron, curl, or portal traffic
- Multiple HITL checkpoints reuse the same execution history entry while creating a new one-time review link for each pause

## Slack Approvals, Buttons and Forms

The [Slack node](../nodes/slack-node.md) with a Slack Bot credential pauses the run the same way for **Request approval**, **Send message with buttons** and **Send form**. Each pause is a review in the inbox, answered in Slack or here with the same buttons and fields. A click in Slack resolves it and takes the buttons off the message; an answer here replaces the buttons with a note, so nobody answers twice. Every answer continues the run on the node's one output, a rejection too: branch on `approval`, or use an [Approval](../nodes/approval-node.md) node, whose `rejected` way out stops what waits for a yes.

## Current Limits

- Approval nodes, agents and the Slack node's waiting operations can pause a run
- HITL uses the agent's text output and does not support JSON output in v1
- A paused execution resumes from the stored workflow snapshot, not the latest edited workflow version
- Nested sub-workflows cannot enter a pending HITL state in v1; request review from the parent agent or workflow before calling them

## Related

- [Approval](../nodes/approval-node.md) - Ask a person at a fixed point of the workflow
- [Agent Node](../nodes/agent-node.md) - Configure HITL on an agent
- [Agent Architecture](./agent-architecture.md) - How agents, tools, sub-agents, and HITL fit together
- [Execution History](./execution-history.md) - Inspect pending and resumed runs
- [Board](../tabs/board-tab.md) - Board chain runs pause the card in a pending (amber) state on HITL
- [Portal](./portal.md) - Public chat flows and HITL review links
