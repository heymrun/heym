import { describe, expect, it } from "vitest";

import { buildTeamUpdatePayload } from "./teamUpdatePayload";

describe("buildTeamUpdatePayload", () => {
  it("sends null when a stored description is cleared", () => {
    const payload = buildTeamUpdatePayload(
      "Initial platform team description",
      "  Platform Ops  ",
      "",
    );

    expect(payload).toEqual({
      name: "Platform Ops",
      description: null,
    });
  });

  it("sends null when a stored description is replaced with whitespace only", () => {
    const payload = buildTeamUpdatePayload(
      "Initial platform team description",
      "Platform Ops",
      "   ",
    );

    expect(payload).toEqual({
      name: "Platform Ops",
      description: null,
    });
  });

  it("omits description when untouched with a non-empty stored value", () => {
    const payload = buildTeamUpdatePayload(
      "Initial platform team description",
      "Renamed Team",
      "Initial platform team description",
    );

    expect(payload).toEqual({ name: "Renamed Team" });
    expect("description" in payload).toBe(false);
  });

  it("omits description when untouched with a stored empty string", () => {
    const payload = buildTeamUpdatePayload("", "Renamed Team", "");

    expect(payload).toEqual({ name: "Renamed Team" });
    expect("description" in payload).toBe(false);

    const whitespacePayload = buildTeamUpdatePayload("", "Renamed Team", "   ");
    expect(whitespacePayload).toEqual({ name: "Renamed Team" });
    expect("description" in whitespacePayload).toBe(false);
  });

  it("omits description when untouched with a stored null or undefined value", () => {
    const nullPayload = buildTeamUpdatePayload(null, "Renamed Team", "");
    expect(nullPayload).toEqual({ name: "Renamed Team" });
    expect("description" in nullPayload).toBe(false);

    const undefinedPayload = buildTeamUpdatePayload(undefined, "Renamed Team", "  ");
    expect(undefinedPayload).toEqual({ name: "Renamed Team" });
    expect("description" in undefinedPayload).toBe(false);
  });

  it("omits description when stored value has surrounding spaces and trimmed text matches", () => {
    const exactPayload = buildTeamUpdatePayload(
      "  Platform team  ",
      "Renamed Team",
      "  Platform team  ",
    );
    expect(exactPayload).toEqual({ name: "Renamed Team" });
    expect("description" in exactPayload).toBe(false);

    const trimmedPayload = buildTeamUpdatePayload(
      "  Platform team  ",
      "Renamed Team",
      "Platform team",
    );
    expect(trimmedPayload).toEqual({ name: "Renamed Team" });
    expect("description" in trimmedPayload).toBe(false);
  });

  it("sends trimmed text when description changes", () => {
    const updatedPayload = buildTeamUpdatePayload(
      "Old description",
      "Platform Ops",
      "  Updated description  ",
    );
    expect(updatedPayload).toEqual({
      name: "Platform Ops",
      description: "Updated description",
    });

    const addedPayload = buildTeamUpdatePayload(
      "",
      "Platform Ops",
      "  Added description  ",
    );
    expect(addedPayload).toEqual({
      name: "Platform Ops",
      description: "Added description",
    });
  });
});
