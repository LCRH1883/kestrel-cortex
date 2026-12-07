// Analysis browser check: analysis exports in a binder edition's hearing pack.
// Creates (API) a private chronology for A12 against C1 "Trial record" edition 1 and another against edition 2; opens
// the first export, follows its hearing-pack note to the Binders desk export dialog; checks the "Analysis exports"
// section lists the edition-1 export (EX id linked to the exports page) and not the edition-2 one, with a one-line note
// counting the others; exports a private pack including it and checks the ZIP has analysis/EX<n>/ entries and the
// request carried analysis_snapshots. With the binder shown as shareable (the edition detail response is rewritten in
// the browser only), the private export is disabled with "Private exports go only into private packs". Refusals
// (400 message, 403 blocked_items) are rendered as warn lines (responses stubbed in the browser). Deletes every export
// it created (also on failure) and nothing else.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-hearing-pack.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
mkdirSync(out, { recursive: true });
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, acceptDownloads: true });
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
const post = async (path, data) =>
  ctx.request.post(`${base}/api/${path}`, { data, headers: { "X-CSRFToken": await csrf() } });
const del = async (path) => ctx.request.delete(`${base}/api/${path}`, { headers: { "X-CSRFToken": await csrf() } });
const A = "proceedings/C1/analysis";
const rowsOf = (d) => (Array.isArray(d) ? d : d?.results ?? []);

async function waitReady(localId, ms = 120000) {
  const t0 = Date.now();
  for (;;) {
    const d = await getJson(`${A}/exports/${localId}`).catch(() => ({}));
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

async function createExport(label, editionId) {
  const r = await post(`${A}/exports`, {
    kind: "chronology",
    audience: "private",
    title: `Hearing pack check ${label}`,
    scope: { kind: "claim", id: "A12" },
    binder_edition_id: editionId,
  });
  const body = await r.json().catch(() => ({}));
  check(`${label}: POST exports → 202`, r.status() === 202, `${r.status()} ${body.local_id ?? JSON.stringify(body)}`);
  if (!body.local_id) throw new Error(`${label}: create failed`);
  created.push(body.local_id);
  const d = await waitReady(body.local_id);
  check(`${label}: ${body.local_id} ready`, d.status === "ready", `${d.status} ${d.error ?? ""}`);
  return d;
}

const dialog = page.getByRole("dialog", { name: /Export hearing pack/ });
const section = dialog.locator("section.u4-pack-analysis");

try {
  const ex1 = await createExport("edition 1 export", ed1.id);
  const ex2 = await createExport("edition 2 export", ed2.id);
  const othersReady = rowsOf(await getJson(`${A}/exports`)).filter((e) => e.status === "ready" && e.binder_edition?.id !== ed1.id).length;

  // 1. The export's hearing-pack note links to the edition's export dialog.
  await page.goto(`${base}/c/C1/analysis/exports?sel=${ex1.local_id}`);
  const pane = page.locator(`.ex-pane[data-export="${ex1.local_id}"]`);
  await pane.waitFor({ timeout: 30000 });
  const packLink = pane.locator(".ex-pack a.ref-link", { hasText: "Trial record, edition 1" });
  await packLink.waitFor({ timeout: 20000 });
  check("hearing pack note: edition is a RefLink", (await packLink.getAttribute("href"))?.includes(`/binders?edition=${ed1.id}&export=1`), await packLink.getAttribute("href"));
  await page.screenshot({ path: `${out}/hp-1-export-pane.png` });
  await packLink.click();
  await page.waitForURL(/\/binders\?/, { timeout: 15000 });
  await dialog.waitFor({ timeout: 20000 });
  check("link opens the export dialog of edition 1", (await dialog.getByText(`edition ${ed1.number}`, { exact: false }).count()) > 0);

  // 2. The section lists this edition's export, not the other edition's.
  const row1 = section.locator(`li[data-export="${ex1.local_id}"]`);
  await row1.waitFor({ timeout: 20000 });
  check("section titled Analysis exports", (await section.getByRole("heading", { name: /Analysis exports/ }).count()) === 1);
  const href = await row1.locator("a.ref-link").getAttribute("href");
  check("EX id links to the exports page selection", href === `/c/C1/analysis/exports?sel=${ex1.local_id}`, href);
  check("row shows title, kind and audience in words", /Hearing pack check edition 1 export/.test(await row1.innerText()) && /Chronology/.test(await row1.innerText()) && /Private work product/.test(await row1.innerText()), await row1.innerText());
  check("edition 2 export not listed", (await section.locator(`li[data-export="${ex2.local_id}"]`).count()) === 0);
  const note = section.locator("[data-testid='pack-other-editions']");
  const noteText = await note.innerText().catch(() => "");
  check("one-line note counts the other exports", noteText.startsWith(`${othersReady} other ready export`), noteText);
  check("no cards", (await page.locator(".ant-card").count()) === 0);
  const cb = row1.getByRole("checkbox");
  check("checkbox enabled for a private pack", await cb.isEnabled());
  await cb.check();
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${out}/hp-2-dialog-private.png` });

  // 3. Refusals render in words (stubbed responses; the real server rules are covered by server tests).
  const exportPath = `/api/proceedings/C1/binder-editions/${ed1.id}/export`;
  await page.route(`**${exportPath}`, (route) =>
    route.fulfill({
      status: 403,
      contentType: "application/json",
      body: JSON.stringify({
        detail: "Export blocked by policy: EV-0042 v1 (not_shareable).",
        blocked_items: [{ label: "EV-0042", version: 1, reason_code: "not_shareable", reason: "Not cleared for sharing", flags: [], analysis_export: ex1.local_id }],
      }),
    }),
  );
  await dialog.getByRole("button", { name: /Download ZIP/ }).click();
  const problem = dialog.locator(".u4-pack-problem");
  await problem.waitFor({ timeout: 10000 });
  const pText = await problem.innerText();
  check("403: blocked item in words with the citing export", /EV-0042 v1, cited by analysis export EX\d+: Not cleared for sharing/.test(pText), pText);
  check("403: warn mark shaped", (await problem.locator(".warn-line .dot.m-warn").count()) >= 2);
  check("403: evidence and export are RefLinks", (await problem.locator("a.ref-link").count()) === 2);
  await page.screenshot({ path: `${out}/hp-3-refused-403.png` });
  await page.unroute(`**${exportPath}`);
  await page.route(`**${exportPath}`, (route) =>
    route.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ detail: `Analysis export ${ex1.local_id} is not ready yet.` }) }),
  );
  await dialog.getByRole("button", { name: /Download ZIP/ }).click();
  await problem.filter({ hasText: "is not ready yet" }).waitFor({ timeout: 10000 });
  check("400: message shown as a warn line", (await problem.locator(".warn-line .dot.m-warn").count()) === 1);
  await page.unroute(`**${exportPath}`);

  // 4. A real private pack including the export.
  const [req, download] = await Promise.all([
    page.waitForRequest((r) => r.url().endsWith(exportPath) && r.method() === "POST"),
    page.waitForEvent("download", { timeout: 120000 }),
    dialog.getByRole("button", { name: /Download ZIP/ }).click(),
  ]);
  const sent = JSON.parse(req.postData() ?? "{}");
  check("request carries analysis_snapshots", JSON.stringify(sent.analysis_snapshots) === JSON.stringify([ex1.local_id]) && sent.audience === "private", JSON.stringify(sent));
  const zipDir = `${out}/hp-download`;
  mkdirSync(zipDir, { recursive: true });
  const zipPath = `${zipDir}/${download.suggestedFilename()}`;
  await download.saveAs(zipPath);
  const listing = execFileSync("unzip", ["-l", zipPath], { encoding: "utf8" });
  const entries = listing.split("\n").filter((l) => l.includes(`analysis/${ex1.local_id}/`));
  check(`ZIP has analysis/${ex1.local_id}/ entries`, entries.length > 0, `${entries.length} entries`);
  check("ZIP has no other analysis exports", !listing.split("\n").some((l) => /analysis\/EX\d+\//.test(l) && !l.includes(`analysis/${ex1.local_id}/`)));
  await dialog.waitFor({ state: "hidden", timeout: 10000 });
  check("dialog closes after download and ?export is dropped", !new URL(page.url()).searchParams.has("export"), page.url());
  await page.screenshot({ path: `${out}/hp-4-after-download.png` });

  // 5. Shareable pack: the private export is disabled with its reason. The binder is private in the fixture, so the
  // edition detail is rewritten in the browser to show a shareable binder (no request is sent).
  await page.route(`**/api/proceedings/C1/binder-editions/${ed1.id}`, async (route) => {
    const res = await route.fetch();
    const json = await res.json();
    json.binder = { ...json.binder, audience: "shareable", audience_label: "Shareable court edition" };
    await route.fulfill({ response: res, json });
  });
  await page.goto(`${base}/c/C1/binders?edition=${ed1.id}&export=1`);
  await dialog.waitFor({ timeout: 20000 });
  await dialog.getByRole("radio", { name: /Shareable court edition/ }).check();
  await row1.waitFor({ timeout: 20000 });
  const cb2 = row1.getByRole("checkbox");
  check("shareable: private export disabled", await cb2.isDisabled());
  check("shareable: reason visible", await row1.getByText("Private exports go only into private packs").isVisible());
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${out}/hp-5-dialog-shareable.png` });
  await page.unroute(`**/api/proceedings/C1/binder-editions/${ed1.id}`);
} catch (e) {
  check("run completed", false, String(e?.message ?? e));
  await page.screenshot({ path: `${out}/hp-error.png` }).catch(() => {});
} finally {
  for (const id of created) {
    let r = await del(`${A}/exports/${id}`);
    for (let i = 0; i < 5 && r.status() >= 500; i++) {
      await new Promise((ok) => setTimeout(ok, 3000));
      r = await del(`${A}/exports/${id}`);
    }
    check(`cleanup: deleted ${id}`, r.status() === 204, String(r.status()));
  }
  const after = rowsOf(await getJson(`${A}/exports`).catch(() => [])).map((e) => e.local_id);
  check("only pre-existing exports remain", after.every((id) => existing.has(id)), after.join(" "));
  const relevant = errors.filter((e) => !/favicon|DevTools|status of 40[03]/.test(e));
  check("no console errors", relevant.length === 0, relevant.slice(0, 5).join(" | "));
  await browser.close();
  log(failures ? `${failures} check(s) failed` : "All checks passed");
  process.exit(failures ? 1 : 0);
}
