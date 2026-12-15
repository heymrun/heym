import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";

import type { Alert } from "@/types/alerts";

vi.mock("@/services/api", () => ({
  alertsApi: {
    update: vi.fn(),
  },
}));

import { useToast } from "@/composables/useToast";
import { alertsApi } from "@/services/api";
import { errorMessage, useAlertsStore } from "@/stores/alerts";

const RESUME_DETAIL =
  "You no longer have access to the workflow this alert watches. " +
  "Ask its owner to share it with you again, then resume the alert.";

function makeAlert(enabled: boolean): Alert {
  return { id: "alert-1", name: "Invoice failures", enabled } as Alert;
}

describe("alerts store toggleEnabled", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.mocked(alertsApi.update).mockReset();
    useToast().hideToast();
  });

  it("shows the server's reason when a paused alert cannot be resumed", async () => {
    vi.mocked(alertsApi.update).mockRejectedValue({
      response: { status: 403, data: { detail: RESUME_DETAIL } },
    });
    const store = useAlertsStore();
    const paused = makeAlert(false);
    store.alerts = [paused];

    const result = await store.toggleEnabled(paused);

    const { toastMessage, toastType, toastVisible } = useToast();
    expect(result).toBeNull();
    expect(toastVisible.value).toBe(true);
    expect(toastType.value).toBe("error");
    expect(toastMessage.value).toBe(RESUME_DETAIL);
    expect(store.alerts[0].enabled).toBe(false);
  });

  it("does not show a toast when the toggle succeeds", async () => {
    const resumed = makeAlert(true);
    vi.mocked(alertsApi.update).mockResolvedValue(resumed);
    const store = useAlertsStore();
    store.alerts = [makeAlert(false)];

    const result = await store.toggleEnabled(store.alerts[0]);

    expect(result).toEqual(resumed);
    expect(useToast().toastVisible.value).toBe(false);
    expect(store.alerts[0].enabled).toBe(true);
  });
});

describe("errorMessage", () => {
  it("prefers the API detail string over an axios Error message", () => {
    const err = Object.assign(new Error("Request failed with status code 404"), {
      response: { status: 404, data: { detail: "Workflow not found" } },
    });
    expect(errorMessage(err, "Could not save the alert")).toBe("Workflow not found");
  });

  it("extracts the first validation error message from a detail list", () => {
    const err = {
      response: { status: 422, data: { detail: [{ msg: "Field required" }] } },
    };
    expect(errorMessage(err, "Could not save the alert")).toBe("Field required");
  });

  it("falls back to Error.message and then the provided fallback", () => {
    expect(errorMessage(new Error("Network down"), "Could not save the alert")).toBe(
      "Network down",
    );
    expect(errorMessage(null, "Could not save the alert")).toBe("Could not save the alert");
  });
});
