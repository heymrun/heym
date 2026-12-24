import { defineConfig, devices } from "@playwright/test";

const url = "http://127.0.0.1:4019";

/** Scripts that make pictures instead of checking something: `bun run nav-previews`. */
export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.capture.ts",
  outputDir: "./.e2e-artifacts/capture",
  fullyParallel: true,
  workers: 4,
  reporter: "line",
  use: { ...devices["Desktop Chrome"], baseURL: url, timezoneId: "UTC", deviceScaleFactor: 2 },
  webServer: {
    command: "node ./node_modules/vite/bin/vite.js --port 4019 --strictPort --host 127.0.0.1",
    url,
  },
});
