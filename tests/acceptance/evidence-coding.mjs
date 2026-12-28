// Tag and set relevance for several evidence items at once, then filter, order and save the result as a view.
// Run against the synthetic demo case with the Playwright setup in acceptance.mjs. Synthetic data only.
// BASE, DEMO_USERNAME and DEMO_PASSWORD identify the local fixture server; SHOTS (optional) is a screenshot folder.
// Tags it adds are removed at the end; relevance calls are append-only, so each item's earlier call is recorded again.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const { BASE: base, DEMO_USERNAME, DEMO_PASSWORD, CHROMIUM_PATH, SHOTS } = process.env;
assert.ok(base && DEMO_USERNAME && DEMO_PASSWORD, "Set BASE and the synthetic demo credentials");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const run = Date.now().toString(36).slice(-5);
const tag = `Audit sample ${run}`;
const evidence = base + "/c/C1/evidence";
const codingApi = base + "/api/proceedings/C1/evidence-coding";
const viewsApi = base + "/api/proceedings/C1/evidence-views";
const picked = ["EV-0043", "EV-0044"];
const errors = [];
let shot = 0;

const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
page.setDefaultNavigationTimeout(90000);
page.on("pageerror", (e) => errors.push(e.message));
const role = (kind, name) => page.getByRole(kind, { name, exact: true });
const button = (name) => role("button", name);
async function capture(title) {
  if (!SHOTS) return;
  shot += 1;
  await page.screenshot({ path: `${SHOTS}/${String(shot).padStart(2, "0")} - ${title}.png` });
}
const rowsShown = () => page.locator(".ev-table tbody tr[data-row-key]").evaluateAll((rows) => rows.map((r) => r.dataset.rowKey));

await page.goto(base);
await page.getByLabel("Username").fill(DEMO_USERNAME);
await page.getByLabel("Password").fill(DEMO_PASSWORD);
await button("Sign in").click();
await page.waitForURL(/\/c\//);
const cases = await (await ctx.request.get(base + "/api/proceedings")).json();
assert.ok(cases.find((c) => c.code === "C1")?.is_synthetic, "Only run against the demo case");
const csrf = async () => ({ "X-CSRFToken": (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value });
const before = (await (await ctx.request.get(codingApi)).json()).items;
let viewId;

try {
  for (const label of picked) {
    assert.notEqual(before[label].relevance, "potentially_relevant",
      `${label} must start with another call (step 2 changes it and undoes the change)`);
  }

  // 1. Tick two rows and tag them in one step.
  await page.goto(`${evidence}?view=all`);
  for (const label of picked) await role("checkbox", `Select ${label}`).check();
  await button("Tag…").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox").fill(tag);
  await page.waitForTimeout(400);  // let the dialog finish opening before the screenshot
  await capture("Tag two ticked items at once");
  await dialog.getByRole("button", { name: "Add tag to 2 items", exact: true }).click();
  await page.getByRole("group", { name: "Selected evidence" }).getByText(`2 items tagged “${tag}”.`).waitFor();
  await page.getByText(tag, { exact: true }).first().waitFor();

  // 2. Mark them potentially relevant from the same selection bar; Undo puts back each item's earlier call.
  const bar = page.getByRole("group", { name: "Selected evidence" });
  const setRelevance = async (choice) => {
    await bar.getByRole("button", { name: "Set relevance" }).click();
    await page.getByRole("menuitem", { name: choice, exact: true }).click();
  };
  await setRelevance("Potentially relevant");
  await bar.getByText(/marked potentially relevant\./).waitFor();
  for (const label of picked) {  // the list has refreshed
    await page.locator(`.ev-table tr[data-row-key="${label}"] .status-chip--ok`, { hasText: "Potentially relevant" }).waitFor();
  }
  await page.getByRole("menu").waitFor({ state: "hidden" });
  await capture("The outcome stays beside the buttons with Undo");
  await bar.getByRole("button", { name: "Undo", exact: true }).click();
  await bar.getByText(/^Undone\./).waitFor();
  const undone = (await (await ctx.request.get(codingApi)).json()).items;
  for (const label of picked) assert.equal(undone[label].relevance, before[label].relevance, `${label} back to its earlier call`);
  await setRelevance("Potentially relevant");
  await bar.getByText(/marked potentially relevant\./).waitFor();
  const after = (await (await ctx.request.get(codingApi)).json()).items;
  for (const label of picked) {
    assert.ok(after[label].tags.includes(tag), `${label} has the tag`);
    assert.equal(after[label].relevance, "potentially_relevant");
  }
  await button("Clear selection").click();

  // 3. The new facets filter the list; the row shows the call and the tag in words.
  await button("Add filter").click();  // "+ Filter": every facet, with how many rows each would show
  // Click, not check(): the box follows the address, which changes a moment after the click.
  await page.getByRole("checkbox", { name: new RegExp(`^${tag} 2$`) }).click();
  await role("button", `Remove filter Tag: ${tag}`).waitFor();
  await button("Add filter").click();
  await page.locator(".filter-menu").waitFor({ state: "detached" });
  await page.waitForFunction(() => document.querySelectorAll(".ev-table tbody tr[data-row-key]").length === 2);
  assert.deepEqual((await rowsShown()).sort(), picked);
  await role("button", `Remove filter Tag: ${tag}`).waitFor();
  assert.ok(await page.locator(".ev-table .status-chip--ok", { hasText: "Potentially relevant" }).first().isVisible());
  await capture("Filter by tag and see relevance in the list");

  // 4. Order by title; the order is part of the URL and of a saved view.
  await role("button", "Sort: Label").click();
  await page.getByRole("menuitem", { name: "Title A–Z" }).click();
  await page.waitForURL(/sort=title/);
  // The list re-orders on the next render after the address changes.
  await page.waitForFunction(() => {
    const titles = [...document.querySelectorAll(".ev-table tbody tr[data-row-key] .ev-title > .ev-name")].map((e) => e.textContent);
    return titles.length === 2 && titles.every((t, i) => !i || titles[i - 1].localeCompare(t, undefined, { sensitivity: "base" }) <= 0);
  }, null, { timeout: 5000 });
  await button("Save view").click();
  await role("textbox", "View name").fill(`Sample ${run}`);
  await page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click();
  // Saved views are tabs named by the view and its count.
  await page.getByRole("tab", { name: new RegExp(`^Sample ${run} \\d+$`) }).waitFor();
  const saved = (await (await ctx.request.get(viewsApi)).json()).find((v) => v.name === `Sample ${run}`);
  viewId = saved.id;
  assert.deepEqual(saved.definition, { side: "all", tag, sort: "title" });
  await capture("A saved view keeps the tag and the order");

  // 5. Remove the tag from both again through the same bulk action.
  await page.goto(`${evidence}?view=all`);
  for (const label of picked) await role("checkbox", `Select ${label}`).check();
  await button("Tag…").click();
  await page.getByRole("dialog").getByText("Remove a tag", { exact: true }).click();
  await page.getByRole("dialog").getByRole("combobox").fill(tag);
  await page.getByRole("dialog").getByRole("button", { name: "Remove tag from 2 items", exact: true }).click();
  await page.getByRole("group", { name: "Selected evidence" }).getByText(`2 items untagged “${tag}”.`).waitFor();
  const cleared = (await (await ctx.request.get(codingApi)).json()).items;
  for (const label of picked) assert.ok(!cleared[label].tags.includes(tag));
  assert.deepEqual(errors, []);
  console.log("evidence coding: ok");
} finally {
  const headers = await csrf();
  await ctx.request.post(codingApi, { headers, data: { labels: picked, remove_tag: tag } });
  for (const label of picked) {
    const was = before[label]?.relevance;
    if (was) await ctx.request.post(codingApi, { headers, data: { labels: [label], relevance: was } });
  }
  const leftover = (await (await ctx.request.get(base + "/api/tags")).json()).find((t) => t.name === tag);
  if (leftover) await ctx.request.delete(`${base}/api/tags/${leftover.id}`, { headers });
  if (viewId) await ctx.request.delete(`${viewsApi}/${viewId}`, { headers });
  await browser.close();
}
