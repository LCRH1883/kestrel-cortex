import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const root = path.resolve(import.meta.dirname, "../../..");

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@caseorg/api-client": path.join(root, "shared/api-client/src"),
      "@caseorg/ui": path.join(root, "shared/ui/src"),
      "@caseorg/viewers": path.join(root, "shared/viewers/src"),
      "@caseorg/osint-web": path.join(root, "modules/osint/web/src"),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5174,
    strictPort: true,
    proxy: { "/api": { target: process.env.API_TARGET ?? "http://127.0.0.1:5184", changeOrigin: false } },
  },
});
