import { describe, expect, it } from "vitest";

import {
  formatMessageTime,
  formatMessageTimeTitle,
  formatReplyDuration,
  replyStartedAt,
  withServerTimes,
} from "./messageTime";

// ICU separates "PM" with a narrow no-break space; compare with plain spaces.
function plain(text: string): string {
  return text.replace(/\s/g, " ");
}

const ISTANBUL = { now: new Date("2026-11-29T15:00:00Z"), timeZone: "Europe/Istanbul" };

describe("formatMessageTime", () => {
  it("shows only the time for a message from today", () => {
    expect(formatMessageTime("2026-11-29T11:32:00Z", { ...ISTANBUL, locale: "tr-TR" })).toBe("14:32");
    expect(plain(formatMessageTime("2026-11-29T11:32:00Z", { ...ISTANBUL, locale: "en-US" }))).toBe(
      "2:32 PM",
    );
  });

  it("decides the day in the viewer's time zone, not in UTC", () => {
    // 21:30 UTC on the 28th is 00:30 on the 29th in Istanbul.
    expect(formatMessageTime("2026-11-28T21:30:00Z", { ...ISTANBUL, locale: "tr-TR" })).toBe("00:30");
    expect(
      plain(formatMessageTime("2026-11-28T21:30:00Z", { ...ISTANBUL, locale: "en-US", timeZone: "UTC" })),
    ).toBe("Yesterday 9:30 PM");
  });

  it("names yesterday in the viewer's language", () => {
    expect(formatMessageTime("2026-11-28T20:05:00Z", { ...ISTANBUL, locale: "tr-TR" })).toBe("Dün 23:05");
    expect(plain(formatMessageTime("2026-11-28T20:05:00Z", { ...ISTANBUL, locale: "en-US" }))).toBe(
      "Yesterday 11:05 PM",
    );
  });

  it("counts yesterday by calendar day across a daylight saving change", () => {
    // New York moved its clocks forward on 2026-03-08; 00:30 on the 9th is under 24h later.
    const options = { now: new Date("2026-03-09T04:30:00Z"), timeZone: "America/New_York", locale: "en-US" };
    expect(plain(formatMessageTime("2026-03-08T05:15:00Z", options))).toBe("Yesterday 12:15 AM");
  });

  it("shows the day and time for an earlier day this year", () => {
    expect(formatMessageTime("2026-11-27T15:05:00Z", { ...ISTANBUL, locale: "tr-TR" })).toBe("27 Kas 18:05");
    expect(plain(formatMessageTime("2026-11-27T15:05:00Z", { ...ISTANBUL, locale: "en-US" }))).toBe(
      "Nov 27 6:05 PM",
    );
  });

  it("adds the year for a message from another year", () => {
    expect(formatMessageTime("2025-11-27T15:05:00Z", { ...ISTANBUL, locale: "tr-TR" })).toBe(
      "27 Kas 2025 18:05",
    );
    expect(plain(formatMessageTime("2025-11-27T15:05:00Z", { ...ISTANBUL, locale: "en-US" }))).toBe(
      "Nov 27, 2025 6:05 PM",
    );
  });

  it("shows nothing for a missing or invalid time", () => {
    expect(formatMessageTime("", ISTANBUL)).toBe("");
    expect(formatMessageTime("not a date", ISTANBUL)).toBe("");
  });
});

describe("formatMessageTimeTitle", () => {
  it("spells out the date with seconds and the time zone", () => {
    const title = plain(formatMessageTimeTitle("2026-11-29T11:32:07Z", { ...ISTANBUL, locale: "en-US" }));
    expect(title).toContain("Sunday");
    expect(title).toContain("November 29, 2026");
    expect(title).toContain("2:32:07 PM");
    expect(title).toContain("GMT+3");
  });

  it("is empty for an invalid time", () => {
    expect(formatMessageTimeTitle("nope", ISTANBUL)).toBe("");
  });
});

describe("formatReplyDuration", () => {
  const sent = "2026-11-29T11:32:00.000Z";

  it("rounds down to whole seconds under a minute", () => {
    expect(formatReplyDuration(sent, "2026-11-29T11:32:48.000Z")).toBe("48s");
    expect(formatReplyDuration(sent, "2026-11-29T11:32:59.900Z")).toBe("59s");
  });

  it("shows nothing under a second, where replies saved before the fix sit (their question's time)", () => {
    expect(formatReplyDuration(sent, sent)).toBeNull();
    expect(formatReplyDuration(sent, "2026-11-29T11:32:00.023Z")).toBeNull();
    expect(formatReplyDuration(sent, "2026-11-29T11:32:00.999Z")).toBeNull();
    expect(formatReplyDuration(sent, "2026-11-29T11:32:01.000Z")).toBe("1s");
  });

  it("shows minutes with padded seconds, and hours with padded minutes", () => {
    expect(formatReplyDuration(sent, "2026-11-29T11:34:05.000Z")).toBe("2m 05s");
    expect(formatReplyDuration(sent, "2026-11-29T12:35:10.000Z")).toBe("1h 03m");
  });

  it("shows nothing for a negative, day-long or invalid gap", () => {
    expect(formatReplyDuration(sent, "2026-11-29T11:31:59.000Z")).toBeNull();
    expect(formatReplyDuration(sent, "2026-11-30T11:32:00.000Z")).toBeNull();
    expect(formatReplyDuration("bad", sent)).toBeNull();
  });
});

describe("replyStartedAt", () => {
  const question = { role: "user", created_at: "2026-11-29T11:32:00Z" };
  const answer = { role: "assistant", created_at: "2026-11-29T11:32:48Z" };

  it("is the question's time for a reply that follows it", () => {
    expect(replyStartedAt([question, answer], 1)).toBe(question.created_at);
  });

  it("is the regenerate's own start for a regenerated version, not the question's time", () => {
    const regenerated = { ...answer, created_at: "2026-11-29T11:36:30Z", reply_started_at: "2026-11-29T11:35:00Z" };

    expect(replyStartedAt([question, regenerated], 1)).toBe("2026-11-29T11:35:00Z");
    expect(formatReplyDuration(replyStartedAt([question, regenerated], 1) ?? "", regenerated.created_at)).toBe("1m 30s");
  });

  it("falls back to the question's time when a version has no start of its own", () => {
    expect(replyStartedAt([question, { ...answer, reply_started_at: null }], 1)).toBe(question.created_at);
  });

  it("is null for a user message or a reply without a question right before it", () => {
    expect(replyStartedAt([question, answer], 0)).toBeNull();
    expect(replyStartedAt([answer], 0)).toBeNull();
    expect(replyStartedAt([question, answer, answer], 2)).toBeNull();
  });
});

describe("withServerTimes", () => {
  const question = { id: "q1", role: "user", created_at: "2026-11-23T18:20:20.539Z" };
  // A reply the browser added live with its own clock, kept in the local chat cache.
  const cachedReply = {
    id: "a1",
    role: "assistant",
    created_at: "2026-11-23T18:20:30.400Z",
    workflowPreview: { id: "wf" },
  };
  const savedReply = { id: "a1", role: "assistant", created_at: "2026-11-23T18:20:30.568Z" };

  it("takes the saved time for a message the server has, keeping the local fields", () => {
    const merged = withServerTimes([question, cachedReply], [question, savedReply]);

    expect(merged[1]).toEqual({ ...cachedReply, created_at: savedReply.created_at });
  });

  it("keeps a message the server does not have yet, and unchanged messages as they are", () => {
    const merged = withServerTimes([question, cachedReply], [question]);

    expect(merged[0]).toBe(question);
    expect(merged[1]).toBe(cachedReply);
  });
});
