# Chat: workflow folders and page rename

Date: 2026-12-22
Status: implemented

## Goal

Three requests for `heym_chat`:

1. Workflow folders: create, rename and delete a folder, and put workflows in it. Deleting a
   folder that holds workflows asks first. Heym shows these folders in the Workflows tab, and
   Heym Work shows the same ones on Home.
2. Drive folders in Heym Work: the same operations. Drive folders exist only in Work, so this is
   a Work tool; its spec is `docs/superpowers/specs/2026-12-22-chat-drive-folders-design.md` in the
   heym-work repository.
3. Rename a page (dashboard) with one simple tool.

`heym_chat` runs Heym's chat engine, so every tool here also works in the Chat tab, Heym Work's
Chat, A2A and the Heym node. MCP `tools/list` does not change.

## Workflow folders

The tools live in `backend/app/api/chat_folders.py`, read the tree through
`backend/app/services/workflow_folder_tree.py`, and act through the folder endpoints' code
(`app/api/folders.py`): same ownership checks, same audit lines.

| Tool | What it does | Turns |
| --- | --- | --- |
| `list_workflow_folders` | The user's folders with path, parent and the workflows filed in each | all |
| `create_workflow_folder` | `name`, optional `parent_folder_id` and `description` | all |
| `update_workflow_folder` | New name, description or parent; `parent_folder_id: null` moves it to the top | all |
| `move_workflows_to_folder` | Up to 50 `workflow_ids` into `folder_id`, or out of folders with `null` | all |
| `delete_workflow_folders` | Up to 20 `folder_ids`, see below | build turns |

- Filing a workflow that is shared with the user is personal, as in the Workflows tab: it is
  stored on their share row and changes nothing for the owner.
- `create_workflow_folder` refuses a second folder with the same name in the same place and
  returns the existing folder's id. The model then uses that folder. The same rule applies to a
  rename or a move that would make two equal siblings.
- `list_workflow_folders` is the only read-only tool (`READ_ONLY_CHAT_TOOLS`). A regenerated
  reply does not repeat the others.

### Deleting a folder

`delete_workflow_folders` is the third cleanup tool, next to `delete_workflows` and
`delete_drive_files`, and keeps their rule: the server decides from the stored reply whether the
user was asked, never the model.

- **No workflow inside** (sub-folders included), and the user asked for it: deleted right away.
- **Workflows inside**: nothing is deleted. Heym adds a question below the reply. Its option
  states everything the deletion takes:
  `Reports · deletes 2 workflows: Weekly, Monthly · 1 folder inside · shared workflows stay: Team digest · used by dashboard Sales`.
- When one folder of a call needs the question, the whole call asks. A step is then either a
  question or a deletion, which Regenerate relies on.
- On `confirmed`, the option's text is built again and must match the text the user saw. For a
  workflow the name is enough; for a folder the contents are what the user agreed to, so a
  workflow added, moved or renamed after the question makes Heym ask again.
- Before deleting, every workflow inside is checked: owned by the user, not a dashboard widget's
  workflow, not the workflow this turn changes, no unfinished run. One failure keeps the whole
  folder. Each workflow is then deleted through `delete_workflow`, so it gets its event, its audit
  line and its analytics cleanup. The folder goes last.
- Workflows of other people that the user filed there are never deleted; they return to the top of
  the list.
- A folder with more than 20 workflows is not deleted from Chat: the question could not show them
  all. The result points to the Workflows tab.
- To keep the workflows, the model moves them out first and deletes the empty folder.

### Two traps

- **Stale relationships.** A chat turn uses one database session with `expire_on_commit=False`,
  and deleting a `Folder` cascades through its loaded `workflows`. A workflow moved out earlier in
  the same turn would still be in that list and would be deleted. The tools read folders and
  contents with column queries, and drop the folders' loaded relationships before deleting.
- **A workflow filed during the deletion.** The folder rows are locked (`FOR UPDATE`) and the
  contents are read again right before the folder goes. Anything new keeps the folder.

## Page rename

`rename_dashboard(dashboard_id, name)` in `chat_dashboards.py`, through the code behind the
Dashboard tab's rename. Owner only, as there; someone the dashboard is shared with is told so.
The `dashboard` stream event gets a new action, `renamed`, with the new name as `title`. Heym Work
uses it to rename the open page; clients that do not know the action ignore it.

## Prompt, profile, docs

- System prompt: rule 17 gains one sentence on renaming, new rule 18 covers folders, and the list
  of offers mentions both.
- `heym_agent/profile.py`: the MCP tool description and the A2A card name folders, Drive folders in
  Heym Work and the page rename.
- Docs: `tabs/chat-tab.md`, `tabs/workflows-tab.md`, `tabs/dashboard-tab.md`, `tabs/mcp-tab.md`,
  `reference/workflow-organization.md`, `reference/features.md`. `AGENTS.md` names the new delete
  tool.

## Decisions made without asking

| Decision | Why |
| --- | --- |
| Deleting a folder deletes its workflows | The Workflows tab does the same after its own warning |
| Folder deletion works only in build turns | Same place and same rule as the other two delete tools |
| Folder icons are not in the tools | Not requested; the Workflows tab has the picker |
| No release tour entry | Recent chat additions of this size had none |

## Tests

- `tests/test_chat_folders.py`: real PostgreSQL for listing, creating, renaming, moving and shared
  workflows, plus the schemas, labels, dispatch and prompt.
  `tests/folder_chat_support.py` holds the shared setup.
- `tests/test_advisory_chat_folder_delete.py`: real PostgreSQL. A turn cannot ask and delete, a
  changed folder is asked about again, other people's folders and workflows stay, a workflow moved
  out in the same session survives.
- `tests/test_chat_dashboard_rename.py`: the rename, the owner rule and the stream event.
