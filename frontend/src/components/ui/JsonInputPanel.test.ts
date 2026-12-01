import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it, vi } from "vitest";

import JsonInputPanel from "@/components/ui/JsonInputPanel.vue";

interface CapturedExpressionInput {
  dialogKeyLabel: string;
  modelValue: string;
  navigationIndex: number;
  navigationTotal: number;
  emitUpdate: (value: string) => void;
}

const capturedInputs: CapturedExpressionInput[] = [];

vi.mock("@/components/ui/ExpressionInput.vue", () => ({
  default: {
    name: "ExpressionInput",
    props: [
      "modelValue",
      "dialogKeyLabel",
      "navigationIndex",
      "navigationTotal",
      "navigationEnabled",
    ],
    setup(
      props: {
        modelValue?: string;
        dialogKeyLabel?: string;
        navigationIndex?: number;
        navigationTotal?: number;
      },
      ctx: { emit: (event: string, value: string) => void },
    ) {
      capturedInputs.push({
        dialogKeyLabel: props.dialogKeyLabel ?? "",
        modelValue: props.modelValue ?? "",
        navigationIndex: props.navigationIndex ?? -1,
        navigationTotal: props.navigationTotal ?? 0,
        emitUpdate: (value: string) => ctx.emit("update:modelValue", value),
      });
      return {};
    },
    ssrRender: (
      ctx: { dialogKeyLabel?: string; navigationIndex?: number },
      push: (val: string) => void,
    ) => {
      push(
        `<div data-expression-key="${ctx.dialogKeyLabel ?? ""}" data-nav-index="${ctx.navigationIndex ?? -1}">ExpressionInput</div>`,
      );
    },
  },
}));

interface SetupResult {
  handleFormat: () => void;
  setSelectiveExpressionRef: (key: string, el: unknown) => void;
}

interface ExposedApi {
  openExpandDialog: (localIndex?: number) => void;
  closeExpandDialog: () => void;
}

const SAMPLE_COLUMNS = [
  { id: "Name", name: "Name", type: "Text" },
  { id: "Email", name: "Email", type: "Text" },
];

async function renderComponent(modelValue: string): Promise<{
  html: string;
  handleFormat: () => void;
  emittedUpdates: string[];
}> {
  capturedInputs.length = 0;
  const emittedUpdates: string[] = [];
  const holder: { componentSetup: SetupResult | null } = { componentSetup: null };

  const app = createSSRApp({
    setup() {
      holder.componentSetup = (
        JsonInputPanel as unknown as {
          setup: (props: unknown, ctx: unknown) => SetupResult;
        }
      ).setup(
        {
          modelValue,
          inputMode: "raw",
          columns: [],
        },
        {
          emit: (event: string, value: string) => {
            if (event === "update:modelValue") {
              emittedUpdates.push(value);
            }
          },
          expose: () => {},
          attrs: {},
          slots: {},
        },
      );
      return () =>
        h(JsonInputPanel, {
          modelValue,
          inputMode: "raw",
        });
    },
  });

  const html = await renderToString(app);

  if (!holder.componentSetup) {
    throw new Error("Failed to initialize JsonInputPanel setup");
  }

  const setup = holder.componentSetup as SetupResult;

  return {
    html,
    handleFormat: setup.handleFormat,
    emittedUpdates,
  };
}

async function renderSelectivePanel(options: {
  modelValue: string;
  showIdField?: boolean;
  selectiveNavigationBaseIndex?: number;
  navigationTotal?: number;
}): Promise<{
  html: string;
  emittedUpdates: string[];
  inputs: CapturedExpressionInput[];
}> {
  capturedInputs.length = 0;
  const emittedUpdates: string[] = [];

  const app = createSSRApp({
    render: () =>
      h(JsonInputPanel, {
        modelValue: options.modelValue,
        inputMode: "selective",
        columns: SAMPLE_COLUMNS,
        navigationEnabled: true,
        selectiveNavigationBaseIndex: options.selectiveNavigationBaseIndex ?? 2,
        navigationTotal: options.navigationTotal ?? 5,
        ...(options.showIdField !== undefined ? { showIdField: options.showIdField } : {}),
        "onUpdate:modelValue": (value: string) => {
          emittedUpdates.push(value);
        },
      }),
  });

  const html = await renderToString(app);

  return {
    html,
    emittedUpdates,
    inputs: [...capturedInputs],
  };
}

async function initSelectiveSetup(showIdField: boolean): Promise<{
  setup: SetupResult;
  exposed: ExposedApi;
}> {
  const holder: {
    componentSetup: SetupResult | null;
    exposedApi: ExposedApi | null;
  } = {
    componentSetup: null,
    exposedApi: null,
  };

  const app = createSSRApp({
    setup() {
      holder.componentSetup = (
        JsonInputPanel as unknown as {
          setup: (props: unknown, ctx: unknown) => SetupResult;
        }
      ).setup(
        {
          modelValue: "{}",
          inputMode: "selective",
          columns: SAMPLE_COLUMNS,
          showIdField,
        },
        {
          emit: () => {},
          expose: (api: ExposedApi) => {
            holder.exposedApi = api;
          },
          attrs: {},
          slots: {},
        },
      );
      return () =>
        h(JsonInputPanel, {
          modelValue: "{}",
          inputMode: "selective",
          columns: SAMPLE_COLUMNS,
          showIdField,
        });
    },
  });

  await renderToString(app);

  if (!holder.componentSetup || !holder.exposedApi) {
    throw new Error("Failed to capture JsonInputPanel setup or exposed API");
  }

  return { setup: holder.componentSetup, exposed: holder.exposedApi };
}

describe("JsonInputPanel formatting safety", () => {
  it("renders the Format button in raw mode", async () => {
    const { html } = await renderComponent('{"a": 1}');
    expect(html).toContain("Format");
    expect(html).toContain("JSON object (supports expressions)");
  });

  it("pretty-prints valid JSON", async () => {
    const unformatted = '{"a":1,"b":["item1","item2"]}';
    const { handleFormat, emittedUpdates } = await renderComponent(unformatted);

    handleFormat();

    expect(emittedUpdates).toHaveLength(1);
    expect(emittedUpdates[0]).toBe(
      JSON.stringify(JSON.parse(unformatted), null, 2),
    );
  });

  it("leaves invalid JSON unchanged without emitting an update", async () => {
    const invalidJson = '{"a": 1, invalid_syntax}';
    const { handleFormat, emittedUpdates } = await renderComponent(invalidJson);

    handleFormat();

    expect(emittedUpdates).toHaveLength(0);
  });

  it("leaves expression-containing input unchanged without emitting an update", async () => {
    const expressionInput = '{"Age": $input.age, "Name": $input.name}';
    const { handleFormat, emittedUpdates } = await renderComponent(expressionInput);

    handleFormat();

    expect(emittedUpdates).toHaveLength(0);
  });
});

describe("JsonInputPanel selective id field visibility", () => {
  it("keeps the id row and serializes id by default (used by Grist Filter)", async () => {
    const { html, inputs, emittedUpdates } = await renderSelectivePanel({
      modelValue: '{"id": 7, "Name": "Alice"}',
      selectiveNavigationBaseIndex: 2,
      navigationTotal: 5,
    });

    expect(html).toContain("(ID)");
    expect(inputs.map((i) => i.dialogKeyLabel)).toEqual(["id", "Name", "Email"]);
    expect(inputs.map((i) => i.navigationIndex)).toEqual([2, 3, 4]);
    expect(inputs[0]?.modelValue).toBe("7");
    expect(inputs[1]?.modelValue).toBe("Alice");

    inputs[1]?.emitUpdate("Bob");

    expect(emittedUpdates).toHaveLength(1);
    expect(JSON.parse(emittedUpdates[0] ?? "{}")).toEqual({
      Name: "Bob",
      id: 7,
    });
  });

  it("hides the id row and neither reads nor writes id when showIdField is false (used by Grist Record Data)", async () => {
    const { html, inputs, emittedUpdates } = await renderSelectivePanel({
      modelValue: '{"id": 99, "Name": "Alice"}',
      showIdField: false,
      selectiveNavigationBaseIndex: 3,
      navigationTotal: 5,
    });

    expect(html).not.toContain("(ID)");
    expect(html).not.toContain('data-expression-key="id"');
    expect(inputs.map((i) => i.dialogKeyLabel)).toEqual(["Name", "Email"]);
    expect(inputs.map((i) => i.navigationIndex)).toEqual([3, 4]);
    expect(inputs[0]?.modelValue).toBe("Alice");

    inputs[0]?.emitUpdate("Bob");

    expect(emittedUpdates).toHaveLength(1);
    const serialized = JSON.parse(emittedUpdates[0] ?? "{}") as Record<string, unknown>;
    expect(serialized).toEqual({ Name: "Bob" });
    expect("id" in serialized).toBe(false);
  });

  it("resolves openExpandDialog localIndex from columns only when showIdField is false", async () => {
    const openedHidden: string[] = [];
    const hidden = await initSelectiveSetup(false);
    hidden.setup.setSelectiveExpressionRef("id", {
      openExpandDialog: () => openedHidden.push("id"),
      closeExpandDialog: () => {},
    });
    hidden.setup.setSelectiveExpressionRef("Name", {
      openExpandDialog: () => openedHidden.push("Name"),
      closeExpandDialog: () => {},
    });
    hidden.setup.setSelectiveExpressionRef("Email", {
      openExpandDialog: () => openedHidden.push("Email"),
      closeExpandDialog: () => {},
    });

    hidden.exposed.openExpandDialog(0);
    hidden.exposed.openExpandDialog(1);
    expect(openedHidden).toEqual(["Name", "Email"]);

    const openedShown: string[] = [];
    const shown = await initSelectiveSetup(true);
    shown.setup.setSelectiveExpressionRef("id", {
      openExpandDialog: () => openedShown.push("id"),
      closeExpandDialog: () => {},
    });
    shown.setup.setSelectiveExpressionRef("Name", {
      openExpandDialog: () => openedShown.push("Name"),
      closeExpandDialog: () => {},
    });
    shown.setup.setSelectiveExpressionRef("Email", {
      openExpandDialog: () => openedShown.push("Email"),
      closeExpandDialog: () => {},
    });

    shown.exposed.openExpandDialog(0);
    shown.exposed.openExpandDialog(1);
    expect(openedShown).toEqual(["id", "Name"]);
  });
});
