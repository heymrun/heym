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

interface ColumnDef {
  id: string;
  name: string;
  type: string;
}

const SAMPLE_COLUMNS: ColumnDef[] = [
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

  return {
    html,
    handleFormat: holder.componentSetup.handleFormat,
    emittedUpdates,
  };
}

async function renderSelectivePanel(options: {
  modelValue: string;
  columns?: ColumnDef[];
  label?: string;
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
  const columns = options.columns ?? SAMPLE_COLUMNS;

  const app = createSSRApp({
    render: () =>
      h(JsonInputPanel, {
        modelValue: options.modelValue,
        inputMode: "selective",
        columns,
        label: options.label ?? "",
        navigationEnabled: true,
        selectiveNavigationBaseIndex: options.selectiveNavigationBaseIndex ?? 2,
        navigationTotal: options.navigationTotal ?? 3 + columns.length,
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

async function initSelectiveSetup(options: {
  showIdField?: boolean;
  columns?: ColumnDef[];
} = {}): Promise<{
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
  const columns = options.columns ?? SAMPLE_COLUMNS;
  const showIdField = options.showIdField ?? true;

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
          columns,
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
          columns,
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
    const hidden = await initSelectiveSetup({ showIdField: false });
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
    const shown = await initSelectiveSetup({ showIdField: true });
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

describe("JsonInputPanel selective column IDs", () => {
  it("writes column IDs instead of labels while showing labels in the UI", async () => {
    const columns: ColumnDef[] = [
      { id: "First_Name", name: "First Name", type: "Text" },
      { id: "Email", name: "Email", type: "Text" },
    ];
    const { html, inputs, emittedUpdates } = await renderSelectivePanel({
      modelValue: "{}",
      columns,
      showIdField: false,
      label: "Record Data (JSON)",
    });

    expect(html).toContain("First Name");
    expect(inputs.map((i) => i.dialogKeyLabel)).toEqual(["First Name", "Email"]);

    inputs[0]?.emitUpdate("Ann");

    expect(emittedUpdates).toHaveLength(1);
    expect(JSON.parse(emittedUpdates[0] ?? "{}")).toEqual({
      First_Name: "Ann",
    });
  });

  it("falls back to column ID as the field label when name is empty", async () => {
    const columns: ColumnDef[] = [
      { id: "Col_Without_Label", name: "", type: "Text" },
    ];
    const { html, inputs } = await renderSelectivePanel({
      modelValue: "{}",
      columns,
      showIdField: false,
    });

    expect(html).toContain("Col_Without_Label");
    expect(inputs.map((i) => i.dialogKeyLabel)).toEqual(["Col_Without_Label"]);
  });

  it("reads a saved label-keyed value and migrates it to the column ID on next edit", async () => {
    const columns: ColumnDef[] = [
      { id: "First_Name", name: "First Name", type: "Text" },
      { id: "Last_Name", name: "Last Name", type: "Text" },
    ];
    const { inputs, emittedUpdates } = await renderSelectivePanel({
      modelValue: '{"First Name": "Ann"}',
      columns,
      showIdField: false,
    });

    // Displayed in the First Name field without dropping the pre-fix value.
    expect(inputs[0]?.modelValue).toBe("Ann");
    expect(inputs[1]?.modelValue).toBe("");

    // Editing another field saves both under their column IDs.
    inputs[1]?.emitUpdate("Lee");

    expect(emittedUpdates).toHaveLength(1);
    expect(JSON.parse(emittedUpdates[0] ?? "{}")).toEqual({
      First_Name: "Ann",
      Last_Name: "Lee",
    });
  });

  it("prefers the column ID key when both ID and label keys are present", async () => {
    const columns: ColumnDef[] = [
      { id: "First_Name", name: "First Name", type: "Text" },
    ];
    const { inputs } = await renderSelectivePanel({
      modelValue: '{"First_Name": "New", "First Name": "Old"}',
      columns,
      showIdField: false,
    });

    expect(inputs[0]?.modelValue).toBe("New");
  });

  it("keeps columns whose label equals their ID unchanged", async () => {
    const columns: ColumnDef[] = [
      { id: "Email", name: "Email", type: "Text" },
    ];
    const { inputs, emittedUpdates } = await renderSelectivePanel({
      modelValue: '{"Email": "ann@example.com"}',
      columns,
      showIdField: false,
    });

    expect(inputs[0]?.modelValue).toBe("ann@example.com");
    inputs[0]?.emitUpdate("bob@example.com");

    expect(emittedUpdates).toHaveLength(1);
    expect(JSON.parse(emittedUpdates[0] ?? "{}")).toEqual({
      Email: "bob@example.com",
    });
  });

  it("applies the same column ID behavior to the Filter editor", async () => {
    const columns: ColumnDef[] = [
      { id: "User_Status", name: "User Status", type: "Choice" },
      { id: "Team_Name", name: "Team Name", type: "Text" },
    ];
    const { inputs, emittedUpdates } = await renderSelectivePanel({
      modelValue: '{"id": 4, "User Status": "Active"}',
      columns,
      label: "Filter (JSON)",
    });

    expect(inputs[0]?.modelValue).toBe("4");
    expect(inputs[1]?.modelValue).toBe("Active");

    inputs[2]?.emitUpdate("Core");

    expect(emittedUpdates).toHaveLength(1);
    expect(JSON.parse(emittedUpdates[0] ?? "{}")).toEqual({
      id: 4,
      User_Status: "Active",
      Team_Name: "Core",
    });
  });

  it("opens the expression expand dialog by column ID when label differs from ID", async () => {
    const columns: ColumnDef[] = [
      { id: "First_Name", name: "First Name", type: "Text" },
      { id: "Email", name: "Email", type: "Text" },
    ];
    const openedWithId: string[] = [];
    const withId = await initSelectiveSetup({ columns, showIdField: true });

    withId.setup.setSelectiveExpressionRef("id", {
      openExpandDialog: () => openedWithId.push("id"),
      closeExpandDialog: () => {},
    });
    withId.setup.setSelectiveExpressionRef("First_Name", {
      openExpandDialog: () => openedWithId.push("First_Name"),
      closeExpandDialog: () => {},
    });
    withId.setup.setSelectiveExpressionRef("Email", {
      openExpandDialog: () => openedWithId.push("Email"),
      closeExpandDialog: () => {},
    });

    withId.exposed.openExpandDialog(0);
    withId.exposed.openExpandDialog(1);
    withId.exposed.openExpandDialog(2);
    expect(openedWithId).toEqual(["id", "First_Name", "Email"]);

    const openedWithoutId: string[] = [];
    const withoutId = await initSelectiveSetup({ columns, showIdField: false });

    withoutId.setup.setSelectiveExpressionRef("First_Name", {
      openExpandDialog: () => openedWithoutId.push("First_Name"),
      closeExpandDialog: () => {},
    });
    withoutId.setup.setSelectiveExpressionRef("Email", {
      openExpandDialog: () => openedWithoutId.push("Email"),
      closeExpandDialog: () => {},
    });

    withoutId.exposed.openExpandDialog(0);
    withoutId.exposed.openExpandDialog(1);
    expect(openedWithoutId).toEqual(["First_Name", "Email"]);
  });

  it("does not copy a saved value into another column whose label matches that column's ID", async () => {
    const columns: ColumnDef[] = [
      { id: "Name", name: "Name", type: "Text" },
      { id: "Name2", name: "Name", type: "Text" },
    ];
    const { inputs, emittedUpdates } = await renderSelectivePanel({
      modelValue: '{"Name": "Ann"}',
      columns,
      showIdField: false,
    });

    expect(inputs[0]?.modelValue).toBe("Ann");
    expect(inputs[1]?.modelValue).toBe("");

    inputs[0]?.emitUpdate("Bob");

    expect(emittedUpdates).toHaveLength(1);
    expect(JSON.parse(emittedUpdates[0] ?? "{}")).toEqual({
      Name: "Bob",
    });
  });

  it("skips label fallback when a unique label equals another column's ID or when multiple columns share a label", async () => {
    // Unique label matching another column's ID.
    const collidingIdCols: ColumnDef[] = [
      { id: "Name", name: "Primary Name", type: "Text" },
      { id: "Alt_Name", name: "Name", type: "Text" },
    ];
    const collidingRes = await renderSelectivePanel({
      modelValue: '{"Name": "Ann"}',
      columns: collidingIdCols,
      showIdField: false,
    });
    expect(collidingRes.inputs[0]?.modelValue).toBe("Ann");
    expect(collidingRes.inputs[1]?.modelValue).toBe("");

    // Two columns sharing the same non-ID label.
    const sharedLabelCols: ColumnDef[] = [
      { id: "Col_A", name: "Shared", type: "Text" },
      { id: "Col_B", name: "Shared", type: "Text" },
    ];
    const sharedRes = await renderSelectivePanel({
      modelValue: '{"Shared": "Ann"}',
      columns: sharedLabelCols,
      showIdField: false,
    });
    expect(sharedRes.inputs[0]?.modelValue).toBe("");
    expect(sharedRes.inputs[1]?.modelValue).toBe("");
  });
});
