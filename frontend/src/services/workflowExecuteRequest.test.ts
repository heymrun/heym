import { describe, expect, it } from "vitest";
import { buildWorkflowExecuteRequest } from "@/services/api";

describe("buildWorkflowExecuteRequest", () => {
  it("wraps generic body in an explicit envelope when pinnedOutputs are provided on a test run", () => {
    const req = buildWorkflowExecuteRequest([1, 2, 3], {
      bodyMode: "generic",
      testRun: true,
      pinnedOutputs: { n1: { ok: true } },
    });

    expect(req.query).toBe("?test_run=true");
    expect(req.headers).toEqual({ "X-Heym-Execute-Envelope": "1" });
    expect(req.payload).toEqual({
      inputs: [1, 2, 3],
      test_run: true,
      pinned_outputs: { n1: { ok: true } },
    });
  });

  it("leaves generic body unwrapped when pinnedOutputs are absent or empty", () => {
    const req = buildWorkflowExecuteRequest({ event: "created" }, {
      bodyMode: "generic",
      testRun: true,
      pinnedOutputs: {},
    });

    expect(req.headers).toEqual({});
    expect(req.payload).toEqual({ event: "created" });
  });

  it("ignores pinnedOutputs when testRun is false", () => {
    const req = buildWorkflowExecuteRequest({ text: "hi" }, {
      bodyMode: "legacy",
      testRun: false,
      pinnedOutputs: { n1: { ok: true } },
    });

    expect(req.headers).toEqual({});
    expect(req.payload).toEqual({
      inputs: { text: "hi" },
      test_run: false,
    });
  });
});
