import { describe, expect, it } from "vitest";
import { ref } from "vue";

import { withBusy } from "@/components/Dashboards/aiWidgetBusy";

describe("withBusy", () => {
  it("clears busy after the task fails so the dialog can be retried", async () => {
    const busy = ref(false);
    await withBusy(busy, async () => {
      expect(busy.value).toBe(true);
      throw new Error("LLM request failed");
    });
    expect(busy.value).toBe(false);
  });

  it("clears busy after the task succeeds", async () => {
    const busy = ref(false);
    await withBusy(busy, async () => {});
    expect(busy.value).toBe(false);
  });

  it("ignores a second call while a request is running", async () => {
    const busy = ref(false);
    let calls = 0;
    let release: () => void = () => {};
    const first = withBusy(busy, () => {
      calls += 1;
      return new Promise<void>((resolve) => {
        release = resolve;
      });
    });
    await withBusy(busy, async () => {
      calls += 1;
    });
    expect(calls).toBe(1);
    release();
    await first;
    expect(busy.value).toBe(false);
  });
});
