import { createSSRApp, defineComponent, h, ref } from "vue";
import { renderToString } from "vue/server-renderer";

import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowNode } from "@/types/workflow";

import RabbitmqNodeProperties from "./RabbitmqNodeProperties.vue";

const mockSelectedNode = ref<WorkflowNode | null>(null);
const mockUpdateNodeData = vi.fn();
const capturedExpressionInputs = new Map<string, string | undefined>();

vi.mock("@/components/ui/ExpressionInput.vue", () => ({
  default: defineComponent({
    props: {
      fieldKey: { type: String, default: undefined },
      modelValue: { type: String, default: undefined },
    },
    setup(props) {
      return () => {
        if (props.fieldKey) {
          capturedExpressionInputs.set(props.fieldKey, props.modelValue);
        }
        return h("div", {
          "data-field-key": props.fieldKey,
          "data-model-value": props.modelValue,
        });
      };
    },
  }),
}));

vi.mock("../usePropertiesPanelController", () => ({
  usePropertiesPanelContext: () => ({
    workflowStore: { nodes: [], nodeResults: {}, edges: [] },
    rabbitmqExchangeInputRef: ref(null),
    rabbitmqRoutingKeyInputRef: ref(null),
    rabbitmqQueueNameInputRef: ref(null),
    rabbitmqMessageBodyInputRef: ref(null),
    selectedNode: mockSelectedNode,
    selectedNodeEvaluateDialogLabel: "publishStep",
    rabbitmqSendExpressionFieldCount: 4,
    handleRabbitmqSendExpressionFieldNavigate: vi.fn(),
    onRabbitmqSendRegisterExpressionFieldIndex: vi.fn(),
    rabbitmqCredentialOptions: [],
    rabbitmqOperationOptions: [],
    updateNodeData: mockUpdateNodeData,
  }),
}));

function createRabbitmqSendNode(data: Partial<WorkflowNode["data"]> = {}): WorkflowNode {
  return {
    id: "mq-1",
    type: "rabbitmq",
    position: { x: 0, y: 0 },
    data: {
      label: "publishStep",
      rabbitmqOperation: "send",
      ...data,
    },
  } as WorkflowNode;
}

async function renderRabbitmqProperties(): Promise<string> {
  capturedExpressionInputs.clear();
  const app = createSSRApp({
    render: () => h(RabbitmqNodeProperties),
  });
  const html = await renderToString(app);
  return html.replace(/&quot;/g, '"').replace(/<!--[\s\S]*?-->/g, "");
}

describe("RabbitmqNodeProperties send message body", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows $input when rabbitmqMessageBody is missing and keeps empty string when cleared", async () => {
    mockSelectedNode.value = createRabbitmqSendNode();
    await renderRabbitmqProperties();
    expect(capturedExpressionInputs.get("rabbitmqMessageBody")).toBe("$input");

    mockSelectedNode.value = createRabbitmqSendNode({ rabbitmqMessageBody: "" });
    await renderRabbitmqProperties();
    expect(capturedExpressionInputs.get("rabbitmqMessageBody")).toBe("");
  });

  it("hints that an empty Message Body field sends an empty message", async () => {
    mockSelectedNode.value = createRabbitmqSendNode();

    const html = await renderRabbitmqProperties();

    expect(html).toContain("an empty field sends an empty message");
  });
});
