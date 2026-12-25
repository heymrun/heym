import type { SlackChannel } from "@/types/slack";

const CHANNEL_ID = /^[CGD][A-Z0-9]{6,}$/;

/** The ids and names in a Slack Trigger's channel list, as the backend reads them. */
export function parseSlackChannels(raw: unknown): string[] {
  const items = Array.isArray(raw) ? raw : String(raw ?? "").split(/[,\s]+/);
  return items.map((item) => String(item ?? "").trim()).filter(Boolean);
}

export function isSlackChannelId(entry: string): boolean {
  return CHANNEL_ID.test(entry);
}

function matches(entry: string, channel: SlackChannel): boolean {
  return entry === channel.id || entry.replace(/^#+/, "").toLowerCase() === channel.name.toLowerCase();
}

/** The list with one more channel, by id, unless it is already there by id or name. */
export function addSlackChannel(raw: unknown, channel: SlackChannel): string {
  const entries = parseSlackChannels(raw);
  if (!entries.some((entry) => matches(entry, channel))) entries.push(channel.id);
  return entries.join(", ");
}

/** The workspace's channels in the list, and the entries that match none of them. */
export function readSlackChannels(
  raw: unknown,
  channels: SlackChannel[],
): { known: SlackChannel[]; unknown: string[] } {
  const known: SlackChannel[] = [];
  const unknown: string[] = [];
  for (const entry of parseSlackChannels(raw)) {
    const channel = channels.find((item) => matches(entry, item));
    if (!channel) unknown.push(entry);
    else if (!known.includes(channel)) known.push(channel);
  }
  return { known, unknown };
}
