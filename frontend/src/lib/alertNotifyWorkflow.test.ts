import { describe, expect, it } from "vitest";

import {
  clearSelfNotifyWorkflow,
  isNotifyWorkflowMissing,
} from "@/lib/alertNotifyWorkflow";

describe("clearSelfNotifyWorkflow", () => {
  it("clears notifyWorkflowId when a workflow scope change makes it match workflowId", () => {
    expect(clearSelfNotifyWorkflow("workflow", "wf-notify", "wf-notify")).toBeNull();
  });

  it("keeps notifyWorkflowId when a workflow scope change selects a different workflow", () => {
    expect(clearSelfNotifyWorkflow("workflow", "wf-watched", "wf-notify")).toBe("wf-notify");
  });

  it("clears notifyWorkflowId for a self-referencing AI draft", () => {
    const draft = {
      scope: "workflow" as const,
      workflow_id: "wf-1",
      notify_workflow_id: "wf-1",
    };

    expect(
      clearSelfNotifyWorkflow(draft.scope, draft.workflow_id, draft.notify_workflow_id),
    ).toBeNull();
  });

  it("clears notifyWorkflowId when opening a saved alert with matching workflow ids", () => {
    const savedAlert = {
      scope: "workflow" as const,
      workflow_id: "wf-self",
      notify_workflow_id: "wf-self",
    };

    expect(
      clearSelfNotifyWorkflow(
        savedAlert.scope,
        savedAlert.workflow_id,
        savedAlert.notify_workflow_id,
      ),
    ).toBeNull();
  });

  it("leaves system scope unchanged even when ids match or workflowId is null", () => {
    expect(clearSelfNotifyWorkflow("system", "wf-1", "wf-1")).toBe("wf-1");
    expect(clearSelfNotifyWorkflow("system", null, "wf-1")).toBe("wf-1");
  });

  it("leaves null and empty ids unchanged", () => {
    expect(clearSelfNotifyWorkflow("workflow", null, "wf-1")).toBe("wf-1");
    expect(clearSelfNotifyWorkflow("workflow", "wf-1", null)).toBeNull();
    expect(clearSelfNotifyWorkflow("workflow", "", "")).toBe("");
  });
});

describe("isNotifyWorkflowMissing", () => {
  it("returns true only when existing mode has no selected workflow", () => {
    expect(isNotifyWorkflowMissing("existing", null)).toBe(true);
    expect(isNotifyWorkflowMissing("existing", "")).toBe(true);
    expect(isNotifyWorkflowMissing("existing", "wf-notify")).toBe(false);
    expect(isNotifyWorkflowMissing("create", null)).toBe(false);
    expect(isNotifyWorkflowMissing("none", null)).toBe(false);
  });
});
