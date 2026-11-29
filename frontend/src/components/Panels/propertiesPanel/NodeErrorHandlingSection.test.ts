import { createSSRApp, h, ref } from "vue";
import { renderToString } from "vue/server-renderer";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowNode } from "@/types/workflow";
import NodeErrorHandlingSection from "./NodeErrorHandlingSection.vue";

const mockSelectedNode = ref<WorkflowNode | null>(null);
const mockUpdateNodeData = vi.fn();

vi.mock("./usePropertiesPanelController", () => ({
  usePropertiesPanelContext: () => ({
    selectedNode: mockSelectedNode,
    updateNodeData: mockUpdateNodeData,
  }),
}));

function createNode(
  retryEnabled = true,
  retryMaxAttempts?: unknown,
  retryWaitSeconds?: unknown,
): WorkflowNode {
  return {
    id: "test-node",
    type: "http",
    position: { x: 0, y: 0 },
    data: {
      label: "HTTP Node",
      retryEnabled,
      ...(retryMaxAttempts !== undefined ? { retryMaxAttempts } : {}),
      ...(retryWaitSeconds !== undefined ? { retryWaitSeconds } : {}),
    },
  } as WorkflowNode;
}

async function renderSection(): Promise<string> {
  const app = createSSRApp({
    render: () => h(NodeErrorHandlingSection),
  });
  return renderToString(app);
}

describe("NodeErrorHandlingSection component integration", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders stored zero retry attempts and wait without replacing them with fallbacks, and displays inline validation errors", async () => {
    mockSelectedNode.value = createNode(true, 0, 0);

    const html = await renderSection();

    // Verify displayed input values are 0, NOT the fallbacks 3 or 5
    expect(html).toContain('value="0"');
    expect(html).not.toMatch(/value="3"/);
    expect(html).not.toMatch(/value="5"/);

    // Verify inline validation error messages
    expect(html).toContain("Max attempts must be a whole number from 1 to 10");
    expect(html).toContain("Wait must be a whole number from 1 to 60");

    // Verify summary text displays actual stored 0s, not 3 or 5
    expect(html).toContain("retry up to 0 times with 0s wait between attempts");
  });

  it("renders valid retry settings without validation errors", async () => {
    mockSelectedNode.value = createNode(true, 4, 15);

    const html = await renderSection();

    expect(html).toContain('value="4"');
    expect(html).toContain('value="15"');
    expect(html).not.toContain("Max attempts must be a whole number from 1 to 10");
    expect(html).not.toContain("Wait must be a whole number from 1 to 60");
    expect(html).toContain("retry up to 4 times with 15s wait between attempts");
  });

  it("handles key-by-key typing, rejects decimals/zeros/negatives/empty inputs, and restores last valid value on blur", async () => {
    mockSelectedNode.value = createNode(true, 3, 5);

    interface SectionSetupResult {
      attemptsDraft: { value: string };
      attemptsError: { value: string | null };
      waitDraft: { value: string };
      waitError: { value: string | null };
      handleAttemptsInput: (val: string) => void;
      handleAttemptsBlur: () => void;
      handleWaitInput: (val: string) => void;
      handleWaitBlur: () => void;
    }

    const holder: { setupResult: SectionSetupResult | null } = { setupResult: null };

    const app = createSSRApp({
      setup() {
        holder.setupResult = (
          NodeErrorHandlingSection as unknown as {
            setup: (props: unknown, ctx: unknown) => SectionSetupResult;
          }
        ).setup(
          {},
          {
            expose: () => {},
            emit: () => {},
            attrs: {},
            slots: {},
          },
        );
        return () => h(NodeErrorHandlingSection);
      },
    });

    await renderToString(app);
    const setup = holder.setupResult!;
    expect(setup).not.toBeNull();

    // Initial state
    expect(setup.attemptsDraft.value).toBe("3");
    expect(setup.waitDraft.value).toBe("5");

    // 1. Zero input shows inline validation and does not overwrite stored data
    setup.handleAttemptsInput("0");
    expect(setup.attemptsDraft.value).toBe("0");
    expect(setup.attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");
    expect(mockUpdateNodeData).not.toHaveBeenCalled();

    // 2. Negative input shows inline validation and does not overwrite stored data
    setup.handleWaitInput("-5");
    expect(setup.waitDraft.value).toBe("-5");
    expect(setup.waitError.value).toBe("Wait must be a whole number from 1 to 60");
    expect(mockUpdateNodeData).not.toHaveBeenCalled();

    // 3. Decimal input is rejected
    setup.handleAttemptsInput("2.5");
    expect(setup.attemptsDraft.value).toBe("2.5");
    expect(setup.attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");
    expect(mockUpdateNodeData).not.toHaveBeenCalled();

    // 4. Intermediate empty input does not overwrite stored workflow data
    setup.handleWaitInput("");
    expect(setup.waitDraft.value).toBe("");
    expect(setup.waitError.value).toBe("Wait must be a whole number from 1 to 60");
    expect(mockUpdateNodeData).not.toHaveBeenCalled();

    // 5. Valid integer updates stored value
    setup.handleAttemptsInput("5");
    expect(setup.attemptsDraft.value).toBe("5");
    expect(setup.attemptsError.value).toBeNull();
    expect(mockUpdateNodeData).toHaveBeenCalledWith("retryMaxAttempts", 5);

    // Update node state to reflect stored update
    mockSelectedNode.value.data.retryMaxAttempts = 5;

    // 6. Typing invalid value then blurring restores last valid value
    setup.handleAttemptsInput("0");
    expect(setup.attemptsDraft.value).toBe("0");
    expect(setup.attemptsError.value).toBe("Max attempts must be a whole number from 1 to 10");

    setup.handleAttemptsBlur();
    expect(setup.attemptsDraft.value).toBe("5");
    expect(setup.attemptsError.value).toBeNull();

    // Blurring invalid wait input restores previous valid wait
    setup.handleWaitBlur();
    expect(setup.waitDraft.value).toBe("5");
    expect(setup.waitError.value).toBeNull();
  });
});
