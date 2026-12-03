import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.P28_API_URL || "http://127.0.0.1:8228";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5228,
    strictPort: true,
    proxy: Object.fromEntries(
      ["/api", "/health", "/openapi.json", "/docs", "/metrics", "/redoc"].map(
        (path) => [path, apiTarget],
      ),
    ),
  },
  preview: { host: "127.0.0.1", port: 5228, strictPort: true },
});
