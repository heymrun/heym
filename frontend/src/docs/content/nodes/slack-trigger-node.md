# Slack Trigger

The **Slack Trigger** node is a zero-input entry point that receives Slack Events API webhooks and starts a workflow automatically. It handles Slack's URL verification challenge and verifies request signatures with a signing secret.

## Overview

| Property | Value |
|----------|-------|
| Inputs | 0 |
| Outputs | 1 |
| Output | `$nodeLabel.event`, `$nodeLabel.headers` |

## Parameters

| Parameter | Type | Description |
|-----------|------|-------------|
| `credentialId` | UUID | `slack_trigger` credential, or a `slack_bot` credential with a signing secret |
| `slackEventScope` | string | What starts a run: `all` (default, every event), `messages` (a person's message in a channel or DM), `directMessages` (DMs to the bot), `mentions` (the bot is mentioned), `channel` (messages in one channel), `reactions` (someone adds a reaction to a message) |
| `slackEventChannel` | string | Channel ID for the `channel` scope, e.g. `C0123ABCD` |
| `slackMentionChannels` | string | **Channels** for the `mentions` scope: comma separated channel IDs or names, e.g. `C0123ABCD, #support`. A mention in any other channel starts nothing. Empty means every channel the bot is in. |
| `slackEventFilesOnly` | boolean | **Only messages with files**: a run starts only when the message carries files. Follow the trigger with a [Slack](./slack-node.md) node's **Download files** to save them to Heym Drive. |

## One Slack app, many workflows

A Slack app has a single Event Subscriptions Request URL. Use the credential's events URL, `<Heym URL>/api/slack/events/<credential id>`, shown in the node panel and in the Slack Bot credential dialog. Every Slack Trigger that uses the credential hears the app's events, and each starts only for its own scope: one workflow can answer DMs while another watches `#support`. The node's own webhook URL still works when only that workflow should hear the app.

## Mentions in chosen channels

With **Mentions of the bot**, fill in **Channels** to limit where a mention starts a run. With a Slack Bot credential, **Add a channel** lists the workspace's channels and adds the one you pick by its ID; you can also type IDs or names, separated by commas.

An ID keeps working when somebody renames the channel. A name is compared with the channel's current name, which Heym asks Slack for with the bot token (`channels:read`, and `groups:read` for private channels). A Slack Trigger credential has no bot token, so use IDs with it. When a name cannot be looked up, the mention starts nothing.

Slack sends mentions only from channels the bot is in, so invite it to each channel first.

## Every message in a channel

To hear everything people write, set **Start on** to **Messages in channels and DMs**, or to **Messages in one channel**. The app needs one bot event and one scope for each kind of conversation:

| Conversation | Bot event | Scope |
|--------------|-----------|-------|
| Public channel | `message.channels` | `channels:history` |
| Private channel | `message.groups` | `groups:history` |
| DM with the bot | `message.im` | `im:history` |
| Group DM | `message.mpim` | `mpim:history` |

The manifest from a Slack Bot credential sets all of them. Slack sends messages only from conversations the bot is in, so invite it to each channel (`/invite @Heym`).

**Every event the app receives** starts on more than messages: on reactions and emoji changes too, and twice for a mention, once as a message and once as a mention.

## Reactions

With **Reactions added to messages**, a run starts when someone adds a reaction. The event has no text. It carries the emoji name in `$nodeLabel.event.reaction`, and the message in `$nodeLabel.event.item.channel` and `$nodeLabel.event.item.ts`, which a [Slack](./slack-node.md) node's **Reply in thread** takes as channel and thread. Add a [Condition](./condition-node.md) node on the emoji name to act on one emoji only.

The app needs the `reaction_added` bot event and the `reactions:read` scope. The manifest sets both. It also subscribes to `reaction_removed` and `emoji_changed`, which start a run only with **Every event the app receives**.

## Direct messages

To start on DMs, the app needs the `im:history` scope, the `message.im` bot event, and its **Messages Tab** turned on with "Allow users to send Slash commands and messages from the messages tab". The manifest from a Slack Bot credential sets all three. A DM arrives with `$nodeLabel.event.channel_type` set to `im`, and a reply to `$nodeLabel.event.channel` answers in the same DM.

## Setup Guide

### 1. Create a `slack_trigger` Credential

1. Go to **Settings → Credentials → New Credential**
2. Select type **Slack Trigger (Signing Secret)**
3. Paste the **Signing Secret** from your Slack App:
   - In Slack: **App settings → Basic Information → App Credentials → Signing Secret**
4. Save the credential

### 2. Add the Node to Your Workflow

1. Open the workflow canvas
2. Drag **Slack Trigger** from the node panel onto the canvas
3. Click the node to open the Properties panel
4. Select your `slack_trigger` credential
5. Copy the **Webhook URL** shown in the panel

### 3. Configure Your Slack App

1. In your Slack App settings go to **Event Subscriptions**
2. Toggle **Enable Events** on
3. Paste the Webhook URL into the **Request URL** field
4. Slack sends a URL verification challenge — Heym responds automatically within milliseconds
5. The field turns green: ✓ Verified
6. Subscribe to the **Bot Events** you need: `app_mention`, `message.channels`, `message.groups`, `message.im`, `message.mpim`, `reaction_added`, `reaction_removed`, `emoji_changed`
7. Save your changes and reinstall the app to your workspace if prompted

## Output Fields

After the node triggers, downstream nodes can access:

| Expression | Description |
|------------|-------------|
| `$nodeLabel.event` | Full Slack event object |
| `$nodeLabel.event.type` | Event type (e.g. `"message"`, `"reaction_added"`) |
| `$nodeLabel.event.text` | Message text (when applicable) |
| `$nodeLabel.event.user` | Slack user ID who triggered the event |
| `$nodeLabel.event.channel` | Channel ID |
| `$nodeLabel.event.ts` | Event timestamp |
| `$nodeLabel.event.files` | Files shared with the message, when it has any |
| `$nodeLabel.event.reaction` | Emoji name of a reaction, e.g. `eyes` |
| `$nodeLabel.event.item` | The message a reaction is on, with its `channel` and `ts` |
| `$nodeLabel.headers` | Sanitized HTTP headers from Slack |

## Example Workflow

**Slack message → LLM reply → Slack send:**

```
slackTrigger → llm → slack
```

- **slackTrigger** label: `slackEvent`
- **LLM** user message: `"Reply to this Slack message: $slackEvent.event.text"`
- **Slack** message: `$llm.text`

## Security

- Requests are verified using **HMAC-SHA256** with your signing secret
- Timestamps older than **5 minutes** are rejected (replay attack prevention)
- Slack's legacy verification `token` in the event body is replaced with `[redacted]` before the run starts, so it never reaches run history or downstream nodes. Heym verifies requests with the signing secret only.
- Sensitive headers (`x-slack-signature`, `authorization`, etc.) are stripped before they reach downstream nodes
- A credential with a signing secret (`slack_trigger` or `slack_bot`) is required; incoming Slack events are rejected without one
- The node's own webhook URL still starts the workflow while the trigger is [paused](../reference/triggers.md#pausing-a-trigger). The credential's events URL does not.

## Notes

- Heym responds with `200 OK` immediately and runs the workflow in the background — this satisfies Slack's 3-second response requirement
- The webhook URL is derived from the node ID and never changes, even after workflow renames
- Only one `slackTrigger` node per workflow is needed; use **Switch** or **Condition** nodes downstream to route different event types
