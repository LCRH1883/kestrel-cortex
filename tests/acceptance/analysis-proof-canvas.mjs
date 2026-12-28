// Analysis browser check — proof map canvas.
// C1 proof map for allegation A12: node kinds and premise-group labels are written in text, I1 shows its review
// prompts as text, ELK ran in a web worker, the Table view is keyboard selectable, selecting an evidence use opens the
// Source tab, dragging a box + "Save layout" stores its position in a proof view and a reload keeps it. The proof view
// this script creates is deleted at the end (nothing else is written).
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-proof-canvas.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 950 } });
const page = await ctx.newPage();
const errors = [];
page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
const log = (...a) => console.log(...a);
let failures = 0;
const check = (name, ok, extra = "") => {
  log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? ` — ${extra}` : ""}`);
  if (!ok) failures++;
};

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/c\//, { timeout: 30000 });

const getJson = async (path) => (await ctx.request.get(`${base}/api/${path}`)).json();
const csrf = async () => (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
const proof = await getJson("proceedings/C1/analysis/proof?claim=A12");
const i1 = proof.nodes?.find((n) => n.kind === "inference" && n.record?.local_id === "I1");
const use = proof.nodes?.find((n) => (n.kind === "use" || n.kind === "anchor") && n.source);
check("fixtures present (I1 and a source on A12)", !!(i1 && use), JSON.stringify({ i1: i1?.id, use: use?.id }));

const node = (id) => page.locator(`.react-flow__node[data-id="${id}"]`);
const waitMap = async () => {
  await page.locator('.pf-canvas[data-layout="ready"]').waitFor({ timeout: 30000 });
  await page.locator(".react-flow__node").first().waitFor({ timeout: 30000 });
  await page.waitForTimeout(600);
};
const transformOf = (id) =>
  page.evaluate((id) => {
    const el = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const m = /translate\(([-\d.]+)px,\s*([-\d.]+)px\)/.exec(el?.style.transform ?? "");
    return m ? { x: Number(m[1]), y: Number(m[2]) } : null;
  }, id);

// 1. The proof map for A12.
await page.goto(`${base}/c/C1/analysis/proof?claim=A12`);
await waitMap();
await page.screenshot({ path: `${out}/proof-canvas-1-proof-map.png` });
check("sidebar shows Proof as current", (await page.locator('nav[aria-label="Main"] .nav-sub[aria-current="page"]', { hasText: /^Proof map$/ }).count()) === 1);
check("toolbar title", (await page.getByText("Proof map", { exact: true }).count()) > 0);
const canvasText = await page.locator(".pf-canvas").innerText();
for (const kind of ["Allegation", "Element", "Reasoning step", "Proposition", "Argument", "Challenge"]) {
  check(`node kind in words: ${kind}`, canvasText.includes(kind));
}
check("source node in words", /Evidence use|Source passage/.test(canvasText));
check("argument side in words", /Our side|Opposing/.test(canvasText));
check("group label: jointly required", canvasText.includes("A · jointly required"), "premise edge text");
check("group label: any one of", canvasText.includes("any one of"));
check("group label: context", /· context/.test(canvasText));
check("challenge edge in words", /challenges premise|undercuts|rebuts/.test(canvasText));
const i1Text = await node(i1.id).innerText();
check("I1 flags as text", /Review: \d+ prompts?/.test(i1Text), i1Text.replace(/\s+/g, " ").slice(0, 160));
const workers = page.workers().map((w) => w.url());
check("ELK ran in a web worker", workers.some((u) => u.includes("elk.worker")), workers.join(", "));
check("no strength or outcome words", !/\b(proved|fails|wins|strong|weak)\b/i.test(canvasText));

// 2. Table view: same records, keyboard selectable.
await page.getByRole("button", { name: "View: Map" }).click();
await page.getByRole("menuitem", { name: "Table" }).click();
const rows = await page.locator(".pf-table tbody tr").count();
check("table lists records and connections", rows >= proof.nodes.length, `${rows} rows for ${proof.nodes.length} nodes`);
const tableText = await page.locator(".pf-table").innerText();
check("table shows group and prompts in text", tableText.includes("jointly required") && /is challenged/.test(tableText));
await page.locator(".pf-table tbody tr").first().focus();
await page.keyboard.press("Enter");
await page.waitForURL(/sel=/);
check("keyboard selects a row", /sel=/.test(page.url()));
await page.screenshot({ path: `${out}/proof-canvas-2-table.png` });

// 3. Select an evidence use on the map → Source tab.
await page.getByRole("button", { name: "View: Table" }).click();
await page.getByRole("menuitem", { name: "Map" }).click();
await waitMap();
await node(use.id).click();
await page.waitForURL(/source=/, { timeout: 10000 });
const activeTab = await page.locator('[role="tab"][aria-selected="true"]').allInnerTexts();
check("selecting a source opens the Source tab", activeTab.some((t) => t.trim() === "Source"), page.url().split("?")[1]);
await page.waitForTimeout(1500);
await page.screenshot({ path: `${out}/proof-canvas-3-source.png` });

// 4. Drag I1, Save layout, reload: it stays put. Then delete the view.
await page.goto(`${base}/c/C1/analysis/proof?claim=A12`);
await waitMap();
const before = await transformOf(i1.id);
const box = await node(i1.id).locator(".pf-label").boundingBox();
await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
await page.mouse.down();
await page.mouse.move(box.x + box.width / 2 + 160, box.y + box.height / 2 + 60, { steps: 12 });
await page.mouse.up();
await page.waitForTimeout(300);
const dragged = await transformOf(i1.id);
check("drag moved I1", !!before && !!dragged && Math.abs(dragged.x - before.x) > 40, JSON.stringify({ before, dragged }));
check("I1 shows it is pinned", (await node(i1.id).innerText()).includes("pinned"));
await page.getByRole("button", { name: "Save layout" }).click();
await page.waitForFunction(() => /[?&]view=\d+/.test(location.search), null, { timeout: 15000 });
const viewId = Number(new URL(page.url()).searchParams.get("view"));
check("Save layout created a proof view", viewId > 0, `view ${viewId}`);
const detail = await getJson(`proceedings/C1/analysis/graph-views/${viewId}`);
check("view is a proof view", detail?.kind === "proof", JSON.stringify(detail?.config));
const saved = detail?.positions?.[i1.id];
check("I1 saved pinned at the dragged spot", !!saved && saved.pinned && Math.abs(saved.x - dragged.x) < 1 && Math.abs(saved.y - dragged.y) < 1,
  JSON.stringify(saved));
await page.reload();
await waitMap();
const after = await transformOf(i1.id);
check("reload keeps the dragged position", !!after && Math.abs(after.x - dragged.x) < 1 && Math.abs(after.y - dragged.y) < 1,
  JSON.stringify({ dragged, after }));
await page.screenshot({ path: `${out}/proof-canvas-4-saved-layout.png` });

const del = await ctx.request.delete(`${base}/api/proceedings/C1/analysis/graph-views/${viewId}`, {
  headers: { "X-CSRFToken": await csrf() },
});
check("cleanup: deleted the proof view it created", del.status() === 204, `HTTP ${del.status()}`);

// 5. Chain depth 0: premise steps past the depth are drawn collapsed, and Expand raises the depth by one.
await page.goto(`${base}/c/C1/analysis/proof?claim=A12&depth=0`);
await waitMap();
const collapsed = page.locator(".pf-collapsed");
if ((await collapsed.count()) > 0) {
  check("collapsed step says so in words", (await collapsed.first().innerText()).includes("Collapsed"));
  await collapsed.first().getByRole("button", { name: "Expand" }).click();
  await page.waitForFunction(() => new URLSearchParams(location.search).get("depth") === "1", null, { timeout: 10000 });
  check("Expand raises the chain depth", true);
} else {
  log("NOTE no collapsed step at depth 0 for A12 (no chained premise steps in the fixture); Expand not exercised");
}

const relevant = errors.filter((e) => !/favicon|ResizeObserver/.test(e));
check("no console errors", relevant.length === 0, relevant.slice(0, 5).join(" | "));
await browser.close();
log(failures ? `${failures} check(s) failed` : "All checks passed");
process.exit(failures ? 1 : 0);
