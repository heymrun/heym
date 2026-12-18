import { describe, expect, it } from "vitest";

import { resizedBubbleWidth, useBubbleWidths } from "@/composables/useBubbleWidths";

describe("resizedBubbleWidth", () => {
  it("grows a reply to the right and a question to the left", () => {
    expect(resizedBubbleWidth(400, 150, "right")).toBe(550);
    expect(resizedBubbleWidth(400, -150, "left")).toBe(550);
  });

  it("narrows a bubble down to the minimum", () => {
    expect(resizedBubbleWidth(400, -100, "right")).toBe(300);
    expect(resizedBubbleWidth(400, -390, "right")).toBe(120);
  });

  it("keeps a bubble that is already shorter than the minimum", () => {
    expect(resizedBubbleWidth(60, 10, "left")).toBe(60);
    expect(resizedBubbleWidth(60, -10, "left")).toBe(70);
  });
});

describe("useBubbleWidths", () => {
  it("keeps widths between conversations and gives a bubble its own width back", () => {
    useBubbleWidths().setWidth("m1", 640);
    const { widths, setWidth } = useBubbleWidths();

    expect(widths.value).toEqual({ m1: 640 });
    setWidth("m1", null);
    expect(widths.value).toEqual({});
  });
});
