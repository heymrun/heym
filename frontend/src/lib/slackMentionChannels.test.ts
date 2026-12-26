import { describe, expect, it } from "vitest";

import { addSlackChannel, isSlackChannelId, parseSlackChannels, readSlackChannels } from "@/lib/slackMentionChannels";
import type { SlackChannel } from "@/types/slack";

function channel(id: string, name: string): SlackChannel {
  return { id, name, is_private: false, is_member: true };
}

const SUPPORT = channel("C0SUPPORT1", "support");
const SALES = channel("C0SALES123", "sales");

describe("Slack Trigger channel list", () => {
  it("reads commas, spaces, lines and lists", () => {
    for (const raw of ["C0SUPPORT1, #sales", "C0SUPPORT1,#sales,", " C0SUPPORT1\n#sales ", ["C0SUPPORT1", " #sales", ""]]) {
      expect(parseSlackChannels(raw)).toEqual(["C0SUPPORT1", "#sales"]);
    }
    expect(parseSlackChannels(undefined)).toEqual([]);
    expect(parseSlackChannels(" , ")).toEqual([]);
  });

  it("tells ids from names", () => {
    expect(isSlackChannelId("C0SUPPORT1")).toBe(true);
    expect(isSlackChannelId("#support")).toBe(false);
    expect(isSlackChannelId("support")).toBe(false);
  });

  it("adds a channel by id, once", () => {
    expect(addSlackChannel("", SUPPORT)).toBe("C0SUPPORT1");
    expect(addSlackChannel("#sales,", SUPPORT)).toBe("#sales, C0SUPPORT1");
    expect(addSlackChannel("C0SUPPORT1", SUPPORT)).toBe("C0SUPPORT1");
    expect(addSlackChannel("#Support", SUPPORT)).toBe("#Support");
  });

  it("names the channels it knows and lists the rest", () => {
    expect(readSlackChannels("C0SUPPORT1, #support, sales, #typo, C0GONE1234", [SUPPORT, SALES])).toEqual({
      known: [SUPPORT, SALES],
      unknown: ["#typo", "C0GONE1234"],
    });
  });
});
