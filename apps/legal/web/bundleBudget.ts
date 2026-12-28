import type { Plugin } from "vite";

// Exemptions are for deferred vendor code. App modules must use the default limit.
const defaultLimitKB = 500;
export const engineLimitKB = 18_000;
export const timelineModule = "/node_modules/vis-timeline/standalone/esm/vis-timeline-graph2d.mjs";

export function limitKB(modules: string[], initial: boolean): number {
  if (initial) return defaultLimitKB;
  const paths = modules.map(id => id.replaceAll("\\", "/"));
  if (paths.length === 1) {
    const [path] = paths;
    if (path.endsWith("/node_modules/@superdoc/docx-engine/dist/docx-engine.es.js")) return engineLimitKB;
    if (/\/node_modules\/superdoc\/dist\/chunks\/pdf\.worker\.min-[\w-]+\.es\.js$/.test(path)) return 1_700;
    if (path.endsWith(timelineModule)) return 600;
  }
  if (paths.some(path => path.endsWith("/node_modules/superdoc/dist/superdoc.es.js")) &&
      paths.every(path => /\/node_modules\/(?:superdoc\/dist\/|konva\/lib\/)/.test(path))) {
    return 1_500;
  }
  return defaultLimitKB;
}

function assetLimitKB(originalFiles: string[], bundledWorkerLimit?: number): number {
  if (bundledWorkerLimit !== undefined) return bundledWorkerLimit;
  if (originalFiles.length === 1) {
    const original = "/" + originalFiles[0].replaceAll("\\", "/");
    if (original.endsWith("/node_modules/pdfjs-dist/build/pdf.worker.min.mjs")) return 1_300;
    if (/\/node_modules\/@superdoc\/docx-engine\/dist\/assets\/docx-zip-worker-[\w-]+\.js$/.test(original)) return 600;
  }
  return defaultLimitKB;
}

// Vite compiles workers in a separate build, then emits their JS as assets without
// a source filename. Record the exception while the worker entry ID is available.
export function workerAssetBudget(elkWorkerEntry: string, workerLimits: Map<string, number>): Plugin {
  return {
    name: "record-worker-budget",
    apply: "build",
    generateBundle: {
      order: "post",
      handler(_, bundle) {
        for (const chunk of Object.values(bundle)) {
          if (chunk.type === "chunk" && chunk.facadeModuleId === elkWorkerEntry) {
            workerLimits.set(chunk.fileName, 1_500);
          }
        }
      },
    },
  };
}

export function bundleBudget(workerLimits = new Map<string, number>()): Plugin {
  return {
    name: "check-browser-bundles",
    apply: "build",
    enforce: "post",
    generateBundle: {
      order: "post",
      handler(_, bundle) {
        const initial = new Set<string>();
        function visit(file: string) {
          const chunk = bundle[file];
          if (initial.has(file) || chunk?.type !== "chunk") return;
          initial.add(file);
          chunk.imports.forEach(visit);
        }
        for (const chunk of Object.values(bundle)) {
          if (chunk.type === "chunk" && chunk.isEntry) visit(chunk.fileName);
        }
        let startupBytes = 0;
        for (const output of Object.values(bundle)) {
          if (output.type === "asset" && !/\.[cm]?js$/i.test(output.fileName)) continue;
          const bytes = Buffer.byteLength(output.type === "chunk" ? output.code : output.source);
          const startup = initial.has(output.fileName);
          if (startup) startupBytes += bytes;
          const limit = output.type === "chunk"
            ? limitKB(output.moduleIds, startup)
            : assetLimitKB(output.originalFileNames, workerLimits.get(output.fileName));
          if (bytes > limit * 1000) this.error(`${output.fileName} exceeds ${limit} kB (${bytes} bytes)`);
        }
        if (startupBytes > 3_000_000) this.error(`Startup JavaScript exceeds 3 MB (${startupBytes} bytes)`);
      },
    },
  };
}
