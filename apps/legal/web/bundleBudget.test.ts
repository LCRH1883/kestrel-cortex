import assert from "node:assert/strict";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test, { type TestContext } from "node:test";
import { build, normalizePath } from "vite";
import { bundleBudget, limitKB, workerAssetBudget } from "./bundleBudget.ts";

test("only deferred prebuilt libraries can exceed the default chunk budget", () => {
  const engine = "/repo/node_modules/@superdoc/docx-engine/dist/docx-engine.es.js";
  assert.equal(limitKB([engine], false), 18_000);
  assert.equal(limitKB([engine], true), 500);
  assert.equal(limitKB(["/src/docx-engine.es.js"], false), 500);
  assert.equal(limitKB(["/repo/node_modules/superdoc/dist/chunks/pdf.worker.min-abc123.es.js"], false), 1_700);
  assert.equal(limitKB(["/repo/node_modules/superdoc/dist/superdoc.es.js"], false), 1_500);
  assert.equal(limitKB(["/repo/node_modules/vis-timeline/standalone/esm/vis-timeline-graph2d.mjs"], false), 600);
});

const engine = "node_modules/@superdoc/docx-engine/dist/docx-engine.es.js";
const pdfWorker = "node_modules/pdfjs-dist/build/pdf.worker.min.mjs";
const payload = (length: number) => `globalThis.fixture = "${"x".repeat(length)}";`;

async function fixture(
  t: TestContext,
  files: Record<string, string>,
  { split = [], proofWorker }: { split?: string[]; proofWorker?: string } = {},
) {
  const root = await mkdtemp(join(tmpdir(), "bundle-budget-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  for (const [name, source] of Object.entries({
    "index.html": '<script type="module" src="/entry.js"></script>',
    ...files,
  })) {
    const file = join(root, name);
    await mkdir(dirname(file), { recursive: true });
    await writeFile(file, source);
  }
  const workerLimits = new Map<string, number>();
  const proofWorkerEntry = proofWorker && normalizePath(join(await realpath(root), proofWorker));
  return () => build({
    configFile: false,
    root,
    logLevel: "silent",
    plugins: [bundleBudget(workerLimits)],
    worker: proofWorkerEntry ? { plugins: () => [workerAssetBudget(proofWorkerEntry, workerLimits)] } : undefined,
    build: {
      write: false,
      assetsInlineLimit: 0,
      rolldownOptions: {
        output: {
          strictExecutionOrder: true,
          hoistTransitiveImports: false,
          codeSplitting: {
            includeDependenciesRecursively: false,
            groups: split.map(name => ({ name, test: id => id.endsWith(`/${name}.js`) })),
          },
        },
      },
    },
  });
}

test("rejects an oversized ordinary deferred chunk", async (t) => {
  const buildFixture = await fixture(t, {
    "entry.js": 'globalThis.load = () => import("./ordinary.js");',
    "ordinary.js": payload(501_000),
  });
  await assert.rejects(buildFixture, /ordinary-.*\.js exceeds 500 kB/);
});

test("follows a transitive static import to a vendor that also has a dynamic importer", async (t) => {
  const buildFixture = await fixture(t, {
    "entry.js": `import "./middle.js"; globalThis.load = () => import("./lazy.js");`,
    "middle.js": `import "./${engine}"; globalThis.middle = true;`,
    "lazy.js": `globalThis.loadVendor = () => import("./${engine}");`,
    [engine]: payload(501_000),
  }, { split: ["middle", "docx-engine.es"] });
  await assert.rejects(buildFixture, /docx-engine\.es-.*\.js exceeds 500 kB/);
});

test("allows the same vendor behind only a dynamic import", async (t) => {
  const buildFixture = await fixture(t, {
    "entry.js": `globalThis.load = () => import("./${engine}");`,
    [engine]: payload(501_000),
  });
  await buildFixture();
});

test("rejects a deferred app chunk that contains a small exempt module", async (t) => {
  const buildFixture = await fixture(t, {
    "entry.js": 'globalThis.load = () => import("./ordinary.js");',
    "ordinary.js": `import "./${engine}"; ${payload(501_000)}`,
    [engine]: 'globalThis.smallVendor = true;',
  });
  await assert.rejects(buildFixture, /ordinary-.*\.js exceeds 500 kB/);
});

test("rejects excess total startup bytes across individually compliant chunks", async (t) => {
  const parts = Array.from({ length: 7 }, (_, i) => `part${i}`);
  const files = Object.fromEntries(parts.map((name, i) => [
    `${name}.js`, `${payload(450_000)} globalThis.part = ${i};`,
  ]));
  const buildFixture = await fixture(t, {
    "entry.js": parts.map(name => `import "./${name}.js";`).join("\n"),
    ...files,
  }, { split: parts });
  await assert.rejects(buildFixture, /Startup JavaScript exceeds 3 MB/);
});

test("rejects an oversized bundled worker emitted by Vite as an asset", async (t) => {
  const buildFixture = await fixture(t, {
    "entry.js": 'globalThis.load = () => new Worker(new URL("./ordinary.worker.js", import.meta.url));',
    "ordinary.worker.js": payload(501_000),
  });
  await assert.rejects(buildFixture, /ordinary\.worker-.*\.js exceeds 500 kB/);
});

test("applies the bounded PDF worker allowance to its emitted asset", async (t) => {
  const files = { "entry.js": `globalThis.workerURL = new URL("./${pdfWorker}", import.meta.url);` };
  const belowLimit = await fixture(t, { ...files, [pdfWorker]: payload(1_280_000) });
  await belowLimit();
  const aboveLimit = await fixture(t, { ...files, [pdfWorker]: payload(1_301_000) });
  await assert.rejects(aboveLimit, /pdf\.worker\.min-.*\.mjs exceeds 1300 kB/);
});

test("does not give an app asset the PDF worker allowance based on its name", async (t) => {
  const buildFixture = await fixture(t, {
    "entry.js": 'globalThis.workerURL = new URL("./pdf.worker.min.mjs", import.meta.url);',
    "pdf.worker.min.mjs": payload(501_000),
  });
  await assert.rejects(buildFixture, /pdf\.worker\.min-.*\.mjs exceeds 500 kB/);
});

test("applies the compiled worker allowance only to the configured entry", async (t) => {
  const proofWorker = "proof/elk.worker.js";
  const files = { "entry.js": `globalThis.load = () => new Worker(new URL("./${proofWorker}", import.meta.url));` };
  const belowLimit = await fixture(t, { ...files, [proofWorker]: payload(1_450_000) }, { proofWorker });
  await belowLimit();
  const aboveLimit = await fixture(t, { ...files, [proofWorker]: payload(1_501_000) }, { proofWorker });
  await assert.rejects(aboveLimit, /elk\.worker-.*\.js exceeds 1500 kB/);
  const otherWorker = await fixture(t, {
    "entry.js": `globalThis.load = () => new Worker(new URL("./other/elk.worker.js", import.meta.url));`,
    "other/elk.worker.js": payload(501_000),
  }, { proofWorker });
  await assert.rejects(otherWorker, /elk\.worker-.*\.js exceeds 500 kB/);
});
