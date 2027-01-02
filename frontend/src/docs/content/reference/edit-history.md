# Edit History

Edit History tracks saved versions of a workflow. Use it to view changes over time, compare versions, or revert to a previous state.

**Note:** Edit History is different from [Execution History](./execution-history.md). Edit History tracks **saves** (workflow structure changes); Execution History tracks **runs** (past executions).

## Where to Find It

**Editor toolbar** → **Edit History** (GitBranch icon)

## Versions

A new version is created each time you **Save** the workflow. The list shows, newest first:

- **Current** – The latest saved state
- **Version N** – Past saves

Each version names the person who saved it and the time of that save. The header shows how many times the workflow was edited. That number only goes up: it also counts edits whose content is no longer stored.

Edits made from [Chat](../tabs/chat-tab.md), over [MCP](../tabs/mcp-tab.md) or with a dashboard widget's **Fine-tune with AI** are listed like any other, under the name of the user who asked for them. When several people [edit the canvas together](./canvas-collaboration.md), the version carries the name of the person who pressed **Save**.

**Editor not recorded** marks a version that was saved before Heym kept this information.

## Comments

Write a comment to remember what a version changed and why. Comments are optional.

1. Click **Add a comment** under a version. **Current** takes one too, and it stays with that version after the next save.
2. Write up to 2,000 characters and click **Save**.

The list shows the first 200 characters of a comment. Click the version, or the comment itself, to read the whole text above **Changes**, where you can fold it away and open it again.

Click the pencil to change a comment. Save it empty to remove it.

- Everyone with **Write** access can add and change comments. With **Read** access you can only read them.
- Only people write comments, in this dialog. Chat and MCP never add one.

## How Long Versions Are Kept

| | Kept |
|---|---|
| Who saved, when, and the comment | As long as the workflow exists |
| Content of a version with a comment | As long as it has the comment |
| Content of a version without a comment | 7 days after the next save |

A version marked **Content no longer stored** stays in the list, but it cannot be compared, previewed or restored.

## Diff View

Select a version to see what changed compared to the current workflow:

| Change Type | Description |
|-------------|--------------|
| **Nodes** | Added, removed, or modified nodes |
| **Edges** | Added, removed, or modified connections |
| **Config** | Workflow-level settings (auth, rate limits, etc.) |

Expand each change to see field-level diffs (e.g. which node properties changed).

## Preview

To see what the workflow looked like at a past version, click **Preview** next to Revert.

A read-only canvas opens showing the nodes and edges of that version. You can pan and zoom to explore the layout; no changes can be made from this view.

## Revert

To restore a past version:

1. Select the version you want
2. Click **Revert**
3. Confirm the action
4. The current workflow is replaced with the selected version; the page reloads

Reverting is a save: the state it replaces is kept as the newest version, so you can revert to it to undo the revert. Triggers are resynced as on any save.

## Clear History

Click the trash icon in the dialog header to remove all past versions with their comments. Only the workflow's owner can do this, and it cannot be undone. The current workflow and its comment remain, and the number of edits goes on from where it was.

## Ask in Chat

Ask [Chat](../tabs/chat-tab.md), or `heym_chat` [over MCP](../tabs/mcp-tab.md), "who changed the invoice workflow last?" or "how many times was it edited?". The answer names the person and the date, quotes the comment and gives the number of edits. It works for every workflow you can open.

## When Versions Are Created

Versions are created only when you **Save** (Ctrl/Cmd+S or the Save button). Unsaved changes are not stored in Edit History until you save. Changing only the name or the description does not create a version.

Agent skill edits are included in these snapshots. To browse or restore a single skill without reverting the entire workflow, use the **History** button on that skill card in the Agent node properties panel. See [Agent Node](../nodes/agent-node.md#skill-history).

## Related

- [Execution History](./execution-history.md) – Past runs and Bring to Canvas
- [Workflow Structure](./workflow-structure.md) – Node and edge format
- [Workflows Tab](../tabs/workflows-tab.md) – Create and manage workflows
