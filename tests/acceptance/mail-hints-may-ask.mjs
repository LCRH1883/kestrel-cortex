// "May ask for something" in Correspondence: the outlined mark, its filter, the band, "Yes, keep track" and "Not a request" with Undo.
// The server's answers about requests are made up here, so nothing in the demo is changed. SHOTS=<folder> keeps pictures; AXE=<axe.min.js> checks access.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const { BASE, CHROMIUM_PATH, DEMO_USERNAME, DEMO_PASSWORD, PLAYWRIGHT_PATH, SHOTS, THEME, AXE } = process.env;
assert(BASE && DEMO_USERNAME && DEMO_PASSWORD && ["localhost", "127.0.0.1"].includes(new URL(BASE).hostname));
const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(PLAYWRIGHT_PATH || "playwright");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const look = async (name) => {
  for (const [width, height, end] of [[1440, 900, ""], [1100, 800, "-1100"]]) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(400);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}${end}${THEME === "dark" ? "-dark" : ""}.png` });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0, `${name} spills at ${width}`);
    if (!AXE) continue;
    await page.evaluate(readFileSync(AXE, "utf8"));
    const found = await page.evaluate(() => window.axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"], resultTypes: ["violations"] }));
    assert.deepEqual(found.violations.map((v) => `${name} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`), []);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
};

const API = "/api/proceedings/C1";
const QUOTE = "Could you tell me who approved the balcony membrane?";
let rows = [];
let hints = {};
let on = true;
let copy = true;
let parts = 0; // answers still to come before the list is complete
const posts = [];
await page.route((u) => u.pathname === `${API}/case-correspondence/requests`, (route) => route.fulfill({ json: rows }));
await page.route((u) => u.pathname === `${API}/case-correspondence/request-hints`, (route) => {
  const more = parts > 0;
  if (more) parts -= 1;
  return route.fulfill({ json: { on, hints: on && !more ? hints : {}, more } });
});
await page.route((u) => u.pathname.startsWith(`${API}/case-correspondence/request-hints/`), (route) => {
  const label = route.request().url().split("/").at(-1);
  if (route.request().method() === "POST") {
    const { dismissed } = route.request().postDataJSON();
    posts.push([label, dismissed]);
    hints = dismissed ? Object.fromEntries(Object.entries(hints).filter(([k]) => k !== label)) : { ...hints, [label]: "them" };
    return route.fulfill({ json: { dismissed } });
  }
  return route.fulfill({ json: { hint: hints[label] ? { asked_by: hints[label], quote: QUOTE, copy } : null } });
});
await page.route((u) => u.pathname === `${API}/case-correspondence/requests/from-email`, (route) => {
  const body = route.request().postDataJSON();
  posts.push(body);
  rows = [{ id: 9, origin_id: 909, origin_subject: "An email", origin_direction: "incoming", deadline: null, deadline_source: "", status: "open",
    status_label: "Open", actor: "admin", created_at: "2026-12-25T10:00:00Z", ...body }];
  return route.fulfill({ status: 201, json: rows[0] });
});

try {
  await page.goto(BASE);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(/\/c\//);
  assert((await (await page.request.get(BASE + API)).json()).is_synthetic);
  if (THEME) await page.evaluate((theme) => localStorage.setItem("caseorg:appearance", JSON.stringify({ theme, rows: "comfortable", motion: "system" })), THEME);
  const list = (await (await page.request.get(`${BASE}${API}/correspondence?sort=-sent&limit=200`)).json()).results;
  const asks = list.find((m) => m.direction === "incoming").label;
  const sent = list.find((m) => m.direction === "outgoing").label;
  hints = { [asks]: "them", [sent]: "you" };
  parts = 2; // a large case is read in parts: the screen asks again by itself

  // The mark and the filter.
  await page.goto(`${BASE}/c/C1/correspondence/${asks}`);
  await page.getByRole("button", { name: "All correspondence", exact: true }).click();
  await page.getByRole("button", { name: "Add filter" }).waitFor();
  const clear = page.getByRole("button", { name: "Clear all", exact: true });
  if (await clear.isVisible()) await clear.click(); // the list keeps its filter from last time
  const marks = page.locator(".corr-table .request-mark--maybe");
  await page.waitForFunction(() => document.querySelectorAll(".corr-table .request-mark--maybe").length === 2);
  assert.equal(parts, 0);
  assert.equal(await marks.first().innerText(), "May ask for something");
  assert(!(await page.locator("body").innerText()).includes(QUOTE), "the list does not repeat the message's words");
  await look("list");
  const [asked] = await Promise.all([
    page.waitForRequest((r) => new URL(r.url()).searchParams.has("labels")),
    page.getByRole("button", { name: "Add filter" }).click().then(() => page.getByText("May ask for something").last().click()),
  ]);
  assert.deepEqual(new URL(asked.url()).searchParams.get("labels").split(",").sort(), [asks, sent].sort());
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelectorAll(".corr-table tbody .corr-open").length === 2);
  await look("filter");
  await clear.click();
  console.log("PASS rows say May ask for something, and the filter leaves only those");

  // Not a request, and Undo.
  const band = page.getByRole("region", { name: "This email may ask for something" });
  await page.goto(`${BASE}/c/C1/correspondence/${sent}`);
  await band.getByText("You may have asked for something").waitFor();
  await page.goto(`${BASE}/c/C1/correspondence/${asks}`);
  await band.getByText(QUOTE).waitFor();
  assert.match(await band.innerText(), /This may ask you for something[\s\S]*Found by its wording, not by AI/);
  await look("message");
  await band.getByRole("button", { name: "Not a request" }).focus();
  await page.keyboard.press("Enter");
  await band.waitFor({ state: "detached" });
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/dismissed${THEME === "dark" ? "-dark" : ""}.png` });
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await band.waitFor();
  assert.deepEqual(posts, [[asks, true], [asks, false]]);
  console.log("PASS Not a request takes the hint away, and Undo brings it back");

  // Yes, keep track: the form has the sentence, or not when the message is protected.
  const form = page.getByRole("dialog", { name: "Add a request" });
  await band.getByRole("button", { name: "Yes, keep track…" }).click();
  assert.equal(await form.getByLabel("What is asked").inputValue(), QUOTE);
  assert.equal(rows.length, 0, "nothing is recorded before Save");
  await look("keep");
  await form.getByRole("button", { name: "Cancel" }).click();
  copy = false;
  await page.reload();
  await band.getByRole("button", { name: "Yes, keep track…" }).click();
  await form.getByText("This message is protected").waitFor();
  assert.equal(await form.getByLabel("What is asked").inputValue(), "");
  await form.getByLabel("What is asked").fill("Who approved it");
  if (!await form.getByLabel("Who has to answer").inputValue()) await form.getByLabel("Who has to answer").fill("Jordan Lee");
  await form.getByRole("button", { name: "Save request" }).click();
  await page.getByRole("region", { name: "Open requests in this email" }).getByText("Who approved it").waitFor();
  await band.waitFor({ state: "detached" });
  assert.equal(posts.at(-1).email_label, asks);
  console.log("PASS keeping track opens the form, a protected message's words are not copied, and the hint gives way");

  on = false;
  rows = [];
  await page.goto(`${BASE}/c/C1/correspondence/${asks}`);
  await page.getByRole("button", { name: "All correspondence", exact: true }).click();
  await page.getByRole("button", { name: "Add filter" }).click();
  await page.getByText("Asks you, still open").waitFor();
  assert.equal(await page.getByText("May ask for something").count(), 0);
  console.log("PASS switched off, there is no mark and no filter");
  assert.deepEqual(errors, []);
} catch (error) {
  console.error(page.url(), errors, (await page.locator("body").innerText()).slice(-900));
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/failed.png` });
  throw error;
} finally {
  await browser.close();
}
