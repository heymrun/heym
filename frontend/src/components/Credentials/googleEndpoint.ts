import type { CredentialConfigGoogle } from "@/types/credential";

export type GoogleEndpoint = "ai_studio" | "agent_platform";
export type GoogleLocationChoice = "global" | "eu" | "us" | "region";

export interface GoogleEndpointForm {
  endpoint: GoogleEndpoint;
  projectId: string;
  locationChoice: GoogleLocationChoice;
  region: string;
}

type PublicFields = Record<string, string | null | undefined> | null | undefined;

export const GOOGLE_ENDPOINT_OPTIONS: { value: GoogleEndpoint; label: string }[] = [
  { value: "ai_studio", label: "Google AI Studio" },
  { value: "agent_platform", label: "Agent Platform (Vertex AI)" },
];

export const GOOGLE_LOCATION_OPTIONS: { value: GoogleLocationChoice; label: string }[] = [
  { value: "global", label: "Global" },
  { value: "eu", label: "European Union (eu)" },
  { value: "us", label: "United States (us)" },
  { value: "region", label: "A single region" },
];

// The same rules as `google_endpoint.py`, so the dialog can say what is wrong before saving.
const PROJECT_ID = /^[a-z][a-z0-9-]{4,28}[a-z0-9]$/;
const REGION = /^[a-z]{2,20}-[a-z]{2,20}[0-9]{1,2}$/;

export function googleEndpointForm(fields?: PublicFields): GoogleEndpointForm {
  const projectId = fields?.project_id ?? "";
  const location = fields?.location || "global";
  const known = location === "global" || location === "eu" || location === "us";
  return {
    endpoint: projectId ? "agent_platform" : "ai_studio",
    projectId,
    locationChoice: known ? location : "region",
    region: known ? "" : location,
  };
}

function locationOf(form: GoogleEndpointForm): string {
  return form.locationChoice === "region" ? form.region.trim() : form.locationChoice;
}

/** What is wrong with a field, or null. Blank fields are only missing, not wrong. */
export function googleProjectIdError(form: GoogleEndpointForm): string | null {
  const projectId = form.projectId.trim();
  if (!projectId || PROJECT_ID.test(projectId)) return null;
  return /^\d+$/.test(projectId)
    ? "This is the project number. Enter the project ID, for example my-project-123."
    : "A project ID has 6 to 30 lowercase letters, digits or hyphens and starts with a letter.";
}

export function googleRegionError(form: GoogleEndpointForm): string | null {
  const region = form.region.trim();
  if (form.locationChoice !== "region" || !region || REGION.test(region)) return null;
  return "Enter a Google Cloud region, for example europe-west4.";
}

export function isGoogleEndpointComplete(form: GoogleEndpointForm): boolean {
  if (form.endpoint === "ai_studio") return true;
  return (
    PROJECT_ID.test(form.projectId.trim()) &&
    (form.locationChoice !== "region" || REGION.test(form.region.trim()))
  );
}

/** A blank project sends a saved credential back to AI Studio; a new one just leaves it out. */
export function buildGoogleConfig(
  apiKey: string,
  form: GoogleEndpointForm,
  isEditing: boolean,
): CredentialConfigGoogle {
  if (form.endpoint === "agent_platform") {
    return { api_key: apiKey, project_id: form.projectId.trim(), location: locationOf(form) };
  }
  return isEditing ? { api_key: apiKey, project_id: "", location: "" } : { api_key: apiKey };
}

/** True when the endpoint differs from the saved one, so it can be saved without the key. */
export function hasGoogleEndpointChange(form: GoogleEndpointForm, saved: PublicFields): boolean {
  const before = buildGoogleConfig("", googleEndpointForm(saved), true);
  const after = buildGoogleConfig("", form, true);
  return before.project_id !== after.project_id || before.location !== after.location;
}
