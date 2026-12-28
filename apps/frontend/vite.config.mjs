import { defineConfig, loadEnv } from "vite";
import { cpSync } from "node:fs";
import { resolve } from "node:path";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_TRACERAG_");
  const target = env.VITE_TRACERAG_API_BASE_URL || "http://127.0.0.1:8000";
  return {
    server: { proxy: { "/api/v1": { target, changeOrigin: true } } },
    plugins: [{
      name: "local-pdf-cmaps",
      apply: "build",
      writeBundle({ dir }) {
        cpSync("node_modules/pdfjs-dist/cmaps", resolve(dir, "pdf-cmaps"), { recursive: true });
      },
    }],
  };
});
