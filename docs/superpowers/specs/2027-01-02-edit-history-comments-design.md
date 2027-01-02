# Edit History: who saved, comments, and Chat access

## Goal

- The Edit History dialog shows who saved each version and when, and a user can write an optional comment on a version there.
- Chat and `heym_chat` over MCP can answer "who changed this workflow last, what did they write, how many edits are there?".

## Before this change

- `workflow_versions` holds one row per save: the state the save **replaced**, with the user who replaced it. Reading `created_by_id` as the author of that version names the wrong person, and "Current" showed no author.
- A nightly job deletes rows older than 7 days. When all of them are gone, version numbers start at 1 again.
- Anyone who can open the workflow can read the history. Saving needs Write; restoring and clearing are owner only.

## Data

New table `workflow_edits`, one small row per version of a workflow. Row N describes the save that **produced** version N.

| Column | Meaning |
|---|---|
| `workflow_id`, `version_number` | Unique together |
| `edited_by_id`, `edited_at` | Who saved it and when. NULL when it was not recorded |
| `comment`, `comment_by_id`, `comment_at` | The optional comment, who wrote it last and when |

- `add_workflow_version` writes the row, so every save that stores a version is covered: editor, Chat, MCP, AI Assistant, widget fine-tune, restore.
- Rows stay as long as the workflow does. The number only goes up: total edits = current version number - 1.
- The graph in `workflow_versions` is still deleted after 7 days, except for versions with a comment, which stay restorable.
- Clearing the history deletes past versions, their comments and their rows. The row of the current version stays, so the count goes on.
- The migration fills in the saves that are still stored. The oldest known version gets a row without a name when its save is no longer known.

## API

- `GET /api/workflows/{id}/edits` (limit, offset): total, current version, and the rows without graphs. Same access as the version list.
- `PUT /api/workflows/{id}/edits/{version}/comment`: Write access. An empty comment removes it. It does not touch `updated_at`, so an open canvas stays saveable.

## Dialog

- The list comes from `/edits`, 50 at a time. Name and time are those of the save that produced the version.
- A comment is written and edited in the list, also on Current. Read-only users see it without the edit controls.
- The list shows the first 200 characters. A click anywhere on a version chooses it, and its whole comment stands above Changes, folded and unfolded with its header.
- A version whose graph is gone says so and offers no Preview or Revert.
- The graph of one version is loaded for Preview only. Before, opening the dialog loaded 50 graphs.

## Chat and MCP

- New read-only tool `get_workflow_edit_history`: total, last edit, edits per person, and a page of edits with comments. Names only, no email addresses.
- Chat and MCP edits are recorded like any other. No tool writes a comment, and none is generated.

## Not included

- No release tour entry.
- Renaming or a new description alone is still not a version.
- When several people edit together, the name is that of the person who pressed Save.
