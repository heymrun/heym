# Codex Node

The **Codex** node runs the OpenAI Codex CLI in an isolated Heym workspace against a GitHub repository. It is designed for coding tasks such as fixing tests, editing files, producing a patch, or opening a draft pull request.

## Overview

| Property | Value |
|----------|-------|
| Inputs | 1 |
| Outputs | 1, plus `question` |
| Credential | Codex access token + GitHub |
| Output | `$nodeLabel.summary`, `$nodeLabel.diff`, `$nodeLabel.changedFiles`, `$nodeLabel.pullRequestUrl` |

## Authentication

The **OpenAI Codex** credential supports two authentication modes:

| Mode | Description |
|------|-------------|
| **Sign in with ChatGPT** (recommended) | Sign-in that uses your ChatGPT Plus/Pro subscription, so runs do **not** incur per-token API costs. See [Signing in with ChatGPT](#signing-in-with-chatgpt). Heym stores the resulting token bundle and refreshes it automatically as it expires. |
| **Access token** | Paste a ChatGPT/Codex `access_token` used only by the local Codex runner. |

### Signing in with ChatGPT

1. In the credential dialog, choose **Sign in with ChatGPT** and click the button of the same name.
2. Heym shows a short code and copies it for you.
3. Click **Open the OpenAI page**, sign in to ChatGPT, and enter the code.
4. Approve the request. Heym notices on its own, closes the OpenAI window, and shows **Connected to ChatGPT**. Click **Create** to save the credential.

The code is valid for 15 minutes. Nothing is pasted back into Heym.

This uses OpenAI's device code sign-in, the same one as `codex login --device-auth`. If OpenAI says device code sign-in is off, turn it on in ChatGPT under **Settings → Security**. On a ChatGPT workspace account an admin has to allow it.

If you cannot turn it on, click **paste a redirect URL instead**. Heym then opens the OpenAI sign-in in a new tab. After you authorize, copy the `localhost:1455` address your browser lands on (the page itself may fail to load) and paste it into Heym.

API keys are not accepted for the Codex credential. The node does not submit cloud Codex tasks; it clones the repository inside the Heym runtime, writes the ChatGPT token bundle to an isolated `auth.json` (or passes `CODEX_ACCESS_TOKEN`) only to the Codex process, and keeps the token out of `$credentials`.

The node also requires a **GitHub** credential for cloning private repositories, pushing the working branch, and creating draft pull requests.

In Docker deployments, Heym runs Codex inside a sibling container from the same Heym image (not a separate GHCR image). That container mounts only this run's workspace and its `.codex-home` directory, never other runs, and lets Codex's own bubblewrap sandbox create namespaces and a fresh `/proc`. The runner adds `SYS_ADMIN`, unconfined seccomp and AppArmor, and `systempaths=unconfined` (Docker Engine 25+). Without the last flag, every command fails before launch with `bwrap: Can't mount proc on /newroot/proc: Operation not permitted`.

On [Kubernetes](../getting-started/kubernetes.md), each Codex run is a restricted pod that mounts the same two directories. Bubblewrap cannot run there, so Codex runs with `danger-full-access` and the pod is the sandbox.

On both backends the clone's `.git` directory is mounted read-only, so Codex can change the working tree but not the repository's configuration or hooks. The git commands Heym runs on the host afterwards also skip hooks, `core.fsmonitor` and external diff tools, and run without the backend's secrets in their environment. Each clone, pull and push gets the GitHub token from a credential helper in that command's own environment, so the token never lands in the clone's `.git/config` and never reaches the sandbox.

OpenAI references:

- [Codex authentication](https://developers.openai.com/codex/auth)
- [Codex access tokens](https://developers.openai.com/codex/enterprise/access-tokens)
- [Codex models](https://learn.chatgpt.com/docs/models?surface=cli)
- [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive)
- [Codex pricing](https://developers.openai.com/codex/pricing)

## Fields

| Field | Description |
|-------|-------------|
| Codex Credential | OpenAI Codex credential (ChatGPT sign-in or `access_token`) |
| GitHub Credential | GitHub PAT credential used for repository access |
| Repository URL | HTTPS GitHub repository URL |
| Base Branch | Branch to clone before Codex runs, default `main` |
| Model | Optional Codex model (editable dropdown, e.g. `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-5.6-luna`); empty uses Codex's default |
| Reasoning Effort | Codex reasoning depth: `low`, `medium`, `high`, `xhigh` (Extra High), `max`, or `ultra` (default `medium`) |
| Task Prompt | Coding task for Codex; supports expressions such as `$input.text` |
| Publish Mode | How changes are delivered (see table below) |
| Branch Name | Working branch for PR/commit modes, default `codex/$executionId` |
| Timeout | Maximum Codex execution time in seconds |

## Publish Modes

| Mode | What it does |
|------|--------------|
| `diff_only` | Edits files locally and returns the patch and changed files. Nothing is pushed. |
| `draft_pr` | Commits to the branch, pushes it, and opens a draft pull request. |
| `open_pr` | Commits to the branch, pushes it, and opens a review-ready (non-draft) pull request. |
| `commit_push` | Commits to the branch and pushes it, without opening a pull request. |
| `direct_commit` | Commits and pushes straight to the base branch (no separate branch or PR). |
| `open_or_update_pr` | Updates the agent's existing open PR when one exists — even if the branch name differs, the runner finds it by author + base — otherwise opens a new one. Best for re-runs and "update the open PR" instructions. |
| `update_existing_pr` | Adds a commit to the existing branch/PR; opens one if none exists yet. |
| `patch_artifact` | Saves the diff as a downloadable file and returns `patchUrl`. Nothing is pushed. |

## Outputs

| Key | Description |
|-----|-------------|
| `status` | `completed` or `needs_input` |
| `summary` | Codex's summary |
| `validation` | Validation notes, tests, or checks reported by Codex |
| `diff` | Git patch when files changed |
| `changedFiles` | Changed file paths |
| `threadId` | Codex thread/session id when available |
| `branchName` | Working branch name |
| `pullRequestUrl` | PR URL in `draft_pr`, `open_pr`, `open_or_update_pr`, and `update_existing_pr` modes |
| `pushedBranch` | Branch that was pushed in commit/PR modes |
| `patchUrl` | Download link for the diff in `patch_artifact` mode |
| `usage` | Usage metadata reported by Codex CLI when available |

## UI screenshots on pull requests

For UI/frontend tasks, Codex should save PNG screenshots under a gitignored path such as `frontend/.e2e-artifacts/` (not in source). If frontend dependencies are missing, Codex may run `bun install` (or npm/pnpm install) and start a short-lived preview/`bun run dev` solely to capture the UI. Heym uploads those images to a single shared GitHub **prerelease** (`codex-pr-assets`) as assets named `<branch>-…`, then embeds them in the PR description **before the pull request is opened**, so a new PR is created already containing its screenshots (existing PRs are updated in place). Codex must also set a meaningful `pull_request_title` (never placeholders such as `Done.`).

Codex sometimes ends a turn mid-task ("…Now let me take a screenshot"), which would finalize the run before the screenshot is captured. To prevent that, the runner prompt requires capturing screenshots **before** the final result, and if the run still finishes with no publishable summary or with a UI change but no screenshot, Heym runs one more Codex pass in the same workspace to finish. If a UI change still has no screenshot afterwards, a visible note is added to the PR body so the gap is never silent.

## What gets published to GitHub

Your **Task Prompt** is private input, not PR content. Only two things are published: a `## Change Summary` describing what the code change does, and a `## Screenshots` section when screenshots were captured. The PR title is derived from the change summary alone.

The runner prompt states this policy, and Heym also enforces it after the run: before anything is committed or opened as a pull request, it strips prompt-echo sections (`## Task`, `## Prompt`, `## Instructions`, `## Original Request`, …) and any paragraph copied verbatim from the task prompt out of the summary, the PR body, and the commit message. Step narration such as `Both pass. Let me do a final review:` is also rejected as a PR title or commit subject.

## Follow-up Questions

If Codex needs missing requirements or a product decision, it returns `needs_input`. Heym pauses the execution and exposes a `question` output handle. Connect that handle to a notification branch, for example Slack or Send Email, to send the reviewer the public follow-up link.

When the reviewer answers, Heym resumes the same execution snapshot and Codex thread from the saved workspace metadata.

## As an agent tool

The Codex node can be attached to an **AI Agent** node's tool handle so the agent can delegate coding tasks. Configure the credential, GitHub credential, and repository on the node, then mark **Task Prompt** (and optionally **Repository URL**) with the agent-provided toggle so the agent supplies them at call time. When Codex runs as a tool, a `needs_input` result is returned inline to the agent instead of pausing the workflow, so the agent can refine the request and call Codex again.

## Example

```json
{
  "id": "codex-1",
  "type": "codex",
  "position": { "x": 420, "y": 120 },
  "data": {
    "label": "fix_pr",
    "credentialId": "codex-credential-uuid",
    "githubCredentialId": "github-credential-uuid",
    "repositoryUrl": "https://github.com/acme/app",
    "baseBranch": "main",
    "taskPrompt": "$input.text",
    "publishMode": "draft_pr",
    "branchName": "codex/$executionId",
    "timeoutSeconds": 3600
  }
}
```

## Related

- [GitHub Node](./github-node.md)
- [Agent Node](./agent-node.md)
- [Credentials](../reference/credentials.md)
- [Credentials Sharing](../reference/credentials-sharing.md)
- [Node Types](../reference/node-types.md)
