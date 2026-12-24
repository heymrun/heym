# Approval

The **Approval** node asks a person and waits. The workflow goes on when somebody approves, picks an answer or fills in what is missing, and takes another way when they say no. The question waits in Heym, and with a Slack Bot credential Heym asks in Slack too. The first answer counts, wherever it comes from, and the question closes everywhere.

## Overview

| Property | Value |
|----------|-------|
| Inputs | 1 |
| Outputs | 3: `output`, `rejected` and `hitl` (plus `error` with **Continue on error**) |
| Output | The answer, who gave it, and the approved text |

## Three Kinds of Questions

| The person can | What they see | Example |
|----------------|---------------|---------|
| **Approve or reject** | Your question, and optionally a text to read. They can approve it, change it themselves, send it back with a note, or reject it. | "Send this reply to the customer?" |
| **Pick an answer** | Up to five answers as buttons, and **None of these** | "Which supplier delivers order 42?" |
| **Fill in a form** | Up to ten fields, and **I don't know** | "The purchase order number is missing." |

## Ways Out

| Output | Runs |
|--------|------|
| `output` | After an approval or an answer |
| `rejected` | After a rejection, **None of these** or **I don't know**. Without a node there, the run ends and nothing behind `output` runs. |
| `hitl` | While the question waits, for example to email the link to somebody. It runs again when Heym reminds. |

Connect what happens after a yes to `output`. You do not need a [Condition](./condition-node.md) for the answer.

## Parameters

| Parameter | Type | Description |
|-----------|------|-------------|
| `label` | string | Node identifier (camelCase) |
| `approvalKind` | string | `approval` (default), `choice` or `form` |
| `message` | expression | **What Heym asks.** Required. |
| `approvalDraft` | expression | **Text to approve** (`approval` only), such as `$writeEmail.text`. If it comes out empty, the node fails instead of asking about nothing. |
| `approvalOptions` | list | **Answers** (`choice` only): up to five `{label, value, style}`. An empty `value` is the label; `style` is `primary` or `danger`. |
| `approvalFields` | list | **Form fields** (`form` only): up to ten `{label, name, type, required, options}`. `type` is `text`, `multiline`, `number`, `email`, `date` or `select`. |
| `approvalDeciders` | expression | **Who decides**: email addresses of Heym users, comma separated, or a list. Left empty, everyone who can open the workflow can answer. |
| `approvalRevisedBy` | string | **Who writes requested changes** (`approval` only): the label of an [LLM](./llm-node.md) or [Agent](./agent-node.md) node before this one. Left empty, Heym takes the one that wrote the text. `none` does not offer change requests. |
| `credentialId` | UUID | **Also ask in Slack**: a Slack Bot credential from [Credentials](../tabs/credentials-tab.md) |
| `slackChannel` | expression | `#name`, a channel id, or a person (user id or email). The bot must be in the channel. |
| `slackThreadTs` | expression | Asks inside a thread, such as `$announce.threadTs` |
| `approvalRemindHours` | number | **Remind after**: hours without an answer before Heym reminds once. Default 48, `0` for never. |
| `approvalCloseHours` | number | **End the run after**: hours without an answer before the run ends. Default 168 (seven days), at most 2160. |

## Requested Changes

When an AI node wrote the text, the person can choose **Request changes** and say what should be different. The AI node gets the note, writes the text again, every node behind it runs again, and the Approval node asks once more with the new text. The run shows every round in its history.

**Edit** is the other way: the person corrects the text themselves and approves their own version.

## Who Decides

Without `approvalDeciders`, everyone who can open the workflow can answer. So can anybody with the review link or in the Slack channel, as with every [human review](../reference/human-in-the-loop.md).

With `approvalDeciders`, only these people can answer, and Heym checks it on the server for every way to answer: the review link asks them to sign in, and in Slack only their buttons work. Other people who can open the workflow see who decides, without buttons. An address that belongs to no Heym user fails the node, so a question never waits for nobody.

## If Nobody Answers

Heym reminds once after `approvalRemindHours`: the Slack message gets a reminder, and the nodes behind `hitl` run again with `reminder` set to `true`. After `approvalCloseHours` the question closes everywhere and the run ends as cancelled. Nothing behind `output` or `rejected` runs.

## Output

| Field | Description |
|-------|-------------|
| `text` | The approved text, with the person's own corrections (`approval`). Use it after the approval instead of the AI node's text. |
| `approval`, `comment` | `approved` or `rejected`, and the reason somebody gave (`approval`) |
| `choice.label`, `choice.value` | The answer picked (`choice`) |
| `values.<name>` | Each field by its output key (`form`) |
| `decision` | `accepted`, `edited` or `refused` |
| `answeredBy.name`, `answeredIn` | Who answered, and `heym` or `slack` |
| `files` | The run's [Drive](../tabs/drive-tab.md) files the question showed, each with `id` and `filename` |
| `channel`, `ts`, `threadTs` | The Slack message, when Heym asked there. A later [Slack](./slack-node.md) node can reply in its thread. |

Nodes behind `hitl` get `summary`, `draftText`, `reviewUrl`, `deciders`, `expiresAt` and `reminder` instead.

## Example: a reply goes out only after somebody approved it

```json
{
  "type": "approval",
  "data": {
    "label": "approveReply",
    "message": "Send this reply to $emailTrigger.email.from?",
    "approvalDraft": "$writeReply.text",
    "approvalDeciders": "team-lead@example.com"
  }
}
```

Connect `output` to a [Gmail Send](./gmail-send-node.md) node with `"emailBody": "$approveReply.text"`. Connect `hitl` to a [Send Email](./send-email-node.md) node with `"to": "$approveReply.deciders"` and the link `$approveReply.reviewUrl` to tell the person about it.

## Where It Can Ask

- The node asks when everything else that can run has run, so nothing beside it is lost while the run waits.
- In a [Loop](./loop-node.md), connect both `output` and `rejected` back to the loop, or a rejected item ends it.
- It cannot ask in a workflow that another workflow or an agent runs, in the [Error Handler](./error-handler-node.md) flow, in a branch that tells people about a question, or after an [Output](./output-node.md) with **Allow Downstream**. It fails there with a message that says so.

## Related

- [Human-in-the-Loop](../reference/human-in-the-loop.md) – Reviews, the review page and where questions wait
- [Slack](./slack-node.md) – Approvals, buttons and forms as Slack messages, with the answer on one output
- [Agent Node](./agent-node.md) – An agent that decides by itself when to ask
- [Dashboard](../tabs/dashboard-tab.md#hitl-widgets) – Answer questions from a widget
- [Node Types](../reference/node-types.md) – Overview of all node types
