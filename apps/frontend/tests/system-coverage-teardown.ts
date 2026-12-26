import { existsSync, writeFileSync } from "node:fs";
import { join } from "node:path";

// With E2E_API_COVERAGE=1 the test API runs under coverage (scripts/coverage_server.py).
// Ask it to stop and wait until it has saved its data, before Playwright kills the web servers.
export const apiCoverageStop = join(import.meta.dirname, "..", "..", "..", "artifacts", "coverage", "backend-system", "stop");

export default async function globalTeardown() {
  if (process.env.E2E_API_COVERAGE !== "1") return;
  writeFileSync(apiCoverageStop, "stop");
  const saved = apiCoverageStop + ".saved";
  for (let waited = 0; waited < 60_000; waited += 250) {
    if (existsSync(saved)) return;
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  console.warn("The test API did not save its coverage data within 60 s; backend system coverage is incomplete.");
}
