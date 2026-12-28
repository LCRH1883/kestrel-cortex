// Start only the app and its API against a fresh disposable database. Leave
// the background worker off so it cannot follow an exact quote before the click.
//   python apps/legal/backend/manage.py shell < tests/acceptance/seed-ocr-citation-review.py
// Set BASE, DEMO_USERNAME, DEMO_PASSWORD and OCR_CITATION_FIXTURE for both commands.
// Use the Playwright setup described in acceptance.mjs.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";

const { BASE, DEMO_USERNAME, DEMO_PASSWORD, OCR_CITATION_FIXTURE, CHROMIUM_PATH } = process.env;
assert(BASE && DEMO_USERNAME && DEMO_PASSWORD && OCR_CITATION_FIXTURE, "Set the isolated stack and fixture environment.");
assert(["127.0.0.1", "localhost"].includes(new URL(BASE).hostname), "Use a loopback development server.");
const fixture = JSON.parse(await readFile(OCR_CITATION_FIXTURE, "utf8"));
const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

const api = `${BASE}/api/proceedings/C1`;
const evidence = `${api}/evidence/${fixture.label}/versions/${fixture.version}`;
const reviewEndpoint = `${evidence}/ocr-citation-review`;
const reader = `${BASE}/c/C1/read/${fixture.label}?v=${fixture.version}`;
const button = (name, root = page) => root.getByRole("button", { name, exact: true });
async function openPageReading() {
  await button(`More actions for ${fixture.label}`).click();
  await page.getByRole("menuitem", { name: "Review page reading…", exact: true }).click();
}
const citationDialog = page.getByRole("dialog", { name: "Review citations", exact: true });

async function read(url) {
  const response = await context.request.get(url);
  assert.equal(response.status(), 200, await response.text());
  return response.json();
}

async function clickAndRead(control, url) {
  const [response] = await Promise.all([
    page.waitForResponse((item) => item.url() === url && item.request().method() === "POST"),
    control.click(),
  ]);
  assert.equal(response.status(), 200, await response.text());
  return response.json();
}

try {
  await page.goto(BASE);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button("Sign in").click();
  await page.waitForURL(/\/c\//);
  assert((await read(`${BASE}/api/proceedings`)).some((item) => item.code === "C1" && item.is_synthetic));

  const oldKeep = await read(`${api}/anchors/${fixture.keep.id}`);
  const oldReplace = await read(`${api}/anchors/${fixture.replace.id}`);
  await page.goto(reader);
  await openPageReading();
  const readingDialog = page.getByRole("dialog", { name: /Review reading/ });
  await button("Try alternate OCR", readingDialog).click();
  await readingDialog.getByRole("checkbox", { name: "I checked the text, positions and amounts against the PDF." }).check();
  const published = await clickAndRead(button("Publish reading", readingDialog), `${evidence}/pdf-reviews/${fixture.review}`);
  assert.equal(published.affected_citations, 2);
  assert.notEqual(published.run, fixture.oldRun);
  await citationDialog.waitFor();
  await citationDialog.getByText(fixture.keep.quote, { exact: true }).waitFor();
  await citationDialog.getByText(fixture.replace.quote, { exact: true }).waitFor();

  const reviewItem = (quote) => citationDialog.locator("section.reader-citation-review-item")
    .filter({ has: page.getByText(quote, { exact: true }) });
  const [originalTab] = await Promise.all([
    context.waitForEvent("page"),
    reviewItem(fixture.keep.quote).getByRole("link", { name: "Original citation · page 1" }).click(),
  ]);
  await originalTab.waitForURL((url) => url.searchParams.get("anchor") === String(fixture.keep.id));
  await button("Open latest reading", originalTab).waitFor();
  await originalTab.locator(".pdf-hl--focus").first().waitFor();
  await originalTab.close();

  const keep = await clickAndRead(
    button("Keep original", reviewItem(fixture.keep.quote)), `${reviewEndpoint}/${fixture.keep.id}`,
  );
  assert.equal(keep.action, "keep_original");
  assert.equal(keep.new_anchor_id, null);
  await reviewItem(fixture.keep.quote).waitFor({ state: "hidden" });

  await page.reload();
  await button("Review citations (1)").click();
  await button("Select replacement text", reviewItem(fixture.replace.quote)).click();
  const currentText = citationDialog.getByRole("textbox", { name: "Current page text" });
  await currentText.waitFor();
  const replacement = fixture.replacementQuote;
  const start = (await currentText.inputValue()).indexOf(replacement);
  assert(start >= 0, "The current reading contains the corrected quote");
  await currentText.focus();
  await currentText.evaluate((textarea, end) => textarea.setSelectionRange(end, end), start + replacement.length);
  for (const _character of replacement) {
    await currentText.press("Shift+ArrowLeft");
  }

  const created = await clickAndRead(
    button("Use selected text", citationDialog), `${reviewEndpoint}/${fixture.replace.id}`,
  );
  assert.equal(created.action, "reanchor");
  assert.notEqual(created.new_anchor_id, fixture.replace.id);
  assert.equal(created.new_anchor.run.id, published.run);
  assert.equal(created.new_anchor.quote, replacement);
  assert.equal(created.new_anchor.segments[0].start, start);
  assert.notEqual(start, oldReplace.segments[0].start);
  assert.notDeepEqual(created.new_anchor.segments[0].rects, oldReplace.segments[0].rects);
  assert.equal(created.moved.comments, 1);
  await citationDialog.getByText("No citations need review for this reading.", { exact: true }).waitFor();

  await page.reload();
  await button(`More actions for ${fixture.label}`).waitFor();
  const reviewed = await read(reviewEndpoint);
  assert.equal(reviewed.current_run.id, published.run);
  assert.equal(reviewed.pending_count, 0);
  assert.deepEqual(reviewed.items, []);
  assert.equal(await page.getByRole("button", { name: /^Review citations \([1-9]/ }).count(), 0);
  const comments = await read(`${evidence}/comments`);
  assert.equal(comments.find((comment) => comment.id === fixture.keep.comment).anchor_id, fixture.keep.id);
  assert.equal(comments.find((comment) => comment.id === fixture.replace.comment).anchor_id, created.new_anchor_id);
  const kept = await read(`${reviewEndpoint}?include_reviewed=1`);
  assert.equal(kept.items.find((item) => item.anchor_id === fixture.keep.id).review_decision.action, "keep_original");
  for (const original of [oldKeep, oldReplace]) {
    const stored = await read(`${api}/anchors/${original.id}`);
    assert.equal(stored.quote, original.quote);
    assert.deepEqual(stored.run, original.run);
    assert.deepEqual(stored.segments, original.segments);
  }
  await openPageReading();
  await readingDialog.getByRole("combobox", { name: "Earlier reading" }).click();
  await page.locator(".ant-select-item-option").filter({ hasText: /^Reading 1$/ }).click();
  await readingDialog.getByRole("checkbox", { name: "Make this earlier reading current as a new generation." }).check();
  const restored = await clickAndRead(button("Restore reading", readingDialog), `${evidence}/pdf-reviews/restore`);
  assert.notEqual(restored.run, fixture.oldRun);
  assert.notEqual(restored.run, published.run);
  assert.equal(restored.affected_citations, 2);
  await citationDialog.waitFor();
  // Both the original and the candidate quote are visible in the same item.
  // Wait for the item to disappear after the click, not either copy of the text.
  const restoredItem = reviewItem(fixture.keep.quote);
  await button("Use new passage", restoredItem).waitFor();
  assert.equal(await restoredItem.getByText(fixture.keep.quote, { exact: true }).count(), 2);
  const exact = await clickAndRead(
    button("Use new passage", restoredItem), `${reviewEndpoint}/${fixture.keep.id}`,
  );
  assert.equal(exact.action, "reanchor");
  assert.equal(exact.new_anchor.run.id, restored.run);
  assert.equal(exact.new_anchor.quote, fixture.keep.quote);
  assert.deepEqual(exact.new_anchor.segments[0].rects, oldKeep.segments[0].rects);
  assert.equal(exact.moved.comments, 1);
  await restoredItem.waitFor({ state: "hidden" });
  const afterRestore = await read(reviewEndpoint);
  assert.deepEqual(afterRestore.items.map((item) => item.anchor_id), [created.new_anchor_id]);
  const restoredComments = await read(`${evidence}/comments`);
  assert.equal(restoredComments.find((c) => c.id === fixture.keep.comment).anchor_id, exact.new_anchor_id);
  assert.equal(restoredComments.find((c) => c.id === fixture.replace.comment).anchor_id, created.new_anchor_id);
  const originalAfterRestore = await read(`${api}/anchors/${fixture.keep.id}`);
  assert.deepEqual(originalAfterRestore.segments, oldKeep.segments);
  assert.deepEqual(originalAfterRestore.run, oldKeep.run);
  assert.deepEqual(errors, []);
  console.log("ocr-citation-review: ok");
} finally {
  await browser.close();
}
