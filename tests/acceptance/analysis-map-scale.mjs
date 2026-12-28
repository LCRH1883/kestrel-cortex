// Run with BASE pointing at the workspace Vite server and Playwright installed.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFile, unlink, writeFile } from "node:fs/promises";
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_PATH || "playwright");
const base = process.env.BASE;
assert.ok(base, "Set BASE to the workspace Vite server");
const fixtureName = `analysis-map-scale-${process.pid}.tsx`;
const fixture = new URL(`../../apps/legal/web/${fixtureName}`, import.meta.url);
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });

try {
  await writeFile(fixture, `
    import { createRef } from "react";
    import { MemoryRouter } from "react-router-dom";
    import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
    import { createRoot } from "react-dom/client";
    import { MapCanvas } from "../../../modules/legal/web/src/features/analysis/map/MapCanvas";
    const count = Number(location.search.slice(1));
    const nodes = Array.from({length: count}, (_, i) => ({ id: "event:" + i, kind: "event", label: "Synthetic event " + i, cases: [i % 2 ? "A" : "B"] }));
    const edges = nodes.slice(1).flatMap((n, i) => [
      {id: "member:" + i, family: "membership", label: "Member", source: nodes[0].id, target: n.id},
      ...(i ? [{id: "order:" + i, family: "relation", label: "Precedes", source: nodes[i].id, target: n.id}] : []),
    ]);
    const ref = createRef();
    window.mapHandle = ref;
    const reader = createRoot(document.getElementById("reader"));
    document.getElementById("open").onclick = async () => {
      window.sourceStarted = performance.now();
      const { PdfReader } = await import("../../../shared/viewers/src/pdf/PdfReader");
      reader.render(<MemoryRouter><QueryClientProvider client={new QueryClient()}>
        <PdfReader code="SCALE" label="EV-0001" version={1} page={1} onPageChange={() => {}} />
      </QueryClientProvider></MemoryRouter>);
    };
    window.started = performance.now();
    const map = createRoot(document.getElementById("root"));
    function render(group) {
      map.render(<MapCanvas nodes={nodes} edges={edges} group={group}
      positions={{}} pinned={new Set()} path={new Set()} showCases={false} onSelect={() => {}}
      summary="Synthetic map" ref={ref} />);
    }
    document.getElementById("group").onclick = () => render("proceeding");
    render();
  `, { flag: "wx" });
  for (const nodes of [100, 500, 2000]) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const pdf = await readFile(new URL("../fixtures/evidence-linking/advice.pdf", import.meta.url));
    await page.route("**/api/proceedings/SCALE/**", route => {
      const { pathname } = new URL(route.request().url());
      if (pathname.endsWith("/file")) return route.fulfill({ contentType: "application/pdf", body: pdf });
      return route.fulfill({ json: pathname.includes("/text") ? { blocks: [], run: null } : [] });
    });
    await page.route("**/scale-map?*", route => route.fulfill({ contentType: "text/html", body: `
      <style>.mp-canvas{width:1100px;height:760px}</style><div id="root"></div><button id="group">Group by proceeding</button><button id="open">Open the source</button><div id="reader"></div><script type="module">
      import RefreshRuntime from "/@react-refresh";
      RefreshRuntime.injectIntoGlobalHook(window);
      window.$RefreshReg$ = () => {}; window.$RefreshSig$ = () => type => type;
      window.__vite_plugin_react_preamble_installed__ = true;
      await import("/${fixtureName}");
      </script>` }));
    await page.goto(new URL(`/scale-map?${nodes}`, base).href);
    await page.waitForFunction(count => window.mapHandle?.current?.positions().length === count, nodes);
    const metrics = await page.evaluate(async count => {
      const painted = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      await painted();
      const initialMs = Math.round(performance.now() - window.started);
      const start = performance.now();
      window.mapHandle.current.focus("event:" + (count - 1));
      window.mapHandle.current.zoomIn();
      await painted();
      return { initialMs, focusZoomMs: Math.round(performance.now() - start) };
    }, nodes);
    await page.getByRole("button", { name: "Group by proceeding" }).click();
    await page.waitForFunction(() => {
      const rows = window.mapHandle.current.positions();
      const first = rows.filter(row => Number(row.node_id.split(":")[1]) % 2);
      const second = rows.filter(row => Number(row.node_id.split(":")[1]) % 2 === 0);
      return Math.max(...first.map(row => row.y)) < Math.min(...second.map(row => row.y));
    });
    await page.getByRole("button", { name: "Open the source" }).click();
    await page.locator(".react-pdf__Page canvas").waitFor({ state: "visible" });
    const sourcePaintMs = await page.evaluate(() => Math.round(performance.now() - window.sourceStarted));
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ nodes, edges: 2 * nodes - 3, ...metrics, sourcePaintMs }));
    await page.close();
  }
} finally {
  await browser.close();
  await unlink(fixture).catch(error => { if (error.code !== "ENOENT") throw error; });
}
