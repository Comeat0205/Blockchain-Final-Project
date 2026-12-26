import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";
import { tmpdir } from "node:os";
import { randomUUID } from "node:crypto";

const root = resolve("../..");
const python =
  process.env.TRACERAG_TEST_PYTHON ||
  (process.platform === "win32" ? ".venv/Scripts/python" : ".venv/bin/python");
const base = "http://127.0.0.1:18181";
export default defineConfig({
  testDir: "./tests",
  testMatch: "**/*.backend.mjs",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:15174",
    channel: process.env.TRACERAG_BROWSER || "msedge",
  },
  webServer: [
    {
      command:
        '"' +
        python +
        '" -m uvicorn apps.backend.mock_app:create_mock_app --factory --host 127.0.0.1 --port 18181',
      cwd: process.env.TRACERAG_TEST_BACKEND_ROOT || root,
      env: {
        TRACERAG_RUNTIME_DIR: resolve(tmpdir(), "tracerag-e-" + randomUUID()),
      },
      url: base + "/api/v1/health",
    },
    {
      command: "npm run dev -- --port 15174 --strictPort",
      env: { VITE_TRACERAG_API_BASE_URL: base, VITE_TRACERAG_MODE: "real" },
      url: "http://127.0.0.1:15174",
    },
  ],
});
