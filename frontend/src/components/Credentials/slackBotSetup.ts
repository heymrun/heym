/**
 * Bot scopes for every Slack node operation, every Slack Trigger event, and the Web API calls workflows
 * make with the bot token, in the order Slack lists them.
 */
export const SLACK_BOT_SCOPES: readonly string[] = [
  "app_mentions:read",
  "channels:history",
  "channels:join",
  "channels:manage",
  "channels:read",
  "chat:write",
  "chat:write.customize",
  "chat:write.public",
  "emoji:read",
  "files:read",
  "files:write",
  "groups:history",
  "groups:read",
  "im:history",
  "im:read",
  "im:write",
  "incoming-webhook",
  "mpim:history",
  "mpim:read",
  "reactions:read",
  "reactions:write",
  "team:read",
  "users:read",
  "users:read.email",
  "users:write",
];

/**
 * Events the Slack Trigger listens to: mentions, messages in channels, private channels, DMs and group DMs,
 * reactions, and changes to the workspace's emoji. Each needs its scope in SLACK_BOT_SCOPES.
 */
export const SLACK_BOT_EVENTS: readonly string[] = [
  "app_mention",
  "emoji_changed",
  "message.channels",
  "message.groups",
  "message.im",
  "message.mpim",
  "reaction_added",
  "reaction_removed",
];

function credentialUrl(publicBaseUrl: string, credentialId: string, part: string): string {
  const base = publicBaseUrl.trim().replace(/\/+$/, "");
  if (!base || !credentialId) return "";
  return `${base}/api/slack/${part}/${credentialId}`;
}

/** Where Slack posts clicks and modal submissions for one Slack Bot credential. */
export function slackInteractivityUrl(publicBaseUrl: string, credentialId: string): string {
  return credentialUrl(publicBaseUrl, credentialId, "interactions");
}

/** Where Slack posts the app's events; every Slack Trigger on the credential hears them. */
export function slackEventsUrl(publicBaseUrl: string, credentialId: string): string {
  return credentialUrl(publicBaseUrl, credentialId, "events");
}

/**
 * A Slack app manifest with every scope, a Messages tab people can write to, and the
 * interactivity and events URLs once the credential is saved.
 */
export function slackAppManifest(interactivityUrl: string, eventsUrl = ""): string {
  const settings: Record<string, unknown> = {
    org_deploy_enabled: false,
    socket_mode_enabled: false,
    token_rotation_enabled: false,
  };
  if (interactivityUrl) {
    settings.interactivity = { is_enabled: true, request_url: interactivityUrl };
  }
  if (eventsUrl) {
    settings.event_subscriptions = { request_url: eventsUrl, bot_events: SLACK_BOT_EVENTS };
  }
  return JSON.stringify(
    {
      display_information: { name: "Heym", description: "Heym workflows in Slack", background_color: "#1a131a" },
      features: {
        app_home: { home_tab_enabled: false, messages_tab_enabled: true, messages_tab_read_only_enabled: false },
        bot_user: { display_name: "Heym", always_online: true },
      },
      oauth_config: { scopes: { bot: SLACK_BOT_SCOPES } },
      settings,
    },
    null,
    2,
  );
}
