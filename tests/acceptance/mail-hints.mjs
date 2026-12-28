// Inbox › Mail, To file: the suggested case, File, Undo and a tie; and newest first with first lines in Correspondence.
// The server's answers to filing are made up here, so nothing in the demo is filed. SHOTS=<folder> keeps pictures.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { BASE, CHROMIUM_PATH, DEMO_USERNAME, DEMO_PASSWORD, PLAYWRIGHT_PATH, SHOTS, THEME } = process.env;
assert(BASE && DEMO_USERNAME && DEMO_PASSWORD && ["localhost", "127.0.0.1"].includes(new URL(BASE).hostname));
const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(PLAYWRIGHT_PATH || "playwright");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const shot = (name) => SHOTS && page.screenshot({ path: `${SHOTS}/${name}.png` });

const row = (id, title, sender, day, attachments = false) => ({
  id, label: `COR-00${id}`, title, area: "correspondence", is_synthetic: false, original_filename: `${id}.eml`, method: "own_records",
  method_label: "Own records", received_from: "", received_on: null, origin_proceeding: null, conditions: "", created_at: "2026-12-24T18:00:00Z",
  sent_at: `2026-12-${day}T17:14:00Z`, sender_name: sender, sender_address: `${sender.split(" ")[0].toLowerCase()}@example.invalid`,
  direction: "incoming", has_attachments: attachments, kind: "email", version: 1, size: 100, status: "unreviewed", status_label: "New",
  notes: "", batch: null, proceedings: [], duplicates: [], processing: null, flags: [], needs_privilege_review: false,
});
const reason = (kind, short, text) => ({ kind, short, text });
const thread = reason("thread", "Same thread", "2 other emails in the same thread are in this case.");
let waiting = [
  row(31, "Re: Balcony membrane, request for documents", "Approvals Desk", 24, true),
  row(30, "Delivery receipt, scanned again", "Harbourview office", 23, true),
  row(29, "Filing accepted: S-DEMO-0001", "Vancouver registry", 22),
  row(24, "Your storage plan renews soon", "Notices", 15),
];
const filedRow = waiting[0];
const hints = {
  31: { clear: true, suggestions: [{ proceeding: "C1", reasons: [thread, reason("correspondent", "Earlier emails", "12 emails with approvals@example.invalid are in this case.")] }] },
  30: { clear: false, suggestions: [{ proceeding: "C1", reasons: [thread] }, { proceeding: "C3", reasons: [thread] }] },
  29: { clear: true, suggestions: [{ proceeding: "C1", reasons: [reason("file_number", "Court file number", "It mentions court file S-DEMO-0001, this case's file number.")] }] },
  24: { clear: false, suggestions: [] },
};
const posts = [];
let hintsFail = false;
await page.route((url) => url.pathname === "/api/inbox", (route) => route.fulfill({ json: {
  results: waiting, total: waiting.length, batches: [], status_counts: {}, sort_counts: { unsorted: waiting.length, sorted: 22, all: 26 },
} }));
await page.route((url) => url.pathname === "/api/inbox/case-hints", (route) => {
  if (hintsFail) return route.fulfill({ status: 500, json: { detail: "No" } });
  const params = new URL(route.request().url()).searchParams;
  const ids = params.get("ids").split(",");
  if (params.get("each") === "1") return route.fulfill({ json: { items: ids.length, each: Object.fromEntries(ids.map((id) => [id, hints[id]])) } });
  return route.fulfill({ json: { items: ids.length, suggestions: hints[ids[0]].suggestions.map((s) => ({
    proceeding: s.proceeding, matched: 1, reasons: s.reasons.map((r) => r.text) })) } });
});
await page.route((url) => url.pathname === "/api/inbox/bulk", (route) => {
  posts.push(route.request().postDataJSON());
  waiting = waiting.filter((r) => r.id !== 31);
  // The case gives it another number; Undo has to ask for that one.
  return route.fulfill({ json: { dry_run: false, items: [], count: 1, cases: [{ proceeding: "C1", count: 1, items: [{ acquisition_id: 31, label: "COR-0132" }] }] } });
});
await page.route((url) => url.pathname.endsWith("/move"), (route) => {
  posts.push([new URL(route.request().url()).pathname, route.request().postDataJSON().to]);
  waiting = [filedRow, ...waiting];
  return route.fulfill({ json: { label: "COR-0132", to: "inbox", kept: [], released: true, not_released: [] } });
});

try {
  await page.goto(BASE);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(/\/c\//);
  assert((await (await page.request.get(BASE + "/api/proceedings/C1")).json()).is_synthetic);
  if (THEME) await page.evaluate((theme) => localStorage.setItem("caseorg:appearance", JSON.stringify({ theme, rows: "comfortable", motion: "system" })), THEME);

  await page.goto(BASE + "/correspondence/inbox");
  await page.getByRole("tab", { name: /^To file/ }).click();
  const file = page.getByRole("button", { name: "File Re: Balcony membrane, request for documents in C1", exact: true });
  await file.waitFor();
  const cell = (id) => page.locator(`[data-row-key="${id}"]`);
  assert.match(await cell(31).innerText(), /C1\s*Same thread/);
  assert.match(await file.getAttribute("title"), /12 emails with/);
  assert.match(await cell(30).innerText(), /C1 or C3\s*Fits both equally/);
  assert.equal(await cell(30).getByRole("button", { name: /^File / }).count(), 0, "a tie has no quick button");
  assert.match(await cell(24).innerText(), /No suggestion/);
  assert.equal(await page.getByRole("columnheader", { name: "Cases" }).count(), 0);
  await shot("mail-to-file");
  console.log("PASS each row says its case and why; a tie and no suggestion have no File button");

  await cell(30).getByRole("button", { name: /^Choose C1 or C3/ }).click();
  await page.getByRole("heading", { name: "Where does this belong?" }).waitFor();
  await page.getByText("C1 and C3 fit equally well.").waitFor();
  assert.equal(new URL(page.url()).searchParams.get("message"), "30");
  await shot("mail-tie-open");
  await page.setViewportSize({ width: 1100, height: 800 });
  await page.waitForTimeout(500);
  assert.match(await cell(31).innerText(), /Same thread|Suggested: C1/);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  await shot("mail-1100-open");
  await page.setViewportSize({ width: 1280, height: 800 });
  await file.waitFor(); // the button stays on a small laptop; the day moves under the subject
  assert.match(await cell(31).innerText(), /24 Dec 2026 · COR-0031/);
  await shot("mail-1280-open");
  await page.setViewportSize({ width: 1440, height: 900 });
  console.log("PASS Choose opens the message at its cases, and the suggestion stays at 1100");

  await file.focus();
  await page.keyboard.press("Enter");
  await page.getByText("COR-0132 filed in C1. Its attachments went with it.").waitFor();
  await cell(31).waitFor({ state: "detached" });
  assert.deepEqual(posts, [{ ids: [31], action: "assign", proceedings: ["C1"] }]);
  assert(await page.evaluate(() => document.activeElement?.classList.contains("inbox-table")), "the keyboard stays in the list");
  await shot("mail-filed");
  await page.getByRole("button", { name: "Undo filing COR-0132 in C1" }).click();
  await page.getByText("COR-0132 is back in To file.").waitFor();
  await cell(31).waitFor();
  assert.deepEqual(posts[1], ["/api/proceedings/C1/evidence/COR-0132/move", "inbox"]);
  console.log("PASS File files one message, and Undo asks for the number it has in the case");

  await cell(29).click({ button: "right" });
  await page.getByRole("menuitem", { name: "File in C1 (suggested)" }).waitFor();
  await page.keyboard.press("Escape");
  hintsFail = true;
  await page.reload();
  await page.getByText("Suggestions could not be loaded.").waitFor();
  assert.equal(await page.getByRole("button", { name: /^File .* in C1$/ }).count(), 0);
  hintsFail = false;
  await page.getByRole("button", { name: "Retry" }).click();
  await file.waitFor();
  console.log("PASS the row menu files it too; when suggestions fail the list still works");

  let asked = "";
  page.on("request", (r) => { const u = new URL(r.url()); if (u.pathname === "/api/proceedings/C1/correspondence" && !u.searchParams.has("label")) asked = u.search; });
  await page.goto(BASE + "/c/C1/correspondence");
  await page.getByRole("button", { name: "All correspondence", exact: true }).click();
  await page.getByRole("table", { name: /Correspondence/ }).waitFor();
  assert.match(asked, /sort=-sent/);
  await page.getByText("Thank you, noted.").first().waitFor();
  await shot("correspondence");
  await page.setViewportSize({ width: 1100, height: 800 });
  await page.waitForTimeout(400);
  await shot("correspondence-1100");
  console.log("PASS Correspondence is newest first and shows each message's first sentence");
  assert.deepEqual(errors, []);
} catch (error) {
  console.error(page.url(), errors, (await page.locator("body").innerText()).slice(-1200));
  await shot("failed");
  throw error;
} finally {
  await browser.close();
}
