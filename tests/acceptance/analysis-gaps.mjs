// Analysis browser check: the gaps page, gap tasks, review impact and source origins (fixtures "Unsupported proposition / absent authority" and "Duplicate native email/attachment
// occurrence"). Opens the C1 gaps page, checks the unsupported jointly required premise and the absent authority are
// listed as neutral workflow prompts, creates a task from one gap, records another as not pursued (refused without a
// rationale, in the form and by the API), opens Review impact for the premise (dependent steps listed, "nothing is
// changed"), checks the origin groups (SO1 reviewed and counted once, SO2 proposed and not merged), the Tasks page
// "Analysis gaps" filter, and the matrix origins count. Deletes the tasks it created (also on failure).
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-gaps.mjs <screenshot-dir>      # CHROMIUM_PATH optional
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
const post = async (path, data) => ctx.request.post(`${base}/api/${path}`, { data, headers: { "X-CSRFToken": await csrf() } });
const del = async (path) => ctx.request.delete(`${base}/api/${path}`, { headers: { "X-CSRFToken": await csrf() } });
const A = "proceedings/C1/analysis";
const T = "proceedings/C1/tasks";
const row = (key) => page.locator(`tr[data-key="${key}"]`);
const rightPanel = () => page.getByRole("tabpanel").filter({ visible: true }).last();

// Fixtures, looked up at run time.
const all = await getJson(`${A}/gaps?state=all`);
const rows = all.rows ?? [];
const premise = rows.find((r) => r.type === "unsupported_premise");
check("fixture: an unsupported jointly required premise is a gap", !!premise, premise?.key);
const authority = rows.filter((r) => r.type === "missing_authority");
check("fixture: an element without authority is a gap", authority.length > 0, authority.map((r) => r.key).join(" "));
check("fixture: an open gap task and a not-pursued one exist", rows.some((r) => r.task && r.task.status !== "not_pursued") && rows.some((r) => r.task?.status === "not_pursued"));
// Two untasked gaps to work on: prefer authority gaps, then anything else.
const free = [...authority, ...rows.filter((r) => r.type !== "missing_authority" && r.type !== "unsupported_premise")].filter((r) => !r.task);
const [gapA, gapB] = free;
check("fixture: two gaps without a task", !!gapA && !!gapB, `${gapA?.key} ${gapB?.key}`);
if (!premise || !gapA || !gapB) {
  await browser.close();
  process.exit(1);
}
const before = new Set(((await getJson(`${T}?status=all&analysis=1`)).results ?? []).map((t) => t.id));
const allBefore = new Set(((await getJson(`${T}?status=all`)).results ?? []).map((t) => t.id));

try {
  // 1. The gaps page lists the premise and the absent authority as neutral prompts.
  // With a state in the address the page does not go back to the filters used last.
  await page.goto(`${base}/c/C1/analysis/gaps?state=open`);
  await row(premise.key).waitFor({ timeout: 30000 });
  // The row carries the short sentence; its details carry the server's whole wording.
  await row(premise.key).click();
  await page.locator(".gp-message").waitFor();
  const premiseText = await page.locator(".gp-pane").first().innerText();
  check("premise gap worded as a coverage gap, not a finding", /coverage gap, not proof it is false/i.test(premiseText), premiseText.split("\n")[1]);
  check("absent authority listed", (await row(authority[0].key).count()) === 1);
  check("no cards", (await page.locator(".ant-card").count()) === 0);
  const body = await page.locator(".an-centre").innerText();
  check("no adverse wording in the table", !/\b(fails|failed|false\b(?!,)|weak|disproved|proved)\b/i.test(body.replace(/not proof it is false/gi, "")));
  await page.getByRole("button", { name: "Add filter" }).click();
  check("gap types can be filtered", (await page.getByText(/No authority recorded/).count()) > 0);
  await page.keyboard.press("Escape");
  await page.screenshot({ path: `${out}/gaps-1-gaps.png` });

  // Keyboard: focus the first row and Enter selects it.
  await page.locator("tbody tr").first().focus();
  await page.keyboard.press("Enter");
  await page.locator("tbody tr.mp-sel").first().waitFor({ timeout: 5000 }).catch(() => {});
  check("Enter selects a row", (await page.locator("tbody tr.mp-sel").count()) === 1);

  // 2. Create a task from gap A.
  await row(gapA.key).click();
  await page.getByRole("tab", { name: "Gap", exact: true }).click();
  await page.getByRole("button", { name: "Create task" }).last().click();
  await row(gapA.key).getByText("To do", { exact: true }).waitFor({ timeout: 15000 });
  check("gap A now shows its task status in words", /To do/.test(await row(gapA.key).innerText()));
  await page.getByRole("link", { name: "Open in Tasks" }).waitFor({ timeout: 10000 });
  await page.screenshot({ path: `${out}/gaps-2-task-created.png` });

  // 3. Record gap B as not pursued: refused without a rationale (form and API), accepted with one.
  await row(gapB.key).click();
  await page.locator(".gp-form").getByRole("radio", { name: "Not pursued" }).click();
  await page.getByRole("button", { name: "Record as not pursued" }).click();
  const refusal = page.getByRole("alert").filter({ hasText: "Give a rationale" });
  check("form refuses not pursued without a rationale", await refusal.isVisible());
  const api400 = await post(`${A}/gaps/tasks`, { key: gapB.key, status: "not_pursued" });
  check("API refuses not pursued without a rationale", api400.status() === 400, String(api400.status()));
  if (api400.ok()) await del(`${T}/${(await api400.json()).id}`);
  await page.getByLabel("Rationale (required)").fill("Acceptance run: covered elsewhere; no further search planned.");
  await page.getByRole("button", { name: "Record as not pursued" }).click();
  await row(gapB.key).waitFor({ state: "detached", timeout: 15000 });
  check("not-pursued gap leaves the open list", (await row(gapB.key).count()) === 0);
  await page.getByRole("tab", { name: /^Not pursued/ }).click();
  await row(gapB.key).waitFor({ timeout: 15000 });
  const bText = await row(gapB.key).innerText();
  check("not-pursued gap shows its status and rationale", /Not pursued/.test(bText) && /covered elsewhere/.test(bText));
  await page.screenshot({ path: `${out}/gaps-3-not-pursued.png` });

  // 4. Review impact for the premise.
  await page.getByRole("tab", { name: /^Open/ }).click();
  await row(premise.key).click();
  await page.getByRole("tab", { name: "Review impact" }).click();
  const impactPanel = page.locator(".gp-impact");
  await impactPanel.waitFor({ timeout: 15000 });
  const impactText = await impactPanel.innerText();
  check("review impact says nothing is changed", /nothing is changed/i.test(impactText));
  check("review impact lists a dependent step", /\bI\d+\b/.test(impactText) && /jointly required/i.test(impactText), impactText.split("\n").slice(0, 4).join(" | "));
  await page.screenshot({ path: `${out}/gaps-4-impact.png` });

  // 5. Source origins: SO1 reviewed and counted once, SO2 proposed and not merged.
  await page.getByRole("tab", { name: "Source origins" }).click();
  const so1 = page.locator('[data-origin="SO1"]');
  await so1.waitFor({ timeout: 15000 });
  const so1Text = await so1.innerText();
  check("SO1 reviewed as one origin, counted once", /Reviewed: one origin/.test(so1Text) && /counted as 1 origin/.test(so1Text), so1Text.split("\n").slice(0, 2).join(" | "));
  const so2Text = await page.locator('[data-origin="SO2"]').innerText().catch(() => "");
  check("SO2 proposed, not merged", /Proposed|not reviewed/i.test(so2Text) && !/counted as 1 origin/.test(so2Text), so2Text.split("\n").slice(0, 2).join(" | "));
  const so2Candidate = await page.locator(".gp-block[data-candidate]", { hasText: "in SO2" }).count();
  check("SO2 shown as a candidate still to review", so2Candidate > 0);
  const origins = await getJson(`${A}/source-origins`);
  check("a candidate to review is listed", (origins.candidates ?? []).some((c) => !c.counted_once), (origins.candidates ?? []).map((c) => `${c.key}:${c.reason}${c.group ? `→${c.group}` : ""}`).join(" "));
  await page.screenshot({ path: `${out}/gaps-5-origins.png` });

  // 6. Tasks page, "Analysis gaps" filter.
  const createdA = (await getJson(`${A}/gaps?state=all`)).rows.find((r) => r.key === gapA.key)?.task;
  await page.goto(`${base}/c/C1/tasks?analysis=1`);
  await page.getByText(createdA?.title ?? "@@none@@").first().waitFor({ timeout: 15000 });
  const listText = await page.locator(".task-list").innerText();
  check("tasks page lists the gap task with its gap type", listText.includes(gapA.type_label), gapA.type_label);
  const ordinary = await getJson(`${T}?status=all&analysis=1`);
  check("analysis filter returns gap tasks only", (ordinary.results ?? []).every((t) => !!t.gap_type));
  await page.goto(`${base}/c/C1/tasks?analysis=1&id=${(await getJson(`${A}/gaps?state=all`)).rows.find((r) => r.key === gapB.key)?.task?.id}`);
  await page.getByText("Rationale", { exact: true }).waitFor({ timeout: 15000 });
  check("a not-pursued task shows Not pursued and its rationale", (await page.getByText(/covered elsewhere/).count()) > 0);
  await page.screenshot({ path: `${out}/gaps-6-tasks.png` });

  // 7. Matrix: copies and origins counted separately.
  await page.goto(`${base}/c/C1/analysis/matrix?claim=A12`);
  await page.locator(".an-count").first().waitFor({ timeout: 30000 });
  const countTexts = await page.locator(".an-count").allInnerTexts();
  check("matrix shows origins next to uses", countTexts.some((t) => / origins?\b/.test(t)), countTexts.slice(0, 3).join(" | "));
  await page.screenshot({ path: `${out}/gaps-7-matrix.png` });
} catch (e) {
  check("run without exceptions", false, e.message.split("\n")[0]);
  await page.screenshot({ path: `${out}/gaps-error.png` }).catch(() => {});
} finally {
  // Clean up: delete every task this run created.
  // Only tasks for the two gaps this run worked on (never anything another session may have added meanwhile).
  const mine = new Set([gapA.key, gapB.key]);
  const now = ((await getJson(`${T}?status=all`)).results ?? []).filter((t) => !allBefore.has(t.id) && mine.has(t.gap_key));
  for (const t of now) await del(`${T}/${t.id}`);
  const after = new Set(((await getJson(`${T}?status=all&analysis=1`)).results ?? []).map((t) => t.id));
  check("cleanup: gap tasks as before", after.size === before.size && [...after].every((id) => before.has(id)), `deleted ${now.length}`);
}

const relevant = errors.filter((e) => !/favicon|ResizeObserver/.test(e));
check("no console errors", relevant.length === 0, relevant.slice(0, 3).join(" | "));
await browser.close();
log(failures ? `${failures} check(s) failed` : "All checks passed");
process.exit(failures ? 1 : 0);
