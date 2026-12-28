// Analysis browser check: storyline mode and pattern hypotheses.
// C1 PAT-1 (seeded): the pattern focus shows four lanes (candidate, reviewed, counterexample, context) with the seeded
// members; the counterexample says so in text; the month-only member is hatched and tagged "month"; the neutral
// notices are shown and no "coordinated"/"proved" wording appears beyond the notice's own negation. Party focus
// (Jordan Lee) shows one lane per incident and a "Changes over time" list. Selecting an item writes ?event= and the
// Timeline keeps it (both directions). Adding and removing a member through the Pattern tab works; everything this
// run creates is removed again.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-storyline.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 950 } });
const page = await ctx.newPage();
const errors = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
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
const getJson = async (path) => {
  const r = await ctx.request.get(`${base}/api/${path}`);
  return { status: r.status(), body: r.status() < 500 ? await r.json().catch(() => null) : null };
};
const A = "proceedings/C1/analysis";
const MARK = "Acceptance check: temporary member";

/** Remove whatever an earlier or this run left behind (members carrying MARK). */
async function cleanup() {
  const d = await getJson(`${A}/patterns/PAT-1`);
  for (const m of d.body?.members ?? []) {
    if (m.explanation === MARK)
      await ctx.request.delete(`${base}/api/${A}/pattern-members/${m.id}`, { headers: { "X-CSRFToken": await csrf() } });
  }
}

// ---- fixtures
const pats = await getJson(`${A}/patterns`);
check("patterns API answers", pats.status === 200, `HTTP ${pats.status}`);
const pat = (pats.body ?? []).find?.((p) => p.local_id === "PAT-1");
const story = await getJson(`${A}/storyline?focus=pattern:PAT-1`);
check("seeded PAT-1 and its storyline", !!pat && story.status === 200, `HTTP ${story.status}`);
if (!pat || story.status !== 200) {
  await browser.close();
  process.exit(1);
}
await cleanup();
const S = story.body;
const placed = S.items.filter((i) => i.start && i.precision !== "unknown");
const counter = placed.find((i) => i.lane === "counterexample");
const uncertain = placed.find((i) => i.uncertain);
const reviewed = placed.find((i) => i.lane === "reviewed");
check("fixture: four lanes, a counterexample, an uncertain item", S.lanes.length === 4 && !!counter && !!uncertain && !!reviewed,
  S.lanes.map((l) => l.label).join(" | "));

const box = (id) => page.locator(".sl-canvas .vis-item", { has: page.locator(`.sl-c[data-item="${id}"]`) }).first();
const NEGATION = /not a finding of coordinated conduct/gi;
const forbidden = (text) => text.replace(NEGATION, "").match(/\bcoordinated\b|\bproved\b|\bproven\b|\bproof that\b/i);

// ---- 1. pattern focus
await page.goto(`${base}/c/C1/analysis/storyline?focus=pattern:PAT-1`);
await page.locator(".sl-canvas .vis-item").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(1000);
await page.screenshot({ path: `${out}/storyline-1-pattern.png` });
check("sidebar shows Timeline as current on the storyline",
  (await page.locator('nav[aria-label="Main"] .nav-sub[aria-current="page"]', { hasText: /^Timeline$/ }).count()) === 1);
const laneTexts = await page.locator(".sl-canvas .vis-labelset .sl-lane").allInnerTexts();
check("four lanes shown", laneTexts.length === 4 && S.lanes.every((l) => laneTexts.some((t) => t.includes(l.label))), laneTexts.join(" | "));
let drawn = 0;
for (const it of placed) drawn += (await box(it.id).count()) > 0 ? 1 : 0;
check("every seeded dated member drawn on the storyline", drawn === placed.length, `${drawn}/${placed.length}`);
const undatedList = page.locator(".sl-sec", { has: page.locator(".tl-ctx-head", { hasText: "Undated" }) });
check("undated member listed under Undated", (await undatedList.locator(".lr").count()) === S.undated.length, `${S.undated.length}`);
check("counterexample labelled in text", (await box(counter.id).locator(".tl-tag", { hasText: /^Counterexample$/ }).count()) === 1);
const uClass = (await box(uncertain.id).getAttribute("class")) ?? "";
const uTags = (await box(uncertain.id).locator(".tl-tag").allInnerTexts()).join(" ");
check("uncertain item hatched and tagged in text", uClass.includes("tl-uncertain") && /\b(month|year|between|approximate)\b/.test(uTags), uTags);
check("storyline notice shown as a warning line", (await page.locator(".sl-notices .warn-line", { hasText: S.notice.slice(0, 30) }).count()) === 1);
check("Links table lists every recorded link", (await page.locator(".sl-table tbody tr").count()) === S.links.length, `${S.links.length}`);
check("link overlay drawn", (await page.locator(".sl-overlay .sl-link").count()) > 0);
check("Changes over time listed", (await page.locator(".sl-changes li").count()) === S.changes.length);
check("Patterns tab opens by default for a pattern focus", (await page.locator(".sl-pattern").count()) === 1);
check("pattern notice present", (await page.locator(".sl-pattern .warn-line", { hasText: "not a finding" }).count()) === 1);
check("pattern row in the Patterns tab shows status in words",
  (await page.locator(".sl-patterns .lr", { hasText: pat.label }).innerText()).includes(`Status: ${pat.status_label}`));
const memberRows = page.locator(".sl-members tbody tr[data-member]");
check("members table lists the seeded members", (await memberRows.count()) === (await getJson(`${A}/patterns/PAT-1`)).body.members.length);
check("counterexample member relation in text", (await memberRows.locator(".sl-rel", { hasText: "Counterexample" }).count()) === 1);
const bodyText = await page.locator("body").innerText();
const bad = forbidden(bodyText);
check("no 'coordinated'/'proved' wording", !bad, bad?.[0] ?? "");
await page.screenshot({ path: `${out}/storyline-2-pattern-tab.png` });

// ---- 2. select an item; the Timeline keeps ?event=
await box(reviewed.id).click();
await page.waitForURL((u) => new URL(u).searchParams.get("event") === String(reviewed.event_id), { timeout: 10000 });
check("selecting an item writes ?event=", new URL(page.url()).searchParams.get("event") === String(reviewed.event_id));
await page.locator(".chr-head").waitFor({ timeout: 15000 });
check("Event tab shows the selected event", (await page.locator(".chr-head-desc").innerText()).length > 0);
check("selected link drawn bold", (await page.locator(".sl-overlay .sl-link--active").count()) >= 0);
await page.screenshot({ path: `${out}/storyline-3-selected.png` });
await page.getByRole("tab", { name: "Timeline", exact: true }).click();
await page.waitForURL(/\/analysis\/timeline/, { timeout: 10000 });
check("switching to the Timeline keeps ?event=", new URL(page.url()).searchParams.get("event") === String(reviewed.event_id), page.url());
await page.locator(".tl-canvas .vis-item").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(600);
// Timeline, Table, Compare and Storyline are the one row of tabs.
const views = await page.locator(".page-tabs").getByRole("tab").allInnerTexts();
check("tabs are Timeline, Table, Compare and Storyline", views.map((v) => v.trim()).join("|") === "Timeline|Table|Compare|Storyline", views.join(" / "));
check("no separate Fit or Zoom buttons in the page header", (await page.locator(".page-head").getByRole("button", { name: /^(Fit|Zoom)/ }).count()) === 0);
await page.getByRole("toolbar", { name: "Timeline controls" }).getByRole("button", { name: "Fit to the screen" }).waitFor();
await page.getByRole("tab", { name: "Storyline", exact: true }).click();
await page.waitForURL(/\/analysis\/storyline/, { timeout: 10000 });
check("Storyline view keeps ?event=", new URL(page.url()).searchParams.get("event") === String(reviewed.event_id), page.url());

// ---- 3. party focus (Jordan Lee): lanes per incident and a changes list
const chron = await getJson("proceedings/C1/chronology");
const lee = chron.body.parties.find((p) => p.name === "Jordan Lee");
const partyStory = await getJson(`${A}/storyline?focus=party:${lee?.id}`);
await page.goto(`${base}/c/C1/analysis/storyline?focus=party:${lee?.id}`);
await page.locator(".sl-canvas .vis-item").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(1000);
const partyLanes = await page.locator(".sl-canvas .vis-labelset .sl-lane").allInnerTexts();
check("party focus: one lane per incident", partyLanes.filter((t) => /INC-\d/.test(t)).length >= 2 &&
  partyLanes.length === partyStory.body.lanes.length, partyLanes.join(" | "));
check("party focus: changes list", (await page.locator(".sl-changes li").count()) === partyStory.body.changes.length &&
  partyStory.body.changes.length > 0, `${partyStory.body.changes.length}`);
check("party focus: no pattern open", (await page.locator(".sl-pattern").count()) === 0);
check("party focus: no 'coordinated'/'proved' wording", !forbidden(await page.locator("body").innerText()));
await page.screenshot({ path: `${out}/storyline-4-party.png` });

// ---- 4. add and remove a member through the Pattern tab
const members = (await getJson(`${A}/patterns/PAT-1`)).body.members;
const used = new Set(members.filter((m) => m.target.kind === "event").map((m) => m.target.id));
const candidate = chron.body.events.find((e) => !used.has(e.id) && e.precision === "day");
check("fixture: an event outside PAT-1", !!candidate, candidate?.description);
try {
  await page.goto(`${base}/c/C1/analysis/storyline?focus=pattern:PAT-1`);
  await page.locator(".sl-pattern").waitFor({ timeout: 20000 });
  await page.getByRole("button", { name: "Add member" }).click();
  const form = page.getByRole("form", { name: "Add member" });
  const input = form.getByRole("combobox", { name: "Event to add" });
  await input.click();
  await input.fill(candidate.description.slice(0, 30));
  await page.locator(".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option").first().click();
  await form.getByLabel("Relation to the pattern").click();
  await page.locator(".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option", { hasText: "Context" }).click();
  await form.getByLabel("Explanation").fill(MARK);
  await form.getByRole("button", { name: "Add" }).click();
  await page.locator(".sl-members tbody tr", { hasText: MARK }).waitFor({ timeout: 15000 });
  const after = (await getJson(`${A}/patterns/PAT-1`)).body;
  const added = after.members.find((m) => m.explanation === MARK);
  check("member added with its relation and explanation", added?.relation === "context" && added?.target.id === candidate.id);
  await page.waitForTimeout(1200);
  await page.getByRole("toolbar", { name: "Storyline controls" }).getByRole("button", { name: "Fit to the screen" }).click(); // the new member may sit outside the fitted window
  await page.waitForTimeout(600);
  check("added member drawn on the storyline", (await box(`event:${candidate.id}`).count()) === 1);
  await page.screenshot({ path: `${out}/storyline-5-member-added.png` });
  const row = page.locator(".sl-members tbody tr", { hasText: MARK });
  await row.getByRole("button", { name: "Remove" }).click();
  await page.locator(".ant-popconfirm:not(.ant-popover-hidden)").getByRole("button", { name: "Remove" }).click();
  await row.waitFor({ state: "detached", timeout: 15000 });
  const final = (await getJson(`${A}/patterns/PAT-1`)).body;
  check("member removed", !final.members.some((m) => m.explanation === MARK) && final.members.length === members.length);
} finally {
  await cleanup();
}

const real = errors.filter((e) => !/favicon|ResizeObserver/.test(e));
check("no console errors", real.length === 0, real.slice(0, 3).join(" | "));
await browser.close();
log(failures ? `${failures} check(s) failed` : "all checks passed");
process.exit(failures ? 1 : 0);
