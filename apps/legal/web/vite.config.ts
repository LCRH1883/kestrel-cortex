import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const repoRoot = path.resolve(import.meta.dirname, "../../..");

// pdf.js loads image decoders (JBIG2, JPEG 2000), colour profiles, the 14 standard
// fonts and CJK character maps at runtime. Serve them from node_modules under
// /pdfjs/ (dev) and copy them into the build, so scanned PDFs render offline.
const pdfjsDir = path.dirname(createRequire(import.meta.url).resolve("pdfjs-dist/package.json"));
const PDFJS_ASSETS = ["wasm", "standard_fonts", "cmaps", "iccs"];

function pdfjsAssets(): Plugin {
  return {
    name: "pdfjs-assets",
    configureServer(server) {
      server.middlewares.use("/pdfjs/", (req, res, next) => {
        const rel = decodeURIComponent((req.url ?? "").split("?")[0]).replace(/^\/+/, "");
        const [dir] = rel.split("/");
        const file = path.resolve(pdfjsDir, rel);
        if (!PDFJS_ASSETS.includes(dir) || !file.startsWith(pdfjsDir + path.sep) || !fs.existsSync(file)) return next();
        if (file.endsWith(".wasm")) res.setHeader("Content-Type", "application/wasm");
        fs.createReadStream(file).pipe(res);
      });
    },
    generateBundle() {
      for (const dir of PDFJS_ASSETS) {
        for (const name of fs.readdirSync(path.join(pdfjsDir, dir))) {
          if (name.startsWith("LICENSE")) continue;
          this.emitFile({ type: "asset", fileName: `pdfjs/${dir}/${name}`, source: fs.readFileSync(path.join(pdfjsDir, dir, name)) });
        }
      }
    },
  };
}

// The browser talks only to Vite; /api is proxied to Django so cookies and
// CSRF stay same-origin. In Compose API_TARGET is http://app:8000.
export default defineConfig({
  plugins: [react(), pdfjsAssets()],
  resolve: {
    alias: {
      "@caseorg/api-client": path.resolve(repoRoot, "shared/api-client/src"),
      "@caseorg/ui": path.resolve(repoRoot, "shared/ui/src"),
      "@caseorg/viewers": path.resolve(repoRoot, "shared/viewers/src"),
      "@caseorg/core-web": path.resolve(repoRoot, "core/web/src"),
      "@caseorg/legal-web": path.resolve(repoRoot, "modules/legal/web/src"),
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    watch: {
      usePolling: Boolean(process.env.CHOKIDAR_USEPOLLING),
      interval: 500,
    },
    fs: {
      allow: [repoRoot],
    },
    proxy: {
      "/api": { target: process.env.API_TARGET ?? "http://localhost:8000", changeOrigin: false },
      "/mcp": { target: process.env.API_TARGET ?? "http://localhost:8000", changeOrigin: false },
    },
  },
});
