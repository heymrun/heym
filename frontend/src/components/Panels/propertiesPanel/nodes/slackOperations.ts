import type { OperationOptionGroup } from "../operationOptions";

export type SlackFieldKey =
  | "slackChannel"
  | "slackUser"
  | "slackThreadTs"
  | "slackMessageTs"
  | "message"
  | "slackFormTitle"
  | "slackSubmitLabel"
  | "slackOutcomeTitle"
  | "slackEmoji"
  | "slackLimit"
  | "slackAllowedUsers"
  | "slackFile"
  | "slackUploadFile"
  | "slackSenderName"
  | "slackSenderIcon";

/** One expression field of a Slack operation, in the order the panel shows it. */
export interface SlackFieldSpec {
  key: SlackFieldKey;
  label: string;
  placeholder: string;
  hint?: string;
  rows?: number;
}

export const SLACK_DEFAULT_OPERATION = "sendMessage";
export const SLACK_WAITING_OPERATIONS: ReadonlySet<string> = new Set([
  "requestApproval",
  "sendButtons",
  "sendForm",
]);

/** Operations that post an ordinary message, which can carry another name and logo. */
export const SLACK_SEND_AS_OPERATIONS: ReadonlySet<string> = new Set([
  "sendMessage",
  "sendDirectMessage",
  "replyInThread",
  "postOutcome",
]);

export const slackOperationGroups: OperationOptionGroup[] = [
  {
    label: "Messages",
    options: [
      { value: "sendMessage", label: "Send channel message" },
      { value: "sendDirectMessage", label: "Send DM" },
      { value: "replyInThread", label: "Reply in thread" },
      { value: "updateMessage", label: "Update message" },
      { value: "postOutcome", label: "Post final outcome" },
    ],
  },
  {
    label: "Ask people (the run waits for the answer)",
    options: [
      { value: "requestApproval", label: "Request approval" },
      { value: "sendButtons", label: "Send message with buttons" },
      { value: "sendForm", label: "Send form" },
    ],
  },
  {
    label: "Files",
    options: [
      { value: "downloadFile", label: "Download files" },
      { value: "sendFile", label: "Send files" },
    ],
  },
  {
    label: "More",
    options: [
      { value: "addReaction", label: "Add reaction" },
      { value: "deleteMessage", label: "Delete message" },
      { value: "getMessages", label: "Read messages" },
      { value: "findUser", label: "Find person" },
    ],
  },
];

export const slackOutcomeOptions = [
  { value: "success", label: "Success" },
  { value: "failure", label: "Failure" },
  { value: "warning", label: "Warning" },
  { value: "info", label: "Info" },
];

const CHANNEL: SlackFieldSpec = {
  key: "slackChannel",
  label: "Channel or person",
  placeholder: "#general, C0123…, U0123… or name@company.com",
  hint: "A person's id or email posts in their direct messages.",
};
const USER: SlackFieldSpec = {
  key: "slackUser",
  label: "Person",
  placeholder: "U0123… or name@company.com",
};
const THREAD: SlackFieldSpec = {
  key: "slackThreadTs",
  label: "Thread",
  placeholder: "$announce.threadTs",
  hint: "Optional. The threadTs of an earlier Slack step keeps the conversation in one thread.",
};
const MESSAGE_TS: SlackFieldSpec = {
  key: "slackMessageTs",
  label: "Message",
  placeholder: "$announce.ts",
  hint: "The ts of the message an earlier Slack step posted.",
};
const MESSAGE: SlackFieldSpec = {
  key: "message",
  label: "Message",
  placeholder: "$input.text",
  hint: "Slack formatting works: *bold*, _italic_, <@U0123>, links.",
  rows: 3,
};
const ALLOWED: SlackFieldSpec = {
  key: "slackAllowedUsers",
  label: "Who can answer",
  placeholder: "Anyone in the channel",
  hint: "Optional. Comma separated user ids or emails.",
};

/** What "Send as" opens; a field left empty keeps the app's own. */
export const SLACK_SENDER_FIELDS: readonly SlackFieldSpec[] = [
  {
    key: "slackSenderName",
    label: "Name (optional)",
    placeholder: "Support Desk",
  },
  {
    key: "slackSenderIcon",
    label: "Logo (optional)",
    placeholder: "https://example.com/logo.png or :robot_face:",
    hint: "A public image address or an emoji.",
  },
];

/** The expression fields an operation needs, in panel order. */
export function slackFieldsFor(operation: string): SlackFieldSpec[] {
  switch (operation) {
    case "sendDirectMessage":
      return [USER, MESSAGE];
    case "replyInThread":
      return [CHANNEL, { ...THREAD, hint: "The threadTs of the message to reply to." }, MESSAGE];
    case "updateMessage":
      return [CHANNEL, MESSAGE_TS, { ...MESSAGE, label: "New text" }];
    case "postOutcome":
      return [
        CHANNEL,
        THREAD,
        { key: "slackOutcomeTitle", label: "Title", placeholder: "Refund approved" },
        { ...MESSAGE, label: "Details" },
      ];
    case "requestApproval":
      return [CHANNEL, THREAD, { ...MESSAGE, label: "What needs approval" }, ALLOWED];
    case "sendButtons":
      return [CHANNEL, THREAD, MESSAGE, ALLOWED];
    case "sendForm":
      return [
        CHANNEL,
        THREAD,
        MESSAGE,
        { key: "slackFormTitle", label: "Form title", placeholder: "Incident details" },
        { key: "slackSubmitLabel", label: "Submit button", placeholder: "Submit" },
        ALLOWED,
      ];
    case "addReaction":
      return [
        CHANNEL,
        MESSAGE_TS,
        { key: "slackEmoji", label: "Emoji", placeholder: "white_check_mark" },
      ];
    case "deleteMessage":
      return [CHANNEL, MESSAGE_TS];
    case "getMessages":
      return [
        CHANNEL,
        { ...THREAD, hint: "Optional. Reads the thread's replies instead of the channel." },
        { key: "slackLimit", label: "How many", placeholder: "20" },
      ];
    case "findUser":
      return [USER];
    case "downloadFile":
      return [
        {
          key: "slackFile",
          label: "Message or files",
          placeholder: "$slackEvent.event",
          hint: "A Slack message brings all its files and its text. A message or file link, a file id (F0123…) or a list of files works too. Files are saved to Heym Drive.",
        },
      ];
    case "sendFile":
      return [
        CHANNEL,
        THREAD,
        {
          key: "slackUploadFile",
          label: "Files",
          placeholder: "$files.file_ids",
          hint: "The run's Drive files: from Download files, a Drive node's Get ($drive.id), a Converter or Code node. An id, a file from an earlier step, or a list.",
        },
        { ...MESSAGE, label: "Message", hint: "Optional. Shown with the files." },
      ];
    default:
      return [CHANNEL, THREAD, MESSAGE];
  }
}

/** Where Slack sends clicks for a credential, on this Heym. */
export function slackInteractionsPath(credentialId: string): string {
  return `/api/slack/interactions/${credentialId}`;
}
