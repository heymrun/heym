import { createRenderer, h, nextTick, ref, ssrContextKey } from "vue";
import { describe, expect, it, vi } from "vitest";

import type { HitlFilter } from "@/types/dashboard";
import HitlCarousel from "@/components/Dashboards/HitlCarousel.vue";
import { hitlPortKey, type HitlPort } from "@/ports";

// DOMPurify needs a browser DOM; these tests check which reviews are asked for.
vi.mock("@/lib/markdown", () => ({ renderChartMarkdown: (text: string): string => text }));

// No DOM in this project's tests: a renderer whose host operations do nothing still runs
// the component's lifecycle, which is what loads the inbox. Vitest compiles components for
// SSR, so they also expect an SSR context.
const { createApp } = createRenderer<object, object>({
  createElement: () => ({}),
  insert: () => {},
  remove: () => {},
  setElementText: () => {},
  createText: () => ({}),
  createComment: () => ({}),
  setText: () => {},
  patchProp: () => {},
  parentNode: () => null,
  nextSibling: () => null,
});

function mountCarousel(sources: HitlFilter[]): {
  inbox: ReturnType<typeof vi.fn>;
  setSources: (next: HitlFilter[]) => void;
} {
  const current = ref(sources);
  const inbox = vi.fn(async () => ({ pending_total: 0, items: [] }));
  const port: HitlPort = { inbox, inboxDecide: vi.fn(), openRun: vi.fn() };
  const app = createApp({ render: () => h(HitlCarousel, { sources: current.value }) });
  app.provide(hitlPortKey, port);
  app.provide(ssrContextKey, { modules: new Set() });
  app.mount({});
  return {
    inbox,
    setSources: (next) => {
      current.value = next;
    },
  };
}

describe("HitlCarousel", () => {
  it("asks for every review when the widget chose no source", () => {
    const { inbox } = mountCarousel([]);

    expect(inbox).toHaveBeenCalledWith([]);
  });

  it("asks for the chosen workflows and steps", () => {
    const sources = [
      { workflow_id: "wf-1", node_id: "agent-1" },
      { workflow_id: "wf-2", node_id: null },
    ];
    const { inbox } = mountCarousel(sources);

    expect(inbox).toHaveBeenCalledWith(sources);
  });

  it("reloads when the sources change, and not when they are the same", async () => {
    const { inbox, setSources } = mountCarousel([{ workflow_id: "wf-1", node_id: null }]);

    setSources([{ workflow_id: "wf-1", node_id: null }]);
    await nextTick();
    expect(inbox).toHaveBeenCalledTimes(1);

    setSources([{ workflow_id: "wf-1", node_id: "agent-2" }]);
    await nextTick();
    expect(inbox).toHaveBeenCalledTimes(2);
    expect(inbox).toHaveBeenLastCalledWith([{ workflow_id: "wf-1", node_id: "agent-2" }]);
  });
});
