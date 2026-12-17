import { defineConfig, mergeConfig } from "vitest/config";
import viteConfig from "./vite.config";

// Unit tests (PA5 c.1/c.3): `npm run test:unit` runs src/**/*.test.ts(x) with V8 coverage.
// Every source file is listed in the report, including files no test imports yet.
export default defineConfig(configEnv => mergeConfig(viteConfig(configEnv), defineConfig({
  test: {
    include: ["src/**/*.test.{ts,tsx}"],
    environment: "node",
    passWithNoTests: true,
    reporters: ["default", "junit"],
    outputFile: { junit: "../../artifacts/test-results/frontend-unit.xml" },
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/**/*.test.{ts,tsx}", "src/**/*.d.ts"],
      reporter: ["text-summary", "html", "json", "json-summary"],
      reportsDirectory: "../../artifacts/coverage/frontend-unit",
    },
  },
})));
