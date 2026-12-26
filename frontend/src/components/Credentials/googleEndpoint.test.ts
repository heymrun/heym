import { describe, expect, it } from "vitest";

import {
  buildGoogleConfig,
  googleEndpointForm,
  googleProjectIdError,
  googleRegionError,
  hasGoogleEndpointChange,
  isGoogleEndpointComplete,
  type GoogleEndpointForm,
} from "@/components/Credentials/googleEndpoint";

const SAVED = { project_id: "demo-project", location: "global" };

function form(changes: Partial<GoogleEndpointForm> = {}): GoogleEndpointForm {
  return { ...googleEndpointForm(SAVED), ...changes };
}

describe("googleEndpointForm", () => {
  it("opens a credential without a project on AI Studio", () => {
    for (const fields of [undefined, null, {}, { project_id: null, location: null }]) {
      expect(googleEndpointForm(fields)).toEqual({
        endpoint: "ai_studio",
        projectId: "",
        locationChoice: "global",
        region: "",
      });
    }
  });

  it("restores the saved project and location", () => {
    expect(googleEndpointForm({ project_id: "demo-project", location: "eu" })).toEqual({
      endpoint: "agent_platform",
      projectId: "demo-project",
      locationChoice: "eu",
      region: "",
    });
    expect(googleEndpointForm({ project_id: "demo-project", location: "europe-west4" })).toEqual({
      endpoint: "agent_platform",
      projectId: "demo-project",
      locationChoice: "region",
      region: "europe-west4",
    });
  });
});

describe("validation", () => {
  it("needs nothing for AI Studio", () => {
    expect(isGoogleEndpointComplete(googleEndpointForm())).toBe(true);
  });

  it("needs a valid project ID, and a region when one is chosen", () => {
    expect(isGoogleEndpointComplete(form())).toBe(true);
    expect(isGoogleEndpointComplete(form({ projectId: "" }))).toBe(false);
    expect(isGoogleEndpointComplete(form({ projectId: "evil.example/" }))).toBe(false);
    expect(isGoogleEndpointComplete(form({ locationChoice: "region" }))).toBe(false);
    expect(
      isGoogleEndpointComplete(form({ locationChoice: "region", region: "europe-west4" })),
    ).toBe(true);
  });

  it("says what is wrong, but not while a field is still blank", () => {
    expect(googleProjectIdError(form({ projectId: "" }))).toBeNull();
    expect(googleProjectIdError(form({ projectId: "1058211821740" }))).toContain("project number");
    expect(googleProjectIdError(form({ projectId: "Demo" }))).toContain("6 to 30");
    expect(googleRegionError(form({ locationChoice: "region" }))).toBeNull();
    expect(googleRegionError(form({ locationChoice: "region", region: "Europe" }))).toContain(
      "europe-west4",
    );
    expect(googleRegionError(form({ locationChoice: "eu", region: "Europe" }))).toBeNull();
  });
});

describe("saving", () => {
  it("sends only the key for a new AI Studio credential", () => {
    expect(buildGoogleConfig("key", googleEndpointForm(), false)).toEqual({ api_key: "key" });
  });

  it("sends the trimmed project and the chosen location", () => {
    expect(buildGoogleConfig("key", form({ projectId: " demo-project " }), false)).toEqual({
      api_key: "key",
      project_id: "demo-project",
      location: "global",
    });
    expect(
      buildGoogleConfig("", form({ locationChoice: "region", region: "europe-west4" }), true),
    ).toEqual({ api_key: "", project_id: "demo-project", location: "europe-west4" });
  });

  it("clears the project when a saved credential goes back to AI Studio", () => {
    expect(buildGoogleConfig("", form({ endpoint: "ai_studio" }), true)).toEqual({
      api_key: "",
      project_id: "",
      location: "",
    });
  });

  it("notices an endpoint change without a new key", () => {
    expect(hasGoogleEndpointChange(form(), SAVED)).toBe(false);
    expect(hasGoogleEndpointChange(form({ locationChoice: "eu" }), SAVED)).toBe(true);
    expect(hasGoogleEndpointChange(form({ projectId: "other-project" }), SAVED)).toBe(true);
    expect(hasGoogleEndpointChange(form({ endpoint: "ai_studio" }), SAVED)).toBe(true);
    expect(hasGoogleEndpointChange(form(), { project_id: null, location: null })).toBe(true);
    expect(hasGoogleEndpointChange(googleEndpointForm(), undefined)).toBe(false);
  });
});
