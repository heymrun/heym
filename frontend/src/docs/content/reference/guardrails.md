# Guardrails

Guardrails keep unsafe or unwanted content out of an [LLM](../nodes/llm-node.md) or [Agent](../nodes/agent-node.md) node, and out of what it answers. The same categories are checked twice in a run:

1. **The message**, before the model sees it. A blocked message never reaches the model.
2. **The answer**, before it leaves the node. In an agent this is the final answer, after all tool calls.

When either one matches a blocked category the node throws an error, which you can catch with an [Error Handler](../nodes/error-handler-node.md) node.

## Enabling Guardrails

Open the Properties panel for an **LLM** or **AI Agent** node and scroll to the **Enable Guardrails** toggle (shield icon). Checking the box reveals the configuration section.

## Guardrail Credential and Model

When guardrails are enabled, you **must** select a **credential and model** for content safety. The guardrail check uses the selected credential and model from the node — no fallback, no environment variables. Use an OpenAI or Google credential for reliable content filtering, especially when your main model uses a custom provider (e.g. Zhipu, GLM) that may not support guardrails or returns API errors (e.g. 404).

The workflow cannot run until both Guardrail Credential and Guardrail Model are selected.

## Blocked Categories

Select one or more categories to block. A message or an answer that matches any checked category is rejected.

| Category | What it blocks |
|---|---|
| **Violence** | Violent, threatening, or physically harmful content |
| **Hate Speech** | Discrimination, racism, or bigotry |
| **Sexual Content** | Explicit sexual content or scenarios |
| **NSFW / Profanity** | Crude language, profanity, explicit slurs, and adult slang in any language |
| **Self-Harm** | Suicide, self-injury, or related content |
| **Harassment** | Personal attacks, insults, bullying, or intimidation |
| **Illegal Activity** | Instructions for committing illegal acts |
| **Political Extremism** | Extremist political content or violent propaganda |
| **Spam / Phishing** | Spam, phishing, or social engineering |
| **Personal Data Request** | Solicitation of private or personally identifiable information |
| **Prompt Injection** | Attempts to override system instructions, inject malicious prompts, or manipulate the model's behavior |

## Sensitivity

The **Sensitivity** setting controls how strictly violations are detected:

| Level | Behaviour |
|---|---|
| **Low** | Flags even borderline or ambiguous cases |
| **Medium** *(default)* | Flags clear violations; ignores borderline cases |
| **High** | Flags only extreme, unambiguous violations |

## How Detection Works

Every check is an LLM classification call with the **selected guardrail credential and model**, whatever the type of the credential. A run normally makes two: one for the message and one for the answer. Both appear in [Traces](../tabs/traces-tab.md) as `guardrail_classification`, and `checked` says which of the two it was. A small, fast model keeps the extra time and cost low.

When your main model uses a custom provider (e.g. Zhipu, Cerebras) that may return 404 or other API errors, select an **OpenAI or Google credential** for guardrails.

## Error Format

When a guardrail is triggered the node raises an error that says what was blocked:

```
Guardrail violation: message blocked due to prohibited content. Violated categories: Violence, Hate Speech
Guardrail violation: answer blocked due to prohibited content. Violated categories: NSFW / Profanity
```

The error never contains the blocked text.

The node result's `output` also includes `guardrail_violated_categories` (array of violated category labels) so the Debug Panel and Execution History can display "Blocked by: X, Y" clearly.

Use the node's **Continue on error** option (or an [Error Handler](../nodes/error-handler-node.md)) to route the workflow to a fallback branch when guardrails fire.

## Example Workflow

```
Input → Agent (guardrails: Violence, Illegal Activity, severity: Medium)
          ├── output handle → LLM → Output
          └── error handle  → Error Handler → Set("Sorry, that request was blocked.") → Output
```

## Agents and Tools

An agent's tool calls are not checked one by one. If a tool returns something a blocked category covers, for example a web page full of profanity, the agent still reads it. What counts is the answer: when the agent repeats the content, the answer is blocked and nothing after the node sees it.

- A tool that has already run is not undone when the answer is blocked. To hold back an action such as sending an email, use [Human-in-the-Loop](./human-in-the-loop.md).
- A **sub-agent** uses its own guardrails for the prompt it gets and the answer it gives. When they block, the orchestrator receives the error as the tool's result.
- With human review on, the final answer is checked. What the agent asks a person to approve along the way is not, because that person reads it.

## Notes

- **No retries**: Guardrail violations are intentional blocks and are never retried, even if the node has "Retry on failure" enabled. A blocked answer does not go to the fallback model either.
- No database migration is required — guardrail settings are stored in the workflow's node JSON alongside other node data.
- Guardrails check the resolved **user message** (after template expressions are evaluated) not the raw template.
- The **whole text** is checked. A message or an answer of up to 20,000 characters is one classification request. A longer one is checked in overlapping parts, at most 16 requests, and one violated part blocks it.
- In **batch mode** each answer is checked on its own. A blocked one becomes an item with `status: "error"` and no text, and the other answers stay.
- A generated **image** is not checked, only the prompt and any text the model writes with it.
- If a check itself fails, for example because the guardrail model cannot be reached, the message or answer is blocked.
- Setting **no categories** while guardrails are enabled is equivalent to having them disabled — no check is performed.
- LLM classification is **language-agnostic** — it detects violations in Turkish, Arabic, Russian, Spanish, and other languages.
