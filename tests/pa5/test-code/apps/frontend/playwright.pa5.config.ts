import { defineConfig } from "@playwright/test";
import live from "./playwright.live.config";

// PA5 live system suite (tests-live/pa5-*.spec.ts) against the running stack. One worker: the cases share a server.
export default defineConfig({ ...live, testMatch: "pa5-*.spec.ts", timeout: 120000, expect: { timeout: 10000 },
  outputDir: "../../artifacts/pa5/results", use: { ...live.use, actionTimeout: 15000, navigationTimeout: 30000 } });
