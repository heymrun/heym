import { request, type FullConfig } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs/promises";
import path from "node:path";

import { E2E_ADMIN, E2E_AUTH_ENV } from "./auth-fixtures";
import { E2E_USER, expectOk, welcomeTourDoneKey } from "./support";

function bootstrapTestAdmin(): void {
  const database = new URL(process.env.DATABASE_URL ?? "");
  if (
    database.protocol !== "postgresql+asyncpg:" ||
    !["127.0.0.1", "localhost"].includes(database.hostname) ||
    database.pathname !== "/heym_e2e" ||
    database.search || database.hash
  ) {
    throw new Error("Only bootstrap the Playwright admin on the local heym_e2e database.");
  }
  const args = ["run", "python", "-m", "app.bootstrap_admin", E2E_ADMIN.email, "--name", "Instance Admin"];
  execFileSync("uv", args, {
    cwd: new URL("../../backend/", import.meta.url),
    env: { ...process.env, ...E2E_AUTH_ENV },
    input: `${E2E_ADMIN.password}\n`,
  });
}

export default async function globalSetup(config: FullConfig): Promise<void> {
  const baseURL = config.projects[0]?.use.baseURL;
  if (typeof baseURL !== "string") {
    throw new Error("Playwright baseURL is required for E2E setup");
  }

  const storageState = config.projects[0]?.use.storageState;
  if (typeof storageState !== "string") {
    throw new Error("Playwright storageState path is required for E2E setup");
  }
  const authStatePath = storageState;
  await fs.mkdir(path.dirname(authStatePath), { recursive: true });

  const context = await request.newContext({ baseURL });
  try {
    // Reuse a previous run's ordinary account without reopening first-admin setup.
    const login = await context.post("/api/auth/login", { data: E2E_USER });
    if (login.status() === 401) {
      bootstrapTestAdmin();
      const registration = await context.post("/api/auth/register", {
        data: { ...E2E_USER, name: "Playwright User" },
      });
      await expectOk(registration);
    } else {
      await expectOk(login);
    }
    const state = await context.storageState();
    state.origins = [
      { origin: baseURL, localStorage: [{ name: await welcomeTourDoneKey(context), value: "1" }] },
    ];
    await fs.writeFile(authStatePath, JSON.stringify(state));
  } finally {
    await context.dispose();
  }
}
