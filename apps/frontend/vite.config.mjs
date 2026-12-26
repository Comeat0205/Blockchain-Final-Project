import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_TRACERAG_");
  const target = env.VITE_TRACERAG_API_BASE_URL || "http://127.0.0.1:8000";
  return { server: { proxy: { "/api/v1": { target, changeOrigin: true } } } };
});
