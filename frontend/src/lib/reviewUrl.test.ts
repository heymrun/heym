import { describe, expect, it } from "vitest";

import { firstReviewUrl, getHitlReviewUrl } from "./reviewUrl";

describe("reviewUrl", () => {
  it("reads the review page of a waiting step", () => {
    expect(getHitlReviewUrl({ reviewUrl: "https://heym.test/review/a" })).toBe("https://heym.test/review/a");
    for (const output of [undefined, null, {}, { reviewUrl: 1 }]) expect(getHitlReviewUrl(output)).toBeNull();
  });

  it("finds the first one among the steps of a run", () => {
    expect(firstReviewUrl([{ output: { text: "hi" } }, { output: { reviewUrl: "u" } }])).toBe("u");
    expect(firstReviewUrl([])).toBeNull();
  });
});
