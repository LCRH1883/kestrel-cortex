// Requests on emails in Correspondence: add one, its mark, the filter, the band, Answered and Not a request.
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
const settle = () => page.waitForTimeout(400);
const shot = async (name) => { await settle(); if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };
const check = async (name) => {
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0, `${name} spills sideways`);
  if (!AXE) return;
  await page.evaluate(readFileSync(AXE, "utf8"));
  const found = await page.evaluate(() => window.axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"], resultTypes: ["violations"] }));
  assert.deepEqual(found.violations.map((v) => `${name} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`), []);
};
const small = async (name) => {
  await page.setViewportSize({ width: 1100, height: 800 });
  await shot(name);
  await check(name);
  await page.setViewportSize({ width: 1440, height: 900 });
};

const API = "/api/proceedings/C1";
let rows = [];
let fail = false;
const posts = [];
let closed = [];
const request = (id, email, direction, more) => ({
  id, origin_id: 900 + id, origin_subject: "An email", email_label: email, origin_direction: direction, asked_by: "", responsible_party: "Jordan Lee",
  asked_on: "2024-05-02", deadline: null, deadline_source: "", status: "open", status_label: "Open", actor: "admin", created_at: "2026-12-25T10:00:00Z", ...more,
});
await page.route((u) => u.pathname === `${API}/case-correspondence/requests`, (route) =>
  fail ? route.fulfill({ status: 500, json: { detail: "No" } }) : route.fulfill({ json: rows }));
await page.route((u) => u.pathname === `${API}/case-correspondence/requests/from-email`, (route) => {
  const body = route.request().postDataJSON();
  posts.push(body);
  const row = request(9, body.email_label, "incoming", body);
  rows = [...rows, row];
  return route.fulfill({ status: 201, json: row });
});
await page.route((u) => /\/request-activity$/.test(u.pathname), (route) => {
  const body = route.request().postDataJSON();
  posts.push(body);
  const status = { response: "closed", close: "closed", not_request: "closed", partial: "partial", reopen: "open" }[body.kind];
  closed = [...closed, ...rows.filter((r) => r.id === body.request_id)];
  rows = status === "closed" ? rows.filter((r) => r.id !== body.request_id)
    : body.kind === "reopen" ? [...rows, closed.at(-1)] : rows.map((r) => (r.id === body.request_id ? { ...r, status } : r));
  return route.fulfill({ status: 201, json: {} });
});

try {
  await page.goto(BASE);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(/\/c\//);
  assert((await (await page.request.get(BASE + API)).json()).is_synthetic);
  if (THEME) await page.evaluate((theme) => localStorage.setItem("caseorg:appearance", JSON.stringify({ theme, rows: "comfortable", motion: "system" })), THEME);

  // An email with a later message from someone else in its thread, one you sent, and a third.
  const list = (await (await page.request.get(`${BASE}${API}/correspondence?sort=sent&limit=200`)).json()).results;
  let asks;
  for (const m of list.filter((x) => x.direction === "incoming")) {
    const thread = (await (await page.request.get(`${BASE}${API}/correspondence/${m.label}/conversation`)).json()).messages;
    const at = thread.findIndex((x) => x.label === m.label);
    const reply = thread.slice(at + 1).find((x) => x.sent_at && x.from[0]?.address !== m.from[0]?.address);
    if (reply) { asks = { ...m, reply }; break; }
  }
  assert(asks, "the demo needs a thread with an answer");
  const sent = list.find((m) => m.direction === "outgoing" && m.label !== asks.reply.label);
  rows = [request(1, sent.label, "outgoing", { subject: "Send the signed inspection report", deadline: "2024-05-10", deadline_source: "the email itself" }),
    request(2, sent.label, "outgoing", { subject: "Name the crew on site", asked_by: "you" })];
  // The preview's own list may be older than the "labels" question, so it is answered here from the real list.
  let labels;
  await page.route((u) => u.pathname === `${API}/correspondence` && u.searchParams.has("labels"), (route) => {
    labels = new URL(route.request().url()).searchParams.get("labels").split(",");
    const results = list.filter((m) => labels.includes(m.label));
    return route.fulfill({ json: { results, count: results.length, limit: 200, offset: 0, total: list.length } });
  });

  // Add a request to an email someone sent.
  await page.goto(`${BASE}/c/C1/correspondence/${asks.label}`);
  await page.getByRole("button", { name: `More actions for ${asks.label}` }).click();
  await page.getByRole("menuitem", { name: "Add a request…" }).click();
  const form = page.getByRole("dialog", { name: "Add a request" });
  assert(await form.getByRole("radio", { name: "Them" }).isChecked(), "someone else sent it, so they ask");
  await form.getByLabel("What is asked").fill("Send the access schedule");
  if (!await form.getByLabel("Who has to answer").inputValue()) await form.getByLabel("Who has to answer").fill("Jordan Lee");
  await shot("request-form");
  await check("request-form");
  await form.getByRole("button", { name: "Save request" }).click();
  await form.waitFor({ state: "hidden" });
  assert.equal(posts[0].email_label, asks.label);
  assert.equal(posts[0].asked_by, "them");
  const band = page.getByRole("region", { name: "Open requests in this email" });
  await band.getByText("Send the access schedule").waitFor();
  assert.match(await band.innerText(), /Asks you for something/);
  await shot("band");
  await check("band");
  await page.setViewportSize({ width: 1100, height: 800 });
  await settle();
  const right = async (what) => { const box = await what.boundingBox(); return box.x + box.width; };
  assert(await right(band.getByRole("button", { name: /^More for/ })) <= await right(band), "the band's buttons fit at 1100");
  await small("band-1100");
  console.log("PASS a request added to an email shows in a band above its text");

  // Marks and the filter in the list.
  await page.getByRole("button", { name: "All correspondence", exact: true }).click();
  await page.getByRole("button", { name: "Add filter" }).waitFor();
  const clear = page.getByRole("button", { name: "Clear all", exact: true });
  if (await clear.isVisible()) await clear.click(); // the list keeps its filter from last time
  const row = (label) => page.locator(".corr-table tbody tr").filter({ has: page.getByText(label, { exact: true }) }).first();
  await page.locator(".corr-table .request-marks").first().waitFor();
  assert.match(await page.locator(".corr-table").innerText(), /1 overdue[\s\S]*You asked for 2 things/);
  await shot("marks");
  await check("marks");
  await small("marks-1100");
  await page.getByRole("button", { name: "Add filter" }).click();
  await page.getByText("Asks you, still open").last().click();
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelectorAll(".corr-table .request-marks").length === 1);
  assert.deepEqual(labels, [asks.label]);
  assert.equal(await page.locator(".corr-table tbody tr").count(), 1);
  await shot("filter");
  await check("filter");
  await clear.click(); // and must not keep this one
  await page.waitForFunction(() => document.querySelectorAll(".corr-table .request-marks").length === 2);
  console.log("PASS rows say what is open, and the filter leaves only those");

  // Answered: later messages of the thread are offered, nothing is picked.
  await row(asks.label).click();
  await band.getByRole("button", { name: "Answered: Send the access schedule" }).click();
  const how = page.getByRole("dialog", { name: "How was it answered?" });
  const answer = how.getByRole("radio", { name: new RegExp(asks.reply.label) });
  await answer.waitFor();
  assert.equal(await how.getByRole("radio", { checked: true }).count(), 0);
  assert(await how.getByRole("button", { name: "Save" }).isDisabled());
  await how.getByRole("radio", { name: "In another message or letter" }).check();
  await how.getByRole("combobox", { name: "Message or letter" }).click();
  await page.locator(".ant-select-item-option").first().waitFor();
  await shot("answered");
  await page.keyboard.press("Escape");
  if (!await how.isVisible()) await band.getByRole("button", { name: "Answered: Send the access schedule" }).click();
  await answer.check();
  await check("answered");
  await how.getByRole("button", { name: "Save" }).click();
  await how.waitFor({ state: "hidden" });
  assert.deepEqual(posts.at(-1), { request_id: 9, kind: "response", closes: true, email_label: asks.reply.label });
  await band.waitFor({ state: "detached" });
  console.log("PASS Answered links the reply and closes the request; the band goes");

  // Not a request, and Undo; then a failure says so.
  await page.goto(`${BASE}/c/C1/correspondence/${sent.label}`);
  await band.getByRole("button", { name: "More for Name the crew on site" }).click();
  await page.getByRole("menuitem", { name: "Not a request" }).click();
  await band.getByText("Name the crew on site").waitFor({ state: "detached" });
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await band.getByText("Name the crew on site").waitFor();
  assert.deepEqual(posts.slice(-2).map((p) => p.kind), ["not_request", "reopen"]);
  fail = true;
  await page.reload();
  await page.getByText("Requests could not be loaded.").waitFor();
  await shot("failed-to-load");
  fail = false;
  await page.getByRole("button", { name: "Retry" }).click();
  await band.waitFor();
  console.log("PASS Not a request can be undone, and a failure offers Retry");
  assert.deepEqual(errors, []);
} catch (error) {
  console.error(page.url(), errors, (await page.locator("body").innerText()).slice(-900));
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/failed.png` });
  throw error;
} finally {
  await browser.close();
}
