import { expect, test } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

import { contrastRatio } from "./color-contrast";
import {
  createWorkflow,
  deleteAllBoards,
  deleteWorkflow,
  prepareAuthenticatedPage,
} from "./support";

// Board tests share one account's board list and assert on its empty state.
test.describe.configure({ mode: "serial" });

test.beforeEach(async ({ page }) => {
  await prepareAuthenticatedPage(page);
  await deleteAllBoards(page);
});

test.afterEach(async ({ page }) => {
  await deleteAllBoards(page);
});

const DEFAULT_COLUMNS = ["Backlog", "Planning", "Development", "Done"];

type ApiColumn = { id: string; name: string };
type ApiCard = { id: string; column_id: string; run_status: string };

interface BoardSetupOptions {
  mapperCredentialId?: string;
}

interface TouchPoint {
  x: number;
  y: number;
}

/** The board dialogs require an Agentic Kanban Model, so the account needs a credential the
 *  API accepts as its own (the models come from the provider catalog, no provider call).
 *  Credential names are unique per user, so reuse an existing Board model across serial tests. */
async function setUpMapperCredential(page: Page): Promise<string> {
  const listResponse = await page.request.get("/api/credentials");
  expect(listResponse.ok()).toBeTruthy();
  const existing = (await listResponse.json()) as Array<{ id: string; name: string; type: string }>;
  const found = existing.find((credential) => credential.name === "Board model");
  if (found) return found.id;

  const response = await page.request.post("/api/credentials", {
    data: { name: "Board model", type: "openai", config: { api_key: "sk-board-e2e" } },
  });
  expect(response.ok()).toBeTruthy();
  const credential = (await response.json()) as { id: string };
  return credential.id;
}

/** Pick the credential and model in a board dialog. */
async function pickMapperModel(page: Page): Promise<void> {
  await page.getByPlaceholder("Credential", { exact: true }).click();
  await page.getByRole("option", { name: "Board model" }).click();
  await page.getByPlaceholder("Model", { exact: true }).click();
  await page.getByRole("option", { name: "GPT-4o", exact: true }).click();
}

/** Board actions are gated on the Agentic Kanban Model in the UI, so tests that need
 *  cards on the board set them up through the API. */
async function createBoardWithCard(
  page: Page,
  title: string,
  options?: BoardSetupOptions,
): Promise<{ boardId: string; cardId: string; columns: ApiColumn[] }> {
  const createResponse = await page.request.post("/api/boards", {
    data: {
      name: "Test",
      mapper_model: options?.mapperCredentialId ? "gpt-4o" : undefined,
      mapper_credential_id: options?.mapperCredentialId,
    },
  });
  expect(createResponse.ok()).toBeTruthy();
  const board = (await createResponse.json()) as { id: string };
  const stateResponse = await page.request.get(`/api/boards/${board.id}`);
  expect(stateResponse.ok()).toBeTruthy();
  const state = (await stateResponse.json()) as {
    columns: ApiColumn[];
    mapper_model: string | null;
    mapper_credential_id: string | null;
  };
  if (options?.mapperCredentialId) {
    expect(state.mapper_credential_id).toBe(options.mapperCredentialId);
    expect(state.mapper_model).toBe("gpt-4o");
  }
  const columns: ApiColumn[] = state.columns;
  const backlog = columns.find((c) => c.name === "Backlog")!;
  const cardResponse = await page.request.post(`/api/boards/${board.id}/cards`, {
    data: { title, column_id: backlog.id },
  });
  expect(cardResponse.ok()).toBeTruthy();
  const card = (await cardResponse.json()) as { id: string };
  return { boardId: board.id, cardId: card.id, columns };
}

async function dispatchSingleTouch(
  target: Locator,
  type: "touchstart" | "touchmove" | "touchend" | "touchcancel",
  point: TouchPoint,
): Promise<void> {
  await target.evaluate(
    (element, eventInit) => {
      const touch = new Touch({
        identifier: 1,
        target: element,
        clientX: eventInit.x,
        clientY: eventInit.y,
        screenX: eventInit.x,
        screenY: eventInit.y,
      });
      const ended = eventInit.type === "touchend" || eventInit.type === "touchcancel";
      element.dispatchEvent(
        new TouchEvent(eventInit.type, {
          bubbles: true,
          cancelable: true,
          touches: ended ? [] : [touch],
          targetTouches: ended ? [] : [touch],
          changedTouches: [touch],
        }),
      );
    },
    { type, ...point },
  );
}

/** Poll the board until the card settles, returning its final column and status. */
async function waitForCard(
  page: Page,
  boardId: string,
  cardId: string,
): Promise<{ column: string; status: string }> {
  let column = "";
  let status = "";
  for (let i = 0; i < 60; i += 1) {
    const s = await (await page.request.get(`/api/boards/${boardId}`)).json();
    const card = (s.cards as ApiCard[]).find((c) => c.id === cardId);
    const columns: ApiColumn[] = s.columns;
    column = columns.find((c) => c.id === card?.column_id)?.name ?? "";
    status = card?.run_status ?? "";
    if (status === "success" || status === "failed") break;
    await page.waitForTimeout(500);
  }
  return { column, status };
}

async function cancelBoardRun(
  page: Page,
  workflowId: string,
  executionId: string,
  boardCard: { boardId: string; cardId: string },
): Promise<void> {
  await page.request.post(`/api/workflows/${workflowId}/executions/${executionId}/cancel`);
  const settled = await waitForCard(page, boardCard.boardId, boardCard.cardId);
  expect(["success", "failed"]).toContain(settled.status);
}

async function createSetOutputWorkflow(page: Page): Promise<{ id: string }> {
  return createWorkflow(
    page,
    `Board WF ${Date.now()}`,
    [
      {
        id: "s1",
        type: "set",
        position: { x: 100, y: 100 },
        data: { label: "greet", mappings: [{ key: "text", value: "ok" }] },
      },
      {
        id: "o1",
        type: "output",
        position: { x: 400, y: 100 },
        data: { label: "out", message: "$greet.text" },
      },
    ],
    [{ id: "e1", source: "s1", target: "o1" }],
  );
}

test("requires the model to create a board, then shows the default columns", async ({ page }) => {
  await setUpMapperCredential(page);
  await page.goto("/?tab=board");
  await expect(page.getByTestId("board-panel")).toBeVisible();

  await page.getByTestId("board-empty-create").click();
  await page.getByPlaceholder("Board name").fill("Launch board");
  // The Agentic Kanban Model is mandatory: a name alone is not enough.
  const create = page.getByRole("button", { name: "Create board" });
  await expect(create).toBeDisabled();

  await pickMapperModel(page);
  await expect(create).toBeEnabled();
  await create.click();

  for (const columnName of DEFAULT_COLUMNS) {
    await expect(page.getByTestId(`board-column-${columnName}`)).toBeVisible();
  }
  // "To Do" is no longer a default column.
  await expect(page.getByTestId("board-column-To Do")).toHaveCount(0);
  await expect(page.getByTestId("board-column-Backlog").getByPlaceholder("Add a card")).toBeEnabled();
});

test("creates and reopens a board with a Model Router and Auto model", async ({ page }) => {
  const providerId = await setUpMapperCredential(page);
  const decisionResponse = await page.request.post("/api/credentials", {
    data: {
      name: `Board decision ${Date.now()}`,
      type: "decision",
      config: { base_url: "https://decision.example.com" },
    },
  });
  expect(decisionResponse.ok()).toBeTruthy();
  const decision = (await decisionResponse.json()) as { id: string };
  let routerId: string | undefined;
  try {
    // The create response can arrive before the credential's transaction commits.
    await expect.poll(async () => {
      const response = await page.request.get("/api/credentials");
      const credentials = await response.json() as Array<{ id: string }>;
      return credentials.some(({ id }) => id === decision.id);
    }).toBe(true);
    const routerResponse = await page.request.post("/api/credentials", {
      data: {
        name: "Board Model Router",
        type: "model_router",
        config: {
          decision_credential_id: decision.id,
          decision_model: "jev-latest",
          routing_instructions: "Pick the model that fits the task.",
          options: [
            {
              id: "fast",
              label: "Fast",
              credential_id: providerId,
              model: "gpt-4o-mini",
              criteria: "Simple tasks",
              is_default: true,
            },
            {
              id: "deep",
              label: "Deep",
              credential_id: providerId,
              model: "gpt-4o",
              criteria: "Complex tasks",
              is_default: false,
            },
          ],
        },
      },
    });
    expect(routerResponse.ok()).toBeTruthy();
    routerId = ((await routerResponse.json()) as { id: string }).id;

    await page.goto("/?tab=board");
    await page.getByTestId("board-empty-create").click();
    await page.getByPlaceholder("Board name").fill("Routed board");
    await page.getByPlaceholder("Credential", { exact: true }).click();
    await expect(page.getByRole("option", { name: "Board model", exact: true })).toBeVisible();
    await expect(page.getByRole("option", { name: /^Board decision/ })).toHaveCount(0);
    await page.getByRole("option", { name: "Board Model Router", exact: true }).click();
    await page.getByPlaceholder("Model", { exact: true }).click();
    await page.getByRole("option", { name: "Auto", exact: true }).click();
    await page.getByRole("button", { name: "Create board" }).click();
    await expect(page.getByTestId("board-column-Backlog")).toBeVisible();
    await expect(page).toHaveURL(/[?&]board=[0-9a-f-]{36}/);

    const boardId = new URL(page.url()).searchParams.get("board");
    const boardResponse = await page.request.get(`/api/boards/${boardId}`);
    expect(boardResponse.ok()).toBeTruthy();
    expect(await boardResponse.json()).toMatchObject({
      mapper_credential_id: routerId,
      mapper_model: "auto",
    });

    await page.reload();
    await page.getByTestId("board-edit").click();
    await expect(page.getByPlaceholder("Credential", { exact: true })).toHaveValue("Board Model Router");
    await expect(page.getByPlaceholder("Model", { exact: true })).toHaveValue("Auto");
  } finally {
    await deleteAllBoards(page);
    if (routerId) await page.request.delete(`/api/credentials/${routerId}`);
    await page.request.delete(`/api/credentials/${decision.id}`);
  }
});

test("blocks board actions until a board has its model", async ({ page }) => {
  // Boards created outside the dialog (here, through the API) can lack a model.
  const { boardId } = await createBoardWithCard(page, "gated");
  await page.goto(`/?tab=board&board=${boardId}`);

  const addCard = page
    .getByTestId("board-column-Backlog")
    .getByPlaceholder("Set the Agentic Kanban Model in board settings first");
  await expect(addCard).toBeDisabled();
});

test("reflects the selected board in the URL and deep-links to it", async ({ page }) => {
  await setUpMapperCredential(page);
  await page.goto("/?tab=board");
  await page.getByTestId("board-empty-create").click();
  await page.getByPlaceholder("Board name").fill("URL board");
  await pickMapperModel(page);
  await page.getByRole("button", { name: "Create board" }).click();

  await expect(page.getByTestId("board-column-Backlog")).toBeVisible();
  await expect(page).toHaveURL(/[?&]board=[0-9a-f-]{36}/);
  const boardId = new URL(page.url()).searchParams.get("board");
  expect(boardId).toBeTruthy();

  await page.goto(`/?tab=board&board=${boardId}`);
  await expect(page.getByTestId("board-column-Backlog")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`board=${boardId}`));
});

test("edits a board name and description from the settings dialog", async ({ page }) => {
  await setUpMapperCredential(page);
  await page.goto("/?tab=board");
  await page.getByTestId("board-empty-create").click();
  await page.getByPlaceholder("Board name").fill("Old name");
  await pickMapperModel(page);
  await page.getByRole("button", { name: "Create board" }).click();
  await expect(page.getByTestId("board-column-Backlog")).toBeVisible();
  await expect(page.getByTestId("board-description")).toHaveCount(0);

  await page.getByTestId("board-edit").click();
  await page.getByTestId("board-edit-name").fill("Launch board");
  await page.getByTestId("board-edit-description").fill("Everything shipping this quarter");
  await page.getByTestId("board-edit-save").click();

  await expect(page.getByTestId("board-description")).toHaveText(
    "Everything shipping this quarter",
  );
  await expect(page.getByPlaceholder("Select board")).toHaveValue("Launch board");
});

test("closes the new board dialog on Escape", async ({ page }) => {
  await page.goto("/?tab=board");
  await page.getByTestId("board-empty-create").click();
  await expect(page.getByPlaceholder("Board name")).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(page.getByPlaceholder("Board name")).not.toBeVisible();
});

test("clones and deletes a card from the hover actions", async ({ page }) => {
  const { boardId } = await createBoardWithCard(page, "Draft brief");
  await page.goto(`/?tab=board&board=${boardId}`);

  const backlog = page.getByTestId("board-column-Backlog");
  await expect(backlog.getByText("Draft brief")).toHaveCount(1);

  const card = backlog.locator("[data-board-card]").first();
  await card.hover();
  await card.locator('[data-testid^="board-card-clone-"]').click();
  await expect(backlog.getByText("Draft brief")).toHaveCount(2);

  page.once("dialog", (dialog) => dialog.accept());
  const firstCard = backlog.locator("[data-board-card]").first();
  await firstCard.hover();
  await firstCard.locator('[data-testid^="board-card-delete-"]').click();
  await expect(backlog.getByText("Draft brief")).toHaveCount(1);
});

test("keeps columns within the viewport and scrolls only the card area", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  const { boardId, columns } = await createBoardWithCard(page, "Card 1");
  const backlog = columns.find((column) => column.name === "Backlog")!;
  for (let index = 2; index <= 18; index += 1) {
    await page.request.post(`/api/boards/${boardId}/cards`, {
      data: { title: `Card ${index}`, column_id: backlog.id },
    });
  }

  await page.goto(`/?tab=board&board=${boardId}`);
  const lane = page.getByTestId("board-column-Backlog");
  const cardArea = page.getByTestId(`board-column-cards-${backlog.id}`);
  const header = page.getByTestId("board-column-handle-Backlog");
  const settings = page.getByTestId(`board-column-settings-${backlog.id}`);

  await expect(lane).toBeVisible();
  await page.waitForTimeout(500);
  const layout = await Promise.all([
    lane.boundingBox(),
    header.boundingBox(),
    settings.boundingBox(),
  ]);
  expect(layout[0]).not.toBeNull();
  expect(layout[1]).not.toBeNull();
  expect(layout[2]).not.toBeNull();
  expect(layout[0]!.width).toBe(288);
  expect(layout[0]!.y + layout[0]!.height).toBeLessThanOrEqual(720);
  expect(layout[0]!.x + layout[0]!.width - (layout[2]!.x + layout[2]!.width)).toBeLessThan(16);
  const pageScroll = await page.evaluate(() => ({
    scrollHeight: document.documentElement.scrollHeight,
    viewportHeight: window.innerHeight,
  }));
  expect(pageScroll.scrollHeight).toBeLessThanOrEqual(pageScroll.viewportHeight);

  const scrollMetrics = await cardArea.evaluate((element) => ({
    clientHeight: element.clientHeight,
    scrollHeight: element.scrollHeight,
  }));
  expect(scrollMetrics.scrollHeight).toBeGreaterThan(scrollMetrics.clientHeight);

  const headerY = layout[1]!.y;
  await cardArea.evaluate((element) => {
    element.scrollTop = element.scrollHeight;
  });
  await expect(header).toBeVisible();
  expect((await header.boundingBox())!.y).toBe(headerY);
});

test("fits board controls and lanes within a mobile viewport", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  const { boardId } = await createBoardWithCard(
    page,
    "Mobile card with a long uninterruptedwordthatmustwrapwithoutoverflowing",
  );

  await page.goto(`/?tab=board&board=${boardId}`);

  const panel = page.getByTestId("board-panel");
  const header = page.getByTestId("board-header");
  const canvas = page.getByTestId("board-canvas");
  const lane = page.getByTestId("board-column-Backlog");
  await expect(lane).toBeVisible();

  const headerBox = await header.boundingBox();
  expect(headerBox).not.toBeNull();
  for (const control of [
    header.getByRole("heading", { name: "Board" }),
    header.getByPlaceholder("Select board"),
    header.getByRole("button", { name: "New board" }),
    header.getByRole("button", { name: "Board settings" }),
    header.getByRole("button", { name: "Delete board" }),
  ]) {
    const controlBox = await control.boundingBox();
    expect(controlBox).not.toBeNull();
    expect(controlBox!.x).toBeGreaterThanOrEqual(headerBox!.x);
    expect(controlBox!.x + controlBox!.width).toBeLessThanOrEqual(
      headerBox!.x + headerBox!.width,
    );
  }

  const layout = await Promise.all([
    panel.evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    })),
    canvas.evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    })),
    lane.boundingBox(),
    lane.evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    })),
  ]);
  expect(layout[0].scrollWidth).toBeLessThanOrEqual(layout[0].clientWidth);
  expect(layout[1].scrollWidth).toBeGreaterThan(layout[1].clientWidth);
  expect(layout[2]).not.toBeNull();
  expect(layout[2]!.width).toBeLessThanOrEqual(layout[1].clientWidth);
  expect(layout[3].scrollWidth).toBeLessThanOrEqual(layout[3].clientWidth);

  const scrollLeft = await canvas.evaluate((element) => {
    element.scrollLeft = element.scrollWidth;
    return element.scrollLeft;
  });
  expect(scrollLeft).toBeGreaterThan(0);
});

test("mobile Back closes card detail without leaving the board", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { boardId, cardId } = await createBoardWithCard(page, "Mobile detail");
  await page.goto(`/?tab=board&board=${boardId}`);
  const boardUrl = page.url();
  const cardPath = `/b/${boardId}/cards/${cardId}`;
  const dialog = page.getByRole("dialog", { name: "Mobile detail" });

  await page.getByTestId(`board-card-${cardId}`).click();
  await expect(dialog).toBeVisible();
  await expect(page).toHaveURL(cardPath);

  await page.goBack();
  await expect(dialog).not.toBeVisible();
  await expect(page).toHaveURL(boardUrl);

  await page.goForward();
  await expect(dialog).toBeVisible();
  await expect(page).toHaveURL(cardPath);
  await page.reload();
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await expect(page).toHaveURL(boardUrl);
});

test("opens a shared card URL directly and keeps the card scoped to its board", async ({ page }) => {
  const { boardId, cardId } = await createBoardWithCard(page, "Linked card");
  const other = await createBoardWithCard(page, "Card on another board");
  await page.goto(`/b/${boardId}/cards/${cardId}`);
  await expect(page.getByRole("dialog", { name: "Linked card" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(`/?tab=board&board=${boardId}`);

  await page.goto(`/b/${boardId}/cards/${other.cardId}`);
  await expect(page.getByRole("alert").filter({ hasText: "Card not found or not accessible." })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Card on another board" })).toHaveCount(0);
});

test("restores the board and target selectors after saving and reloading a Heym node", async ({ page }) => {
  const { cardId, columns } = await createBoardWithCard(page, "Saved card");
  const other = await page.request.post("/api/boards", { data: { name: "Other board" } });
  expect(other.ok()).toBeTruthy();
  const workflow = await createWorkflow(page, "Saved board targets", [
    { id: "reader", type: "heym", position: { x: 0, y: 0 }, data: { label: "reader", heymOperation: "getBoardColumn" } },
  ]);
  const panel = page.locator(".properties-panel");
  const board = panel.getByPlaceholder("Select a board…", { exact: true });
  const node = page.locator('.vue-flow__node[data-id="reader"]');

  async function openProperties(): Promise<void> {
    await expect(node).toBeVisible();
    await page.getByRole("button", { name: "Properties", exact: true }).click();
    await node.click();
  }

  try {
    await page.goto(`/workflows/${workflow.id}`);
    await openProperties();
    await board.click();
    await page.getByRole("option", { name: "Test", exact: true }).click();

    for (const target of [
      { operation: "getBoardColumn", picker: "Select a column…", label: "Backlog", field: "heymBoardColumnId", id: columns[0].id },
      { operation: "getBoardCardId", picker: "Select a card…", label: "Saved card", field: "heymBoardCardId", id: cardId },
    ]) {
      await panel.getByTestId("heym-operation").locator("select").selectOption(target.operation);
      const picker = panel.getByPlaceholder(target.picker, { exact: true });
      await picker.click();
      await page.getByRole("option").filter({ hasText: target.label }).click();
      const saved = page.waitForResponse((response) =>
        response.request().method() === "PUT" && new URL(response.url()).pathname === `/api/workflows/${workflow.id}`,
      );
      await page.getByTestId("save-workflow-button").click();
      expect((await saved).ok()).toBeTruthy();

      await page.reload();
      await openProperties();
      await expect(board).toHaveValue("Test");
      await expect(picker).toHaveValue(target.label);
      await expect(panel.getByTestId(`heym-field-${target.field}`).locator("textarea")).toHaveValue(target.id);
    }
  } finally {
    await deleteWorkflow(page, workflow.id);
  }
});

test("drags a card between columns with touch and shows drop feedback", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId, columns } = await createBoardWithCard(page, "Touch move", {
    mapperCredentialId,
  });
  const planning = columns.find((column) => column.name === "Planning")!;
  await page.goto(`/?tab=board&board=${boardId}`);

  const card = page.getByTestId(`board-card-${cardId}`);
  // Touch drag is gated on the Agentic Kanban Model; wait until the card is actionable.
  await expect(card).toHaveAttribute("draggable", "true");
  const cardBox = await card.boundingBox();
  expect(cardBox).not.toBeNull();
  const start = {
    x: cardBox!.x + cardBox!.width / 2,
    y: cardBox!.y + cardBox!.height / 2,
  };
  await dispatchSingleTouch(card, "touchstart", start);
  await page.waitForTimeout(350);
  await expect(card).toHaveAttribute("aria-grabbed", "true");

  await dispatchSingleTouch(card, "touchcancel", start);
  await expect(card).toHaveAttribute("aria-grabbed", "false");
  await expect(page.getByTestId("board-column-Backlog")).not.toHaveAttribute(
    "data-touch-drag-over",
    "true",
  );
  await dispatchSingleTouch(card, "touchstart", start);
  await page.waitForTimeout(350);
  await expect(card).toHaveAttribute("aria-grabbed", "true");

  // Holding near the edge scrolls the horizontal board until the next lane is reachable.
  for (let index = 0; index < 20; index += 1) {
    await dispatchSingleTouch(card, "touchmove", { x: 385, y: start.y });
  }
  const canvasScroll = await page.getByTestId("board-canvas").evaluate((element) =>
    element.scrollLeft
  );
  expect(canvasScroll).toBeGreaterThan(0);

  const planningLane = page.getByTestId("board-column-Planning");
  const planningBox = await planningLane.boundingBox();
  expect(planningBox).not.toBeNull();
  const destination = {
    x: Math.max(20, Math.min(370, planningBox!.x + planningBox!.width / 2)),
    y: planningBox!.y + Math.min(140, planningBox!.height / 2),
  };
  await dispatchSingleTouch(card, "touchmove", destination);
  await expect(planningLane).toHaveAttribute("data-touch-drag-over", "true");
  await page.screenshot({ path: ".e2e-artifacts/mobile-kanban-touch-drag.png" });

  await dispatchSingleTouch(card, "touchend", destination);
  await expect(planningLane.getByTestId(`board-card-${cardId}`)).toBeVisible();
  await expect(page.getByPlaceholder("Describe the job for this card")).toHaveCount(0);
  await expect
    .poll(async () => {
      const state = await (await page.request.get(`/api/boards/${boardId}`)).json();
      return (state.cards as ApiCard[]).find((entry) => entry.id === cardId)?.column_id;
    })
    .toBe(planning.id);
});

test("keeps desktop card drag and drop working", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId, columns } = await createBoardWithCard(page, "Desktop move", {
    mapperCredentialId,
  });
  const planning = columns.find((column) => column.name === "Planning")!;
  await page.goto(`/?tab=board&board=${boardId}`);

  const dataTransfer = await page.evaluateHandle(() => new DataTransfer());
  await page.getByTestId(`board-card-${cardId}`).dispatchEvent("dragstart", { dataTransfer });
  await page.getByTestId("board-column-Planning").dispatchEvent("drop", { dataTransfer });

  await expect(page.getByTestId("board-column-Planning").getByTestId(`board-card-${cardId}`))
    .toBeVisible();
  await expect
    .poll(async () => {
      const state = await (await page.request.get(`/api/boards/${boardId}`)).json();
      return (state.cards as ApiCard[]).find((entry) => entry.id === cardId)?.column_id;
    })
    .toBe(planning.id);
});

test("keeps a card's place when it is updated and keeps a dragged order", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId, columns } = await createBoardWithCard(page, "Older card", {
    mapperCredentialId,
  });
  const backlog = columns.find((column) => column.name === "Backlog")!;
  const newerCard = await (
    await page.request.post(`/api/boards/${boardId}/cards`, {
      data: { title: "Newer card", column_id: backlog.id },
    })
  ).json() as { id: string };

  await page.goto(`/?tab=board&board=${boardId}`);
  const cards = page.getByTestId(`board-column-cards-${backlog.id}`).locator("[data-board-card]");
  // A new card goes on top of its column.
  await expect(cards.nth(0)).toContainText("Newer card");
  await expect(cards.nth(1)).toContainText("Older card");

  await page.getByTestId(`board-card-${cardId}`).click();
  await page.getByPlaceholder("Describe the job for this card").fill("Recently updated");
  await page.getByTestId("card-description-save").click();
  await expect(page.getByTestId("card-description-saved")).toBeVisible();
  await page.keyboard.press("Escape");

  // Editing a card no longer moves it.
  await expect(cards.nth(0)).toContainText("Newer card");
  await expect(cards.nth(1)).toContainText("Older card");

  // Drop the older card above the newer one; the order survives a reload.
  const dataTransfer = await page.evaluateHandle(() => new DataTransfer());
  await page.getByTestId(`board-card-${cardId}`).dispatchEvent("dragstart", { dataTransfer });
  await page.getByTestId("board-column-Backlog").dispatchEvent("drop", { dataTransfer });
  await expect(cards.nth(0)).toContainText("Older card");
  await page.reload();
  await expect(cards.nth(0)).toContainText("Older card");
  await expect(cards.nth(1)).toContainText("Newer card");
  await expect(page.getByTestId(`board-card-${newerCard.id}`)).toBeVisible();
});

test("sets a card's assignee, priority, due date and labels and shows them", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "NDA for Acme", {
    mapperCredentialId,
  });
  const members = await (await page.request.get(`/api/boards/${boardId}/members`)).json() as
    { user_id: string; name: string | null; email: string }[];
  const owner = members[0];

  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  await page.locator("#card-field-assignee").click();
  await page.getByRole("option", { name: owner.name || owner.email, exact: true }).click();
  await page.locator("#card-field-priority").click();
  await page.getByRole("option", { name: "Urgent", exact: true }).click();
  await page.getByTestId("card-field-due").fill("2020-01-15");
  await page.getByTestId("card-field-labels").fill("Acme, NDA");
  await page.getByTestId("card-fields-save").click();
  await expect(page.getByText("Details saved")).toBeVisible();
  await page.keyboard.press("Escape");

  await expect(page.getByTestId(`board-card-priority-${cardId}`)).toContainText("Urgent");
  await expect(page.getByTestId(`board-card-due-${cardId}`)).toHaveAttribute("data-due", "overdue");
  await expect(page.getByTestId(`board-card-assignee-${cardId}`)).toContainText(
    owner.name || owner.email,
  );
  await expect(page.getByTestId(`board-card-label-${cardId}`)).toHaveCount(2);

  const state = await (await page.request.get(`/api/boards/${boardId}`)).json();
  const saved = (state.cards as { id: string; fields: { priority: string; labels: string[] } }[])
    .find((card) => card.id === cardId)!;
  expect(saved.fields.priority).toBe("urgent");
  expect(saved.fields.labels).toEqual(["Acme", "NDA"]);
});

test("refuses to overwrite a card someone else changed", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Shared card", {
    mapperCredentialId,
  });
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  await page.locator("#card-field-priority").click();
  await page.getByRole("option", { name: "Low", exact: true }).click();

  // Someone else sets the priority while the dialog is open.
  const other = await page.request.patch(`/api/boards/${boardId}/cards/${cardId}`, {
    data: { priority: "high" },
  });
  expect(other.ok()).toBeTruthy();

  await page.getByTestId("card-fields-save").click();
  await expect(page.getByText("This card was changed by someone else.")).toBeVisible();
  await expect(page.locator("#card-field-priority")).toHaveValue("High");
});

test("refuses to overwrite a description someone else changed", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Shared description", {
    mapperCredentialId,
  });
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  const editor = page.getByPlaceholder("Describe the job for this card");
  await editor.fill("My draft");

  // Someone else writes the description while the dialog is open.
  const other = await page.request.patch(`/api/boards/${boardId}/cards/${cardId}`, {
    data: { content: "Their version" },
  });
  expect(other.ok()).toBeTruthy();

  await page.getByTestId("card-description-save").click();
  await expect(page.getByText("This card was changed by someone else.")).toBeVisible();
  await expect(editor).toHaveValue("Their version");
  const saved = await page.request.get(`/api/boards/${boardId}/cards/${cardId}`);
  expect((await saved.json()).card.content).toBe("Their version");
});

test("keeps a description draft when someone else changed another field", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Draft and priority", {
    mapperCredentialId,
  });
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  const editor = page.getByPlaceholder("Describe the job for this card");
  await editor.fill("My draft");

  // Someone else changes only the priority while the description is being edited.
  const other = await page.request.patch(`/api/boards/${boardId}/cards/${cardId}`, {
    data: { priority: "high" },
  });
  expect(other.ok()).toBeTruthy();

  await page.getByTestId("card-description-save").click();
  await expect(page.getByTestId("card-description-saved")).toBeVisible();
  await expect(page.getByText("This card was changed by someone else.")).toHaveCount(0);
  await expect(editor).toHaveValue("My draft");
  const saved = (await (await page.request.get(`/api/boards/${boardId}/cards/${cardId}`)).json()).card;
  expect(saved.content).toBe("My draft");
  expect(saved.fields.priority).toBe("high");
});

test("refuses a description saved elsewhere after the card reloaded", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Draft across a reload", {
    mapperCredentialId,
  });
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  const editor = page.getByPlaceholder("Describe the job for this card");
  await editor.fill("My draft");

  const other = await page.request.patch(`/api/boards/${boardId}/cards/${cardId}`, {
    data: { content: "Their version" },
  });
  expect(other.ok()).toBeTruthy();
  // A comment reloads the card; the draft is kept and must still be checked against the
  // version it started from.
  await page.getByTestId("card-comment-input").fill("Looking at it");
  await page.getByTestId("card-comment-submit").click();
  await expect(page.getByText("Looking at it")).toBeVisible();
  await expect(editor).toHaveValue("My draft");

  await page.getByTestId("card-description-save").click();
  await expect(page.getByText("This card was changed by someone else.")).toBeVisible();
  await expect(editor).toHaveValue("Their version");
  const saved = await page.request.get(`/api/boards/${boardId}/cards/${cardId}`);
  expect((await saved.json()).card.content).toBe("Their version");
});

test("keeps someone else's priority when the details form was loaded before it", async ({
  page,
}) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Details across a reload", {
    mapperCredentialId,
  });
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  await page.getByTestId("card-field-labels").fill("Acme");

  const other = await page.request.patch(`/api/boards/${boardId}/cards/${cardId}`, {
    data: { priority: "high" },
  });
  expect(other.ok()).toBeTruthy();
  await page.getByTestId("card-comment-input").fill("Looking at it");
  await page.getByTestId("card-comment-submit").click();
  await expect(page.getByText("Looking at it")).toBeVisible();

  // Only the labels are saved; the priority someone else set stays.
  await page.getByTestId("card-fields-save").click();
  await expect(page.getByText("Details saved")).toBeVisible();
  await expect(page.getByText("This card was changed by someone else.")).toHaveCount(0);
  const saved = (await (await page.request.get(`/api/boards/${boardId}/cards/${cardId}`)).json()).card;
  expect(saved.fields.labels).toEqual(["Acme"]);
  expect(saved.fields.priority).toBe("high");
});

test("refuses details when someone else changed the same field", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Same field elsewhere", {
    mapperCredentialId,
  });
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  await page.getByTestId("card-field-labels").fill("Acme");

  const other = await page.request.patch(`/api/boards/${boardId}/cards/${cardId}`, {
    data: { labels: ["Globex"] },
  });
  expect(other.ok()).toBeTruthy();

  await page.getByTestId("card-fields-save").click();
  await expect(page.getByText("This card was changed by someone else.")).toBeVisible();
  await expect(page.getByTestId("card-field-labels")).toHaveValue("Globex");
  const saved = (await (await page.request.get(`/api/boards/${boardId}/cards/${cardId}`)).json()).card;
  expect(saved.fields.labels).toEqual(["Globex"]);
});

test("saves the description and then the details in the same dialog", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Both editors", {
    mapperCredentialId,
  });
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  await page.locator("#card-field-priority").click();
  await page.getByRole("option", { name: "High", exact: true }).click();
  await page.getByPlaceholder("Describe the job for this card").fill("Scope and dates");

  await page.getByTestId("card-description-save").click();
  await expect(page.getByTestId("card-description-saved")).toBeVisible();
  await page.getByTestId("card-fields-save").click();
  await expect(page.getByText("Details saved")).toBeVisible();
  await expect(page.getByText("This card was changed by someone else.")).toHaveCount(0);
  await expect(page.locator("#card-field-priority")).toHaveValue("High");
  const saved = (await (await page.request.get(`/api/boards/${boardId}/cards/${cardId}`)).json()).card;
  expect(saved.content).toBe("Scope and dates");
  expect(saved.fields.priority).toBe("high");
});

test("keeps description text typed while the save is on the way", async ({ page }) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Typing during a save", {
    mapperCredentialId,
  });
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();
  const editor = page.getByPlaceholder("Describe the job for this card");
  await editor.fill("First line");

  // Hold the save until more text has been typed.
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(`**/api/boards/${boardId}/cards/${cardId}`, async (route) => {
    if (route.request().method() === "PATCH") await held;
    await route.continue();
  });
  await page.getByTestId("card-description-save").click();
  await editor.fill("First line and a second one");
  release();
  await expect(page.getByTestId("card-description-saved")).toBeVisible();

  await expect(editor).toHaveValue("First line and a second one");
  await expect(page.getByTestId("card-description-save")).toBeVisible();
  const saved = await page.request.get(`/api/boards/${boardId}/cards/${cardId}`);
  expect((await saved.json()).card.content).toBe("First line");
});

test("runs a column workflow chain to completion when a card enters", async ({ page }) => {
  const wf = await createSetOutputWorkflow(page);
  try {
    const { boardId, cardId, columns } = await createBoardWithCard(page, "run me");
    const planning = columns.find((c) => c.name === "Planning")!;
    await page.request.patch(`/api/boards/${boardId}/columns/${planning.id}`, {
      data: { workflow_ids: [wf.id] },
    });
    await page.request.post(`/api/boards/${boardId}/cards/${cardId}/move`, {
      data: { to_column_id: planning.id },
    });

    const { status } = await waitForCard(page, boardId, cardId);
    expect(status).toBe("success");

    const detail = await (
      await page.request.get(`/api/boards/${boardId}/cards/${cardId}`)
    ).json();
    expect(detail.runs.length).toBeGreaterThanOrEqual(1);
    expect(detail.runs[0].status).toBe("success");
  } finally {
    await deleteAllBoards(page);
    await deleteWorkflow(page, wf.id);
  }
});

test("opens a running card workflow on the live canvas", async ({ page }) => {
  const wf = await createWorkflow(
    page,
    `Board Live WF ${Date.now()}`,
    [
      {
        id: "input_board_live",
        type: "textInput",
        position: { x: 100, y: 100 },
        data: { label: "boardInput", inputFields: [{ key: "board" }] },
      },
      {
        id: "wait_board_live",
        type: "wait",
        position: { x: 400, y: 100 },
        data: { label: "waitBoardLive", duration: 12_000 },
      },
      {
        id: "output_board_live",
        type: "output",
        position: { x: 700, y: 100 },
        data: { label: "out", message: "board live complete" },
      },
    ],
    [
      { id: "edge_board_input", source: "input_board_live", target: "wait_board_live" },
      { id: "edge_board_live", source: "wait_board_live", target: "output_board_live" },
    ],
  );

  let activeExecutionId = "";
  let boardCard: { boardId: string; cardId: string } | undefined;
  let cardRunId = "";
  let liveInputText = "";
  try {
    const { boardId, cardId, columns } = await createBoardWithCard(page, "watch live");
    boardCard = { boardId, cardId };
    const planning = columns.find((column) => column.name === "Planning")!;
    await page.request.patch(`/api/boards/${boardId}/columns/${planning.id}`, {
      data: { workflow_ids: [wf.id] },
    });
    await page.request.post(`/api/boards/${boardId}/cards/${cardId}/move`, {
      data: { to_column_id: planning.id },
    });

    await expect
      .poll(async () => {
        const response = await page.request.get(`/api/boards/${boardId}/cards/${cardId}`);
        const detail = (await response.json()) as {
          runs: Array<{ id: string; active_execution_id: string | null }>;
        };
        cardRunId = detail.runs[0]?.id ?? "";
        activeExecutionId = detail.runs[0]?.active_execution_id ?? "";
        return activeExecutionId;
      })
      .not.toBe("");

    await expect
      .poll(async () => {
        const response = await page.request.get("/api/workflows/executions/active");
        const active = (await response.json()) as Array<{
          execution_id: string;
          inputs: Record<string, unknown>;
        }>;
        const inputs = active.find(
          (entry) => entry.execution_id === activeExecutionId,
        )?.inputs;
        liveInputText = inputs?.board ? JSON.stringify(inputs.board) : "";
        return liveInputText;
      })
      .not.toBe("");

    await page.goto(`/?tab=board&board=${boardId}`);
    await page.getByTestId(`board-card-${cardId}`).click();
    await page.getByTestId(`run-open-live-${cardRunId}`).click();
    await expect
      .poll(() => new URL(page.url()).pathname)
      .toBe(`/workflows/${wf.id}/${activeExecutionId}`);
    await expect(page.locator('[data-id="wait_board_live"] .node-base')).toHaveClass(
      /animate-heartbeat/,
    );
    await expect(page.getByPlaceholder("Enter board...")).toHaveValue(liveInputText);
  } finally {
    if (activeExecutionId && boardCard) {
      await cancelBoardRun(page, wf.id, activeExecutionId, boardCard);
    }
    await deleteAllBoards(page);
    await deleteWorkflow(page, wf.id);
  }
});

test("shows the live canvas action after starting a card from its dialog", async ({ page }) => {
  const wf = await createWorkflow(
    page,
    `Board Dialog Live WF ${Date.now()}`,
    [
      {
        id: "wait_board_dialog_live",
        type: "wait",
        position: { x: 100, y: 100 },
        data: { label: "waitBoardDialogLive", duration: 12_000 },
      },
      {
        id: "output_board_dialog_live",
        type: "output",
        position: { x: 400, y: 100 },
        data: { label: "out", message: "dialog live complete" },
      },
    ],
    [
      {
        id: "edge_board_dialog_live",
        source: "wait_board_dialog_live",
        target: "output_board_dialog_live",
      },
    ],
  );

  let activeExecutionId = "";
  let boardCard: { boardId: string; cardId: string } | undefined;
  try {
    const { boardId, cardId, columns } = await createBoardWithCard(page, "run live from dialog");
    boardCard = { boardId, cardId };
    const backlog = columns.find((column) => column.name === "Backlog")!;
    await page.request.patch(`/api/boards/${boardId}/columns/${backlog.id}`, {
      data: { workflow_ids: [wf.id] },
    });

    await page.goto(`/?tab=board&board=${boardId}`);
    await page.getByTestId(`board-card-${cardId}`).click();
    await page.getByTestId("card-run-followup").click();

    await expect
      .poll(async () => {
        const response = await page.request.get(`/api/boards/${boardId}/cards/${cardId}`);
        const detail = (await response.json()) as {
          runs: Array<{ active_execution_id: string | null }>;
        };
        activeExecutionId = detail.runs[0]?.active_execution_id ?? "";
        return activeExecutionId;
      })
      .not.toBe("");

    const openLive = page.locator('[data-testid^="run-open-live-"]');
    await expect(openLive).toBeVisible();
    await openLive.click();
    await expect
      .poll(() => new URL(page.url()).pathname)
      .toBe(`/workflows/${wf.id}/${activeExecutionId}`);
  } finally {
    if (activeExecutionId && boardCard) {
      await cancelBoardRun(page, wf.id, activeExecutionId, boardCard);
    }
    await deleteAllBoards(page);
    await deleteWorkflow(page, wf.id);
  }
});

test("blocks dragging a running card into a different column", async ({ page }) => {
  // This guard is pure frontend behavior (the backend's own race guard is covered by
  // the Python integration tests), so the card's "running" state is stubbed at the
  // network boundary rather than driven by a real backend chain — a genuine run would
  // need the board's Agentic Kanban Model mapper to succeed against a real LLM, which
  // this account's test credential cannot do.
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId, columns } = await createBoardWithCard(page, "still running", {
    mapperCredentialId,
  });
  const backlog = columns.find((column) => column.name === "Backlog")!;

  await page.route(`**/api/boards/${boardId}`, async (route) => {
    const response = await route.fetch();
    const json = (await response.json()) as { cards: ApiCard[] };
    for (const card of json.cards) {
      if (card.id === cardId) card.run_status = "running";
    }
    await route.fulfill({ response, json });
  });

  await page.goto(`/?tab=board&board=${boardId}`);
  await expect(page.getByTestId(`board-card-${cardId}`)).toBeVisible();

  const dataTransfer = await page.evaluateHandle(() => new DataTransfer());
  await page.getByTestId(`board-card-${cardId}`).dispatchEvent("dragstart", { dataTransfer });
  await page.getByTestId("board-column-Planning").dispatchEvent("drop", { dataTransfer });

  await expect(page.getByRole("alert")).toContainText("still running");
  await expect(page.getByTestId("board-column-Backlog").getByTestId(`board-card-${cardId}`))
    .toBeVisible();

  await page.unroute(`**/api/boards/${boardId}`);
  const state = await (await page.request.get(`/api/boards/${boardId}`)).json();
  expect((state.cards as ApiCard[]).find((entry) => entry.id === cardId)?.column_id).toBe(
    backlog.id,
  );
});

test("disables the Run button while a follow-up round is in flight", async ({ page }) => {
  const wf = await createSetOutputWorkflow(page);
  try {
    const { boardId, cardId } = await createBoardWithCard(page, "double click guard");

    await page.goto(`/?tab=board&board=${boardId}`);
    await page.getByTestId(`board-card-${cardId}`).click();

    const runRequests: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes(`/cards/${cardId}/run`)) runRequests.push(request.url());
    });

    const runButton = page.getByTestId("card-run-followup");
    // Two native clicks dispatched in the same synchronous DOM tick: the first click's
    // handler sets the in-flight guard before its first await, so the second click's
    // handler sees it set and returns immediately — this is the actual guard under
    // test, not a race against how fast Playwright can issue two separate clicks.
    await runButton.evaluate((el: HTMLButtonElement) => {
      el.click();
      el.click();
    });

    await expect.poll(() => runRequests.length).toBeGreaterThan(0);
    expect(runRequests.length).toBe(1);
  } finally {
    await deleteAllBoards(page);
    await deleteWorkflow(page, wf.id);
  }
});

test("planning runs but waits there — it does not auto-advance", async ({ page }) => {
  const wf = await createSetOutputWorkflow(page);
  try {
    const { boardId, cardId, columns } = await createBoardWithCard(page, "plan me");
    const planning = columns.find((c) => c.name === "Planning")!;
    await page.request.patch(`/api/boards/${boardId}/columns/${planning.id}`, {
      data: { workflow_ids: [wf.id] },
    });
    await page.request.post(`/api/boards/${boardId}/cards/${cardId}/move`, {
      data: { to_column_id: planning.id },
    });

    const { column, status } = await waitForCard(page, boardId, cardId);
    expect(status).toBe("success");
    // The planning gate: the card stays put waiting for a human answer.
    expect(column).toBe("Planning");
  } finally {
    await deleteAllBoards(page);
    await deleteWorkflow(page, wf.id);
  }
});

test("planning follow-up run waits for a comment before advancing", async ({ page }) => {
  const wf = await createSetOutputWorkflow(page);
  try {
    const { boardId, cardId, columns } = await createBoardWithCard(page, "revise my plan");
    const planning = columns.find((column) => column.name === "Planning")!;
    await page.request.patch(`/api/boards/${boardId}/columns/${planning.id}`, {
      data: { workflow_ids: [wf.id] },
    });
    await page.request.post(`/api/boards/${boardId}/cards/${cardId}/move`, {
      data: { to_column_id: planning.id },
    });

    const initial = await waitForCard(page, boardId, cardId);
    expect(initial).toEqual({ column: "Planning", status: "success" });
    const initialDetail = (await (
      await page.request.get(`/api/boards/${boardId}/cards/${cardId}`)
    ).json()) as { runs: Array<{ status: string }> };

    await page.goto(`/?tab=board&board=${boardId}`);
    await page.getByTestId(`board-card-${cardId}`).click();
    const runRequestPromise = page.waitForRequest(
      (request) =>
        request.method() === "POST" &&
        new URL(request.url()).pathname === `/api/boards/${boardId}/cards/${cardId}/run`,
    );
    await page.getByTestId("card-run-followup").click();
    const runRequest = await runRequestPromise;
    expect(new URL(runRequest.url()).searchParams.get("skip_auto_advance")).toBe("true");

    await expect
      .poll(async () => {
        const response = await page.request.get(`/api/boards/${boardId}/cards/${cardId}`);
        const cardDetail = (await response.json()) as { runs: Array<{ status: string }> };
        if (cardDetail.runs.length <= initialDetail.runs.length) return "waiting";
        return cardDetail.runs[0]?.status ?? "missing";
      })
      .toBe("success");

    await page.waitForTimeout(750);
    const waiting = await waitForCard(page, boardId, cardId);
    expect(waiting).toEqual({ column: "Planning", status: "success" });

    await page.getByTestId("card-comment-input").fill("The plan is approved");
    await page.getByTestId("card-comment-submit").click();
    await expect
      .poll(async () => (await waitForCard(page, boardId, cardId)).column)
      .toBe("Done");
  } finally {
    await deleteAllBoards(page);
    await deleteWorkflow(page, wf.id);
  }
});

test("cascades to the last column once past the planning gate", async ({ page }) => {
  const wf = await createSetOutputWorkflow(page);
  try {
    const { boardId, cardId, columns } = await createBoardWithCard(page, "flow me");
    // Chain on "Development" (index 2, past the gate). "Done" is empty and must be
    // passed through, so the card should end up there.
    const development = columns.find((c) => c.name === "Development")!;
    await page.request.patch(`/api/boards/${boardId}/columns/${development.id}`, {
      data: { workflow_ids: [wf.id] },
    });
    await page.request.post(`/api/boards/${boardId}/cards/${cardId}/move`, {
      data: { to_column_id: development.id },
    });

    const { column, status } = await waitForCard(page, boardId, cardId);
    expect(status).toBe("success");
    expect(column).toBe("Done");
  } finally {
    await deleteAllBoards(page);
    await deleteWorkflow(page, wf.id);
  }
});

test("opens card detail, saves the description and posts a comment", async ({ page }) => {
  const { boardId } = await createBoardWithCard(page, "Plan the beta");
  await page.goto(`/?tab=board&board=${boardId}`);

  const backlog = page.getByTestId("board-column-Backlog");
  await backlog.getByText("Plan the beta").click();

  // Saving the description confirms and updates the board card.
  await page.getByPlaceholder("Describe the job for this card").fill("Ship the beta plan");
  await page.getByTestId("card-description-save").click();
  await expect(page.getByTestId("card-description-saved")).toBeVisible();

  await page.getByTestId("card-comment-input").fill("Focus on developer onboarding");
  await page.getByTestId("card-comment-submit").click();
  await expect(page.getByText("Focus on developer onboarding")).toBeVisible();
});

test("previews Markdown descriptions without saving or losing edits in a wider dialog", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { boardId, cardId } = await createBoardWithCard(page, "Formatted brief");
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByTestId(`board-card-${cardId}`).click();

  const dialog = page.getByRole("dialog", { name: "Formatted brief", exact: true });
  await expect.poll(async () => (await dialog.boundingBox())?.width ?? 0).toBe(896);
  await dialog.getByRole("button", { name: "Preview", exact: true }).click();
  const preview = page.getByTestId("card-description-preview");
  await expect(preview).toContainText("No description yet.");
  await expect(page.getByTestId("card-description-save")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Edit", exact: true }).click();

  const markdown = [
    "## Launch plan",
    "Share the **beta brief** with [the team](https://example.com).",
    "- Collect feedback",
    "",
    "```text",
    "A long code sample " + "word ".repeat(100),
    "```",
    "",
    "| Task | Owner |",
    "| --- | --- |",
    "| Review | Team |",
    '<img src="x" onerror="window.__boardPreviewUnsafe = true">',
    '<a href="javascript:alert(1)">Unsafe link</a>',
  ].join("\n");
  const editor = page.getByPlaceholder("Describe the job for this card");
  await editor.fill(markdown);
  await dialog.getByRole("button", { name: "Preview", exact: true }).click();
  await expect(dialog.getByRole("button", { name: "Edit", exact: true }))
    .toHaveAttribute("aria-pressed", "true");
  await expect(preview.getByRole("heading", { name: "Launch plan" })).toBeVisible();
  await expect(preview.locator("strong")).toHaveText("beta brief");
  await expect(preview.getByRole("listitem")).toHaveText("Collect feedback");
  await expect(preview.getByRole("link", { name: "the team" }))
    .toHaveAttribute("href", "https://example.com");
  expect(await contrastRatio(preview.getByRole("link", { name: "the team" })))
    .toBeGreaterThanOrEqual(4.5);
  await expect(preview.getByRole("cell", { name: "Review", exact: true })).toBeVisible();
  await expect(preview.locator("[onerror], a[href^='javascript:'], script")).toHaveCount(0);
  await expect(editor).toHaveCount(0);
  const unsaved = await page.request.get(`/api/boards/${boardId}/cards/${cardId}`);
  expect((await unsaved.json()).card.content).toBe("");
  await dialog.screenshot({ path: testInfo.outputPath("description-preview-desktop.png") });

  await dialog.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(editor).toHaveValue(markdown);
  await dialog.getByRole("button", { name: "Preview", exact: true }).click();
  await page.getByTestId("card-description-save").click();
  await expect(page.getByTestId("card-description-saved")).toBeVisible();
  const saved = await page.request.get(`/api/boards/${boardId}/cards/${cardId}`);
  expect((await saved.json()).card.content).toBe(markdown);

  await page.keyboard.press("Escape");
  await page.getByTestId(`board-card-${cardId}`).click();
  await expect(editor).toHaveValue(markdown);
  await expect(preview).toHaveCount(0);

  await page.setViewportSize({ width: 320, height: 800 });
  await dialog.getByRole("button", { name: "Preview", exact: true }).click();
  await expect(preview).toBeVisible();
  const mobileLayout = await dialog.evaluate((element) => ({
    width: element.getBoundingClientRect().width,
    scrollWidth: element.scrollWidth,
    clientWidth: element.clientWidth,
  }));
  expect(mobileLayout.width).toBeLessThanOrEqual(288);
  expect(mobileLayout.scrollWidth).toBeLessThanOrEqual(mobileLayout.clientWidth);
  await dialog.screenshot({ path: testInfo.outputPath("description-preview-mobile.png") });
});

test("keeps label chips readable in both themes and exposes their full names", async ({ page }) => {
  const { boardId, cardId } = await createBoardWithCard(page, "Labeled brief");
  const label = "Customer onboarding project";
  const response = await page.request.patch(`/api/boards/${boardId}/cards/${cardId}`, {
    data: { labels: [label] },
  });
  expect(response.ok()).toBeTruthy();
  await page.goto(`/?tab=board&board=${boardId}`);

  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => localStorage.setItem("theme", value), theme);
    await page.reload();
    const chip = page.getByTestId(`board-card-label-${cardId}`);
    await expect(chip).toBeVisible();
    await expect(chip).toHaveAttribute("title", label);
    expect(await contrastRatio(chip), `${theme} label contrast`).toBeGreaterThanOrEqual(4.5);
  }
});

test("attaches a file to a card and removes it", async ({ page }) => {
  const { boardId } = await createBoardWithCard(page, "Needs a brief");
  await page.goto(`/?tab=board&board=${boardId}`);
  const card = page.getByTestId("board-column-Backlog").getByText("Needs a brief");
  await card.click();

  await page.getByTestId("card-attachment-input").setInputFiles({
    name: "brief.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("launch brief"),
  });

  const attachment = page.getByTestId("card-attachment-brief.txt");
  await expect(attachment).toBeVisible();

  // The canvas card shows a paperclip with the attachment count.
  await page.keyboard.press("Escape");
  const badge = page.locator("[data-testid^='board-card-attachments-']");
  await expect(badge).toHaveText("1");

  await card.click();
  await attachment.getByRole("button", { name: "Remove brief.txt" }).click();
  await expect(page.getByTestId("card-attachment-brief.txt")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-testid^='board-card-attachments-']")).toHaveCount(0);
});

test("attaches a file dropped on the card's dropzone", async ({ page }) => {
  const { boardId } = await createBoardWithCard(page, "Drop a brief");
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByText("Drop a brief").click();

  // Build a DataTransfer in the page and drop it on the zone.
  const dataTransfer = await page.evaluateHandle(() => {
    const transfer = new DataTransfer();
    transfer.items.add(new File(["dropped brief"], "dropped.txt", { type: "text/plain" }));
    return transfer;
  });
  await page.getByTestId("card-attachment-dropzone").dispatchEvent("drop", { dataTransfer });

  await expect(page.getByTestId("card-attachment-dropped.txt")).toBeVisible();
});

test("shares a board with a user from the settings dialog", async ({ page, playwright }) => {
  await setUpMapperCredential(page);
  await page.goto("/?tab=board");
  await page.getByTestId("board-empty-create").click();
  await page.getByPlaceholder("Board name").fill("Shared board");
  await pickMapperModel(page);
  await page.getByRole("button", { name: "Create board" }).click();
  await expect(page.getByTestId("board-column-Backlog")).toBeVisible();

  // Share with a second account, then take the share back. The account is registered from
  // its own request context so the page keeps its own session.
  const email = `board-share-${Date.now()}@example.com`;
  const guest = await playwright.request.newContext({ baseURL: page.url() });
  const registered = await guest.post("/api/auth/register", {
    data: { email, password: "Password123!", name: "Share Target" },
  });
  expect(registered.ok()).toBeTruthy();
  await guest.dispose();

  await page.getByTestId("board-edit").click();
  await page.getByTestId("board-share-email").fill(email);
  await page.getByTestId("board-share-add").click();

  const share = page.getByTestId(`board-share-${email}`);
  await expect(share).toContainText("read");

  await share.getByRole("button", { name: `Remove ${email}` }).click();
  await expect(page.getByTestId(`board-share-${email}`)).toHaveCount(0);
});

test("hides card write actions from read-only users while keeping them for owner and writer", async ({
  page,
  browser,
  baseURL,
}) => {
  const mapperCredentialId = await setUpMapperCredential(page);
  const { boardId, cardId } = await createBoardWithCard(page, "Shared card", {
    mapperCredentialId,
  });

  const stamp = Date.now();
  const readerEmail = `board-reader-${stamp}@example.com`;
  const writerEmail = `board-writer-${stamp}@example.com`;
  const readerContext = await browser.newContext({
    baseURL,
    storageState: { cookies: [], origins: [] },
  });
  const writerContext = await browser.newContext({
    baseURL,
    storageState: { cookies: [], origins: [] },
  });
  try {
    const readerPage = await readerContext.newPage();
    const writerPage = await writerContext.newPage();
    await prepareAuthenticatedPage(readerPage);
    await prepareAuthenticatedPage(writerPage);

    expect(
      (
        await readerPage.request.post("/api/auth/register", {
          data: { email: readerEmail, password: "Password123!", name: "Board Reader" },
        })
      ).ok(),
    ).toBeTruthy();
    expect(
      (
        await writerPage.request.post("/api/auth/register", {
          data: { email: writerEmail, password: "Password123!", name: "Board Writer" },
        })
      ).ok(),
    ).toBeTruthy();

    expect(
      (
        await page.request.post(`/api/boards/${boardId}/shares`, {
          data: { email: readerEmail, permission: "read" },
        })
      ).ok(),
    ).toBeTruthy();
    expect(
      (
        await page.request.post(`/api/boards/${boardId}/shares`, {
          data: { email: writerEmail, permission: "write" },
        })
      ).ok(),
    ).toBeTruthy();

    // Owner and write user still see Clone, Delete, and the Add a card row.
    for (const [label, viewer] of [
      ["owner", page],
      ["writer", writerPage],
    ] as const) {
      await viewer.goto(`/?tab=board&board=${boardId}`);
      const backlog = viewer.getByTestId("board-column-Backlog");
      const card = backlog.getByTestId(`board-card-${cardId}`);
      await expect(card, `${label} card`).toBeVisible();
      await card.hover();
      await expect(
        card.getByTestId(`board-card-clone-${cardId}`),
        `${label} clone button`,
      ).toBeVisible();
      await expect(
        card.getByTestId(`board-card-delete-${cardId}`),
        `${label} delete button`,
      ).toBeVisible();
      await expect(
        backlog.getByPlaceholder("Add a card"),
        `${label} add card input`,
      ).toBeVisible();
    }

    // Read-only user sees none of the write actions or the model message.
    await readerPage.goto(`/?tab=board&board=${boardId}`);
    const readerBacklog = readerPage.getByTestId("board-column-Backlog");
    const readerCard = readerBacklog.getByTestId(`board-card-${cardId}`);
    await expect(readerCard).toBeVisible();
    await readerCard.hover();
    await expect(readerCard.getByTestId(`board-card-clone-${cardId}`)).toHaveCount(0);
    await expect(readerCard.getByTestId(`board-card-delete-${cardId}`)).toHaveCount(0);
    await expect(readerBacklog.getByPlaceholder("Add a card")).toHaveCount(0);
    await expect(
      readerBacklog.getByPlaceholder("Set the Agentic Kanban Model in board settings first"),
    ).toHaveCount(0);

    // Failed cards still expose the read-only error history button on hover.
    await readerPage.route(`**/api/boards/${boardId}`, async (route) => {
      const response = await route.fetch();
      const json = (await response.json()) as { cards: ApiCard[] };
      for (const entry of json.cards) {
        if (entry.id === cardId) entry.run_status = "failed";
      }
      await route.fulfill({ response, json });
    });
    await readerPage.reload();
    const failedCard = readerPage
      .getByTestId("board-column-Backlog")
      .getByTestId(`board-card-${cardId}`);
    await expect(failedCard).toBeVisible();
    await failedCard.hover();
    await expect(failedCard.getByTestId(`board-card-error-history-${cardId}`)).toBeVisible();
    await expect(failedCard.getByTestId(`board-card-clone-${cardId}`)).toHaveCount(0);
    await expect(failedCard.getByTestId(`board-card-delete-${cardId}`)).toHaveCount(0);
  } finally {
    await readerContext.close();
    await writerContext.close();
  }
});

test("hides card detail edit actions from read-only users while keeping them for owner and writers", async ({
  page,
  browser,
  baseURL,
}) => {
  const { boardId, cardId, columns } = await createBoardWithCard(page, "Permission card");
  const backlog = columns.find((column) => column.name === "Backlog")!;
  const emptyCardResponse = await page.request.post(`/api/boards/${boardId}/cards`, {
    data: { title: "No attachments card", column_id: backlog.id },
  });
  expect(emptyCardResponse.ok()).toBeTruthy();
  const emptyCard = (await emptyCardResponse.json()) as { id: string };

  const description = "## Launch notes\n\nReady for **review**.";
  const descriptionResponse = await page.request.patch(`/api/boards/${boardId}/cards/${cardId}`, {
    data: { content: description },
  });
  expect(descriptionResponse.ok()).toBeTruthy();

  const attachmentResponse = await page.request.post(
    `/api/boards/${boardId}/cards/${cardId}/attachments`,
    {
      multipart: {
        file: {
          name: "brief.txt",
          mimeType: "text/plain",
          buffer: Buffer.from("launch brief"),
        },
      },
    },
  );
  expect(attachmentResponse.ok()).toBeTruthy();

  const commentResponse = await page.request.post(
    `/api/boards/${boardId}/cards/${cardId}/comments`,
    { data: { content: "Existing update" } },
  );
  expect(commentResponse.ok()).toBeTruthy();
  const comment = (await commentResponse.json()) as { id: string };

  const suffix = Date.now();
  const readerEmail = `board-reader-${suffix}@example.com`;
  const writerEmail = `board-writer-${suffix}@example.com`;
  const readerContext = await browser.newContext({
    baseURL,
    storageState: { cookies: [], origins: [] },
  });
  const writerContext = await browser.newContext({
    baseURL,
    storageState: { cookies: [], origins: [] },
  });

  try {
    const readerPage = await readerContext.newPage();
    await prepareAuthenticatedPage(readerPage);
    const readerRegister = await readerPage.request.post("/api/auth/register", {
      data: { email: readerEmail, password: "Password123!", name: "Board Reader" },
    });
    expect(readerRegister.ok()).toBeTruthy();

    const writerPage = await writerContext.newPage();
    await prepareAuthenticatedPage(writerPage);
    const writerRegister = await writerPage.request.post("/api/auth/register", {
      data: { email: writerEmail, password: "Password123!", name: "Board Writer" },
    });
    expect(writerRegister.ok()).toBeTruthy();

    for (const share of [
      { email: readerEmail, permission: "read" },
      { email: writerEmail, permission: "write" },
    ]) {
      const shareResponse = await page.request.post(`/api/boards/${boardId}/shares`, {
        data: share,
      });
      expect(shareResponse.ok()).toBeTruthy();
    }

    // Read-only user can read description, attachment and activity, with no edit actions.
    await readerPage.goto(`/?tab=board&board=${boardId}`);
    await readerPage.getByTestId(`board-card-${cardId}`).click();
    const readerDialog = readerPage.getByRole("dialog", { name: "Permission card", exact: true });
    const preview = readerDialog.getByTestId("card-description-preview");
    await expect(preview.getByRole("heading", { name: "Launch notes" })).toBeVisible();
    await expect(preview.locator("strong")).toHaveText("review");
    await expect(readerDialog.getByRole("button", { name: "Preview", exact: true })).toHaveCount(0);
    await expect(readerDialog.getByRole("button", { name: "Edit", exact: true })).toHaveCount(0);
    await expect(
      readerDialog.getByPlaceholder("Describe the job for this card"),
    ).toHaveCount(0);
    await expect(readerDialog.getByTestId("card-description-save")).toHaveCount(0);
    await expect(readerDialog.getByTestId("card-run-followup")).toHaveCount(0);

    const readerAttachment = readerDialog.getByTestId("card-attachment-brief.txt");
    await expect(readerAttachment.getByRole("link", { name: "brief.txt" })).toBeVisible();
    await expect(readerAttachment.getByRole("button", { name: "Remove brief.txt" })).toHaveCount(0);
    await expect(readerDialog.getByTestId("card-attachment-dropzone")).toHaveCount(0);

    await readerDialog.getByText("Existing update").hover();
    await expect(readerDialog.getByTestId(`activity-copy-${comment.id}`)).toBeVisible();
    await expect(readerDialog.getByTestId(`activity-delete-${comment.id}`)).toHaveCount(0);
    await expect(readerDialog.getByTestId("card-comment-input")).toHaveCount(0);
    await expect(readerDialog.getByTestId("card-comment-submit")).toHaveCount(0);
    await expect(readerDialog.getByRole("heading", { name: "Runs", exact: true })).toBeVisible();

    await readerPage.keyboard.press("Escape");
    await readerPage.getByTestId(`board-card-${emptyCard.id}`).click();
    const emptyDialog = readerPage.getByRole("dialog", {
      name: "No attachments card",
      exact: true,
    });
    await expect(emptyDialog.getByTestId("card-description-preview")).toContainText(
      "No description yet.",
    );
    await expect(emptyDialog.getByRole("heading", { name: "Attachments", exact: true })).toHaveCount(
      0,
    );

    // Owner and write collaborator still see every edit action.
    for (const activePage of [page, writerPage]) {
      await activePage.goto(`/?tab=board&board=${boardId}`);
      await activePage.getByTestId(`board-card-${cardId}`).click();
      const dialog = activePage.getByRole("dialog", { name: "Permission card", exact: true });
      await expect(dialog.getByTestId("card-run-followup")).toBeVisible();
      await expect(dialog.getByRole("button", { name: "Preview", exact: true })).toBeVisible();
      const editor = dialog.getByPlaceholder("Describe the job for this card");
      await expect(editor).toHaveValue(description);
      await editor.fill(`${description}\nDraft`);
      await expect(dialog.getByTestId("card-description-save")).toBeVisible();
      await editor.fill(description);

      const attachment = dialog.getByTestId("card-attachment-brief.txt");
      await expect(attachment.getByRole("link", { name: "brief.txt" })).toBeVisible();
      await expect(attachment.getByRole("button", { name: "Remove brief.txt" })).toBeVisible();
      await expect(dialog.getByTestId("card-attachment-dropzone")).toBeVisible();

      await dialog.getByText("Existing update").hover();
      await expect(dialog.getByTestId(`activity-copy-${comment.id}`)).toBeVisible();
      await expect(dialog.getByTestId(`activity-delete-${comment.id}`)).toBeVisible();
      await expect(dialog.getByTestId("card-comment-input")).toBeVisible();
      await expect(dialog.getByTestId("card-comment-submit")).toBeVisible();
      await activePage.keyboard.press("Escape");
    }
  } finally {
    await readerContext.close();
    await writerContext.close();
  }
});

test("deletes an activity from the card timeline", async ({ page }) => {
  const { boardId } = await createBoardWithCard(page, "Timeline card");
  await page.goto(`/?tab=board&board=${boardId}`);
  await page.getByText("Timeline card").click();

  await page.getByTestId("card-comment-input").fill("Drop this note");
  await page.getByTestId("card-comment-submit").click();
  const comment = page.getByText("Drop this note");
  await expect(comment).toBeVisible();

  const entry = page.locator("[data-testid^='activity-delete-']").first();
  await entry.click();

  await expect(page.getByText("Drop this note")).toHaveCount(0);
});

test("reorders columns by dragging a column header", async ({ page }) => {
  const { boardId } = await createBoardWithCard(page, "Stay put");
  await page.goto(`/?tab=board&board=${boardId}`);

  const dataTransfer = await page.evaluateHandle(() => new DataTransfer());
  await page
    .getByTestId("board-column-handle-Done")
    .dispatchEvent("dragstart", { dataTransfer });
  await page
    .getByTestId("board-column-handle-Planning")
    .dispatchEvent("drop", { dataTransfer });

  const headers = page.locator("[data-testid^='board-column-handle-']");
  await expect(headers.nth(1)).toHaveAttribute("data-testid", "board-column-handle-Done");

  const state = await (await page.request.get(`/api/boards/${boardId}`)).json();
  expect((state.columns as ApiColumn[]).map((c) => c.name)).toEqual([
    "Backlog",
    "Done",
    "Planning",
    "Development",
  ]);
});
