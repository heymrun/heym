import { expect, test, type Locator, type Page } from "@playwright/test";

import { createWorkflow, deleteWorkflow, prepareAuthenticatedPage } from "./support";

interface NavigationTargetCase {
  id: string;
  type: string;
  label: string;
  data: Record<string, unknown>;
  expectedHeading: string;
  expectFallback?: boolean;
}

const NAVIGATION_CASES: NavigationTargetCase[] = [
  {
    id: "tg",
    type: "telegram",
    label: "Telegram Target",
    data: { credentialId: "", chatId: "123", message: "$input.text" },
    expectedHeading: "Telegram Target – Message",
  },
  {
    id: "dec",
    type: "decision",
    label: "Decision Target",
    data: {
      credentialId: "",
      model: "",
      state: "$input.text",
      questions: [],
      imagesEnabled: false,
      images: [],
      customBodyEnabled: false,
      customBody: "",
    },
    expectedHeading: "Decision Target – State",
  },
  {
    id: "oc",
    type: "opencodeGo",
    label: "OpenCode Target",
    data: {
      credentialId: "",
      githubCredentialId: "",
      repositoryUrl: "https://github.com/acme/demo",
      baseBranch: "main",
      taskPrompt: "$input.text",
      branchName: "opencode/$executionId",
    },
    expectedHeading: "OpenCode Target – Task prompt",
  },
  {
    id: "sen",
    type: "sentry",
    label: "Sentry Target",
    data: {
      credentialId: "",
      sentryOperation: "getIssue",
      sentryOrganizationSlug: "acme",
      sentryIssueId: "42",
    },
    expectedHeading: "Sentry Target – Organization Slug",
  },
  {
    id: "notn",
    type: "notion",
    label: "Notion Target",
    data: {
      credentialId: "",
      notionOperation: "search",
      notionQuery: "$input.text",
    },
    expectedHeading: "Notion Target – Search Query",
  },
  {
    id: "gm",
    type: "googleMeet",
    label: "Google Meet Target",
    data: {
      credentialId: "",
      gmOperation: "read",
      gmCalendarId: "primary",
      gmTimeZone: "UTC",
    },
    expectedHeading: "Google Meet Target – Calendar ID or Email",
  },
  {
    id: "outc",
    type: "outlookCalendar",
    label: "Outlook Calendar Target",
    data: {
      credentialId: "",
      ocOperation: "read",
      ocCalendarId: "primary",
      ocTimeZone: "UTC",
    },
    expectedHeading: "Outlook Calendar Target – Calendar",
  },
  {
    id: "appr",
    type: "approval",
    label: "Approval Target",
    data: {
      approvalKind: "approval",
      message: "Go on with this?",
      approvalDraft: "$input.text",
    },
    expectedHeading: "Approval Target – What Heym asks",
  },
  {
    id: "heym-hist",
    type: "heym",
    label: "Heym History",
    data: {
      heymOperation: "getExecutionHistory",
      heymWorkflowId: "",
      heymStatus: "success",
    },
    expectedHeading: "Heym History – Status filter",
  },
  {
    id: "gd",
    type: "googleDrive",
    label: "Google Drive Target",
    data: {
      credentialId: "",
      gdOperation: "listFolderFiles",
      gdFolderId: "root",
    },
    expectedHeading: "Google Drive Target – Folder ID or URL",
  },
  {
    id: "heym-wf",
    type: "heym",
    label: "Heym Workflow",
    data: {
      heymOperation: "getWorkflow",
      heymWorkflowId: "",
    },
    expectedHeading: "Heym Workflow – No expression fields",
    expectFallback: true,
  },
  {
    id: "notn-empty",
    type: "notion",
    label: "Notion Empty",
    data: {
      credentialId: "",
      notionOperation: "",
    },
    expectedHeading: "Notion Empty – No expression fields",
    expectFallback: true,
  },
  {
    id: "gd-empty",
    type: "googleDrive",
    label: "Google Drive Empty",
    data: {
      credentialId: "",
      gdOperation: "",
    },
    expectedHeading: "Google Drive Empty – No expression fields",
    expectFallback: true,
  },
];

function openDialogContainer(page: Page, heading: string): Locator {
  return page
    .locator("div.pointer-events-auto.relative.z-10")
    .filter({ has: page.getByRole("heading", { name: heading, exact: true }) });
}

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
});

test("navigates between expression-capable nodes, Heym operations, and fallback targets", async ({
  page,
}) => {
  const nodes: Record<string, unknown>[] = [
    {
      id: "hub",
      type: "set",
      position: { x: 80, y: 260 },
      data: {
        label: "Hub Set",
        mappings: [{ key: "text", value: "$input.text" }],
      },
    },
    ...NAVIGATION_CASES.map((item, index) => ({
      id: item.id,
      type: item.type,
      position: { x: 460, y: 40 + index * 90 },
      data: {
        label: item.label,
        ...item.data,
      },
    })),
  ];

  const edges: Record<string, unknown>[] = NAVIGATION_CASES.map((item) => ({
    id: `edge-hub-${item.id}`,
    source: "hub",
    target: item.id,
  }));

  const workflow = await createWorkflow(
    page,
    `Expression Dialog Nav ${Date.now()}`,
    nodes,
    edges,
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    const hubNode = page.locator('.vue-flow__node[data-id="hub"]');
    await expect(hubNode).toBeVisible();

    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await hubNode.dblclick();

    await expect(
      page.getByRole("heading", { name: "Hub Set – text", exact: true }),
    ).toBeVisible();
    await expect(page.locator("[data-expression-evaluate-dialog]")).toHaveCount(1);

    for (const target of NAVIGATION_CASES) {
      const hubDialog = page.locator("[data-expression-evaluate-dialog]");
      await hubDialog.getByRole("button", { name: target.label, exact: true }).click();

      const heading = page.getByRole("heading", {
        name: target.expectedHeading,
        exact: true,
      });
      await expect(heading).toBeVisible();

      if (target.expectFallback) {
        await expect(page.getByText("This node has no expression editor.")).toBeVisible();
        await expect(page.locator("[data-expression-evaluate-dialog]")).toHaveCount(0);
      } else {
        await expect(page.locator("[data-expression-evaluate-dialog]")).toHaveCount(1);
        await expect(page.getByText("This node has no expression editor.")).toHaveCount(0);
      }

      const targetDialog = openDialogContainer(page, target.expectedHeading);
      await targetDialog.getByRole("button", { name: "Hub Set", exact: true }).click();

      await expect(
        page.getByRole("heading", { name: "Hub Set – text", exact: true }),
      ).toBeVisible();
      await expect(page.locator("[data-expression-evaluate-dialog]")).toHaveCount(1);
    }
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("closes prior dialog and preserves unsaved text when navigating from second Set mapping", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Set Mapping Nav ${Date.now()}`,
    [
      {
        id: "set-one",
        type: "set",
        position: { x: 100, y: 180 },
        data: {
          label: "Set One",
          mappings: [
            { key: "first", value: "$input.a" },
            { key: "second", value: "$input.b" },
          ],
        },
      },
      {
        id: "set-two",
        type: "set",
        position: { x: 460, y: 180 },
        data: {
          label: "Set Two",
          mappings: [
            { key: "targetFirst", value: "$Set One.first" },
            { key: "targetSecond", value: "$Set One.second" },
          ],
        },
      },
    ],
    [
      {
        id: "edge-set-one-two",
        source: "set-one",
        target: "set-two",
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    const setOneNode = page.locator('.vue-flow__node[data-id="set-one"]');
    await expect(setOneNode).toBeVisible();

    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await setOneNode.click();

    const panel = page.locator(".properties-panel");
    const expandButtons = panel.getByTitle("Expand editor");
    await expect(expandButtons).toHaveCount(2);
    await expandButtons.nth(1).click();

    await expect(
      page.getByRole("heading", { name: "Set One – second", exact: true }),
    ).toBeVisible();
    await expect(page.locator("[data-expression-evaluate-dialog]")).toHaveCount(1);

    const unsavedText = "$input.b + ' unsaved'";
    const sourceDialog = page.locator("[data-expression-evaluate-dialog]");
    await sourceDialog.locator("textarea").fill(unsavedText);
    await sourceDialog.getByRole("button", { name: "Set Two", exact: true }).click();

    await expect(
      page.getByRole("heading", { name: "Set Two – targetFirst", exact: true }),
    ).toBeVisible();
    await expect(page.locator("[data-expression-evaluate-dialog]")).toHaveCount(1);

    await page
      .locator("[data-expression-evaluate-dialog]")
      .getByRole("button", { name: "Cancel", exact: true })
      .click();
    await expect(page.locator("[data-expression-evaluate-dialog]")).toHaveCount(0);

    await setOneNode.click();
    const mappingRows = panel.locator("div.grid").filter({ has: page.getByTitle("Expand editor") });
    await expect(mappingRows.nth(1).locator("input").nth(1)).toHaveValue(unsavedText);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("keeps Approval dialog open with typed text when preview run finishes", async ({
  page,
}) => {
  const workflow = await createWorkflow(
    page,
    `Approval Preview Persistence ${Date.now()}`,
    [
      {
        id: "wait-node",
        type: "wait",
        position: { x: 80, y: 180 },
        data: {
          label: "Wait",
          duration: 1200,
        },
      },
      {
        id: "set-node",
        type: "set",
        position: { x: 340, y: 180 },
        data: {
          label: "Set",
          mappings: [{ key: "text", value: "" }],
        },
      },
      {
        id: "approval-node",
        type: "approval",
        position: { x: 600, y: 180 },
        data: {
          label: "Approval",
          approvalKind: "approval",
          message: "Go on with this?",
          approvalDraft: "$Set.text",
        },
      },
    ],
    [
      {
        id: "edge-wait-set",
        source: "wait-node",
        target: "set-node",
      },
      {
        id: "edge-set-approval",
        source: "set-node",
        target: "approval-node",
      },
    ],
  );

  try {
    await page.goto(`/workflows/${workflow.id}`);
    const setNode = page.locator('.vue-flow__node[data-id="set-node"]');
    await expect(setNode).toBeVisible();

    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await setNode.dblclick();

    await expect(
      page.getByRole("heading", { name: "Set – text", exact: true }),
    ).toBeVisible();

    const executeResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        new URL(response.url()).pathname === `/api/workflows/${workflow.id}/execute`,
    );
    const evaluateResponsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        new URL(response.url()).pathname === "/api/expressions/evaluate",
    );

    const setDialog = page.locator("[data-expression-evaluate-dialog]");
    await setDialog.getByRole("button", { name: "Approval", exact: true }).click();

    const approvalHeading = page.getByRole("heading", {
      name: "Approval – What Heym asks",
      exact: true,
    });
    await expect(approvalHeading).toBeVisible();

    const typedText = "Send update for $Set.text?";
    const approvalDialog = page.locator("[data-expression-evaluate-dialog]");
    const approvalTextarea = approvalDialog.locator("textarea");
    await approvalTextarea.fill(typedText);

    const executeResponse = await executeResponsePromise;
    expect(executeResponse.ok()).toBeTruthy();
    const evaluateResponse = await evaluateResponsePromise;
    expect(evaluateResponse.ok()).toBeTruthy();

    await expect(approvalHeading).toBeVisible();
    await expect(page.locator("[data-expression-evaluate-dialog]")).toHaveCount(1);
    await expect(approvalTextarea).toHaveValue(typedText);
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});
