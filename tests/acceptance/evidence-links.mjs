// Run against an isolated seed_demo instance using the Playwright setup in acceptance.mjs.
// BASE, DEMO_USERNAME and DEMO_PASSWORD identify the local fixture server.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const { BASE: base, DEMO_USERNAME, DEMO_PASSWORD, CHROMIUM_PATH } = process.env;
assert.ok(base && DEMO_USERNAME && DEMO_PASSWORD, "Set BASE and the synthetic demo credentials");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
page.setDefaultNavigationTimeout(90000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const role = (kind, name) => page.getByRole(kind, { name, exact: true });
const button = (name) => role("button", name);
/** Saved views are tabs named by the view and its count ("Renovation PDFs 3"). */
const viewTab = (name) => page.getByRole("tab", { name: new RegExp(`^${name} (\\d+|–)$`) });
/** "+ Filter" lists every facet with its count. Open it, wait for (and optionally tick) an option, close it again. */
async function facet(name, tick = false) {
  await button("Add filter").click();
  const option = role("checkbox", name);
  await option.waitFor();
  // Click, not check(): the box follows the address, which changes a moment after the click.
  if (tick && !(await option.isChecked())) {
    await option.click();
    await page.getByRole("checkbox", { name, checked: true, exact: true }).waitFor();
  }
  await button("Add filter").click();
  await page.locator(".filter-menu").waitFor({ state: "detached" });
}
const evidence = base + "/c/C1/evidence";
const api = base + "/api/proceedings/C1";
const passage = "Open passage linked to A2 in the reader";
const remove = async (path) => {
  const token = (await ctx.cookies()).find((c) => c.name === "csrftoken").value;
  await ctx.request.delete(api + path, { headers: { "X-CSRFToken": token } });
};
let createdUse, createdPair;
const createdGroupLinks = new Set();
try {
  await page.goto(base);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button("Sign in").click();
  await page.waitForURL(/\/c\//);
  const cases = await (await ctx.request.get(base + "/api/proceedings")).json();
  assert.ok(cases.find((c) => c.code === "C1")?.is_synthetic, "Only run against the demo case");

  // The first PDF request fails. A retry must open the same passage without losing the reader.
  const file = api + "/evidence/EV-0042/versions/1/file**";
  await page.goto(evidence + "/EV-0042?tab=uses");
  await page.route(file, (route) => route.fulfill({ status: 502, body: "Temporarily unavailable" }), { times: 1 });
  await button(passage).click();
  await page.getByText("This file could not be displayed.", { exact: true }).waitFor();
  await button("Retry").click();
  await page.locator('[data-page-number="5"] .textLayer span').first().waitFor();
  const target = role("combobox", "Link to");
  await target.click();
  await page.getByText(/^A2 · Already linked/).first().waitFor();
  const choice = page.getByText(/^A1 · Approval request submitted$/).first();
  await choice.click();
  const saved = page.waitForResponse((r) => r.url() === api + "/evidence-uses" && r.request().method() === "POST");
  await button("Link passage").click();
  const response = await saved;
  assert.equal(response.status(), 201);
  createdUse = (await response.json()).id;
  await button("More parts and actions").click();  // Uses sits under ⋯ while the panel is too narrow for its tab
  await role("menuitem", "Uses 5").waitFor();
  await page.keyboard.press("Escape");
  await page.goBack();
  await page.locator(".ev-places-more summary").first().click();  // more than three claims: the rest open under Show all
  const action = button("Actions for passage linked to A1");
  await action.click();
  await role("menuitem", "Unlink passage from A1…").click();
  await button("Cancel").click();
  await action.click();
  await role("menuitem", "Unlink passage from A1…").click();
  await button("Unlink").click();
  await action.waitFor({ state: "hidden" });
  await button(passage).waitFor();
  createdUse = undefined;

  // A saved view re-runs a scoped list query, never opens a stale file, and can be removed independently.
  await page.goto(evidence + "/EV-0042?kind=pdf&q=EV-004");
  await button("More parts and actions").click();
  await role("menuitem", "Uses").click();
  const claims = role("list", "Claims and facts");  // each claim once, with its passage
  const approval = claims.getByRole("link", { name: /^A2 / });
  await approval.waitFor();
  assert.equal(await approval.count(), 1);
  assert.equal(await claims.getByRole("link", { name: /^A1 / }).count(), 0);
  assert.match(await approval.getAttribute("href"), /\/claims\/A2$/);
  await page.route(file, (route) => route.fulfill({ status: 404, body: "Unavailable" }), { times: 1 });
  await role("tab", "Preview").click();
  const previewPane = role("region", "File preview");
  await previewPane.getByText(/PDF preview unavailable/).waitFor();
  await previewPane.getByRole("button", { name: "Retry", exact: true }).click();
  await previewPane.locator("canvas").waitFor();
  const widthBefore = (await previewPane.locator("canvas").boundingBox()).width;
  await button("Zoom in").click();
  await page.waitForFunction((width) => document.querySelector(".ev-preview canvas")?.getBoundingClientRect().width > width, widthBefore);
  await button("Fit page to width").click();
  await page.waitForFunction((width) => Math.abs(document.querySelector(".ev-preview canvas")?.getBoundingClientRect().width - width) < 1, widthBefore);
  await previewPane.getByRole("button", { name: "Next" }).click();
  await previewPane.getByText("2 / 5").waitFor();
  await button("Save view").click();
  await role("textbox", "View name").fill("Renovation PDFs");
  await button("Save").click();
  await viewTab("Renovation PDFs").waitFor();
  await page.reload();
  await button("Clear all").click();
  await viewTab("Renovation PDFs").click();
  await button("Remove filter Kind: PDF").waitFor();
  assert.equal(await page.getByLabel("Filter evidence").inputValue(), "EV-004");
  assert.equal(new URL(page.url()).pathname, "/c/C1/evidence");
  assert.equal(new URL(page.url()).searchParams.get("tab"), null);
  assert.equal(await button("Save view").count(), 0);
  await button("Manage view Renovation PDFs").click();
  await role("menuitem", "Rename").click();
  await role("textbox", "View name").fill("Renovation");
  await role("dialog", "Rename view").getByRole("button", { name: "Rename" }).click();
  await button("Manage view Renovation").click();
  await role("menuitem", "Delete view").click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete view" }).click();
  await viewTab("Renovation").waitFor({ state: "hidden" });
  await button("Remove filter Kind: PDF").waitFor();

  const relation = (from, to) => role("combobox", `Relationship from ${from} to ${to}`);
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height });
    await page.goto(evidence + "/EV-0042");
    await button("Link evidence").click();
    await role("textbox", "Search evidence to link").fill("receipt");
    await relation("EV-0042", "each new file").selectOption("supported_by");
    await button("Preview EV-0043").click();
    await role("dialog", "Link evidence to EV-0042").locator("canvas").waitFor();
    await button("Back to matches").click();
    assert.equal(await role("textbox", "Search evidence to link").inputValue(), "receipt");
    const linked = page.waitForResponse((r) => r.url() === api + "/evidence/EV-0042/links");
    await button("Link EV-0043").click();
    const pair = await linked;
    assert.equal(pair.status(), 201);
    createdPair = true;
    await button("Unlink EV-0043").waitFor();
    await page.reload();
    await role("list", "Related evidence").getByRole("link").click();
    await button("Unlink EV-0042").waitFor();
    const reverse = relation("EV-0043", "EV-0042");
    assert.equal(await reverse.inputValue(), "supports");
    const patch = page.waitForResponse((r) => r.url() === api + "/evidence/EV-0043/links/EV-0042" && r.request().method() === "PATCH");
    await reverse.selectOption("attachment");
    assert.equal((await patch).status(), 200);
    const updated = await (await ctx.request.get(api + "/evidence/EV-0042")).json();
    assert.equal(updated.related_types["EV-0043"], "has_attachment");
    await button("Link evidence").click();
    await role("dialog", "Link evidence to EV-0043").getByRole("textbox").fill("EV-0042");
    await page.getByText("Already linked", { exact: true }).waitFor();
    assert.equal(await button("Link EV-0042").count(), 0);
    await page.keyboard.press("Escape");
    await button("Unlink EV-0042").click();
    await button("Unlink").click();
    await button("Unlink EV-0042").waitFor({ state: "hidden" });
    createdPair = false;

    // Select two files across filters without requiring a second linked case.
    await page.goto(evidence);
    const check = (label) => role("checkbox", "Select " + label);
    await check("EV-0042").check();
    await page.getByLabel("Filter evidence").fill("receipt");
    await check("EV-0043").check();
    await page.getByText(/1 outside filters/).waitFor();
    // A linked demo case also exercises the multi-item sharing preview. Cancel without granting access.
    const share = page.getByRole("button", { name: /Also use in/ });
    if (await share.isVisible()) {
      await share.click();
      await page.getByRole("menuitem").first().click();
      await page.getByText("Outside current filters").waitFor();
      assert.equal(await role("list", "Items to share").getByRole("listitem").count(), 2);
      await button("Cancel").click();
    }
    const pairChoice = relation("EV-0042", "EV-0043");
    await pairChoice.selectOption("contradicts");
    if (width === 390) {
      const selection = role("group", "Selected evidence");
      assert.ok(await selection.evaluate((el) => el.scrollWidth <= el.clientWidth));
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.getByPlaceholder("Find evidence").waitFor({ state: "detached" });  // the wide list
      assert.equal(await pairChoice.inputValue(), "contradicts");
      await page.setViewportSize({ width, height });
      await page.getByPlaceholder("Find evidence").waitFor();  // the phone list
    }
    await button("Link selected").click();
    await button("Link selected").waitFor({ state: "hidden" });
    createdPair = true;
    await button("Clear all").click();
    await page.reload();
    await check("EV-0043").check();
    await check("EV-0042").check();
    await role("link", "Already linked · View link").click();
    assert.equal(await relation("EV-0043", "EV-0042").inputValue(), "contradicts");
    await button("Unlink EV-0042").click();
    await button("Cancel").click();
    await button("Unlink EV-0042").click();
    await button("Unlink").click();
    await button("Unlink EV-0042").waitFor({ state: "hidden" });
    assert.equal(await role("group", "Selected evidence").count(), 0);
    createdPair = false;
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(evidence);
  const select = (id) => role("checkbox", "Select " + id).check();
  for (const id of ["EV-0042", "EV-0043", "EV-0044", "EV-0061"]) await select(id);
  await page.getByLabel("Filter evidence").fill("receipt");
  await button("Review selected evidence").click();
  await button("Deselect EV-0061").click();
  await button("Done").click();
  await page.getByText(/2 outside filters/).waitFor();
  await button("Link selected…").click();
  const primary = page.getByRole("radio", { name: /EV-0044/ });
  await primary.check();
  await button("Cancel").click();
  await button("Link selected…").click();
  await primary.check();
  const groupChoice = relation("EV-0044", "each new file");
  await groupChoice.selectOption("duplicate");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByPlaceholder("Find evidence").waitFor({ state: "attached" });
  assert.ok(await primary.isChecked());
  assert.equal(await groupChoice.inputValue(), "duplicate");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByPlaceholder("Find evidence").waitFor({ state: "detached" });
  const posting = page.waitForResponse((r) =>
    r.url() === api + "/evidence/EV-0044/links" && r.request().method() === "POST");
  await button("Create 2 links").click();
  const posted = await posting;
  assert.equal(posted.status(), 201);
  for (const id of (await posted.json()).created) createdGroupLinks.add(id);
  assert.deepEqual([...createdGroupLinks].sort(), ["EV-0042", "EV-0043"]);
  await button("Clear filters").click();  // the notice: the open item is hidden by the search
  await button("Unlink EV-0043").waitFor();
  assert.equal(await relation("EV-0044", "EV-0043").inputValue(), "duplicate");
  await role("link", "Show together in list").click();
  await page.waitForURL(/related=EV-0044/);
  await page.reload();
  const checks = page.getByRole("checkbox", { name: /^Select EV-/ });
  await checks.first().waitFor();
  assert.deepEqual(await checks.evaluateAll((inputs) => inputs.map((x) => x.getAttribute("aria-label"))),
    ["Select EV-0044", "Select EV-0042", "Select EV-0043"]);
  for (const id of ["EV-0042", "EV-0043", "EV-0044"]) await select(id);
  await button("Link selected…").click();
  await button("Create 1 link").waitFor();
  await primary.check();
  await button("View links").click();
  for (const id of createdGroupLinks) {
    await button("Unlink " + id).click();
    await button("Unlink").click();
    await button("Unlink " + id).waitFor({ state: "hidden" });
    createdGroupLinks.delete(id);
  }
  await checks.nth(1).waitFor({ state: "hidden" });
  assert.equal(await checks.count(), 1);

  // Check multiple files from Details across searches, including a change of layout.
  await page.goto(evidence + "/EV-0044?kind=pdf&q=EV-004");
  await button("Link evidence").waitFor();
  await facet("PDF 3");
  await button("Link evidence").click();
  const search = role("textbox", "Search evidence to link");
  await search.fill("receipt");
  await role("checkbox", "Select EV-0043 to link").check();
  await search.fill("EV-0042");
  await button("Preview EV-0042").click();
  await role("dialog", "Link evidence to EV-0044").locator("canvas").waitFor();
  await button("Back to matches").click();
  await button("Deselect EV-0043").waitFor();
  const opened = ctx.waitForEvent("page");
  await role("list", "Evidence matches").getByRole("link", { name: /EV-0042/ }).click();
  const preview = await opened;
  await preview.waitForURL(evidence + "/EV-0042");
  await preview.getByRole("button", { name: "Open in reader", exact: true }).waitFor();
  await preview.close();
  assert.equal(await search.inputValue(), "EV-0042");
  await button("Deselect EV-0043").waitFor();
  await role("checkbox", "Select EV-0042 to link").check();
  await page.setViewportSize({ width: 390, height: 844 });
  await role("dialog", "EV-0044").waitFor();
  await button("Deselect EV-0043").click();
  await button("Create 1 link").waitFor();
  await search.fill("receipt");
  await role("checkbox", "Select EV-0043 to link").check();
  assert.equal(await role("list", "Files selected to link").getByRole("listitem").count(), 2);
  await page.setViewportSize({ width: 1440, height: 900 });
  const saving = page.waitForResponse((r) =>
    r.url() === api + "/evidence/EV-0044/links" && r.request().method() === "POST");
  await button("Create 2 links").click();
  const batch = await saving;
  assert.equal(batch.status(), 201);
  for (const id of (await batch.json()).created) createdGroupLinks.add(id);
  assert.deepEqual([...createdGroupLinks].sort(), ["EV-0042", "EV-0043"]);
  await button("Unlink EV-0043").waitFor();
  await role("link", "2 linked").click();
  await button("Exit group").waitFor();
  await facet("PDF 3");
  assert.equal(await checks.count(), 3);
  await facet("PDF 3", true);
  await page.getByLabel("Filter evidence").fill("receipt");
  await select("EV-0043");
  await facet("PDF 1");
  await button("Remove filter Kind: PDF").click();
  await button("Exit group").click();
  await button("Exit group").waitFor({ state: "hidden" });
  assert.equal(await page.getByLabel("Filter evidence").inputValue(), "receipt");
  assert.ok(await role("checkbox", "Select EV-0043").isChecked());
  await page.goBack();
  await button("Exit group").waitFor();
  await button("Clear all").click();  // the search; the group stays
  await facet("PDF 3");
  assert.equal(await checks.count(), 3);

  await page.goto(evidence + "/EV-0042");
  const original = await ctx.request.get(api + "/evidence/EV-0042/versions/1/file?copy=original");
  assert.equal(original.status(), 200);
  await button("Actions for EV-0042").click();
  const chooser = page.waitForEvent("filechooser");
  await role("menuitem", "Replace file…").click();
  const upload = page.waitForResponse((r) => r.url() === base + "/api/imports");
  await (await chooser).setFiles({ name: "renamed.pdf", mimeType: "application/pdf", buffer: await original.body() });
  const unchanged = await upload;
  assert.equal(unchanged.status(), 200);
  assert.equal((await unchanged.json()).unchanged, true);
  await page.getByText(/current version is unchanged/).waitFor();
  await button("Actions for EV-0042").click();
  await role("menuitem", "Delete…").click();
  const trash = role("dialog", "Move EV-0042 to Trash?");
  await trash.getByText("every case").waitFor();
  await trash.getByText(/^Used in \d+ places in this case, \d+ locked$/).waitFor();
  await trash.getByText("Locked", { exact: true }).first().waitFor();
  await button("Cancel").click();
  // Where it is used is information only: a failed check never stops the move.
  await page.route("**/evidence/EV-0042/overview?v=2", (route) => route.fulfill({ status: 404, json: { detail: "x" } }));
  await button("Actions for EV-0042").click();
  await role("menuitem", "Delete…").click();
  await trash.getByText("Couldn’t check where it is used.", { exact: false }).waitFor();
  assert.ok(await trash.getByRole("button", { name: "Move to Trash", exact: true }).isEnabled());
  await page.unroute("**/evidence/EV-0042/overview?v=2");
  await button("Cancel").click();
  await button("Open in reader").waitFor();
  assert.deepEqual(errors, []);
  console.log("Saved views, overview, previews, passages, typed two-way links, multi-file picker, responsive layout, filters, history, unlink and replacement passed");
} finally {
  for (const id of createdGroupLinks) await remove("/evidence/EV-0044/links/" + id);
  if (createdUse) await remove("/evidence-uses/" + createdUse);
  if (createdPair) await remove("/evidence/EV-0042/links/EV-0043");
  await browser.close();
}
