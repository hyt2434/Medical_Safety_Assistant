import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import istanbul from "vite-plugin-istanbul";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, import.meta.dirname, "");
  // System-test coverage: VITE_COVERAGE=true serves istanbul-instrumented source
  // (counters in window.__coverage__, collected by tests/coverage.ts). Off by default.
  const coverage = process.env.VITE_COVERAGE === "true";
  return {
    plugins: [
      react(),
      ...(coverage ? [istanbul({ include: "src/*", exclude: ["node_modules", "tests"], extension: [".ts", ".tsx"], requireEnv: false })] : []),
    ],
    server: {
      host: "127.0.0.1",
      port: Number(process.env.FRONTEND_PORT || env.FRONTEND_PORT || 5173),
      strictPort: false,
      proxy: {
        "/api":
          process.env.API_PROXY_URL ||
          env.API_PROXY_URL ||
          "http://127.0.0.1:8000",
      },
    },
  };
});
