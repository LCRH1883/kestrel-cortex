// Citation check browser check, on the made-up demo case C1 (seed_demo). It writes a note that quotes a page of
// EV-0042: one quote is right, one was changed, one place needs a source. It checks the Sources panel of the note, and
// on its Word copy the line under the draft, what a part of it opens, the keyboard, "Show in draft", that the
// numbers follow a save, and the fixes: the source's words and a chosen source, in Word and in the note. The drafts are archived at the end, also on failure.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   DEMO_USERNAME=… DEMO_PASSWORD=… node tests/acceptance/draft-citations.mjs <screenshot-dir>
// Optional: BASE, CHROMIUM_PATH, PLAYWRIGHT_FROM (a package.json that has Playwright), AXE (path to axe.min.js),
// PICTURES=1 (also 1100x800 and dark).
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM ?? "/tmp/caseorg-acc/package.json")("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
page.setDefaultTimeout(15000);
const errors = [];
page.on("console", (m) => { if (m.type() === "error" && !/409 \(Conflict\)|500 \(Internal|502 \(Bad/.test(m.text())) errors.push(`${m.text()} ${m.location()?.url ?? ""}`); });
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
let failures = 0;
const check = (name, ok, extra = "") => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? ` — ${extra}` : ""}`);
  if (!ok) failures++;
};

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/(c\/|cases|case|$)/, { timeout: 30000 });
await page.waitForLoadState("networkidle").catch(() => {});

const send = async (method, path, data) => {
  const token = (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
  const res = await ctx.request.fetch(`${base}/api/${path}`, { method, data, headers: { "X-CSRFToken": token } });
  if (!res.ok()) throw new Error(`${method} ${path}: ${res.status()} ${(await res.text()).slice(0, 300)}`);
  return res.status() === 204 ? null : res.json();
};
const D = "proceedings/C1/drafts";
const line = page.getByRole("group", { name: "Citations in this draft" });
const fix = page.getByRole("list", { name: "Citations to fix" });
const part = (words) => line.getByRole("button", { name: words }).first();
const axe = process.env.AXE ? readFileSync(process.env.AXE, "utf8") : "";
async function look(name) {
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/${name}.png` });
  if (axe) {
    await page.evaluate(axe);
    const found = await page.evaluate(async () => (await window.axe.run({ include: [[".cite-room"], [".cite-items"], [".ant-modal"]].filter(([s]) => document.querySelector(s)) }, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"], resultTypes: ["violations"] }))
      .violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html.slice(0, 110)).join(" ;; ")}`));
    check(`axe: ${name}`, found.length === 0, found.join(" | "));
  }
  if (!process.env.PICTURES) return;
  await page.setViewportSize({ width: 1100, height: 800 }); await page.waitForTimeout(400);
  const spill = await page.evaluate(() => {
    const el = [...document.querySelectorAll(".cite-line-full, .cite-line-short")].find((e) => getComputedStyle(e).visibility !== "hidden" && e.offsetWidth);
    return el ? el.getBoundingClientRect().right - document.querySelector(".cite-room").getBoundingClientRect().right : 0;
  });
  check(`the line fits at 1100: ${name}`, spill <= 0, `${spill}`);
  await page.screenshot({ path: `${out}/${name}-1100.png` });
  await page.setViewportSize({ width: 1440, height: 900 });
}
/** Choose EV-0042 p. 1 as the source of a row. */
async function choose(row) {
  await row.getByRole("button", { name: "Choose a source" }).click();
  await page.getByRole("textbox", { name: "Search case items" }).fill("EV-0042");
  await page.getByRole("option", { name: /EV-0042/ }).first().click();
  const dialog = page.getByRole("dialog").filter({ hasText: "Use this source" });
  await dialog.getByLabel("Page").fill("1");
  await look("citations-choose-source");
  await dialog.getByRole("button", { name: "Use this source" }).click();
}

const made = [];
try {
  const taken = await send("POST", `${D}/from-source`, { sources: [{ label: "EV-0042", version: 1, pages: [1] }], format: "markdown" });
  made.push(taken.id);
  const words = taken.links[0].original_quote.split(/\s+/);
  const quote = words.slice(6, 18).join(" ").replace(/["“”]/g, "");
  const changed = [...quote.split(" ").slice(0, 6), "never", ...quote.split(" ").slice(6)].join(" ");
  const text = [
    "# Reply (made up)", `The letter says “${quote}” (EV-0042 p. 1).`, `It also says “${changed}” (EV-0042 p. 1).`,
    "The consultant came in March [source needed].",
  ].join("\n\n");
  // A note shows them in its panel only, which starts closed.
  const note = await send("POST", D, { title: "Citation check (made up)", content: text, format: "markdown" });
  made.push(note.id);
  await page.goto(`${base}/c/C1/notes/${note.id}`);
  await page.locator('[data-reopen="right"]').click();
  await fix.waitFor();
  check("a note lists what to fix, without a line", await fix.locator(":scope > li").count() === 2 && await line.count() === 0);
  await look("citations-note");

  // A Word draft has the line.
  const word = await send("POST", `${D}/${note.id}/revisions/${note.revision.number}/convert`, {});
  made.push(word.id);
  await page.goto(`${base}/c/C1/drafts/${word.id}`);
  await line.waitFor();
  const said = async () => (await line.innerText()).replace(/\s+/g, " ");
  check("the line counts each kind", /3 citations/.test(await said()) && /1 checked by/.test(await said()) && /1 needs a source/.test(await said())
    && /1 quote does not match/.test(await said()), await said());
  await part(/quote does not match/).focus();
  await page.keyboard.press("Enter");
  await fix.waitFor();
  await page.waitForTimeout(300);
  const focused = await page.evaluate(() => document.activeElement?.dataset.state);
  check("a part opens the panel at its first row, from the keyboard", focused === "mismatch", focused);
  check("both wordings are shown", await fix.getByText("Your draft").isVisible() && await fix.getByText("The source", { exact: true }).isVisible());
  check("the word that differs is marked", (await fix.locator("mark").first().innerText()).includes("never"));
  await fix.locator('[data-state="needs_source"]').getByRole("button", { name: "Show in draft" }).click();
  await page.locator(".word-host").getByText("source needed").first().waitFor({ timeout: 30000 });
  await page.waitForTimeout(2500);
  check("Show in draft finds the place in Word", await page.getByText("These words are not in the draft").count() === 0);
  await look("citations-word");

  // The numbers follow a save made in the browser.
  await page.getByRole("button", { name: /^Mode/ }).click();
  await page.getByRole("menuitemradio", { name: "Editing" }).or(page.getByRole("option", { name: "Editing" })).or(page.getByRole("menuitem", { name: "Editing" })).first().click();
  await page.locator(".word-host").getByText("source needed").first().click();
  await page.keyboard.press("End");
  await page.keyboard.type(" See EV-0042 p. 1.");
  await line.getByText("at the last save").waitFor();
  check("old numbers say they are from the last save", (await said()).includes("3 citations"), await said());
  await line.getByText("4 citations").first().waitFor({ timeout: 30000 });
  await line.getByText("at the last save").waitFor({ state: "hidden" });
  check("the numbers follow the save", /2 checked by/.test(await said()), await said());

  // What is open is said before a copy is made, and never holds it back.
  const say = (d) => d.getByRole("list", { name: "Citations in this copy" });
  await page.getByRole("tab", { name: "Details" }).click();
  await page.getByRole("button", { name: "Freeze PDF" }).click();
  const before = page.getByRole("dialog").filter({ hasText: "Freeze anyway" });
  check("freezing says what is open", /1 quote does not match[\s\S]*1 needs a source[\s\S]*2 checked by the app/.test(await say(before).innerText()));
  await look("citations-before-freeze");
  await say(before).getByRole("button", { name: "Show" }).first().click();
  await fix.waitFor();
  await page.waitForTimeout(500);
  const at = await page.evaluate(() => document.activeElement?.dataset.state);
  check("Show closes the window and goes to the citation", at === "mismatch" && await before.count() === 0, at);
  await page.getByRole("tab", { name: "Details" }).click();
  await page.getByRole("button", { name: "Clean copy…" }).click();
  const clean = page.getByRole("dialog").filter({ hasText: "Create clean copy" });
  check("so does a clean copy", await say(clean).isVisible());
  await look("citations-before-clean");
  await clean.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Download .docx", exact: true }).click();
  const saved = page.waitForEvent("download", { timeout: 20000 });
  await page.getByRole("button", { name: "Download anyway" }).click();
  check("Download anyway downloads", /\.docx$/.test((await saved).suggestedFilename()));
  await page.route("**/citations", (r) => r.fulfill({ status: 500, body: "{}" }));
  await page.reload();
  await page.getByText("Could not check the citations.").waitFor({ timeout: 30000 });
  await page.getByRole("tab", { name: "Details" }).click();
  await page.getByRole("button", { name: "Freeze PDF" }).click();
  check("without an answer it says Not checked", /Not checked/.test(await say(before).innerText()));
  await page.unroute("**/citations");
  // A stack without the PDF maker answers 502; what counts here is that the window did not hold it back.
  const freeze = page.waitForResponse((r) => /\/revisions\/\d+\/pdf$/.test(r.url()) && r.request().method() === "POST", { timeout: 90000 });
  await before.getByRole("button", { name: "Freeze anyway" }).click();
  const frozen = (await freeze).status();
  check("Freeze anyway goes on", frozen < 300 || frozen === 502, `${frozen}`);
  await page.reload();
  await line.waitFor();
  await page.getByRole("button", { name: "Edit in browser" }).click();
  await page.locator(".word-host").getByText("source needed").first().waitFor({ timeout: 60000 });
  await page.getByRole("tab", { name: "Sources" }).click();

  // Fixes in the open Word editor: tracked changes, and the editor shows them.
  const fixIn = (state) => fix.locator(`:scope > [data-state="${state}"]`);
  await page.getByText("Changed, as a tracked change").waitFor({ state: "hidden" }).catch(() => {});
  if (!(await fix.isVisible())) await part(/quote does not match/).click();
  await fixIn("mismatch").getByRole("button", { name: "Use the source’s words" }).click();
  await line.getByText("quote does not match").waitFor({ state: "hidden", timeout: 30000 });
  check("the source’s words are put back", /3 checked by the app/.test(await said()), await said());
  const { review } = await send("GET", `${D}/${word.id}`);
  check("as a tracked change with a comment", review.tracked_deletions === 1 && review.comments === 1, JSON.stringify(review));
  check("the editor stays open", await page.locator(".word-host").getByText("source needed").first().isVisible());
  await choose(fixIn("needs_source"));
  await line.getByText("needs a source").waitFor({ state: "hidden", timeout: 30000 });
  check("a chosen source counts", /5 citations|4 citations/.test(await said()) && /all checked by the app/.test(await said()), await said());
  await look("citations-word-fixed");
  await page.getByRole("tab", { name: "Details" }).click();
  const straight = page.waitForEvent("download", { timeout: 20000 });
  await page.getByRole("button", { name: "Download .docx", exact: true }).click();
  check("with nothing open there is no window", !!(await straight) && await page.getByRole("dialog").filter({ hasText: "Download anyway" }).count() === 0);
  await page.getByRole("tab", { name: "Sources" }).click();

  // The same in a note: its text changes at once, and only one revision is added each time.
  await page.goto(`${base}/c/C1/notes/${note.id}`);
  if (!(await fix.isVisible().catch(() => false))) await page.locator('[data-reopen="right"][aria-expanded="false"]').click({ timeout: 5000 }).catch(() => {});
  await fix.waitFor();
  // Somebody else saved in between: nothing is changed, and it is said.
  const moved = await send("PUT", `${D}/${note.id}/content`, { content: `${text}\n\nMore.`, parent_revision: note.revision.number, idempotency_key: crypto.randomUUID() });
  await fixIn("mismatch").getByRole("button", { name: "Use the source’s words" }).click();
  await page.locator(".ant-message-warning").waitFor();
  check("a draft that moved on is not changed", (await send("GET", `${D}/${note.id}`)).head_revision === moved.head_revision,
    await page.locator(".ant-message-warning").innerText());
  await page.waitForTimeout(1000);
  await fixIn("mismatch").getByRole("button", { name: "Use the source’s words" }).click();
  await fixIn("mismatch").waitFor({ state: "hidden" });
  await choose(fixIn("needs_source"));
  await fix.waitFor({ state: "hidden" });
  await page.waitForTimeout(3000);
  const after = await send("GET", `${D}/${note.id}`);
  check("a note is changed in place", !after.content.includes("never") && after.content.includes("([EV-0042 p. 1](/c/C1/read/EV-0042?v=1&page=1))"), after.content);
  check("one revision for each fix", after.head_revision === moved.head_revision + 2, `${after.head_revision}`);
  check("the chosen source is linked", after.links.some((l) => l.label === "EV-0042"));

  await page.locator(".ProseMirror p").last().click();
  await page.keyboard.press("End");
  await page.keyboard.type(" It was late /source");
  await page.getByText("Source needed", { exact: true }).click();
  await fixIn("needs_source").waitFor({ timeout: 20000 });
  const typed = (await send("GET", `${D}/${note.id}`)).content;
  check("Source needed marks a place from the / menu", /It was late \\?\[source needed\\?\]/.test(typed), typed.slice(-80));

  if (process.env.PICTURES) {
    await page.evaluate(() => localStorage.setItem("caseorg:appearance", JSON.stringify({ theme: "dark", rows: "comfortable", motion: "system" })));
    await page.goto(`${base}/c/C1/drafts/${word.id}`);
    await line.waitFor();
    await look("citations-dark");
  }
} catch (e) {
  check("ran to the end", false, e.message.split("\n").slice(0, 3).join(" "));
  await page.screenshot({ path: `${out}/citations-failed.png` }).catch(() => {});
} finally {
  for (const id of made) await send("POST", `${D}/${id}/archive`).catch((e) => check("made-up draft archived", false, e.message));
  await browser.close();
}
check("no browser errors", errors.length === 0, [...new Set(errors)].slice(0, 5).join(" | "));
process.exit(failures ? 1 : 0);
