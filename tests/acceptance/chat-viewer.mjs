// Read-only. Set BASE, DEMO_USERNAME, DEMO_PASSWORD and CHAT_LABEL for a ready synthetic chat in C1.
// Optionally set CHAT_TRANSCRIPT_QUERY to a phrase in one of its linked voice notes.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { BASE, DEMO_USERNAME, DEMO_PASSWORD, CHAT_LABEL, CHAT_TRANSCRIPT_QUERY, CHROMIUM_PATH } = process.env;
assert.ok(BASE && DEMO_USERNAME && DEMO_PASSWORD && CHAT_LABEL, "Set the demo login, BASE and CHAT_LABEL");
const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (entry) => { if (entry.type() === "error") errors.push(entry.text()); });
page.on("response", (r) => { if (r.status() >= 400) errors.push([r.status(), new URL(r.url()).pathname]); });

try {
  await page.goto(BASE);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(/\/c\//);
  const cases = await (await page.request.get(BASE + "/api/proceedings")).json();
  assert.ok(cases.some((c) => c.code === "C1" && c.is_synthetic), "Only run against the synthetic demo case");
  await page.goto(BASE + "/c/C1/chats/" + encodeURIComponent(CHAT_LABEL));
  const messages = page.locator(".ws-centre:not([inert]) [data-seq]");
  const openList = page.locator('[data-reopen="left"]');
  const selected = page.locator('.chat-sources button[aria-current="true"]');
  const tools = page.getByRole("group", { name: "Chat tools" });
  const right = page.locator(".ws-right:not([inert])");
  await messages.first().waitFor();

  await openList.click();
  await page.locator(".chat-find .chat-person-filter").click();
  const people = page.locator(".chat-person-choice");
  await people.first().waitFor();
  const response = page.waitForResponse(r => r.url().includes("/messages?") && new URL(r.url()).searchParams.has("person"));
  await people.first().click();
  const multiple = await people.count() > 1;
  if (multiple) await people.nth(1).click();
  await page.getByRole("button", { name: "Apply filter" }).click();
  const filtered = await (await response).json();
  assert.ok(filtered.total > 0);
  if (multiple) assert.equal(new URL(page.url()).searchParams.get("person").split(",").length, 2);
  await messages.first().waitFor();
  await page.locator(".chat-filterbar").getByRole("button", { name: "Show all" }).click();
  await page.waitForURL(url => !url.searchParams.has("person"));
  await messages.first().waitFor();

  // A second selection of the same source must also dismiss the full-width list.
  for (let i = 0; i < 2; ++i) {
    await openList.click();
    await tools.waitFor();
    assert.ok(await tools.evaluate((el) => el.clientWidth > 200 && el.scrollWidth <= el.clientWidth + 1));
    await selected.click();
    await messages.first().waitFor();
  }
  let row = messages.first();
  if (CHAT_TRANSCRIPT_QUERY) {
    await openList.click();
    const search = page.getByLabel("Search this chat", { exact: true }).first();
    await search.fill(CHAT_TRANSCRIPT_QUERY);
    await search.press("Enter");
    const hit = page.locator(".chat-transcript-hits [role=listitem]").filter({ hasText: /message \d+/ }).first();
    const seq = (await hit.innerText()).match(/message (\d+)/)[1];
    await hit.click();
    await page.waitForURL((url) => url.searchParams.get("msg") === seq && !url.searchParams.get("q"));
    row = page.locator('.ws-centre:not([inert]) [data-seq="' + seq + '"]');
    await row.waitFor();
  }
  assert.ok(await row.locator(".chat-body").evaluate((el) =>
    el.clientWidth > 190 && el.scrollWidth <= el.clientWidth + 1));
  // Virtualized rows can already be in the DOM below or above the viewport.
  // Scroll before opening the menu, which closes on a subsequent scroll event.
  await row.scrollIntoViewIfNeeded();
  await row.hover();
  await row.click({ button: "right" });
  await page.getByRole("menuitem", { name: /Show in original/ }).click();
  await right.locator(".chat-orig-meta").filter({ hasText: /^Lines / }).waitFor();
  await page.locator('[data-collapse="right"]').click();
  await openList.click();
  await selected.click({ button: "right" });
  await page.getByRole("menuitem", { name: /Open settings/ }).click();
  await right.getByRole("tab", { name: "Settings", selected: true }).waitFor();
  await page.setViewportSize({ width: 1440, height: 900 });
  await messages.first().waitFor();
  await right.getByRole("tab", { name: "Settings", selected: true }).waitFor();
  // Open and cancel the import dialog. A narrow device still needs to show the destination.
  await page.getByRole("button", { name: /Import/ }).first().click();
  await page.getByText(/Review chat in Chats/).click();
  await page.getByText("Original file and folder imports").click();
  await page.getByRole("button", { name: "File original chat directly as evidence" }).click();
  const dialog = page.getByRole("dialog", { name: "Import chats" });
  await dialog.waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForFunction(() => document.querySelector(".chat-imp-form")?.clientWidth < 390);
  assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
  await dialog.getByText("Use in", { exact: true }).waitFor();
  // Let the import dropdown finish handing focus to the new dialog.
  await page.waitForFunction(() => {
    const dialog = document.activeElement?.closest('[role="dialog"]');
    return dialog && !dialog.getAnimations().length && !document.querySelector(".ant-dropdown:not(.ant-dropdown-hidden)");
  });
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });
  assert.equal(await page.locator("vite-error-overlay").count(), 0);
  assert.deepEqual(errors, []);
  console.log("Chat selection, message width, original lines, settings and import passed.");
} finally {
  await browser.close();
}
