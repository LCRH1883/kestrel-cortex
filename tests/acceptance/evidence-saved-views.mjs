// Saved evidence views live in the database: two browser sessions (separate storage, like the server's web page and
// the desktop app) see the same views, a browser's old views move in once, and a deleted view never comes back.
// Run against an isolated seed_demo instance using the Playwright setup in acceptance.mjs. Synthetic data only.
// BASE, DEMO_USERNAME and DEMO_PASSWORD identify the local fixture server; SHOTS (optional) is a screenshot folder.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const { BASE: base, DEMO_USERNAME, DEMO_PASSWORD, CHROMIUM_PATH, SHOTS } = process.env;
assert.ok(base && DEMO_USERNAME && DEMO_PASSWORD, "Set BASE and the synthetic demo credentials");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const run = Date.now().toString(36).slice(-5);  // unique names: deleted views stay deleted, so reruns need new ones
const evidence = base + "/c/C1/evidence";
const api = base + "/api/proceedings/C1/evidence-views";
const legacyKey = "caseorg:evidence:views:" + JSON.stringify([DEMO_USERNAME, "C1"]);
const legacy = [
  { name: `Emails ${run}`, filters: `view=all&kind=email&q=${run}&page=2&tab=text` },
  { name: `Restricted ${run}`, filters: `view=court&flag=restricted&q=${run}` },
];
const errors = [];
let shot = 0;

async function session(seed) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  if (seed) {
    // Plays a browser that kept views before they moved into the database (set once, before the app loads).
    await ctx.addInitScript(([key, value]) => {
      if (!sessionStorage.getItem("seeded")) { localStorage.setItem(key, value); sessionStorage.setItem("seeded", "1"); }
    }, [legacyKey, JSON.stringify(seed)]);
  }
  const page = await ctx.newPage();
  page.setDefaultNavigationTimeout(90000);
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(base);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(/\/c\//);
  const cases = await (await ctx.request.get(base + "/api/proceedings")).json();
  assert.ok(cases.find((c) => c.code === "C1")?.is_synthetic, "Only run against the demo case");
  const role = (kind, name) => page.getByRole(kind, { name, exact: true });
  return { ctx, page, role, button: (name) => role("button", name), tab: (name) => viewTab(page, name) };
}

/** A view tab: its name is the view's name then its count ("Renovation PDFs 3"), after "Starred: " when starred. */
function viewTab(page, name) {
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return page.getByRole("tab", { name: new RegExp(`^(Starred: )?${escaped} (\\d+|–)$`) });
}

async function capture(page, title) {
  if (!SHOTS) return;
  shot += 1;
  await page.screenshot({ path: `${SHOTS}/${String(shot).padStart(2, "0")} - ${title}.png` });
}

const views = async (ctx) => (await ctx.request.get(api)).json();
const created = new Set();

const a = await session(legacy);
let b;
try {
  // Views left by an interrupted earlier run would already match this run's filters.
  const leftover = /^(Emails|Restricted|Renovation|Renovation PDFs|Stale name|Offline) [0-9a-z]{5}$/;
  const csrf = (await a.ctx.cookies()).find((c) => c.name === "csrftoken")?.value;
  for (const v of await views(a.ctx)) {
    if (leftover.test(v.name) && !v.name.endsWith(run)) await a.ctx.request.delete(`${api}/${v.id}`, { headers: { "X-CSRFToken": csrf } });
  }
  // 1. The browser's old views move into the database once, then leave the browser.
  await a.page.goto(evidence);
  await a.page.getByText(/^Moved 2 saved views from this browser into C1/).waitFor();
  await a.tab(`Emails ${run}`).waitFor();
  assert.equal(await a.page.evaluate((key) => localStorage.getItem(key), legacyKey), null);
  for (const v of await views(a.ctx)) if (v.name.endsWith(run)) created.add(v.id);
  await capture(a.page, "Browser views moved into the case");

  // 2. Save a new view from the current filters.
  await a.page.goto(`${evidence}?view=all&kind=pdf&q=EV-004`);
  await a.button("Save view").click();
  await a.role("textbox", "View name").fill(`Renovation PDFs ${run}`);
  await capture(a.page, "Save the current filters");
  await a.page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click();
  await a.tab(`Renovation PDFs ${run}`).waitFor();
  const saved = (await views(a.ctx)).find((v) => v.name === `Renovation PDFs ${run}`);
  created.add(saved.id);
  assert.deepEqual(saved.definition, { side: "all", kind: "pdf", q: "EV-004" });
  assert.equal(await a.button("Save view").count(), 0);

  // 3. A second session (its own storage, like the desktop app) sees the same views and opens one.
  b = await session();
  await b.page.goto(evidence);
  await b.tab(`Renovation PDFs ${run}`).click();
  await b.button("Remove filter Kind: PDF").waitFor();
  assert.equal(await b.page.getByLabel("Filter evidence").inputValue(), "EV-004");
  assert.equal(new URL(b.page.url()).searchParams.get("saved"), String(saved.id));
  await capture(b.page, "The same view in a second session");

  // 4. Change the filters, then update the view in place.
  await b.button("Remove filter Kind: PDF").click();
  await b.page.getByText("Filters changed").waitFor();
  await capture(b.page, "Filters changed from a saved view");
  await b.page.locator(".ev-saved-changed").getByRole("button", { name: "Update view", exact: true }).click();
  await b.page.getByText(/now uses these filters/).waitFor();
  assert.deepEqual((await views(b.ctx)).find((v) => v.id === saved.id).definition, { side: "all", q: "EV-004" });

  // 5. Rename in session B; session A's copy is now stale and must not overwrite it.
  await b.button(`Manage view Renovation PDFs ${run}`).click();
  await b.role("menuitem", "Rename").click();
  await b.role("textbox", "View name").fill(`Renovation ${run}`);
  await b.role("dialog", "Rename view").getByRole("button", { name: "Rename" }).click();
  await b.tab(`Renovation ${run}`).waitFor();
  await a.button(`Manage view Renovation PDFs ${run}`).click();
  await a.role("menuitem", "Rename").click();
  await a.role("textbox", "View name").fill(`Stale name ${run}`);
  await a.role("dialog", "Rename view").getByRole("button", { name: "Rename" }).click();
  await a.page.getByText(/changed on another device or tab/).waitFor();
  await capture(a.page, "A stale rename is refused");
  await a.role("dialog", "Rename view").getByRole("button", { name: "Cancel" }).click();
  await a.tab(`Renovation ${run}`).waitFor();  // refreshed with session B's name

  // 6. Delete in session A; it disappears in session B, and re-importing the old browser views never restores it.
  const emails = (await views(a.ctx)).find((v) => v.name === `Emails ${run}`);
  await a.tab(`Emails ${run}`).click();  // the ⋯ menu belongs to the open tab
  await a.button(`Manage view Emails ${run}`).click();
  await a.role("menuitem", "Delete view").click();
  await a.page.getByRole("dialog").getByText("It is removed from every device.").waitFor();
  await a.page.getByRole("dialog").getByRole("button", { name: "Delete view" }).click();
  await a.tab(`Emails ${run}`).waitFor({ state: "hidden" });
  await b.page.reload();
  await b.tab(`Renovation ${run}`).waitFor();
  assert.equal(await b.tab(`Emails ${run}`).count(), 0);
  const replay = await session(legacy);
  await replay.page.goto(evidence);
  await replay.tab(`Restricted ${run}`).waitFor();
  await replay.page.waitForFunction((key) => localStorage.getItem(key) === null, legacyKey);
  assert.equal(await replay.tab(`Emails ${run}`).count(), 0);
  assert.ok(!(await views(replay.ctx)).some((v) => v.id === emails.id));
  await replay.ctx.close();

  // 7. Phone layout: the view tabs wrap, so every view stays reachable without a filters drawer.
  await b.page.setViewportSize({ width: 390, height: 844 });
  await b.page.goto(evidence);
  await b.tab(`Renovation ${run}`).waitFor();
  await capture(b.page, "Saved views on a phone");
  await b.tab(`Renovation ${run}`).click();
  await b.page.waitForFunction(() => document.querySelector('input[aria-label="Filter evidence"]')?.value === "EV-004");
  assert.match(b.page.url(), /saved=/);

  // 8. The server cannot be reached: nothing is lost and the person is told.
  await a.page.route(api, (route) => route.abort("connectionrefused"));
  await a.page.goto(`${evidence}?view=court&kind=email`);
  await a.page.unroute(api);
  await a.page.route(api, (route) => (route.request().method() === "POST" ? route.abort("connectionrefused") : route.continue()));
  await a.button("Save view").click();
  await a.role("textbox", "View name").fill(`Offline ${run}`);
  await a.page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click();
  await a.page.getByText(/server cannot be reached/).waitFor();
  await capture(a.page, "Saving while the server is unreachable");
  await a.page.unroute(api);
  await a.page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click();
  await a.tab(`Offline ${run}`).waitFor();
  const offline = (await views(a.ctx)).filter((v) => v.name === `Offline ${run}`);
  assert.equal(offline.length, 1);
  created.add(offline[0].id);

  assert.deepEqual(errors, []);
  console.log("Saved views: import, two sessions, update, rename conflict, delete, no re-import, phone and offline passed");
} finally {
  const token = (await a.ctx.cookies()).find((c) => c.name === "csrftoken")?.value;
  for (const id of created) await a.ctx.request.delete(`${api}/${id}`, { headers: { "X-CSRFToken": token } });
  await browser.close();
}
