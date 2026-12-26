// Merge the istanbul counters saved by tests/coverage.ts (.nyc_output/*.json) into
// HTML + JSON reports under artifacts/coverage/frontend-system (PA5 c.3).
// Usage after `VITE_COVERAGE=true npx playwright test`: npm run coverage:system:report
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import libCoverage from "istanbul-lib-coverage";
import libReport from "istanbul-lib-report";
import reports from "istanbul-reports";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const input = join(root, ".nyc_output");
const output = join(root, "..", "..", "artifacts", "coverage", "frontend-system");

let files;
try { files = readdirSync(input).filter(name => name.endsWith(".json")); } catch { files = []; }
if (!files.length) {
  console.error("No coverage in apps/frontend/.nyc_output. Run Playwright with VITE_COVERAGE=true first.");
  process.exit(1);
}
const map = libCoverage.createCoverageMap({});
for (const name of files) map.merge(JSON.parse(readFileSync(join(input, name), "utf8")));
// Only the application source; never test helpers or dependencies.
map.filter(file => relative(join(root, "src"), file).split(/[\\/]/)[0] !== "..");

const context = libReport.createContext({ dir: output, coverageMap: map, defaultSummarizer: "nested" });
for (const reporter of ["html", "json", "json-summary", "text-summary"]) reports.create(reporter).execute(context);
console.log(`${files.length} coverage snapshots, ${map.files().length} source files -> ${relative(root, output)}`);
