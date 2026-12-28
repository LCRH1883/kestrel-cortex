// Analysis browser check: the relationship map.
// C1 map rooted at INC-A compared with C2 → path INC-A → INC-B through a shared source passage (hops shown with
// direction, reversed hops marked); INC-C → INC-B gives the neutral "no eligible connection" message (restricted
// bridge); Table view lists the same records; save a view, reopen it from its URL, then delete it again.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-relationship-map.mjs <screenshot-dir>      # CHROMIUM_PATH optional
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

// Fixture ids are looked up at run time (seed: INC-A = C1 "Balcony membrane…", INC-B = C2 "Northgate's notice…",
// INC-C = C1 "Water staining…").
const getJson = async (path) => (await ctx.request.get(`${base}/api/${path}`)).json();
const c1 = await getJson("proceedings/C1/analysis/incidents");
const c2 = await getJson("proceedings/C2/analysis/incidents");
const incA = c1.find((i) => i.label.startsWith("Balcony membrane"));
const incC = c1.find((i) => i.label.startsWith("Water staining"));
const incB = c2.find((i) => i.label.startsWith("Northgate's notice"));
check("fixtures present", !!(incA && incB && incC), JSON.stringify({ a: incA?.id, b: incB?.id, c: incC?.id }));

const pickView = async (name) => {
  await page.getByRole("button", { name: /^View: / }).click();
  await page.getByRole("menuitem", { name: new RegExp(`^${name}`) }).click();
};
const table = () => pickView("Table");
const mapView = () => pickView("Map");
// Saved views are kept under Display.
const openDisplay = () => page.getByRole("button", { name: /^Display/ }).click();

async function findPathTo(fromLabel, targetText) {
  await table();
  await page.locator(".mp-table tr", { hasText: fromLabel }).first().click();
  await page.waitForURL(/sel=incident/);
  await page.getByRole("button", { name: "Find path", exact: true }).click();
  await page.getByLabel("Find path to").fill(targetText);
  await page.locator(".ant-select-item-option", { hasText: targetText }).first().click();
  await page.getByRole("button", { name: "Find", exact: true }).click();
}

// 1. The map, rooted at INC-A, compared with C2.
await page.goto(`${base}/c/C1/analysis/map?root=incident:${incA.id}&compare=C2`);
await page.locator(".mp-canvas canvas").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(1500);
await page.screenshot({ path: `${out}/relationship-map-1-map.png` });
check("sidebar shows Chronology → Map as current", (await page.locator('nav[aria-label="Main"] .nav-sub[aria-current="page"]', { hasText: /^Map$/ }).count()) === 1);

// 2. Table view: the same records, keyboard reachable.
await table();
const rows = await page.locator(".mp-table tbody tr").count();
check("table lists records and connections", rows > 1, `${rows} rows`);
const firstRow = page.locator(".mp-table tbody tr").first();
await firstRow.focus();
await page.keyboard.press("Enter");
await page.waitForURL(/sel=/);
check("keyboard selects a row", /sel=/.test(page.url()));
await page.screenshot({ path: `${out}/relationship-map-2-table.png` });

// 3. Path INC-A → INC-B through a shared source passage.
await findPathTo("Balcony membrane", "Northgate's notice");
await page.locator(".mp-path-head").first().waitFor({ timeout: 20000 });
const hops = await page.locator(".mp-hop").allInnerTexts();
log("hops:", JSON.stringify(hops));
check("path has hops", hops.length >= 2, `${hops.length} hops`);
check("reversed hop marked", hops.some((h) => h.includes("walked backwards")));
const paths = await (
  await ctx.request.post(`${base}/api/proceedings/C1/analysis/paths`, {
    headers: { "X-CSRFToken": (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "" },
    data: { from: `incident:${incA.id}`, to: `incident:${incB.id}`, compare: ["C2"], mode: "union" },
  })
).json();
const shared = paths.paths?.find((p) => p.nodes.some((n) => n.startsWith("anchor:")));
check("one path runs through a shared source passage", !!shared, shared?.nodes.join(" → "));
check("path note says it is not a causal conclusion", (await page.getByText("not a causal conclusion").count()) > 0);
await mapView();
await page.waitForTimeout(800);
await page.screenshot({ path: `${out}/relationship-map-3-path.png` });

// 4. INC-C → INC-B only connects through a restricted bridge: neutral message.
await page.goto(`${base}/c/C1/analysis/map?root=incident:${incC.id}&compare=C2`);
await page.locator(".mp-canvas canvas").first().waitFor({ timeout: 20000 });
await findPathTo("Water staining", "Northgate's notice");
await page.getByText("No eligible connection within these filters.").waitFor({ timeout: 20000 });
check("restricted path gives the neutral message", true);
check("no 'no connection exists' wording", (await page.getByText(/no connection exists/i).count()) === 0);
await page.screenshot({ path: `${out}/relationship-map-4-restricted.png` });

// 5. Save a view, reopen it from its URL, then delete it.
const viewName = `Browser-check view ${Date.now()}`;
await page.goto(`${base}/c/C1/analysis/map?root=incident:${incA.id}&compare=C2&depth=2`);
await page.locator(".mp-canvas canvas").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(1500);
await openDisplay();
await page.getByRole("button", { name: "Save view" }).click();
await page.getByLabel("New view name").fill(viewName);
await page.getByRole("button", { name: "Save", exact: true }).click();
await page.waitForURL(/view=\d+/, { timeout: 15000 });
const viewId = Number(new URL(page.url()).searchParams.get("view"));
check("view saved", viewId > 0, `view ${viewId}`);
const detail = await getJson(`proceedings/C1/analysis/graph-views/${viewId}`);
check("view stores config", detail?.config?.depth === 2 && detail?.config?.compare?.includes("C2"), JSON.stringify(detail?.config));
const posCount = Array.isArray(detail?.positions) ? detail.positions.length : Object.keys(detail?.positions ?? {}).length;
check("view stores positions", posCount > 0, `${posCount} positions`);

await page.goto(`${base}/c/C1/analysis/map`);
await openDisplay();
await page.locator(".vb-group").getByRole("button", { name: viewName, exact: true }).click();
await page.waitForURL(/view=\d+/);
await page.locator(".mp-canvas canvas").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(1000);
const reopened = new URL(page.url()).searchParams;
check("reopened view restores filters", reopened.get("depth") === "2" && reopened.getAll("compare").includes("C2"), page.url());
await page.screenshot({ path: `${out}/relationship-map-5-view.png` });

// Clean up what this check created.
const csrf = (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
for (const v of (await getJson("proceedings/C1/analysis/graph-views")).filter((v) => v.name.startsWith("Browser-check view"))) {
  await ctx.request.delete(`${base}/api/proceedings/C1/analysis/graph-views/${v.id}`, { headers: { "X-CSRFToken": csrf } });
}
const left = (await getJson("proceedings/C1/analysis/graph-views")).filter((v) => v.name.startsWith("Browser-check view"));
check("cleanup", left.length === 0);

log("console errors:", JSON.stringify(errors.slice(0, 10)));
log(failures ? `${failures} check(s) failed` : "all checks passed");
await browser.close();
process.exit(failures ? 1 : 0);
