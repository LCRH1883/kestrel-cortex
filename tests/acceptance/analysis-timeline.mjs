// Analysis browser check: the timeline (claim/case/incident timelines agree on event identity; later and undated
// context remains visible).
// C1 master chronology: the March 12 inspection sits on March 12 with its April 4 later account placed on April 4,
// outlined and linked; the month-only event is hatched and tagged "month" with no invented day; the undated event is
// listed under "Undated" and stays there under a narrow window, while out-of-window links move to the context lists.
// Arriving with ?event= selects it; Table view is keyboard selectable; the same event id appears in the claim and
// incident lenses; the statement dimension places accounts by when they were given.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-timeline.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require(process.env.PLAYWRIGHT_PATH || "playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
// 990 = the 950 this check was sized for, plus the 40px analysis tab bar above the workspace.
const ctx = await browser.newContext({ viewport: { width: 1600, height: 990 } });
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

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/c\//, { timeout: 30000 });

const getJson = async (path) => {
  const r = await ctx.request.get(`${base}/api/${path}`);
  return { status: r.status(), body: r.status() < 500 ? await r.json() : null };
};

// Fixtures are looked up at run time by wording (seed: E1 March 12 membrane inspection with an April 4 later
// account; E4 month-only maintenance log; E5 undated neighbour observation).
const master = await getJson("proceedings/C1/analysis/timeline");
check("timeline API answers", master.status === 200, `HTTP ${master.status}`);
if (master.status !== 200) {
  await browser.close();
  process.exit(1);
}
const all = [...master.body.items, ...master.body.context.earlier, ...master.body.context.later, ...master.body.context.undated];
const e1 = master.body.items.find((i) => i.type === "event" && i.start?.startsWith("2024-03-12"));
const e3 = all.find((i) => i.type === "account" && i.describes?.event_id === e1?.event_id && i.start?.startsWith("2024-04-04"));
const e4 = all.find((i) => i.type === "event" && i.precision === "month");
const e5 = master.body.context.undated.find((i) => i.type === "event");
check("fixtures present (E1 March 12, E3 April 4 account, E4 month, E5 undated)", !!(e1 && e3 && e4 && e5),
  JSON.stringify({ e1: e1?.id, e3: e3?.id, e4: e4?.id, e5: e5?.id }));
check("E4 is placed over its whole month, not a day", e4?.display === "range" && e4?.uncertain && e4?.end > e4?.start,
  `${e4?.start} → ${e4?.end}`);
check("undated rows have no position", master.body.context.undated.every((i) => i.start === null));

const isSelected = async (loc) => {
  await page.waitForTimeout(300);
  return /\b(vis-selected|tl-selected)\b/.test((await loc.getAttribute("class")) ?? "");
};
const item = (id) => page.locator(`.tl-canvas .vis-item.tl-item`).filter({ has: page.locator(".tl-label", { hasText: labelOf(id) }) });
function labelOf(id) {
  return all.find((i) => i.id === id)?.label.slice(0, 40) ?? id;
}

// Dates follow the date style chosen in Settings.
const MARCH_12 = /12 Mar 2024|March 12, 2024|2024-03-12/;

// 1. Master chronology.
await page.goto(`${base}/c/C1/analysis/timeline?dimension=occurrence`);
await page.locator(".tl-canvas .vis-item").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(800);
await page.screenshot({ path: `${out}/timeline-1-master.png` });
check("sidebar shows Timeline as current",
  (await page.locator('nav[aria-label="Main"] .nav-sub[aria-current="page"]', { hasText: /^Timeline$/ }).count()) === 1);
check("no 'today' marker", (await page.locator(".tl-canvas .vis-current-time").count()) === 0);
const e4box = item(e4.id).first();
check("month-only event is hatched", ((await e4box.getAttribute("class")) ?? "").includes("tl-uncertain"));
check("month-only event carries the text tag 'month'", (await e4box.locator(".tl-tag", { hasText: /^month$/ }).count()) === 1);
check("month-only event shows no invented day", !/\b\w+ 1, 20\d\d/.test(e4.date_label), e4.date_label);
const e3box = item(e3.id).first();
// vis-timeline only mounts visible lanes. The later accounts lane follows the incidents.
if (!(await e3box.count())) {
  await page.locator(".tl-canvas .vis-panel.vis-center").first().hover();
  await page.mouse.wheel(0, 1600);
}
check("later account drawn as an outlined account item", ((await e3box.getAttribute("class")) ?? "").includes("tl-account"));
check("later account says what it describes", new RegExp(`describes (${MARCH_12.source})`).test(await e3box.locator(".tl-describes").innerText()));
const undated = page.locator(".tl-ctx", { has: page.locator(".tl-ctx-head", { hasText: "Undated" }) });
check("undated event listed under Undated", (await undated.locator(".tl-chip", { hasText: labelOf(e5.id) }).count()) === 1);

// 2. Select the later account: both highlighted, inspector explains the link.
await e3box.click();
await page.waitForURL(/account=/);
const u = new URL(page.url()).searchParams;
check("selecting the account selects its event", u.get("event") === String(e1.event_id) && u.get("account") === String(e3.account_id),
  page.url());
await page.locator(".tl-describes-line").waitFor({ timeout: 15000 });
check("inspector says where the event is placed", new RegExp(`Event placed at (${MARCH_12.source})`).test(await page.locator(".tl-describes-line").innerText()));
check("event item highlighted as linked", ((await item(e1.id).first().getAttribute("class")) ?? "").includes("tl-linked"));
await page.locator(".chr-head").waitFor({ timeout: 15000 });
check("EventDetail shows the event", (await page.locator(".chr-head-desc").innerText()).length > 0);
const incHref = await page.getByRole("link", { name: "Open in incident" }).getAttribute("href");
const mapHref = await page.getByRole("link", { name: "Open on map" }).getAttribute("href");
check("Open in incident / Open on map links carry the event", incHref?.includes(`event=${e1.event_id}`) && decodeURIComponent(mapHref ?? "").includes(`event:${e1.event_id}`) && incHref?.includes("/incidents/"),
  `${incHref} · ${mapHref}`);
await page.screenshot({ path: `${out}/timeline-2-account.png` });
await page.getByRole("button", { name: "Select the event" }).click();
await page.waitForFunction(() => !new URL(location.href).searchParams.get("account"));
check("'Select the event' selects the March 12 event", new URL(page.url()).searchParams.get("event") === String(e1.event_id));
check("event item selected on the canvas", await isSelected(item(e1.id).first()));

// 3. Narrow window: out-of-window links go to the context lists, undated stays.
await page.goto(`${base}/c/C1/analysis/timeline?dimension=occurrence&from=2024-03-01&to=2024-03-31&event=${e1.event_id}`);
await page.locator(".tl-canvas .vis-item").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(800);
const laterList = page.locator(".tl-ctx", { has: page.locator(".tl-ctx-head", { hasText: "Later, outside the window" }) });
check("April 4 account listed under 'Later, outside the window'",
  (await laterList.locator(".tl-chip", { hasText: labelOf(e3.id) }).count()) >= 1);
check("undated event still listed in a narrow window", (await undated.locator(".tl-chip", { hasText: labelOf(e5.id) }).count()) === 1);
check("arriving with ?event= selects it", await isSelected(item(e1.id).first()));
await page.screenshot({ path: `${out}/timeline-3-window.png` });

// 4. Table view, keyboard.
await page.getByRole("tab", { name: "Table", exact: true }).click();
const rows = page.locator(".tl-table tbody tr[tabindex]");
await rows.first().waitFor();
check("table lists items and context", (await rows.count()) > 3, `${await rows.count()} rows`);
check("table includes the Undated section", (await page.locator(".tl-table caption", { hasText: "Undated" }).count()) === 1);
const undatedRow = page.locator(".tl-table tbody tr", { hasText: labelOf(e5.id) }).first();
await undatedRow.focus();
await page.keyboard.press("Enter");
await page.waitForURL(new RegExp(`event=${e5.event_id}`));
check("keyboard selects an undated row", new URL(page.url()).searchParams.get("event") === String(e5.event_id));
await page.screenshot({ path: `${out}/timeline-4-table.png` });

// 5. Same event identity in claim and incident lenses.
const ev = await getJson(`proceedings/C1/events/${e1.event_id}`);
const claim = ev.body?.claims?.find((c) => c.case === "C1")?.claim;
const incident = e1.incidents?.[0]?.local_id;
for (const [lens, extra] of [["claim", claim && `claim=${claim}`], ["incident", incident && `incident=${incident}`]]) {
  if (!extra) {
    check(`${lens} lens fixture`, false, "no claim/incident linked to E1");
    continue;
  }
  const r = await getJson(`proceedings/C1/analysis/timeline?lens=${lens}&${extra}`);
  const ids = [...(r.body?.items ?? []), ...(r.body?.context?.earlier ?? []), ...(r.body?.context?.later ?? [])].map((i) => i.id);
  check(`${lens} lens has the same id ${e1.id}`, ids.includes(e1.id), extra);
  await page.goto(`${base}/c/C1/analysis/timeline?dimension=occurrence&lens=${lens}&${extra}&event=${e1.event_id}`);
  await page.locator(".tl-canvas .vis-item").first().waitFor({ timeout: 20000 });
  await page.waitForTimeout(600);
  check(`${lens} lens selects the same event on arrival`, await isSelected(item(e1.id).first()));
  await page.screenshot({ path: `${out}/timeline-5-${lens}.png` });
}

// 6. Statement dimension: accounts placed by when they were given.
await page.goto(`${base}/c/C1/analysis/timeline?dimension=statement`);
await page.locator(".tl-canvas .vis-item").first().waitFor({ timeout: 20000 });
await page.waitForTimeout(600);
check("statement dimension draws accounts", (await page.locator(".tl-canvas .vis-item.tl-account").count()) > 0);
check("statement items show the date they describe", (await page.locator(".tl-canvas .tl-describes").count()) > 0);
await page.screenshot({ path: `${out}/timeline-6-statement.png` });
await page.getByRole("button", { name: /^Place by:/ }).click();
await page.getByRole("menuitem", { name: /^Reported about/ }).click();
await page.waitForURL((url) => url.searchParams.get("dimension") === "reported");
const reported = await getJson("proceedings/C1/analysis/timeline?dimension=reported");
const account = [...reported.body.items, ...reported.body.context.undated].find((row) => row.id === e3.id);
check("reported occurrence preserves the later statement date", account?.recorded_on === "2024-04-04"
  && account.start !== account.recorded_on && account.date_label === account.account_date.date_label);
await page.locator(".tl-canvas .vis-item").first().waitFor({ timeout: 20000 });

// 7. Open the account source, then follow the inspector's event link to the map.
await page.goto(`${base}/c/C1/analysis/timeline?dimension=occurrence&event=${e1.event_id}&account=${e3.account_id}`);
await page.locator(".tl-describes-line").waitFor({ timeout: 20000 });
const srcBtn = page.locator(".tl-account-box .chr-locator").first();
if (await srcBtn.count()) {
  await srcBtn.click();
  await page.waitForURL(/source=/);
  check("account source opens in the Source tab", /source=/.test(page.url()));
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${out}/timeline-7-source.png` });
} else check("account has a source", false);
await page.getByRole("tab", { name: "Details", exact: true }).click();
await page.getByRole("link", { name: "Open on map", exact: true }).click();
await page.waitForURL(/analysis\/map/);
check("opening the event on the map keeps its selection", new URL(page.url()).searchParams.get("sel") === e1.id, page.url());

log("console errors:", JSON.stringify(errors.slice(0, 10)));
log(failures ? `${failures} check(s) failed` : "all checks passed");
await browser.close();
process.exit(failures ? 1 : 0);
