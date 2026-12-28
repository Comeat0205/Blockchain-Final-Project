import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  testMatch: "**/*.spec.mjs",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:15173",
    channel: process.env.TRACERAG_BROWSER || "msedge",
  },
  webServer: {
    command: "npm run dev -- --port 15173 --strictPort",
    // A local demo .env.local may point at a persistent Fabric ledger.
    env: { VITE_TRACERAG_MODE: "mock", VITE_TRACERAG_API_BASE_URL: "http://127.0.0.1:18181" },
    url: "http://127.0.0.1:15173",
    reuseExistingServer: false,
  },
});
