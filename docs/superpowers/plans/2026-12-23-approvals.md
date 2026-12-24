# Approvals Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every question a run asks a person is one record that can be listed, answered from any place, and closed everywhere by the first answer.

**Architecture:** `hitl_requests` stays the single record. It learns what is asked (approval, choice, form), who may answer, and who answered where. One module stores every decision (Heym, chat, Slack, review link). A new `approval` node asks without Slack, and a scheduler job reminds and ends requests nobody answers.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, the workflow executor, Vue 3.

---

## Rules that must hold

1. Existing workflows, callers and widgets keep their behaviour: `accept`, `edit` and `refuse` mean what they mean today, the Slack steps keep their output, "Who can answer" on them stays a Slack rule.
2. The first answer counts. The claim stays one conditional UPDATE.
3. Who may answer is checked on the server on every path: signed in, review link, chat tool, Slack click.
4. A request that names people is closed to everybody else, also to the owner, an administrator and somebody who has the link. The flag is a column, so a deleted account never opens the request to everyone.
5. Nothing that was not approved runs. An agent asked for changes comes back with a question or its result waits as one.
6. A choice or a form is never answered empty.
7. Secrets: the review link and the Slack key never appear in a list. Names of pages, boards and conversations only for readers who can open them.
8. A decision counts for the run of the step it was about. In a loop the next item asks for itself.
9. Behind a rejected approval step nothing runs, also not a step that waits for something else besides. Agents and Slack steps keep going on with the answer.
10. An approval step asks when nothing else runs any more, because a pause cuts off every branch beside it. Where nobody could give the run an answer (sub-workflow, error flow, notify and status branch, after an early response) it fails and says so.

## Data

Migration `177_approval_requests`:

- `hitl_requests`: `kind` (`approval`, `choice`, `form`), `question` JSON, `deciders_only` bool, `answer` JSON, `decided_by_user_id`, `decided_by_name`, `decided_in`, `decided_in_id`, `conversation_id`, `asked_at`, `remind_at`, `reminded_at`.
- `hitl_request_deciders (request_id, user_id)`, both cascade.
- Requests that ran out before the upgrade stay as they are: Cancel and deleting the workflow still close them, which only works on `pending`. The new job ends what ran out in the last seven days.

## Files

| File | Job |
|---|---|
| `services/review_question.py` | What is asked: options, fields, validation of an answer. Pure. |
| `services/review_deciders.py` | Who may see and answer: SQL clauses, looking up the people of a step. |
| `services/review_decisions.py` | Turns an action into what is stored, claims the request, records who and where. |
| `services/review_list.py` | The list and the count for one person. |
| `services/review_places.py` | Where a request is asked, by what the reader can open. |
| `services/review_deadlines.py` | Reminds, ends, tells Slack and the board chain, asks once more. |
| `services/agent_review_resume.py` | What an agent or LLM step reads after a decision; holds a new version that came as the final answer. |
| `services/review_notify.py` | Makes the notify branch ready to announce the next question. |
| `services/node_execution/review_people.py` | Looks up the people a step's "Who decides" names. |
| `services/node_execution/nodes/approval_node.py` | The approval step: reads its fields, asks, leaves the run waiting. |
| `services/approval_step.py` | What the answered step gives the flow, and which way the flow goes. |
| `services/approval_slack.py` | The step's question as a Slack message. |
| `services/review_revision.py` | Which AI step writes again after a change request, and what runs again with it. |
| `services/held_steps.py` | Steps that wait for their turn to ask. |
| `services/node_execution/review_pause.py` | How a step stops the run; also used by the Slack steps. |
| `services/hitl_service.py` | Keeps pausing and resuming; uses the modules above. |
| `api/hitl.py` | Routes: `approvals`, `approvals/count`, `approvals/{id}`, `approvals/{id}/ask-again`; `changes` and `answer`. |

## Tasks

- [x] **1. Record.** Migration, models, `review_question.py`, derive kind and question when a run pauses. Tests: old rows, Slack buttons, Slack form, agent.
- [x] **2. One way to decide.** `review_decisions.py` used by `api/hitl.py`, `ai_assistant.resolve_hitl_review_tool` and `slack_interactions.record_answer`; who and where; choices and forms from Heym; `accept` on a choice or form is refused with a plain message. Tests: race, validation, Slack output unchanged.
- [x] **3. Request changes for agents.** `changes` with a note; resume text; the blocked tool call is not approved; single review policy does not hide the new question; a final text without a question waits as one; the notify branch runs again. Tests with a scripted model.
- [x] **4. Who decides.** Emails on the step, looked up when it pauses; clauses; link, chat, Slack, inbox and widget counts. Security tests in `test_advisory_approval_deciders.py`.
- [x] **5. List and count.** `GET /api/hitl/approvals`, `/count`, `/{id}`; browser forms of the signed-in user; places asked in. A review widget takes several flows (`hitlSources`) and a layout (`hitlLayout`); a named person sees the widget on a page shared with them. Security tests in `test_advisory_approval_list.py`.
- [x] **6. Deadlines.** The scheduler reminds (Slack thread, notify branch once more) and ends requests: `expired`, the run `cancelled` with the reason, the board card released, the Slack buttons gone. "Ask again" lets the run wait as long as the first time, except a board card's. Tests in `test_review_deadlines.py`.
- [x] **7. Approval step.** Handler, registry, placement; the ways out `output`, `rejected` and `hitl`; changes go back to the AI step before it and everything behind that step runs again; the question in Slack; DSL prompt and credential catalog. Two faults of the resume go with it: the error branch of a Slack step ran after an approval, and an agent with a tool step did not run for the next item of a loop. Tests in `test_approval_step.py`, `test_approval_step_changes.py`, `test_approval_step_slack.py`.
- [x] **8. Heym interface.** Carousel, review page, run history labels, node on the canvas and its form, "Who decides" on the agent, docs, release tour.
- [x] **9. Checks.** `ruff`, touched tests, one full backend run, frontend lint, types, unit tests, the approval specs in a browser.
