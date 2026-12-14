// Fingerprint an instance and open evidence, drafts and binder editions in the UI.
// node restore-check.mjs <base-url> <out-dir> <tag>   (writes <tag>-fingerprint.json; diff two instances)
//
// Setup (once, outside the repo; Playwright is not a project dependency):
//   mkdir -p /tmp/caseorg-acc && cd /tmp/caseorg-acc && npm init -y && npm i playwright && npx playwright install chromium
//   cp "<repo>/tests/acceptance/"*.mjs /tmp/caseorg-acc/
// Run (stack up, seed_demo loaded):
//   set -a; . "<repo>/.env"; set +a          # DEMO_USERNAME / DEMO_PASSWORD; nothing is printed
//   REPO_DIR="<repo>" node /tmp/caseorg-acc/restore-check.mjs http://127.0.0.1:5199 ./out restored
import crypto from "node:crypto";
import fs from "node:fs";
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
    const r = await ctx.request.fetch(`${base}/api/${path}`, { method, headers, data: init.body });
    let body = null;
    try { body = await r.json(); } catch { body = null; }
    return { status: r.status(), body, raw: r };
  };
  return { browser, ctx, page, errors, api };
}

const [base, out, tag] = process.argv.slice(2);
const { browser, page, errors, api } = await launch(base);
const sha = (buf) => crypto.createHash("sha256").update(buf).digest("hex");
const fp = { evidence: {}, files: {}, drafts: {}, editions: {}, lookups: {} };

for (const code of ["C1", "C2", "C3"]) {
  const r = await api(`proceedings/${code}/evidence`);
  fp.evidence[code] = r.body.map((x) => x.label).sort();
}
for (const label of ["EV-0042", "EV-0043"]) {
  const d = (await api(`proceedings/C1/evidence/${label}`)).body;
  const r = await api(`proceedings/C1/evidence/${label}/versions/1/file`);
  const bytes = await r.raw.body();
  fp.files[label] = { status: r.status, recorded: d.versions[0].sha256, actual: sha(bytes), match: d.versions[0].sha256 === sha(bytes) };
}
// Archived notes are hidden from the plain list but are still records to fingerprint.
const drafts = [...(await api("proceedings/C1/drafts")).body, ...(await api("proceedings/C1/drafts?archived=1")).body];
for (const dr of drafts) {
  const head = dr.head_revision;
  const revs = [];
  for (let n = 1; n <= head; n++) {
    const r = await api(`proceedings/C1/drafts/${dr.id}/revisions/${n}/file`);
    revs.push(r.status === 200 ? sha(await r.raw.body()).slice(0, 16) : `HTTP ${r.status}`);
  }
  fp.drafts[`${dr.id} ${dr.title}`] = revs;
}
for (const b of (await api("proceedings/C1/binders")).body) {
  for (const e of b.editions) {
    const m = await api(`proceedings/C1/binder-editions/${e.id}/manifest`);
    fp.editions[`${b.title} ed ${e.number}`] = { status: e.status, recorded: e.manifest_sha256, manifest_status: m.status, manifest_sha256: m.body?.manifest_sha256 };
  }
}
for (const [code, q] of [["C1", "edition 1 vol 2 tab 7 leaf 143"], ["C1", "edition 2 vol 2 tab 7 leaf 157"], ["C2", "tab 12 leaf 88"], ["C1", "C1-D017"]]) {
  const r = await api(`proceedings/${code}/binders/resolve?q=${encodeURIComponent(q)}`);
  fp.lookups[`${code}: ${q}`] = r.body?.message ?? `${r.body?.kind} ${r.body?.candidates?.length} candidate(s)`;
}

// UI: evidence list, reader at the binder page, a draft, the binder desk lookup.
await page.goto(`${base}/c/C1/evidence`);
await page.waitForSelector("text=EV-0042");
await page.screenshot({ path: `${out}/${tag}-evidence.png` });
await page.goto(`${base}/c/C1/read/EV-0042?v=1&page=5`);
await page.waitForSelector(".textLayer span", { timeout: 30000 });
await page.waitForTimeout(800);
await page.screenshot({ path: `${out}/${tag}-reader.png` });
const firstDraft = Object.keys(fp.drafts)[0]?.split(" ")[0];
if (firstDraft) {
  await page.goto(`${base}/c/C1/drafts/${firstDraft}`);
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `${out}/${tag}-draft.png` });
}
await page.goto(`${base}/c/C1/binders`);
await page.waitForSelector("text=Find by paper location");
await page.locator("#bl-text").fill("vol 2 tab 7 leaf 143");
await page.locator("#bl-text").press("Enter");
await page.waitForSelector("text=/binder leaf 143 is EV-0042 v1, PDF page 5/", { timeout: 15000 });
await page.screenshot({ path: `${out}/${tag}-binders.png`, fullPage: true });

fs.writeFileSync(`${out}/${tag}-fingerprint.json`, JSON.stringify(fp, null, 2));
console.log(JSON.stringify(fp, null, 2));
console.log("errors:", errors.length ? errors.join("\n") : "none");
await browser.close();
