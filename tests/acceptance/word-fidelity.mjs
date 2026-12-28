// The browser half of the Word fidelity suite: open a synthetic Word file in the app's own Word editor, change it,
// and keep the bytes the editor saves. API responses are synthetic, so this needs Vite only, never a database.
//   python core/caseorg_core/drafts/testing_word.py fixture.docx
//   node tests/acceptance/word-fidelity.mjs fixture.docx saved.docx ["words to type after" ...]
//   CASEORG_WORD_FIXTURE=fixture.docx CASEORG_WORD_EDITOR_EXPORT=saved.docx \
//     pytest core/caseorg_core/drafts/test_word_fidelity_editor.py
// Set APP_URL (Vite), and optionally PLAYWRIGHT_PACKAGE, CHROMIUM_PATH and WORD_SCREENSHOT.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";

const [fixture, saved, ...editAt] = process.argv.slice(2);
assert(fixture && saved, "Give the synthetic fixture and the path for the saved file.");
const { chromium } = createRequire(process.env.PLAYWRIGHT_PACKAGE ?? import.meta.url)("playwright");
const origin = process.env.APP_URL ?? "http://localhost:5173";
const EDIT = " (Browser edit)";
const places = editAt.length ? editAt : ["Statement of facts (synthetic)"];
const docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

// Set WORD_MODE=Suggesting to make the edits as tracked changes.
const at = "2026-12-01T10:00:00Z";
let current = readFileSync(fixture);
let number = 1;
const allowed = { allowed: true, sources_allowed: true, blocked_sources: [], can_approve: false, flags: [] };
const NOT_SHOWN = "2 form fields";
const MAY_CHANGE = "1 footnote with its own mark";
const review = { tracked_insertions: 0, tracked_deletions: 0, tracked_moves: 0, tracked_formatting: 0, comments: 0,
  tables: 0, sections: 1, not_shown: [NOT_SHOWN], may_change: [MAY_CHANGE] };
const draft = () => ({
  id: 1, proceeding: "SAMPLE", title: "Synthetic", kind: "draft", format: "docx", origin: "imported",
  privacy: "private", created_at: at, updated_at: at, archived_at: null, url: "/c/SAMPLE/drafts/1",
  head_revision: number, content: "", masked: false, read_only: false, restriction: allowed, uses: {}, links: [],
  conflicts: [], derived_from: null, derivation: {}, review,
  revision: { number, parent: null, title: "Synthetic", created_at: at, created_by: "test", size: current.length,
    sha256: String(number), is_head: true, conflict_of: null, frozen_pdf: null },
  file_url: `/api/proceedings/SAMPLE/drafts/1/revisions/${number}/file`,
});

/** The bytes of the `file` part of a multipart body. */
function filePart(request) {
  const body = request.postDataBuffer();
  const boundary = Buffer.from(`\r\n--${request.headers()["content-type"].split("boundary=")[1]}`);
  const start = body.indexOf("\r\n\r\n", body.indexOf('name="file"')) + 4;
  return body.subarray(start, body.indexOf(boundary, start));
}

// WORD_ACTION: what to do at each place. "type" (the default) adds words at the end of the line; "split" breaks the
// paragraph after its first letters and joins it again; "format" makes the whole line bold.
const action = process.env.WORD_ACTION ?? "type";
const ACTIONS = {
  type: async () => {
    await page.keyboard.press("End");
    await page.keyboard.type(EDIT);
  },
  split: async () => {
    await page.keyboard.press("Home");
    for (let i = 0; i < 3; i += 1) await page.keyboard.press("ArrowRight");
    await page.keyboard.press("Enter");
    await page.keyboard.press("Backspace");
    await page.keyboard.type("~");
  },
  format: async () => {
    await page.keyboard.press("Home");
    await page.keyboard.press("Shift+End");
    await page.keyboard.press("ControlOrMeta+b");
  },
};
assert(ACTIONS[action], `Unknown WORD_ACTION ${action}`);

const browser = await chromium.launch(
  process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
);
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
const errors = [];
let saves = 0;
page.on("pageerror", (error) => errors.push(error.message));
await page.route("**/api/**", (route) => {
  const request = route.request();
  const path = new URL(request.url()).pathname;
  if (path.endsWith("/drafts/1/content")) {
    current = filePart(request);
    number += 1;
    saves += 1;
    return route.fulfill({ json: draft() });
  }
  if (path.includes("/drafts/1/revisions/")) return route.fulfill({ body: current, contentType: docx });
  if (path.endsWith("/authorities")) return route.fulfill({ json: { cases: [], legislation: [], unresolved: [] } });
  if (path.endsWith("/drafts/1")) return route.fulfill({ json: draft() });
  const json = path === "/api/auth/session" ? { authenticated: true, username: "test" }
    : path === "/api/proceedings" ? [{ code: "SAMPLE", title: "Sample case" }] : [];
  return route.fulfill({ json });
});

try {
  await page.goto(`${origin}/c/SAMPLE/drafts/1?word=edit`);
  const host = page.locator(".word-host");
  await host.getByText(places[0]).first().waitFor({ timeout: 60_000 });
  await page.getByText(`This file has parts you can't see here: ${NOT_SHOWN}.`).waitFor();
  await page.getByText(`Edit these lines in Word, not here: ${MAY_CHANGE}.`).waitFor();
  if (process.env.WORD_MODE) {
    await page.getByRole("button", { name: /^Mode:/ }).click();
    await page.getByRole("menuitem", { name: process.env.WORD_MODE }).click();
  }
  for (const place of places) {
    await host.getByText(place).first().click();
    await ACTIONS[action]();
  }
  await page.getByRole("status").filter({ hasText: /Saved .*\(rev \d+/ }).waitFor({ timeout: 30_000 });
  assert(saves > 0, "The editor saved the changed file");
  writeFileSync(saved, current);

  // Reopen what was saved: the edit is there and the editor can still read the file.
  await page.reload();
  await host.getByText(action === "type" ? EDIT.trim() : places[0].slice(0, 3)).first().waitFor({ timeout: 60_000 });
  assert.equal(await page.getByText("Word could not display part of this document.").count(), 0);
  assert.deepEqual(errors, [], "Uncaught browser errors");
  console.log(`Saved ${saves} time(s) and reopened: ${saved} (${current.length} bytes)`);
} finally {
  if (process.env.WORD_SCREENSHOT) await page.screenshot({ path: process.env.WORD_SCREENSHOT });
  await browser.close();
}
