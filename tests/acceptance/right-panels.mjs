// Run against seed_demo with BASE, DEMO_USERNAME and DEMO_PASSWORD (see acceptance.mjs).
// Only open and cancel forms. No record changes are required.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const { BASE, DEMO_USERNAME, DEMO_PASSWORD, CHROMIUM_PATH } = process.env;
assert.ok(BASE && DEMO_USERNAME && DEMO_PASSWORD, "Set BASE and the synthetic demo credentials");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1440, height: 660 } });
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const panel = page.locator('[data-panel="right"]');
const details = panel.getByRole("tabpanel", { name: "Details" });
const button = (scope, name) => scope.getByRole("button", { name, exact: true });
const section = (title) => details.locator("section").filter({ has: page.getByText(title, { exact: true }) });
const resize = page.getByLabel("Resize right panel", { exact: true });

async function assertFits(body) {
  await body.waitFor();
  // A button's click animation can briefly keep its old width during a resize.
  await page.waitForFunction((el) => el.scrollWidth <= el.clientWidth + 1, await body.elementHandle(), { timeout: 5000 });
}

async function assertFocused(locator) {
  await locator.and(page.locator(":focus")).waitFor({ timeout: 4000 });
}

async function assertStacked(stacked) {
  await page.waitForFunction((expected) => {
    const list = document.querySelector('[data-panel="right"] .props');
    if (!list) return false;
    const label = list.querySelector("dt").getBoundingClientRect();
    const value = list.querySelector("dd").getBoundingClientRect();
    return expected ? value.top >= label.bottom && value.left === label.left : value.left > label.right;
  }, stacked);
  await assertFits(details);
}

try {
  await page.goto(BASE);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button(page, "Sign in").click();
  await page.waitForURL(/\/c\//);
  const cases = await (await ctx.request.get(BASE + "/api/proceedings")).json();
  assert.ok(cases.find((c) => c.code === "C1")?.is_synthetic, "Only run against the demo case");
  // Let the first document finish opening before selecting the demo amendment.
  await details.getByRole("heading").first().waitFor();
  await page.locator(".reg-title-main", { hasText: /amended notice of civil claim/i }).first().click();
  await details.getByRole("heading", { name: /amended notice of civil claim/i }).waitFor();
  const versions = section("Versions, drafts and files");
  const events = section("Procedural events");
  const record = button(events, "Record event / service");
  await button(versions, "Add amended version").waitFor();
  await button(versions, "Add draft").waitFor();
  await button(versions, "Compare versions").waitFor();
  await button(section("Filing details"), "Edit filers").waitFor();
  await assertStacked(false);
  await resize.press("Home");
  await assertStacked(true);

  const toggle = versions.getByRole("button", { name: /^Versions, drafts and files/ });
  await toggle.press("Enter");
  await button(versions, "Add draft").waitFor({ state: "hidden" });
  await toggle.press("Space");
  await versions.getByRole("button", { name: /^Actions for version/ }).first().press("Enter");
  await page.getByRole("menuitem", { name: "Rename / edit details…" }).waitFor();
  await page.keyboard.press("Escape");
  await record.click();
  const dialog = page.getByRole("dialog", { name: /^Record event/ });
  await button(dialog, "Cancel").press("Enter");
  await dialog.waitFor({ state: "hidden" });

  const remove = button(details, "Delete document…");
  await remove.scrollIntoViewIfNeeded();
  assert.ok(await details.evaluate((el) => el.scrollTop > 0), "Details own the scroll");
  // Ant Design adds the tab position to the focused tab's accessible name.
  const source = panel.getByRole("tab", { name: /Source/ });
  const detailsTab = panel.getByRole("tab", { name: /Details/ });
  assert.ok((await source.boundingBox()).y >= (await panel.boundingBox()).y, "Tabs stay in view");
  await source.click();
  await panel.getByRole("tabpanel", { name: "Source" }).waitFor();
  await detailsTab.click();
  await details.waitFor();
  await resize.press("End");
  await assertStacked(false);

  for (const viewport of [{ width: 1280, height: 840 }, { width: 760, height: 540 }]) {
    await page.setViewportSize(viewport);
    await assertFits(details);
    await assertFits(panel.getByRole("tablist"));
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await assertStacked(true);
  assert.ok((await panel.boundingBox()).width > 300, "The inspector gets the available work area");
  const hide = button(panel, "Hide right panel");
  const reopen = page.locator('[data-reopen="right"]');
  await source.click();
  await hide.press("Enter");
  await assertFocused(reopen);
  await reopen.press("Enter");
  await assertFocused(source);
  await detailsTab.click();
  await hide.press("Enter");
  await page.locator(".reg-table-wrap").waitFor();
  await page.locator(".reg-row-selected .reg-title-main").first().click();
  await assertFocused(detailsTab);
  await assertFits(details);
  await page.setViewportSize({ width: 1440, height: 660 });
  await assertStacked(false);

  await page.goto(BASE + "/c/C1/evidence/EV-0042");
  await details.getByRole("group", { name: "Version files" }).getByRole("link", { name: "Download original" }).waitFor();
  await resize.press("Home");
  await assertStacked(true);
  await button(details, "Link evidence").click();
  await page.getByRole("dialog", { name: "Link evidence to EV-0042" }).waitFor();
  await page.keyboard.press("Escape");
  assert.deepEqual(errors, []);
  console.log("Right panel grouping, resizing, keyboard menus, scrolling, tabs and narrow layouts passed");
} finally {
  await browser.close();
}
