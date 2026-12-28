// Analysis browser check — key events and the overview.
// C1 fixture "High-degree generic event and low-degree material event": sorted by degree the generic event is first
// while the material event shows "High priority" with few connections; sorting by priority puts it first; each
// indicator has its own column and none is labelled as strength or importance; the table is keyboard selectable;
// setting a priority (a rationale is required for "Not material") and clearing it works and changes no indicator;
// overview rows open filtered views. The only record this script writes is a priority review on an event that had
// none; it is cleared in the browser and, if anything fails, deleted at the end.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-key-events.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 950 } });
const page = await ctx.newPage();
const errors = [];
page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
const log = (...a) => console.log(...a);
let failures = 0;
const check = (name, ok, extra = "") => {
  log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? ` — ${extra}` : ""}`);
  if (!ok) failures++;
};
const FORBIDDEN = /\b(strength|strong|weak|importan\w*|score|weight\w*|decisive|proved|verdict)\b/i;
// Disclaimers ("… not evidentiary weight.", "None is a measure of importance …") may name the words they rule out.
const affirmative = (text) => text.replace(/[^.\n]*\b(not|never|none|no)\b[^.\n]*[.\n]/gi, " ");

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/c\//, { timeout: 30000 });

const getJson = async (path) => (await ctx.request.get(`${base}/api/${path}`)).json();
const csrf = async () => (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
const KE = "proceedings/C1/analysis/key-events";

// Fixtures, read from the API the page uses.
const byDegree = await getJson(`${KE}?sort=degree`);
const generic = byDegree.rows?.[0];
const material = byDegree.rows?.find((r) => r.review?.priority === "high");
check(
  "fixtures present (high-degree event first by degree; a high-priority event with fewer connections)",
  !!(generic && material && generic.event.id !== material.event.id && material.metrics.degree < generic.metrics.degree),
  JSON.stringify({ generic: generic && [generic.event.id, generic.metrics.degree], material: material && [material.event.id, material.metrics.degree] }),
);
check("generic event joined to at least 5 events", (generic?.metrics.degree ?? 0) >= 5, `degree ${generic?.metrics.degree}`);
const target = [...(byDegree.rows ?? [])].reverse().find((r) => !r.review);
check("an event without a priority to review", !!target, String(target?.event.id));

const rowOf = (id) => page.locator(`.ke-table tbody tr[data-event="${id}"]`);
const firstRowId = async () => Number(await page.locator(".ke-table tbody tr").first().getAttribute("data-event"));
const waitTable = async () => {
  await page.locator(".ke-table tbody tr").first().waitFor({ timeout: 30000 });
  await page.waitForTimeout(300);
};
const priorityCell = (id) => rowOf(id).locator("td").nth(1);

let createdReview = null;
try {
  // 1. Sorted by degree: the generic event first; the material event shows its priority with few connections.
  await page.goto(`${base}/c/C1/analysis/key-events?sort=degree`);
  await waitTable();
  await page.screenshot({ path: `${out}/key-events-1-key-events-degree.png` });
  check("sidebar shows Key events as current", (await page.locator('nav[aria-label="Main"] .nav-sub[aria-current="page"]', { hasText: /^Key events$/ }).count()) === 1);
  check("generic event ranks first by degree", (await firstRowId()) === generic?.event.id, `first ${await firstRowId()}`);
  const matText = (await priorityCell(material.event.id).innerText()).trim();
  check("material event shows High in its own priority column", /High/.test(matText), matText);
  const matDegree = (await rowOf(material.event.id).locator("td").nth(3).innerText()).trim();
  check("material event shows its few connections", Number(matDegree) === material.metrics.degree, `degree cell ${matDegree}`);
  const headers = await page.locator(".ke-table thead th").allInnerTexts();
  const headerText = headers.join(" | ").replace(/\s+/g, " ");
  for (const h of ["Your priority", "Claims it touches", "Connections", "Sources"]) {
    check(`usual column: ${h}`, headerText.includes(h));
  }
  // The other indicators are columns to choose under Display.
  await page.getByRole("button", { name: /^Display/ }).click();
  const extra = ["In dispute", "Gaps", "Between other events", "Joins separate parts", "Incidents joined", "Cases"];
  const choose = page.getByRole("group", { name: "Columns" });
  for (const h of extra) await choose.getByRole("checkbox", { name: h, exact: true }).check();
  const allHeaders = (await page.locator(".ke-table thead th").allInnerTexts()).join(" | ").replace(/\s+/g, " ");
  for (const h of extra) check(`column added from Display: ${h}`, allHeaders.includes(h));
  check("no added column labelled as strength, importance or a score", !FORBIDDEN.test(allHeaders), allHeaders);
  for (const h of extra) await choose.getByRole("checkbox", { name: h, exact: true }).uncheck();
  await page.keyboard.press("Escape");
  check("no column labelled as strength, importance or a score", !FORBIDDEN.test(headerText), headerText);
  const bodyText = await page.locator(".ke-table tbody").innerText();
  check("no strength or importance words in the table", !FORBIDDEN.test(bodyText));
  check("caption says no combined score", /none is combined into a score/.test(await page.locator(".ke-table caption").innerText()));
  const meaning = page.locator(".ke-meaning");
  check("'What these indicators mean' is visible", await meaning.getByText("What these indicators mean").isVisible());
  check("limits listed", (await meaning.innerText()).includes(byDegree.limits?.[0] ?? "∅"));
  check("projection described", (await meaning.innerText()).includes(byDegree.projection?.description?.slice(0, 40) ?? "∅"));
  if (byDegree.coverage && !byDegree.coverage.complete) {
    check("coverage banner in words", (await page.locator(".ke-coverage").innerText()).includes("Coverage incomplete"));
  }

  // 2. Sort by the user's priority (column header): the material event first.
  await page.locator(".ke-table thead").getByRole("button", { name: /Your priority/ }).click();
  await page.waitForFunction(() => new URLSearchParams(location.search).get("sort") === "priority", null, { timeout: 10000 });
  await page.waitForFunction((id) => document.querySelector(".ke-table tbody tr")?.getAttribute("data-event") === String(id), material.event.id, {
    timeout: 15000,
  });
  check("sorting by priority puts the material event first", (await firstRowId()) === material.event.id);
  check("priority header marked as the sort", (await page.locator('.ke-table th[aria-sort]').innerText()).includes("Your priority"));
  await page.screenshot({ path: `${out}/key-events-2-key-events-priority.png` });

  // 3. Details: explanation, indicators each with a meaning, priority kept apart.
  await rowOf(material.event.id).click();
  await page.locator('[data-testid="ke-explanation"]').waitFor({ timeout: 15000 });
  const details = page.locator(".ke-details");
  const dText = await details.innerText();
  check("details show the explanation", dText.includes(material.explanation.slice(0, 30)), material.explanation);
  check("details show High priority in words", dText.includes("High priority"));
  check("details list indicators with their meaning", dText.includes("Connected events") && dText.includes("does not mean an argument fails"));
  check("details: map and timeline links", (await details.getByRole("link", { name: "Open on the map" }).count()) === 1 &&
    (await details.getByRole("link", { name: "Open on the timeline" }).count()) === 1);
  check("no strength or importance words in details", !FORBIDDEN.test(affirmative(dText)), (affirmative(dText).match(FORBIDDEN) ?? [""])[0]);
  await page.screenshot({ path: `${out}/key-events-3-details.png` });

  // 4. Keyboard: arrow to the next row, Enter selects it.
  await rowOf(material.event.id).focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await page.waitForFunction((id) => {
    const e = new URLSearchParams(location.search).get("event");
    return e && e !== String(id);
  }, material.event.id, { timeout: 10000 });
  check("keyboard: arrow + Enter selects the next row", true);

  // 5. Set a priority on an event that had none: "Not material" needs a rationale; then clear it.
  await page.goto(`${base}/c/C1/analysis/key-events?sort=degree&event=${target.event.id}`);
  await waitTable();
  await page.locator("form.ke-form").waitFor({ timeout: 15000 });
  await page.locator("#ke-priority").click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option", { hasText: "Not material" }).click();
  await page.getByRole("button", { name: "Set priority" }).click();
  check("rationale required for Not material", await page.getByText("Write a rationale before saving.").isVisible());
  await page.locator("#ke-explanation").fill("Acceptance check: routine record, not material to the pleaded issues.");
  await page.getByRole("button", { name: "Set priority" }).click();
  await page.waitForFunction((id) => /Not material/.test(document.querySelector(`.ke-table tbody tr[data-event="${id}"] td:nth-child(2)`)?.textContent ?? ""),
    target.event.id, { timeout: 15000 });
  const reviews = await getJson("proceedings/C1/analysis/key-event-reviews");
  const list = Array.isArray(reviews) ? reviews : reviews.results ?? reviews.rows ?? [];
  createdReview = list.find((r) => r.target?.kind === "event" && r.target.id === target.event.id) ?? null;
  check("review saved", createdReview?.priority === "not_material", JSON.stringify(createdReview));
  const after = (await getJson(`${KE}?sort=degree`)).rows.find((r) => r.event.id === target.event.id);
  check("a priority changes no indicator", JSON.stringify(after?.metrics) === JSON.stringify(target.metrics));
  await page.screenshot({ path: `${out}/key-events-4-review-set.png` });
  await page.getByRole("button", { name: "Clear priority" }).click();
  await page.locator(".ant-popconfirm:visible").getByRole("button", { name: "Clear" }).click();
  await page.waitForFunction((id) => /Not reviewed/.test(document.querySelector(`.ke-table tbody tr[data-event="${id}"] td:nth-child(2)`)?.textContent ?? ""),
    target.event.id, { timeout: 15000 });
  check("clearing the priority works", true);
  createdReview = null;

  // 6. Overview: one list at a time (?list=); rows open filtered views.
  await page.goto(`${base}/c/C1/analysis/overview?list=priority`);
  await page.locator(".ov-section").first().waitFor({ timeout: 30000 });
  await page.screenshot({ path: `${out}/key-events-5-overview.png`, fullPage: false });
  const ovText = await page.locator(".ov-list").innerText();
  check("overview: no cards", (await page.locator(".ov-list .ant-card").count()) === 0);
  check("overview: no strength or importance words", !FORBIDDEN.test(ovText));
  const prio = page.locator('.ov-section[data-section="priority"] .ov-rows a').first();
  if ((await prio.count()) > 0) {
    const href = await prio.getAttribute("href");
    await prio.click();
    await page.waitForURL((u) => !u.pathname.endsWith("/overview"), { timeout: 10000 });
    check("overview priority row opens a filtered view", page.url().includes("/analysis/"), `${href} → ${page.url()}`);
    if (page.url().includes("/key-events")) {
      await waitTable();
      check("opened key events with the event selected", new URL(page.url()).searchParams.has("event"));
    }
    await page.screenshot({ path: `${out}/key-events-6-overview-row-opened.png` });
  } else check("overview priority section lists the reviewed event", false);
  await page.goto(`${base}/c/C1/analysis/overview?list=gaps`);
  await page.locator(".ov-section").first().waitFor({ timeout: 30000 });
  const gapsAll = page.locator('.ov-section[data-section="gaps"] .ov-all');
  if ((await gapsAll.count()) > 0) {
    await gapsAll.click();
    await page.waitForURL(/\/analysis\/gaps/, { timeout: 10000 });
    check("overview gaps section opens the gaps view", true);
  } else log("NOTE gaps section has no link");
} finally {
  if (createdReview) {
    const del = await ctx.request.delete(`${base}/api/proceedings/C1/analysis/key-event-reviews/${createdReview.id}`, {
      headers: { "X-CSRFToken": await csrf() },
    });
    check("cleanup: deleted the review it created", del.status() === 204, `HTTP ${del.status()}`);
  }
}

const relevant = errors.filter((e) => !/favicon|ResizeObserver/.test(e));
check("no console errors", relevant.length === 0, relevant.slice(0, 5).join(" | "));
await browser.close();
log(failures ? `${failures} check(s) failed` : "All checks passed");
process.exit(failures ? 1 : 0);
