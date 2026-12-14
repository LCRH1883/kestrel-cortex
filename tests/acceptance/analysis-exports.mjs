// Analysis browser check: "Prepare presentation" exports.
// Opens the exports page from the analysis toolbar with allegation A12, prepares a private chronology with C1 binder
// edition 1 (EV-0042 p.5 at vol 2 · tab 7 · leaf 143), another with edition 2 (leaf 157) and checks the first still
// says 143; prepares a shareable relationship export of the whole case (compared with C2) and checks the app-only omission
// note while the downloaded snapshot.json carries no trace of the restricted EV-0901 bridge and no "omitted" /
// "redacted" wording; checks shareable key events is disabled with a reason. Deletes every export it created (also on
// failure) and nothing else.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-exports.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await ctx.newPage();
const errors = [];
page.on("console", (m) => { if (m.type() === "error") errors.push(`${m.text()} ${m.location()?.url ?? ""}`); });
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
const log = (...a) => console.log(...a);
let failures = 0;
const check = (name, ok, extra = "") => {
  log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? ` — ${extra}` : ""}`);
  if (!ok) failures++;
};

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/c\//, { timeout: 30000 });

const csrf = async () => (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
const getJson = async (path) => (await ctx.request.get(`${base}/api/${path}`)).json();
const del = async (path) => ctx.request.delete(`${base}/api/${path}`, { headers: { "X-CSRFToken": await csrf() } });
const A = "proceedings/C1/analysis";
const rowsOf = (d) => (Array.isArray(d) ? d : d?.results ?? []);

/** Pick an option in an antd Select by its label, typing to filter. */
async function pick(scope, label, text) {
  const input = scope.getByLabel(label, { exact: true });
  await input.click();
  await input.fill(text).catch(() => {});
  const opt = page.locator(".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option", { hasText: text }).first();
  await opt.waitFor({ timeout: 10000 });
  await opt.click();
}

/** Wait (API) until the export is ready or failed. */
async function waitReady(localId, ms = 120000) {
  const t0 = Date.now();
  for (;;) {
    const d = await getJson(`${A}/exports/${localId}`).catch(() => ({})); // tolerate a reload (502) mid-poll
    if (d.status === "ready" || d.status === "failed") return d;
    if (Date.now() - t0 > ms) return d;
    await page.waitForTimeout(1500);
  }
}

// Fixtures.
const binders = await getJson("proceedings/C1/binders");
const trial = binders.find((b) => b.title === "Trial record");
const ed1 = trial?.editions.find((e) => e.number === 1);
const ed2 = trial?.editions.find((e) => e.number === 2);
check("fixture: Trial record editions 1 and 2 are frozen", !!(ed1?.frozen && ed2?.frozen));
const before = await ctx.request.get(`${base}/api/${A}/exports`);
check("exports API answers", before.status() === 200, String(before.status()));
if (before.status() !== 200 || !ed1 || !ed2) {
  await browser.close();
  process.exit(1);
}
const existing = new Set(rowsOf(await before.json()).map((e) => e.local_id));
const created = [];

const form = page.getByRole("form", { name: "Prepare a presentation" });

async function prepare(label) {
  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/exports`) && r.request().method() === "POST"),
    form.getByRole("button", { name: "Prepare" }).click(),
  ]);
  const body = await resp.json().catch(() => ({}));
  check(`${label}: POST exports → 202`, resp.status() === 202, `${resp.status()} ${body.local_id ?? JSON.stringify(body)}`);
  if (!body.local_id) throw new Error(`${label}: create failed`);
  created.push(body.local_id);
  const d = await waitReady(body.local_id);
  check(`${label}: ${body.local_id} ready`, d.status === "ready", `${d.status} ${d.error ?? ""}`);
  // The details pane shows the selected export (the URL selects it after Prepare).
  await page.locator(`.ex-pane[data-export="${body.local_id}"]`).waitFor({ timeout: 20000 });
  await page.locator(`.ex-pane[data-export="${body.local_id}"] .ex-status`).filter({ hasText: d.status_label }).waitFor({ timeout: 20000 });
  return d;
}

/** The source index row for EV-0042 p.5 in the details pane. */
const ev42p5 = () => page.locator(".ex-sources tbody tr[data-evidence='EV-0042']").filter({ hasText: /p\. 5\b|pp\. 5–/ });

try {
  // 1. From the timeline with A12, the tab bar's Prepare presentation link carries the allegation.
  await page.goto(`${base}/c/C1/analysis/timeline?claim=A12`);
  const present = page.getByRole("navigation", { name: "Analysis views" }).getByRole("link", { name: /Prepare presentation/ });
  await present.waitFor({ timeout: 30000 });
  await present.click();
  await page.waitForURL(/\/analysis\/exports\?/, { timeout: 15000 });
  check("Prepare presentation keeps the allegation", new URL(page.url()).searchParams.get("claim") === "A12", page.url());
  await form.waitFor({ timeout: 20000 });
  check("Prepare presentation marked as the current page", (await page.locator('a.an-tabbar-present[aria-current="page"]').count()) === 1);
  check("no cards", (await page.locator(".ant-card").count()) === 0);
  check("audience explains what shareable leaves out", (await form.getByText(/Leaves out anything resting on a source not cleared/).count()) === 1);

  // 2. Shareable key events is disabled with a reason.
  await form.getByRole("radio", { name: /Shareable court edition/ }).check();
  const keRadio = form.getByRole("radio", { name: /Key events/ });
  check("shareable: key events disabled", await keRadio.isDisabled());
  check("shareable: reason shown", (await form.getByRole("radio", { name: /Key events.*Private only/ }).count()) === 1);
  check("shareable: worksheet disabled", await form.getByRole("radio", { name: /Argument worksheet/ }).isDisabled());
  check("shareable selected", await form.getByRole("radio", { name: /Shareable court edition/ }).isChecked());
  await page.waitForTimeout(400); // let the radio transition finish before the screenshot
  await page.screenshot({ path: `${out}/exports-1-form-shareable.png` });
  await form.getByRole("radio", { name: /Private work product/ }).check();

  // 3. Private chronology for A12 with edition 1.
  check("scope prefilled with A12", (await form.locator(".ant-select").filter({ hasText: "A12" }).count()) > 0);
  await pick(form, "Frozen binder edition", "Trial record, edition 1");
  const first = await prepare("chronology ed.1");
  await ev42p5().first().waitFor({ timeout: 20000 });
  const paper1 = await ev42p5().first().locator(".ex-paper").innerText();
  check("edition 1: EV-0042 p.5 at vol 2 · tab 7 · leaf 143", paper1.includes("vol 2 · tab 7 · leaf 143"), paper1);
  check("chronology rows shown", (await page.locator(".ex-pane table[aria-label='Chronology rows'] tbody tr").count()) > 0);
  check("files listed with download links", (await page.locator(".ex-files a[href]").count()) >= 1, String(first.files.length));
  const kinds = ["pdf", "html", "json", "zip"].filter((x) => !first.files.some((f) => f.name.endsWith(`.${x}`)));
  check("PDF, HTML, JSON and ZIP files present", kinds.length === 0, first.files.map((f) => f.name).join(" "));
  for (const f of first.files) {
    const r = await ctx.request.get(new URL(f.href, base).toString());
    const body = await r.body();
    const cd = r.headers()["content-disposition"] ?? "";
    check(`download ${f.name}: size and name`, r.status() === 200 && body.length === f.size && cd.includes(first.local_id), `${r.status()} ${body.length}/${f.size} ${cd}`);
  }
  check("hearing pack hint names the edition", (await page.locator(".ex-pack").filter({ hasText: "Trial record, edition 1" }).count()) === 1);
  await page.screenshot({ path: `${out}/exports-2-chronology-ed1.png` });
  await page.locator(".ex-sources").scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${out}/exports-2b-source-index-ed1.png` });

  // 4. Same with edition 2: leaf 157, and the first export still says 143.
  await pick(form, "Frozen binder edition", "Trial record, edition 2");
  const second = await prepare("chronology ed.2");
  await ev42p5().first().waitFor({ timeout: 20000 });
  const paper2 = await ev42p5().first().locator(".ex-paper").innerText();
  check("edition 2: EV-0042 p.5 at leaf 157", paper2.includes("vol 2 · tab 7 · leaf 157"), paper2);
  await page.locator(`.ex-list-table tr[data-key="${first.local_id}"]`).click();
  await page.locator(`.ex-pane[data-export="${first.local_id}"]`).waitFor({ timeout: 15000 });
  await ev42p5().first().waitFor({ timeout: 20000 });
  const paper1b = await ev42p5().first().locator(".ex-paper").innerText();
  check(`${first.local_id} still says leaf 143`, paper1b.includes("leaf 143") && !paper1b.includes("157"), paper1b);
  // Keyboard: rows take focus and Enter selects.
  await page.locator(`.ex-list-table tr[data-key="${first.local_id}"]`).focus();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Enter");
  await page.locator(`.ex-pane[data-export="${second.local_id}"]`).waitFor({ timeout: 15000 });
  check("keyboard: ArrowUp + Enter selects the newer export", true);
  await page.screenshot({ path: `${out}/exports-3-chronology-ed2.png` });

  // 5. Shareable relationship export of the whole case (INC-C and the restricted bridge included), compared with C2.
  await page.goto(`${base}/c/C1/analysis/exports?kind=relationship&compare=C2`);
  await form.waitFor({ timeout: 20000 });
  await form.getByRole("radio", { name: /Shareable court edition/ }).check();
  const third = await prepare("shareable relationship");
  check("shareable: audience label", /shareable/i.test(third.audience_label), third.audience_label);
  const note = page.locator("[data-testid='omitted-note']");
  if (third.omitted_count > 0) {
    check("app-only omission note shown", (await note.count()) === 1 && /not cleared for this audience were left out|was left out/.test(await note.innerText()), await note.innerText().catch(() => ""));
  } else {
    check("app-only omission note shown (omitted_count > 0 expected)", false, `omitted_count=${third.omitted_count}`);
  }
  const json = third.files.find((f) => f.name === "snapshot.json");
  check("snapshot.json listed", !!json);
  if (json) {
    const res = await ctx.request.get(new URL(json.href, base).toString());
    const text = await res.text();
    check("snapshot.json downloads", res.status() === 200, `${res.status()} ${text.length} bytes`);
    const cd = res.headers()["content-disposition"] ?? "";
    check("served as an attachment", /attachment/i.test(cd), cd);
    for (const marker of ["EV-0901", "Council minutes", "council minutes", "council discussed", "envelope consultant"]) {
      check(`snapshot.json has no "${marker}"`, !text.includes(marker));
    }
    check('snapshot.json has no "omitted"/"redacted"', !/omitted|redacted/i.test(text));
  }
  await page.screenshot({ path: `${out}/exports-4-shareable-relationship.png` });
  await page.locator(".ex-pane table[aria-label='Register']").scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${out}/exports-4b-register.png` });

  // 6. Delete one through the UI (confirm), the rest below.
  await page.locator(`.ex-pane[data-export="${third.local_id}"]`).getByRole("button", { name: "Delete export" }).click();
  const [delResp] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/exports/${third.local_id}`) && r.request().method() === "DELETE"),
    page.locator(".ant-popconfirm").getByRole("button", { name: "Delete" }).click(),
  ]);
  check("delete through the UI → 204", delResp.status() === 204, String(delResp.status()));
  if (delResp.status() === 204) created.splice(created.indexOf(third.local_id), 1);
  await page.locator(`.ex-list-table tr[data-key="${third.local_id}"]`).waitFor({ state: "detached", timeout: 15000 });
  check("deleted export gone from the table", true);
} catch (e) {
  check("run completed", false, String(e?.message ?? e));
  await page.screenshot({ path: `${out}/exports-error.png` }).catch(() => {});
} finally {
  for (const id of created) {
    let r = await del(`${A}/exports/${id}`);
    for (let i = 0; i < 5 && r.status() >= 500; i++) {
      await new Promise((ok) => setTimeout(ok, 3000)); // the dev server may be reloading
      r = await del(`${A}/exports/${id}`);
    }
    check(`cleanup: deleted ${id}`, r.status() === 204, String(r.status()));
  }
  const after = rowsOf(await getJson(`${A}/exports`).catch(() => [])).map((e) => e.local_id);
  check("only pre-existing exports remain", after.every((id) => existing.has(id)), after.join(" "));
  const relevant = errors.filter((e) => !/favicon|DevTools/.test(e));
  check("no console errors", relevant.length === 0, relevant.slice(0, 5).join(" | "));
  await browser.close();
  log(failures ? `${failures} check(s) failed` : "All checks passed");
  process.exit(failures ? 1 : 0);
}
