// Evidence › Files view tabs: All files, Not read, Part-read, No date yet and one per upload, each with its
// count, and the Privilege filter that is always shown as a pill (default: Not marked privileged).
// Run against an isolated seed_demo instance using the Playwright setup in acceptance.mjs. Synthetic data only.
// BASE, DEMO_USERNAME and DEMO_PASSWORD identify the local fixture server; SHOTS (optional) is a screenshot folder.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const { BASE: base, DEMO_USERNAME, DEMO_PASSWORD, CHROMIUM_PATH, SHOTS } = process.env;
assert.ok(base && DEMO_USERNAME && DEMO_PASSWORD, "Set BASE and the synthetic demo credentials");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
page.setDefaultNavigationTimeout(90000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const run = Date.now().toString(36).slice(-5);
const evidence = base + "/c/C1/evidence";
// The screen remembers its last filters, so every visit names the default privilege choice and no tab.
const defaultList = evidence + "?view=court";
const api = base + "/api/proceedings/C1";
const role = (kind, name) => page.getByRole(kind, { name, exact: true });
const button = (name) => role("button", name);
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** A view tab is named by its label then its count ("Part-read 3"). */
const tab = (name, count) => page.getByRole("tab", { name: new RegExp(`^${esc(name)} ${count ?? "(\\d+|–)"}$`) });
const get = async (path) => (await ctx.request.get(api + path)).json();
const csrf = async () => (await ctx.cookies()).find((c) => c.name === "csrftoken").value;
let shot = 0;
async function capture(title) {
  if (!SHOTS) return;
  shot += 1;
  await page.screenshot({ path: `${SHOTS}/${String(shot).padStart(2, "0")} - ${title}.png` });
}
/** Tick a "+ Filter" option; its name ends with the count it would show ("All evidence 12"). */
async function pick(name) {
  const option = (checked) => page.getByRole("checkbox", { name: new RegExp(`^${esc(name)}( \\d+)?$`), checked });
  await button("Add filter").click();
  await option(false).click();
  await option(true).waitFor();
  await button("Add filter").click();
  await page.locator(".filter-menu").waitFor({ state: "detached" });
}
const shownLabels = () => page.locator("#evidence-list tr[data-row-key]").evaluateAll(
  (rows) => rows.map((r) => r.getAttribute("data-row-key")));
const added = [];

try {
  await page.goto(base);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(/\/c\//);
  const cases = await (await ctx.request.get(base + "/api/proceedings")).json();
  assert.ok(cases.find((c) => c.code === "C1")?.is_synthetic, "Only run against the demo case");

  // Two files added together are one upload.
  const batch = `acc-tabs-${run}-${Date.now()}`;
  for (const n of [1, 2]) {
    const res = await ctx.request.post(base + "/api/imports", {
      headers: { "X-CSRFToken": await csrf() },
      multipart: {
        file: { name: `tabs-${run}-${n}.md`, mimeType: "text/markdown", buffer: Buffer.from(`# Synthetic note ${run} ${n}\n`) },
        proceeding: "C1", request_id: `acc-tabs-${run}-${n}-${Date.now()}`, batch,
      },
    });
    assert.equal(res.status(), 201, await res.text());
    added.push((await res.json()).label);
  }

  const court = await get("/evidence-view-counts?view=court");
  const courtList = await get("/evidence?view=court");
  const privileged = await get("/evidence?view=privileged");
  assert.equal(court.total, courtList.length, "the All files count is the default list");
  assert.ok(courtList.every((r) => !r.flags?.some((f) => f.code === "privilege_asserted")), "no privileged item by default");
  const newest = court.uploads[0];
  assert.equal(newest.count, 2);

  await page.goto(defaultList);
  await tab("All files", court.total).waitFor();
  assert.equal(await tab("All files").getAttribute("aria-selected"), "true");
  await tab("Not read", court.unreviewed).waitFor();
  await tab("Part-read", court.part_read).waitFor();
  await tab("No date yet", court.undated).waitFor();
  await page.locator(".filter-pill", { hasText: "Privilege: Not marked privileged" }).waitFor();
  await capture("Files tabs, default privilege pill");

  // The newest upload is a tab that lists just its files.
  const uploadTab = page.getByRole("tab", { name: /^Upload .* 2$/ }).first();
  // Past six tabs the rest are listed under "More".
  if (await uploadTab.count()) await uploadTab.click();
  else {
    await page.getByRole("button", { name: /^\d+ more: / }).click();
    await page.getByRole("menuitem", { name: /^Upload .* 2$/ }).first().click();
  }
  await page.waitForURL(new RegExp(`upload=${newest.id}`));
  await page.waitForFunction((n) => document.querySelectorAll("#evidence-list tr[data-row-key]").length === n, 2);
  assert.deepEqual((await shownLabels()).sort(), [...added].sort());
  await capture("Upload tab");

  // Reading one page of a longer file moves it to Part-read.
  const longer = courtList.find((r) => (r.version?.extraction?.page_count ?? 0) > 1 && r.version?.kind === "pdf");
  if (longer) {
    const res = await ctx.request.post(`${api}/evidence/${longer.label}/versions/${longer.version.number}/reading-progress`, {
      headers: { "X-CSRFToken": await csrf(), "Content-Type": "application/json" }, data: { pages: [1] },
    });
    assert.equal(res.status(), 200, await res.text());
    const after = await get("/evidence-view-counts?view=court");
    await page.goto(defaultList);
    await tab("Part-read", after.part_read).click();
    await page.waitForURL(/reading=part_read/);
    await page.locator(`#evidence-list tr[data-row-key="${longer.label}"]`).waitFor();
  } else {
    console.log("No multi-page PDF in the demo case; Part-read move not checked");
  }

  // Privilege: same view= key as the old tabs; the pill always says what is shown.
  await page.goto(defaultList);
  await tab("All files").waitFor();
  await pick("Privileged — not for court");
  await page.waitForURL(/view=privileged/);
  await page.locator(".filter-pill", { hasText: "Privilege: Privileged — not for court" }).waitFor();
  await tab("All files", privileged.length).waitFor();
  await capture("Privileged choice");
  await button("Remove filter Privilege: Privileged — not for court").click();
  await page.waitForURL(/view=court/);
  await button("Remove filter Privilege: Not marked privileged").click();
  await page.waitForURL(/view=all/);
  await page.locator(".filter-pill", { hasText: "Privilege: All evidence" }).waitFor();
  const all = await get("/evidence?view=all");
  await tab("All files", all.length).waitFor();

  // Phone width: the tabs and the pill are still there.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(defaultList);
  await tab("All files").waitFor();
  await page.locator(".filter-pill", { hasText: "Privilege: Not marked privileged" }).waitFor();
  await capture("Phone width");

  assert.deepEqual(errors, []);
  console.log("evidence-file-tabs: ok");
} finally {
  for (const label of added) {
    await ctx.request.post(`${api}/evidence/${label}/trash`, {
      headers: { "X-CSRFToken": await csrf(), "Content-Type": "application/json" }, data: { reason: "acceptance run" },
    });
  }
  await browser.close();
}
