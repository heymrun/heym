/**
 * The short time under a chat bubble, in the viewer's own time zone and language.
 * API-free: Heym Work renders it too (see ports/presentationalImports.test.ts).
 */

/** Only tests pass these; the app uses the browser's locale, time zone and clock. */
export interface MessageTimeOptions {
  now?: Date;
  locale?: string;
  timeZone?: string;
}

interface DatedMessage {
  role: string;
  created_at: string;
  /** A regenerated reply's own start; without it a reply started with the question. */
  reply_started_at?: string | null;
}

const DAY_MS = 24 * 60 * 60 * 1000;

function parse(iso: string): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** The calendar day in `timeZone` as a day count, so day differences ignore clock changes. */
function dayNumber(date: Date, timeZone: string | undefined): { day: number; year: number } {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "numeric",
    day: "numeric",
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes): number =>
    Number(parts.find((entry) => entry.type === type)?.value);
  const year = part("year");
  return { day: Date.UTC(year, part("month") - 1, part("day")) / DAY_MS, year };
}

function capitalize(text: string, locale: string | undefined): string {
  return text.charAt(0).toLocaleUpperCase(locale) + text.slice(1);
}

/** `14:32` today, `Yesterday 14:32`, `Nov 27 14:32`, or with the year; `""` when invalid. */
export function formatMessageTime(iso: string, options: MessageTimeOptions = {}): string {
  const date = parse(iso);
  if (!date) return "";
  const { locale, timeZone } = options;
  // The locale's own short time: `14:32` and `00:30` in Turkish, `2:32 PM` in US English.
  const time = new Intl.DateTimeFormat(locale, { timeStyle: "short", timeZone }).format(date);
  const sent = dayNumber(date, timeZone);
  const today = dayNumber(options.now ?? new Date(), timeZone);
  const daysAgo = today.day - sent.day;
  if (daysAgo === 0) return time;
  if (daysAgo === 1) {
    const yesterday = new Intl.RelativeTimeFormat(locale, { numeric: "auto" }).format(-1, "day");
    return `${capitalize(yesterday, locale)} ${time}`;
  }
  const day = new Intl.DateTimeFormat(locale, {
    month: "short",
    day: "numeric",
    ...(sent.year === today.year ? {} : { year: "numeric" }),
    timeZone,
  }).format(date);
  return `${day} ${time}`;
}

/** The full date with seconds and time zone, for the time's tooltip. */
export function formatMessageTimeTitle(iso: string, options: MessageTimeOptions = {}): string {
  const date = parse(iso);
  if (!date) return "";
  return new Intl.DateTimeFormat(options.locale, {
    dateStyle: "full",
    timeStyle: "long",
    timeZone: options.timeZone,
  }).format(date);
}

/**
 * How long a reply took: `48s`, `2m 05s`, `1h 03m`; null under a second or from a day on.
 * Replies saved before Heym stamped them at save time carry their question's time, a few
 * milliseconds after it; no model answers within a second, so no duration beats a false `<1s`.
 */
export function formatReplyDuration(fromIso: string, toIso: string): string | null {
  const from = parse(fromIso);
  const to = parse(toIso);
  if (!from || !to) return null;
  const ms = to.getTime() - from.getTime();
  if (ms < 1000 || ms >= DAY_MS) return null;
  const seconds = Math.floor(ms / 1000);
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  const pad = (value: number): string => String(value).padStart(2, "0");
  if (minutes < 60) return `${minutes}m ${pad(seconds % 60)}s`;
  return `${Math.floor(minutes / 60)}h ${pad(minutes % 60)}m`;
}

/**
 * When a reply that directly follows a user message started, else null: the question's time, or
 * the regenerate's own start for a regenerated version, so Regenerate does not count the time
 * of the answers before it.
 */
export function replyStartedAt(messages: readonly DatedMessage[], index: number): string | null {
  const message = messages[index];
  const previous = index > 0 ? messages[index - 1] : undefined;
  if (message?.role !== "assistant" || previous?.role !== "user") return null;
  return message.reply_started_at || previous.created_at;
}

/**
 * The local messages with the server's `created_at` where the server has them. The chat cache
 * keeps a reply the browser added live, stamped with the browser clock; the saved time is the
 * one every view (Heym Work too) shows. Other local fields, such as a workflow preview, stay.
 */
export function withServerTimes<T extends { id: string; created_at: string }>(
  local: readonly T[],
  server: readonly { id: string; created_at: string }[],
): T[] {
  const saved = new Map(server.map((message) => [message.id, message.created_at]));
  return local.map((message) => {
    const createdAt = saved.get(message.id);
    return createdAt && createdAt !== message.created_at ? { ...message, created_at: createdAt } : message;
  });
}
