import type { Message } from "@/types/chat";

/** Whether the reply at `index` can be answered again: the latest message, a reply to a question. */
export function canRegenerate(messages: readonly Message[], index: number): boolean {
  const message = messages[index];
  if (!message || message.role !== "assistant" || index !== messages.length - 1) return false;
  return messages.slice(0, index).some((earlier) => earlier.role === "user");
}

/** Whether the reply at `index` shows a version switcher: the latest reply, with versions. */
export function canSwitchVersions(messages: readonly Message[], index: number): boolean {
  const message = messages[index];
  return Boolean(
    message &&
      message.role === "assistant" &&
      index === messages.length - 1 &&
      (message.version_count ?? 0) > 1,
  );
}

/**
 * The local thread after a reload: a reply whose shown version changed on the server, as after
 * a stopped regenerate or a switch in another tab, takes the server's copy.
 */
export function withServerVersions<T extends Message>(local: readonly T[], server: readonly Message[]): T[] {
  const saved = new Map(server.map((message) => [message.id, message]));
  return local.map((message) => {
    const stored = saved.get(message.id);
    if (!stored || (stored.version ?? null) === (message.version ?? null)) return message;
    // Fields only the stream carried belong to the version that streamed, not to this one.
    return stored as T;
  });
}
