import { defineConfig } from "@playwright/test";
import base from "./playwright.config";
import { apiCoverageStop } from "./tests/system-coverage-teardown";

// System tests on the real API and PostgreSQL, without page.route mocks (PA5 c.2).
// scripts/system_server.py gives every run a fresh database. Run: npx playwright test -c playwright.system.config.ts
const port = Number(process.env.E2E_PORT || 5186);
const apiPort = Number(process.env.E2E_API_PORT || 8016);
const coverage = process.env.E2E_API_COVERAGE === "1";
const origin = `http://127.0.0.1:${port}`;

export default defineConfig({
  ...base,
  testDir: "./tests-system",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  outputDir: process.env.E2E_OUTPUT_DIR || "test-results-system",
  use: { ...base.use, actionTimeout: 15_000, navigationTimeout: 30_000, baseURL: origin, extraHTTPHeaders: { Origin: origin }, locale: "vi-VN", timezoneId: "Asia/Ho_Chi_Minh" },
  webServer: [
    {
      command: `"${process.env.E2E_PYTHON || "python"}" -X utf8 ../../scripts/system_server.py --port ${apiPort}${coverage ? ` --stop-file "${apiCoverageStop}"` : ""}`,
      cwd: "../backend",
      url: `http://127.0.0.1:${apiPort}/health`,
      timeout: 600_000, // The first run imports the medication catalog.
      reuseExistingServer: false,
      env: { AUTH_ALLOWED_ORIGINS: origin, AUTH_LOGIN_ACCOUNT_LIMIT: "1000", AUTH_LOGIN_IP_LIMIT: "2000" },
    },
    {
      command: "npm run dev",
      url: origin,
      reuseExistingServer: false,
      env: { FRONTEND_PORT: String(port), API_PROXY_URL: `http://127.0.0.1:${apiPort}` },
    },
  ],
});
