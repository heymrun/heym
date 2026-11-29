import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AgentSuiteRunCount from "./AgentSuiteRunCount.vue";

interface RunCountSetupResult {
  clamp: (val: number) => number;
  isValidIntegerInput: (val: string) => boolean;
  onInput: (event: Event) => void;
  onBlur: (event: Event) => void;
}

function createSetupHarness(props: { modelValue: number; min?: number; max?: number }): {
  setup: RunCountSetupResult;
  emittedUpdates: number[];
} {
  const fullProps = { min: 1, max: 20, ...props };
  const emittedUpdates: number[] = [];
  const holder: { setup: RunCountSetupResult | null } = { setup: null };

  const app = createSSRApp({
    setup() {
      holder.setup = (
        AgentSuiteRunCount as unknown as {
          setup: (
            props: unknown,
            ctx: {
              emit: (evt: string, val: number) => void;
              expose: () => void;
              attrs: Record<string, unknown>;
              slots: Record<string, unknown>;
            },
          ) => RunCountSetupResult;
        }
      ).setup(fullProps, {
        emit: (event: string, value: number) => {
          if (event === "update:modelValue") {
            emittedUpdates.push(value);
          }
        },
        expose: () => {},
        attrs: {},
        slots: {},
      });
      return () => h(AgentSuiteRunCount, fullProps);
    },
  });

  void renderToString(app);
  if (!holder.setup) {
    throw new Error("Failed to initialize AgentSuiteRunCount setup");
  }
  return { setup: holder.setup, emittedUpdates };
}

describe("AgentSuiteRunCount component", () => {
  it("renders modelValue and attributes into the input element", async () => {
    const app = createSSRApp({
      render: () => h(AgentSuiteRunCount, { modelValue: 5, min: 1, max: 20 }),
    });
    const html = await renderToString(app);

    expect(html).toContain('value="5"');
    expect(html).toContain('inputmode="numeric"');
    expect(html).toContain('aria-label="Runs"');
    expect(html).toContain('data-testid="agent-suite-run-count"');
  });

  it("1. updates the model when a valid integer is entered", () => {
    const { setup, emittedUpdates } = createSetupHarness({ modelValue: 3 });
    const inputElement = { value: "4" };
    const event = { target: inputElement } as unknown as Event;

    setup.onInput(event);

    expect(emittedUpdates).toEqual([4]);
    expect(inputElement.value).toBe("4");
  });

  it("2. does not update the model when pasting fractional '2.9'", () => {
    const { setup, emittedUpdates } = createSetupHarness({ modelValue: 3 });
    const inputElement = { value: "2.9" };
    const event = { target: inputElement } as unknown as Event;

    setup.onInput(event);

    expect(emittedUpdates).toHaveLength(0);
    expect(inputElement.value).toBe("2.9");
  });

  it("3. does not update the model when typing incomplete '2.'", () => {
    const { setup, emittedUpdates } = createSetupHarness({ modelValue: 3 });
    const inputElement = { value: "2." };
    const event = { target: inputElement } as unknown as Event;

    setup.onInput(event);

    expect(emittedUpdates).toHaveLength(0);
    expect(inputElement.value).toBe("2.");
  });

  it("4. does not update the model on empty input", () => {
    const { setup, emittedUpdates } = createSetupHarness({ modelValue: 3 });
    const inputElement = { value: "" };
    const event = { target: inputElement } as unknown as Event;

    setup.onInput(event);

    expect(emittedUpdates).toHaveLength(0);
    expect(inputElement.value).toBe("");
  });

  it("5. restores the last valid value on blur after invalid or intermediate input", () => {
    const { setup, emittedUpdates } = createSetupHarness({ modelValue: 3 });
    const inputElement = { value: "2.9" };
    const event = { target: inputElement } as unknown as Event;

    // Pasting decimal does not emit
    setup.onInput(event);
    expect(emittedUpdates).toHaveLength(0);
    expect(inputElement.value).toBe("2.9");

    // Blur restores the displayed input value back to the modelValue
    setup.onBlur(event);
    expect(inputElement.value).toBe("3");

    // Typing '2.' and blurring
    inputElement.value = "2.";
    setup.onInput(event);
    expect(emittedUpdates).toHaveLength(0);
    setup.onBlur(event);
    expect(inputElement.value).toBe("3");

    // Clearing to empty and blurring
    inputElement.value = "";
    setup.onInput(event);
    expect(emittedUpdates).toHaveLength(0);
    setup.onBlur(event);
    expect(inputElement.value).toBe("3");
  });

  it("6. preserves existing clamping behavior for valid whole-number input outside range", () => {
    const { setup, emittedUpdates } = createSetupHarness({ modelValue: 3, min: 1, max: 20 });
    const inputElement = { value: "25" };
    const event = { target: inputElement } as unknown as Event;

    // Above max: clamped to 20
    setup.onInput(event);
    expect(emittedUpdates).toEqual([20]);

    // Below min: clamped to 1
    inputElement.value = "0";
    setup.onInput(event);
    expect(emittedUpdates).toEqual([20, 1]);

    // Negative integer: clamped to 1
    inputElement.value = "-5";
    setup.onInput(event);
    expect(emittedUpdates).toEqual([20, 1, 1]);
  });
});
