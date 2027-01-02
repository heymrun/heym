# One-time jobs in Chat

## Goal

- "Send this to Slack" or "email the report" needs no workflow that stays. Chat recognizes such a request, asks whether to do it once in a temporary workflow and with which account, does it, and leaves nothing behind.
- When Chat made a file or a report, it can offer to send it.

## Decisions

- The offer to send comes once for each reply that made something people send on. After a "no" it never comes again in that conversation.
- The run appears in All History, without **Bring to Canvas**.
- Credentials, data tables, variables and files that were added only for the job are asked about afterwards. The temporary workflow itself is always deleted without a question.
- The feature has a release tour entry.

## How it works

1. The model calls `run_once` with the whole job as a workflow. Heym refuses until the stored conversation shows that Chat asked and this user answered (`read_agreement`). The model then asks with a `heym-clarify` block: run it once or keep a workflow, the account, and what is missing.
2. After the answer Heym checks the nodes like `save_workflow` does, saves the workflow with the kind `temporary`, runs it in the chat's process and reports the result.
3. When a step fails, the model fixes the workflow and tries again, at most five times in a turn. Steps that already acted are refused (`node_effects.py`, `repeated_steps`).
4. Heym writes the run to `run_history` (`one_time_run`) and deletes the workflow with its runs. The result lists what was added during the conversation for this job, and the model may propose it for deletion with `delete_leftovers`.

## Limits that do not depend on the model

| Limit | Where |
|---|---|
| Nothing runs without an answer of the same person | `read_agreement` |
| A job that worked does not run again | `OneTimeState.closed`, and the agreement is used up |
| A step that acted is not repeated by a later attempt or turn | `repeated_steps`, `earlier_attempts` |
| A step that failed but may have acted (timeout, an agent that stopped midway) runs again only after a new yes | `unclear_steps`, `OneTimeState.unclear` |
| A step with an error branch that failed is never reported as sent | `marked_results` |
| Heym does not retry an acting step by itself | `for_one_run` |
| A run cut off by a restart or Stop is asked about again | `Consent.UNKNOWN_RUN`, `take_up` |
| Only own items added in this conversation can be deleted, after a question | `leftover_rows`, `AskedReply` |

## Special cases

- A job that waits for a person keeps its workflow until the answer. A job on the leader deletes what is left every ten minutes, after one hour at the earliest.
- A workflow with a trigger is refused: a one-time run starts right away.
- A2A and the Heym node have nobody to ask, so the message is the order. They never offer to send and never suggest a deletion.
- Heym Work shows the run in Activity as "One-time run". Its database role may not read the inputs, where the name is.

## Not included

- No migration: the kind of a workflow and the type of a run are text columns.
