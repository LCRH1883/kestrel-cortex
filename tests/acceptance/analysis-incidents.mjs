// Analysis browser check: the incident workspace. Opens INC-A (C1 "Balcony membrane…"), checks the summary sections, selects a member (EventDetail in
// the right panel, ?event= in the URL), runs "Find earlier context", adds one suggestion and removes it again,
// opens the timeline with the incident lens keeping ?event=, then creates and deletes a throwaway incident.
// Everything it creates is removed again (also on failure).
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-incidents.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 950 } });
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

// Fixtures are looked up at run time: INC-A = C1 "Balcony membrane…".
const incidents = await getJson("proceedings/C1/analysis/incidents");
const incA = incidents.find((i) => i.label.startsWith("Balcony membrane"));
check("fixture INC-A present", !!incA, incA ? `${incA.local_id} · ${incA.label}` : "");
if (!incA) process.exit(1);
const incPath = `proceedings/C1/analysis/incidents/${encodeURIComponent(incA.local_id)}`;
const before = await getJson(incPath);
const memberIds = new Set(before.members.map((m) => m.event.id));

// Finders and links to other views are under the incident's ⋯ menu.
const openMore = () => page.getByRole("button", { name: `More for ${incA.local_id}` }).click();

// Cleanup bookkeeping: memberships and incidents this run created.
const createdMembers = [];
const createdIncidents = [];

try {
  // 1. Open INC-A: sections, span, plain rows.
  await page.goto(`${base}/c/C1/analysis/incidents/${encodeURIComponent(incA.local_id)}`);
  await page.locator(".inc-summary").waitFor({ timeout: 20000 });
  const titles = await page.locator(".inc-summary .ps-title").allInnerTexts();
  log("sections:", JSON.stringify(titles));
  for (const t of ["Before (conditions)", "During", "After (consequences)", "Competing accounts", "Undated context", "People", "Legal issues", "Sources", "Relations"]) {
    check(`section "${t}"`, titles.includes(t));
  }
  check("sidebar shows Incidents as current", (await page.locator('nav[aria-label="Main"] .nav-sub[aria-current="page"]', { hasText: /^Incidents$/ }).count()) === 1);
  check("the page shows the incident", (await page.locator(".inc-title", { hasText: incA.label }).count()) === 1 &&
    (await page.locator(".inc-facts", { hasText: incA.local_id }).count()) === 1);
  // The span follows the date style chosen in Settings, so only its year is compared.
  const spanYear = before.span?.date_label?.match(/\d{4}/)?.[0] ?? "§";
  check("span shown", (await page.locator(".inc-facts").innerText()).includes(spanYear), before.span?.date_label);
  const rows = await page.locator(".inc-member").count();
  check("one row per member", rows === before.members.length, `${rows} rows, ${before.members.length} members`);
  check("no cards", (await page.locator(".ant-card").count()) === 0);
  check("left list shows INC-A selected", (await page.locator('.inc-left [aria-current="true"]', { hasText: incA.local_id }).count()) === 1);
  await page.screenshot({ path: `${out}/incidents-1-summary.png` });

  // 2. Select a core member → ?event= and EventDetail on the right.
  const core = before.sections.during[0] ?? before.sections.before[0];
  await page.locator(`#inc-event-${core.event.id} .lr-hit`).click();
  await page.waitForURL(new RegExp(`event=${core.event.id}`));
  check("selecting a member writes ?event=", true);
  await page.locator(".chr-head-desc").waitFor({ timeout: 15000 });
  const head = await page.locator(".chr-head-desc").innerText();
  check("EventDetail shows the selected event", head.trim() === core.event.description.trim(), head);
  await page.screenshot({ path: `${out}/incidents-2-event.png` });

  // Arriving with ?event= selects it.
  await page.reload();
  await page.locator(".chr-head-desc").waitFor({ timeout: 15000 });
  check("arriving with ?event= selects it", (await page.locator(`#inc-event-${core.event.id} [aria-current="true"]`).count()) > 0);

  // 3. Find earlier context → add one suggestion → remove it again.
  const earlier = await getJson(`${incPath}/find?kind=earlier`);
  const candidate = (earlier.results ?? []).find((r) => r.event && !memberIds.has(r.event.id));
  await openMore();
  await page.getByRole("menuitem", { name: "Find earlier context" }).click();
  await page.locator(".inc-find-row").first().waitFor({ timeout: 15000 });
  const findRows = await page.locator(".inc-find-row").count();
  check("finder lists results with reasons", findRows > 0 && (await page.locator(".inc-find-row .inc-why li").count()) > 0, `${findRows} rows`);
  await page.screenshot({ path: `${out}/incidents-3-find.png` });
  if (candidate) {
    const row = page.locator(".inc-find-row", { hasText: candidate.event.description });
    const addBtn = row.getByRole("button", { name: /^Add as / });
    const addLabel = await addBtn.innerText();
    check("add button names the suggested role", addLabel.toLowerCase().includes((candidate.suggested_role ?? "context").slice(0, 7)), addLabel);
    await addBtn.click();
    await page.locator(`#inc-event-${candidate.event.id}`).waitFor({ timeout: 15000 });
    const afterAdd = await getJson(incPath);
    const added = afterAdd.members.find((m) => m.event.id === candidate.event.id);
    if (added) createdMembers.push(added.id);
    check("suggestion added as a member", !!added, added ? `${added.role}` : "");
    await page.screenshot({ path: `${out}/incidents-4-added.png` });

    // Remove it through the row's Actions menu.
    await page.locator(`#inc-event-${candidate.event.id} .inc-actions-btn`).click();
    await page.locator(".ant-dropdown-menu-item", { hasText: "Remove from incident" }).click();
    await page.locator(".ant-popconfirm .ant-btn-primary", { hasText: "Remove" }).click();
    await page.locator(`#inc-event-${candidate.event.id}`).waitFor({ state: "detached", timeout: 15000 });
    const afterRemove = await getJson(incPath);
    const gone = !afterRemove.members.some((m) => m.event.id === candidate.event.id);
    if (gone) createdMembers.length = 0;
    check("suggestion removed again", gone);
  } else {
    check("an earlier-context suggestion that is not yet a member", false, "none found in the fixtures");
  }

  // 4. Open in timeline keeps ?event= and uses the incident lens.
  await openMore();
  await page.getByRole("menuitem", { name: "Open in timeline" }).click();
  await page.waitForURL(/\/analysis\/timeline/);
  const tl = new URL(page.url());
  check(
    "timeline link keeps event, incident and lens",
    tl.searchParams.get("event") === String(core.event.id) && tl.searchParams.get("incident") === incA.local_id && tl.searchParams.get("lens") === "incident",
    tl.search,
  );
  await page.goBack();
  await page.locator(".inc-summary").waitFor({ timeout: 20000 });
  await openMore();
  await page.getByRole("menuitem", { name: "Open on map" }).click();
  await page.waitForURL(/\/analysis\/map/);
  check("map link roots the map on the incident", new URL(page.url()).searchParams.getAll("root").includes(`incident:${incA.id}`), page.url());
  await page.goBack();
  await page.locator(".inc-summary").waitFor({ timeout: 20000 });

  // 5. Create a throwaway incident, then delete it.
  const name = `Browser-check incident ${Date.now()}`;
  await page.getByRole("button", { name: "New incident" }).click();
  await page.getByLabel("Incident name").first().fill(name);
  await page.getByLabel("Neutral summary").first().fill("Throwaway grouping created by the browser check.");
  await page.getByRole("button", { name: "Create incident" }).click();
  await page.waitForURL((u) => /\/analysis\/incidents\/INC-\d+/.test(u.pathname) && !u.pathname.endsWith(`/${incA.local_id}`), { timeout: 15000 });
  const newId = decodeURIComponent(new URL(page.url()).pathname.split("/").pop());
  createdIncidents.push(newId);
  await page.locator(".inc-title", { hasText: name }).waitFor({ timeout: 15000 });
  check("new incident created and opened", true, newId);
  check("new incident in the left list", (await page.locator(".inc-left", { hasText: name }).count()) === 1);
  await page.screenshot({ path: `${out}/incidents-5-new.png` });
  await page.getByRole("tab", { name: "Details" }).click();
  await page.getByRole("button", { name: "Delete incident" }).click();
  await page.locator(".ant-popconfirm .ant-btn-dangerous", { hasText: "Delete" }).click();
  await page.waitForURL((u) => u.pathname.endsWith("/analysis/incidents"), { timeout: 15000 });
  const gone = await ctx.request.get(`${base}/api/proceedings/C1/analysis/incidents/${encodeURIComponent(newId)}`);
  check("throwaway incident deleted", gone.status() === 404, `status ${gone.status()}`);
  if (gone.status() === 404) createdIncidents.length = 0;
} finally {
  for (const id of createdMembers) await del(`${incPath}/events/${id}`);
  for (const id of createdIncidents) await del(`proceedings/C1/analysis/incidents/${encodeURIComponent(id)}`);
  const after = await getJson(incPath);
  check("INC-A members unchanged at the end", after.members.length === before.members.length, `${after.members.length} members`);
}

const relevant = errors.filter((e) => !/favicon|Download the React DevTools/.test(e));
check("no console errors", relevant.length === 0, relevant.slice(0, 3).join(" | "));
await browser.close();
log(failures ? `${failures} check(s) failed` : "all checks passed");
process.exit(failures ? 1 : 0);
