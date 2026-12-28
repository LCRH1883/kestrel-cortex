// End-to-end acceptance walk-through.
//
//   node acceptance.mjs [base-url] [out-dir] [--no-restart]
//
// Open a named allegation → open its PDF → select a passage (keyboard, "Passages on this page")
// → link it to the allegation → extract it to a note and edit the note → search finds the note
// and the passage → binder lookup resolves C1-D017 and a printed page → restart app + worker →
// everything is still there. Writes acceptance.json and screenshots to out-dir.
// Uses only synthetic seed data (seed_demo). Creates one evidence use and one note in C1.
//
// Setup (once, outside the repo; Playwright is not a project dependency):
//   mkdir -p /tmp/caseorg-acc && cd /tmp/caseorg-acc && npm init -y && npm i playwright && npx playwright install chromium
//   cp "<repo>/tests/acceptance/"*.mjs /tmp/caseorg-acc/
// Run (stack up, seed_demo loaded):
//   set -a; . "<repo>/.env"; set +a          # DEMO_USERNAME / DEMO_PASSWORD; nothing is printed
//   REPO_DIR="<repo>" node /tmp/caseorg-acc/acceptance.mjs http://127.0.0.1:5173 ./out
import { execSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

async function launch(base, viewport = { width: 1440, height: 900 }) {
  // CHROMIUM_PATH overrides; otherwise Playwright's own Chromium (npx playwright install chromium).
  const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
  const ctx = await browser.newContext({ viewport });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", e => errors.push("pageerror: " + e.message));
  await page.goto(base + "/");
  await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
  await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/c\//, { timeout: 30000 });
  const csrf = async () => (await ctx.cookies()).find(c => c.name === "csrftoken")?.value ?? "";
  const api = async (path, init = {}) => {
    const method = init.method ?? "GET";
    const headers = { Accept: "application/json", ...(method !== "GET" ? { "X-CSRFToken": await csrf(), "Content-Type": "application/json" } : {}) };
    // A dev server restarts for a second or two whenever a server file is saved; the proxy then
    // answers 502 with no body. Reads retry through that window (up to ~10 s); writes never retry.
    let r;
    for (let attempt = 0; ; attempt++) {
      r = await ctx.request.fetch(`${base}/api/${path}`, { method, headers, data: init.body }).catch((e) => e);
      const transient = r instanceof Error || [502, 503, 504].includes(r.status());
      if (!transient || method !== "GET" || attempt >= 20) break;
      await new Promise((res) => setTimeout(res, 500));
    }
    if (r instanceof Error) throw r;
    let body = null;
    try { body = await r.json(); } catch { body = null; }
    return { status: r.status(), body, raw: r };
  };
  return { browser, ctx, page, errors, api };
}


const args = process.argv.slice(2).filter((a) => !a.startsWith("--"));
const base = args[0] ?? "http://127.0.0.1:5173";
const out = args[1] ?? "out";
const restart = !process.argv.includes("--no-restart");
const REPO = process.env.REPO_DIR ?? path.resolve(import.meta.dirname, "../..");
const CODE = "C1";
const CLAIM = "A7";
const SOURCE = "EV-0042";
const PAGE = 3;
fs.mkdirSync(out, { recursive: true });

const rand = Array.from({ length: 8 }, () => "abcdefghjkmnpqrstuvwxyz"[Math.floor(Math.random() * 23)]).join("");
const TOKEN = `quillmark${rand}`;
const checks = [];
const t0 = Date.now();
const linkExplanation = `Acceptance check ${randomUUID()} · passage linked from the reader (synthetic).`;
async function check(id, name, fn) {
  const start = Date.now();
  try {
    const detail = await fn();
    checks.push({ id, name, pass: true, detail: detail ?? "", ms: Date.now() - start });
    console.log(`PASS ${id} ${name}${detail ? ` — ${detail}` : ""}`);
  } catch (e) {
    checks.push({ id, name, pass: false, detail: String(e.message ?? e).split("\n")[0], ms: Date.now() - start });
    console.log(`FAIL ${id} ${name} — ${String(e.message ?? e).split("\n")[0]}`);
    await page.screenshot({ path: `${out}/acc-FAIL-${id}.png` }).catch(() => {});
  }
}
const expect = (cond, msg) => {
  if (!cond) throw new Error(msg);
};

const { browser, page, errors, api } = await launch(base);
const proceedings = await api("proceedings");
if (!Array.isArray(proceedings.body) || !proceedings.body.some((c) => c.code === CODE && c.is_synthetic === true)) {
  await browser.close();
  throw new Error("Only run against the synthetic demo case");
}
const state = {};

await check("1", `Open allegation ${CODE} ${CLAIM}`, async () => {
  await page.goto(`${base}/c/${CODE}/claims/${CLAIM}`);
  const brief = await api(`proceedings/${CODE}/claims/${CLAIM}/brief`);
  expect(brief.status === 200, `brief HTTP ${brief.status}`);
  // Workbench: the allegation is selected in the left list and its title heads the centre.
  await page.locator(`nav[aria-label="Claims"] [aria-current="true"]`, { hasText: CLAIM }).waitFor({ timeout: 20000 });
  await page.getByRole("heading", { level: 1, name: brief.body.title }).waitFor({ timeout: 20000 });
  await page.screenshot({ path: `${out}/acc-1-claim.png` });
  state.usesBefore = brief.body.evidence_uses.length;
  return `"${brief.body.title}", ${state.usesBefore} evidence use(s) before`;
});

await check("2", `Open ${SOURCE} PDF page ${PAGE} in the reader`, async () => {
  await page.goto(`${base}/c/${CODE}/read/${SOURCE}?v=1&page=${PAGE}&claim=${CLAIM}`);
  await page.waitForSelector(".textLayer span", { timeout: 30000 });
  await page.screenshot({ path: `${out}/acc-2-reader.png` });
  return page.url().replace(base, "");
});

await check("3", "Select a passage with the keyboard (Passages on this page)", async () => {
  await page.getByRole("button", { name: "Passages on this page" }).click();
  const boxes = page.getByRole("group", { name: /Stored text lines/ }).getByRole("checkbox");
  await boxes.first().waitFor({ timeout: 20000 });
  const n = await boxes.count();
  expect(n >= 2, `only ${n} stored line(s) on page ${PAGE}`);
  await boxes.nth(0).focus();
  await page.keyboard.press("Space");
  await boxes.nth(1).focus();
  await page.keyboard.press("Space");
  await page.getByRole("button", { name: /Use lines 1–2/ }).click();
  // The displayed preview adds curly quotes around the selected text.
  state.preview = ((await page.locator(".pdf-reader__selection .preview").getAttribute("title")) ?? "").trim();
  expect(state.preview.length > 10, "no selection preview");
  await page.screenshot({ path: `${out}/acc-3-selected.png` });
  return `"${state.preview.replace(/\s+/g, " ").slice(0, 90)}"`;
});

await check("4", `Link the passage to ${CLAIM}`, async () => {
  await page.locator(".pdf-reader__selection").getByRole("button", { name: "Link to claim" }).click();
  const modal = page.getByRole("dialog", { name: "Link a passage" });
  await modal.getByLabel("Quoted passage (as stored)", { exact: true }).waitFor();
  // The reader preselects the requested claim once it has checked the existing links.
  await modal.getByText(new RegExp(`^${CLAIM} · `)).waitFor();
  await modal.getByLabel("Explanation").fill(linkExplanation);
  await page.screenshot({ path: `${out}/acc-4-link.png` });
  await modal.getByRole("button", { name: "Link passage" }).click();
  await modal.waitFor({ state: "hidden", timeout: 15000 });
  const brief = (await api(`proceedings/${CODE}/claims/${CLAIM}/brief`)).body;
  expect(brief.evidence_uses.length === state.usesBefore + 1, `uses ${state.usesBefore} → ${brief.evidence_uses.length}`);
  const use = brief.evidence_uses.find((u) => u.explanation === linkExplanation);
  expect(use, "new use not in the claim brief");
  expect(use.claim === CLAIM && use.label === SOURCE && use.version === 1 && use.page_start === PAGE && use.page_end === PAGE,
    "the linked passage points to a different claim, source, version or page");
  const words = (text) => text.trim().replace(/\s+/g, " ");
  expect(words(use.quote) === words(state.preview), "the stored quote differs from the selected text");
  state.use = use;
  return `use ${use.id}: ${use.label} p.${use.page_start} "${words(use.quote).slice(0, 60)}"`;
});

await check("5", "Extract the passage to a note and edit it (autosave)", async () => {
  // The selection is still pending after the modal closes; if not, re-select.
  const extract = page.locator(".pdf-reader__selection").getByRole("button", { name: "Extract to note" });
  if (!(await extract.count()) || (await extract.isDisabled())) {
    const group = page.getByRole("group", { name: /Stored text lines/ });
    if (!(await group.count())) await page.getByRole("button", { name: "Passages on this page" }).click();
    const boxes = group.getByRole("checkbox");
    await boxes.nth(0).check(); // idempotent: the panel may remember earlier ticks
    await boxes.nth(1).check();
    await page.getByRole("button", { name: /Use lines 1–2/ }).click();
  }
  // The note opens in its own window beside the document.
  const opened = page.waitForResponse((r) => /\/notes\/\d+$/.test(new URL(r.url()).pathname), { timeout: 20000 });
  await extract.click();
  state.draftId = Number(new URL((await opened).url()).pathname.match(/notes\/(\d+)$/)[1]);
  const editor = page.getByRole("dialog", { name: "Note" }).locator(".ProseMirror");
  await editor.waitFor({ timeout: 20000 });
  await editor.click();
  await page.keyboard.press("ControlOrMeta+End");
  await page.keyboard.type(`\nFollow-up ${TOKEN}: confirm who sent the approval request.`);
  await page.locator('.note-window [role="status"][title^="Saved (rev"]:not([title^="Saved (rev 1,"])').waitFor({ timeout: 20000 });
  await page.screenshot({ path: `${out}/acc-5-note.png` });
  const d = (await api(`proceedings/${CODE}/drafts/${state.draftId}`)).body;
  state.draftTitle = d.title;
  state.draftRev = d.head_revision ?? d.revision?.number;
  const file = await api(`proceedings/${CODE}/drafts/${state.draftId}/revisions/${state.draftRev}/file`);
  const text = (await file.raw.body()).toString("utf8");
  expect(text.includes(TOKEN), "saved revision does not contain the edit");
  await page.getByRole("button", { name: "Close the note" }).click();
  return `note ${state.draftId} "${d.title}", rev ${state.draftRev} saved with the edit`;
});

await check("6", "Search finds the note (⌘K box)", async () => {
  const box = page.getByRole("combobox", { name: /go to a screen/ });
  await box.fill(TOKEN);
  await box.press("Enter");
  await page.waitForURL(new RegExp(`/c/${CODE}/search\\?q=${TOKEN}`));
  await page.waitForSelector(`text=${state.draftTitle}`, { timeout: 20000 });
  expect((await box.inputValue()) === TOKEN, "header box lost the query");
  await page.screenshot({ path: `${out}/acc-6-search-note.png` });
  const r = (await api(`proceedings/${CODE}/search?q=${TOKEN}`)).body;
  const hit = r.results.find((x) => x.kind === "draft");
  expect(hit, "no draft result from the API");
  return `${r.results.length} result(s); note "${hit.title}"`;
});

await check("7", "Search finds the passage (quoted phrase)", async () => {
  const words = state.preview.split(/\s+/).filter((w) => /\w/.test(w)).slice(0, 5).join(" ");
  const q = `"${words}"`;
  await page.goto(`${base}/c/${CODE}/search?q=${encodeURIComponent(q)}`);
  await page.getByRole("region", { name: "Evidence", exact: true }).waitFor({ timeout: 20000 });
  await page.screenshot({ path: `${out}/acc-7-search-passage.png` });
  const r = (await api(`proceedings/${CODE}/search?q=${encodeURIComponent(q)}`)).body;
  const hit = r.results.find((x) => x.kind === "evidence_passage" && x.label === SOURCE && x.page === PAGE);
  expect(hit, `no ${SOURCE} p.${PAGE} passage for ${q}`);
  return `${q} → ${hit.label} p.${hit.page} (${hit.case_label ?? ""}), ${hit.binder_locations.length} binder location(s)`;
});

await check("8", "Binder: C1-D017 forward lookup and reverse lookup of leaf / printed page", async () => {
  await page.goto(`${base}/c/${CODE}/binders`);
  const fieldsToggle = page.getByRole("button", { name: /Find by fields/i });
  await fieldsToggle.waitFor({ timeout: 20000 });
  if ((await fieldsToggle.getAttribute("aria-expanded")) === "false") await fieldsToggle.click();
  await page.locator("#ev-label").waitFor({ state: "visible", timeout: 15000 });
  await page.locator("#ev-label").fill("C1-D017");
  await page.locator("#ev-page").fill("5");
  await page.locator("#ev-page").press("Enter");
  await page.waitForSelector("text=/2 binder location/", { timeout: 15000 });
  await page.locator("#bl-text").fill("vol 2 tab 7 leaf 143");
  await page.locator("#bl-text").press("Enter");
  await page.waitForSelector("text=/binder leaf 143 is EV-0042 v1, PDF page 5/", { timeout: 15000 });
  await page.screenshot({ path: `${out}/acc-8-binder.png`, fullPage: true });
  const printed = (await api(`proceedings/${CODE}/binders/resolve?q=${encodeURIComponent("edition 2 vol 2 tab 7 printed page 5")}`)).body;
  expect(printed.candidates?.length === 1 && printed.candidates[0].label === SOURCE && printed.candidates[0].source_page === 5,
    `printed page lookup: ${printed.message}`);
  const btn = page.getByRole("button", { name: `Open ${SOURCE} PDF page 5` }).first();
  await btn.click();
  await page.waitForURL(new RegExp(`/c/${CODE}/read/${SOURCE}\\?v=1&page=5`));
  // Navigation finishes before the file request. Verify the binder page before restarting the server.
  await page.locator('[data-page-number="5"] .textLayer span').first().waitFor();
  return `C1-D017 p.5 → 2 locations; leaf 143 → EV-0042 PDF p.5; "${printed.message}"; Open page → ${page.url().replace(base, "")}`;
});

if (restart) {
  await check("9", "docker compose restart app worker", async () => {
    const s = Date.now();
    // The legal server stack's compose file (the repository root has none since the monorepo layout).
    const compose = process.env.COMPOSE_FILE ?? path.join(REPO, "apps/legal/server/compose.yaml");
    execSync(`docker compose -f "${compose}" restart app worker`, { cwd: REPO, stdio: "pipe" });
    for (let i = 0; i < 90; i++) {
      const r = await api("health/live").catch(() => ({ status: 0 }));
      if (r.status === 200) return `back after ${((Date.now() - s) / 1000).toFixed(1)} s`;
      await new Promise((r) => setTimeout(r, 1000));
    }
    throw new Error("app did not come back within 90 s");
  });

  await check("10", "After restart: link, note, search and binder lookup are all still there", async () => {
    await page.goto(`${base}/c/${CODE}/claims/${CLAIM}`);
    const brief = (await api(`proceedings/${CODE}/claims/${CLAIM}/brief`)).body;
    const restored = brief.evidence_uses.find((u) => u.id === state.use.id);
    expect(restored && restored.anchor_id === state.use.anchor_id && restored.quote === state.use.quote,
      "linked passage missing or changed after restart");
    await page.goto(`${base}/c/${CODE}/read/${SOURCE}?v=1&page=${PAGE}&anchor=${restored.anchor_id}`);
    await page.locator(`[data-page-number="${PAGE}"] .textLayer span`).first().waitFor();
    await page.goto(`${base}/c/${CODE}/notes/${state.draftId}`);
    await page.waitForSelector(`.ProseMirror:has-text("${TOKEN}")`, { timeout: 20000 });
    await page.screenshot({ path: `${out}/acc-10-note-after-restart.png` });
    const search = (await api(`proceedings/${CODE}/search?q=${TOKEN}`)).body;
    expect(search.results.some((x) => x.kind === "draft"), "note not found by search after restart");
    const rev = (await api(`proceedings/${CODE}/binders/resolve?q=${encodeURIComponent("vol 2 tab 7 leaf 143")}`)).body;
    expect(rev.candidates?.[0]?.label === SOURCE, "binder lookup changed after restart");
    // The worker registers its heartbeat a few seconds after it restarts.
    let health = (await api("health")).body;
    for (let i = 0; i < 30 && !health.checks.worker.ok; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      health = (await api("health")).body;
    }
    expect(health.checks.worker.ok, `worker: ${health.checks.worker.detail}`);
    return `use ${state.use.id}, note ${state.draftId} (contains token), search hit, leaf 143 → ${SOURCE}; worker ${health.checks.worker.detail}`;
  });
}

// Other runs can share the demo case. Remove only this run's link and archive its note with revisions intact.
await check("11", "Remove this run's link and archive its note", async () => {
  const brief = (await api(`proceedings/${CODE}/claims/${CLAIM}/brief`)).body;
  const ours = brief.evidence_uses.filter((u) => u.explanation === linkExplanation);
  for (const u of ours) {
    const r = await api(`proceedings/${CODE}/evidence-uses/${u.id}`, { method: "DELETE" });
    expect(r.status === 204 || r.status === 200, `delete use ${u.id}: HTTP ${r.status}`);
  }
  const after = (await api(`proceedings/${CODE}/claims/${CLAIM}/brief`)).body.evidence_uses;
  expect(!after.some((u) => u.explanation === linkExplanation), "link still present after cleanup");
  let note = "no note made";
  if (state.draftId) {
    const r = await api(`proceedings/${CODE}/drafts/${state.draftId}/archive`, { method: "POST" });
    expect(r.status === 200 && r.body?.archived_at, `archive note ${state.draftId}: HTTP ${r.status}`);
    const listed = (await api(`proceedings/${CODE}/drafts`)).body;
    expect(!listed.some((d) => d.id === state.draftId), "archived note still in the notes list");
    const revs = (await api(`proceedings/${CODE}/drafts/${state.draftId}/revisions`)).body;
    expect(revs.length >= 2, "archived note lost its revisions");
    note = `note ${state.draftId} archived (${revs.length} revisions kept)`;
  }
  return `removed ${ours.length} link(s); ${CLAIM} back to ${after.length} evidence use(s); ${note}`;
});

const result = {
  base,
  ran_at: new Date().toISOString(),
  seconds: Math.round((Date.now() - t0) / 1000),
  token: TOKEN,
  checks,
  console_errors: errors,
};
fs.writeFileSync(path.join(out, "acceptance.json"), JSON.stringify(result, null, 2));
console.log(`\n${checks.filter((c) => c.pass).length}/${checks.length} passed in ${result.seconds}s; console errors: ${errors.length}`);
if (errors.length) console.log(errors.join("\n"));
await browser.close();
process.exit(checks.every((c) => c.pass) ? 0 : 1);
