// "Find in the order" browser check, on a made-up case it starts itself with a made-up two-page order without an
// application. AI is asked through the screen; what it finds is accepted, changed first, and dismissed, and the check
// reads that nothing is listed before Accept and that the link opens the order at its page. It also decides one in the Inbox.
//
// It is off in the app: term_finder.ON is empty until a blind set has passed. Then this checks only that it is not offered
// and is refused. For the whole check, run the scratch copy (server and worker) with ON = {"qwen3.5:4b-q4_K_M"}.
//
// The AI is a stand-in started here, unless AI_URL names an Ollama server with AI_MODEL (qwen3.5:4b-q4_K_M). Its profile is
// added to the installation under test and removed at the end, so use a scratch copy with a worker (manage.py qcluster).
// The case goes to the Trash at the end. Setup and options as in order-requirements.mjs:
//   DEMO_USERNAME=… DEMO_PASSWORD=… node tests/acceptance/find-in-order.mjs <screenshot-dir>
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM ?? "/tmp/caseorg-acc/package.json")("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const code = `QA-FIND-${Date.now() % 100000}`;
const label = "Lee v. Northgate (made up)";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
page.setDefaultTimeout(10000);
const errors = [];
page.on("console", (m) => { if (m.type() === "error") errors.push(`${m.text()} ${m.location()?.url ?? ""}`); });
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
let failures = 0;
const check = (name, ok, extra = "") => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? ` — ${extra}` : ""}`);
  if (!ok) failures++;
};

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/(c\/|cases|case|$)/, { timeout: 30000 });
await page.waitForLoadState("networkidle").catch(() => {});

const send = async (method, path, data) => {
  const token = (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
  const res = await ctx.request.fetch(`${base}/api/${path}`, { method, data, headers: { "X-CSRFToken": token } });
  if (!res.ok()) throw new Error(`${method} ${path}: ${res.status()} ${(await res.text()).slice(0, 300)}`);
  return res.status() === 204 ? null : res.json();
};
const P = `proceedings/${code}`;
const requirements = async () => (await send("GET", `${P}/order-requirements`)).requirements;
const day = (today, n) => { const d = new Date(`${today}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const section = page.getByRole("region", { name: "What the orders require" });
const row = (text) => section.locator("tr", { hasText: text });
const panel = page.locator(".court-panel").filter({ visible: true });
const dialog = page.getByRole("dialog").filter({ visible: true }).last();
const settle = async () => { await page.waitForLoadState("networkidle", { timeout: 6000 }).catch(() => {}); await page.waitForTimeout(500); };
const pick = async (field, option) => {
  await dialog.getByLabel(field, { exact: true }).click();
  await page.locator(".ant-select-item-option").filter({ visible: true, hasText: option }).first().click();
};
const axe = process.env.AXE ? readFileSync(process.env.AXE, "utf8") : "";
async function look(name) {
  await settle();
  await page.screenshot({ path: `${out}/${name}.png` });
  if (axe) {
    await page.evaluate(axe);
    const found = await page.evaluate(async () => (await window.axe.run({ include: [[".court-list"], [".court-panel"], [".ant-modal"]].filter(([s]) => document.querySelector(s)) }, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"], resultTypes: ["violations"] }))
      .violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html.slice(0, 110)).join(" ;; ")}`));
    check(`axe: ${name}`, found.length === 0, found.join(" | "));
  }
  if (!process.env.PICTURES) return;
  await page.setViewportSize({ width: 1100, height: 800 }); await page.waitForTimeout(400);
  const spill = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  check(`fits 1100: ${name}`, spill <= 1, `${spill}`);
  await page.screenshot({ path: `${out}/${name}-1100.png` });
  await page.setViewportSize({ width: 1440, height: 900 });
}

/** A made-up two-page PDF, written by hand so that nothing else is needed. */
function pdf(pages) {
  const objects = ["<</Type/Catalog/Pages 2 0 R>>", `<</Type/Pages/Count ${pages.length}/Kids[${pages.map((_, i) => `${4 + i * 2} 0 R`).join(" ")}]>>`,
    "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"];
  pages.forEach((text, i) => {
    const stream = `BT /F1 12 Tf 16 TL 72 720 Td ${text.split("\n").map((l) => `(${l.replace(/[()\\]/g, "\\$&")}) Tj T*`).join(" ")} ET`;
    objects.push(`<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents ${5 + i * 2} 0 R>>`,
      `<</Length ${stream.length}>>stream\n${stream}\nendstream`);
  });
  let body = "%PDF-1.4\n";
  const at = objects.map((o, i) => { const start = body.length; body += `${i + 1} 0 obj${o}endobj\n`; return start; });
  const xref = body.length;
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${at.map((n) => `${String(n).padStart(10, "0")} 00000 n \n`).join("")}`;
  return Buffer.from(`${body}trailer<</Size ${objects.length + 1}/Root 1 0 R>>\nstartxref\n${xref}\n%%EOF`);
}


// The stand-in requires everything it is asked about, and answers slowly enough to see that it is reading.
const server = process.env.AI_URL ? null : createServer((req, res) => {
  let body = "";
  req.on("data", (d) => { body += d; });
  req.on("end", () => setTimeout(() => {
    const asked = req.url.endsWith("/api/chat") ? JSON.parse(JSON.parse(body).messages[1].content) : [];
    const short = (t) => (/names of all/.test(t) ? "Northgate must name everyone told to stop work." : "");
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify({ models: [], message: { content: JSON.stringify(asked.map((p) => ({ n: p.n, requires: true, short: short(p.text) }))) } }));
  }, 2500));
});
if (server) await new Promise((done) => server.listen(0, "127.0.0.1", done));
const aiUrl = process.env.AI_URL ?? `http://127.0.0.1:${server.address().port}`;

const ORDER = [
  "MADE-UP CASE PLAN ORDER\nTHIS COURT ORDERS that:\n1. The plaintiff shall deliver a list of documents by January 29, 2027.\n2. The trial is adjourned.\n3. Harbour Glass Ltd. shall produce its invoices by March 5.",
  "4. Northgate shall provide the names of all persons who were instructed to stop work.\n5. The defendant shall pay the costs of the motion within 30 days after they are assessed.",
];
const card = page.getByRole("group", { name: "AI suggestion" });
const waiting = async () => (await send("GET", `${P}/ai/proposals?kind=requirement&status=pending`)).proposals;

let started = false, profile;
try { whole: {
  await send("POST", "proceedings", { code, label, parties: [
    { name: "Jordan Lee (made up)", short_name: "Lee", kind: "person", role: "plaintiff", side: "ours", create_new: true },
    { name: "Northgate Property (made up)", short_name: "Northgate", kind: "organization", role: "defendant", side: "opposing", create_new: true },
  ] });
  started = true;
  profile = await send("POST", "ai/profiles", { name: "On this computer", kind: "local_ollama", destination: "local_ai", base_url: aiUrl,
    model_id: process.env.AI_MODEL ?? "qwen3.5:4b-q4_K_M", is_default: true, timeout_s: 300 });
  const token = (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
  const added = await ctx.request.post(`${base}/api/imports`, { headers: { "X-CSRFToken": token }, multipart: {
    file: { name: "case-plan-order.pdf", mimeType: "application/pdf", buffer: pdf(ORDER) },
    proceeding: code, request_id: `qa-find-${Date.now()}`, batch: `qa-find-${Date.now()}` } });
  check("made-up order file added", added.status() === 201, String(added.status()));
  await page.goto(`${base}/c/${code}/applications`);
  await section.waitFor();
  if (!(await send("GET", `${P}/order-requirements`)).find_with) {
    console.log("NOTE it is off here (term_finder.ON), so only that is checked");
    check("off: the button is not there", (await section.getByRole("button", { name: "Find in the order" }).count()) === 0);
    check("off: a requirement can still be added by hand", await section.getByRole("button", { name: "Add what an order requires" }).isVisible());
    const refusal = await send("POST", `${P}/order-requirements/find`, { version_id: 1 }).then(() => "", (e) => e.message);
    check("off: the server refuses", /409 .*not turned on/.test(refusal), refusal);
    await look("find-off");
    break whole;
  }
  await section.getByRole("button", { name: "Find in the order" }).click();
  await dialog.getByText("no made order with a file").waitFor();
  check("without an order it says what to do", true);
  await page.keyboard.press("Escape");
  await send("POST", `${P}/documents`, { display_label: "Case plan order", doc_type_code: "case_plan_order", meaningful_date: "2026-12-01", date_kind: "entered", evidence_label: (await added.json()).label });
  await page.waitForTimeout(4000); // the worker reads the file
  await page.reload();
  await section.waitFor();

  await section.getByRole("button", { name: "Find in the order" }).click();
  await dialog.getByRole("button", { name: "Start" }).waitFor();
  check("it says which AI reads the order", /stays on this computer|On this computer/.test(await dialog.innerText()));
  check("there is no AI to choose and nothing to add to the question", await dialog.locator("textarea").count() === 0 && await dialog.getByLabel("AI service").count() === 0);
  await look("find-window");
  await dialog.getByRole("button", { name: "Start" }).click();
  await dialog.getByText(/Reading the order|Waiting to start/).waitFor();
  await page.keyboard.press("Escape");
  await section.getByText("AI is reading an order").waitFor();
  check("the list says that AI is reading", true);
  await card.waitFor({ timeout: 240000 });
  const found = await waiting();
  check("it found the four things the order requires", found.map((p) => p.payload.paragraph).sort().join() === "1,3,4,5", found.map((p) => p.payload.paragraph).join(", "));
  check("words read from a scan say so", found.every((p) => /^A scan/.test(p.payload.read_from ?? "")) && /Read from a scan/.test(await card.innerText()));
  check("nothing is listed before it is accepted", (await requirements()).length === 0 && /Nothing recorded yet/.test(await section.innerText()));
  check("the first has its date and person", /Due 29 Jan 2027, as read from a scan/.test(await card.innerText()) && /Who: Jordan Lee|Who: Lee/.test(await card.innerText()) && /1 of 4/.test(await card.innerText()));
  await look("find-card");

  const list = (url) => url.pathname.endsWith(`/${P}/order-requirements`);
  await page.route(list, async (route) => { const res = await route.fetch(); await route.fulfill({ response: res, json: { ...(await res.json()), find_with: null } }); });
  await page.reload();
  await card.waitFor();
  check("turned off, what already waits is still shown and can be decided", (await section.getByRole("button", { name: "Find in the order" }).count()) === 0
    && await card.getByRole("button", { name: "Accept", exact: true }).isEnabled());
  await look("find-off-waiting");
  await page.unroute(list);
  await page.reload();
  await card.waitFor();

  await card.getByRole("link", { name: /Case plan order, page 1, para. 1/ }).click();
  await page.waitForURL(/\/read\//);
  check("its place opens the order at the page", /[?&]page=1\b/.test(page.url()), page.url().replace(base, ""));
  await page.goBack();
  await card.waitFor();
  await card.getByRole("button", { name: "Accept", exact: true }).focus();
  await page.keyboard.press("Enter");
  await card.getByText("1 of 3").waitFor();
  let rows = await requirements();
  check("Accept adds one requirement", rows.length === 1 && rows[0].due_date === "2027-01-29" && rows[0].place.page === 1 && rows[0].application === null);

  check("a date without a year is left to a person", /read yourself/.test(await card.innerText()) && /left empty/.test(await card.innerText()));
  await look("find-choose");
  await card.getByRole("button", { name: "Choose and accept…" }).click();
  check("the order's words cannot be changed", await dialog.getByLabel("What the order says").getAttribute("readonly") !== null && await dialog.getByLabel("Page", { exact: true }).isDisabled());
  await dialog.getByRole("button", { name: "Accept", exact: true }).click();
  await dialog.getByText("Say where the date comes from.").waitFor();
  await dialog.getByLabel("It is written in the order").check();
  await dialog.getByLabel("Due", { exact: true }).fill("2027-03-05");
  await dialog.getByRole("button", { name: "Accept", exact: true }).click();
  await dialog.getByText(/not written in these words/).waitFor();
  check("a date the words do not give is refused as written", true);
  await dialog.getByLabel("I worked it out").check();
  await dialog.getByLabel("Counted from").fill("2026-12-01");
  await dialog.getByLabel("How", { exact: true }).fill("The page says March 5: the first one after the order");
  check("the refusal goes once the window is changed", (await dialog.getByText(/not written in these words/).count()) === 0);
  await look("find-edit");
  await dialog.getByRole("button", { name: "Accept", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
  await panel.getByText("The page says March 5: the first one after the order").waitFor();
  check("after a change it opens in the list", (await requirements()).length === 2);

  await card.getByText("1 of 2").waitFor();
  await card.getByRole("button", { name: "Next suggestion" }).click();
  check("time counted from something is not worked out", /no day, only: “within 30 days after they are assessed”/.test(await card.innerText()), (await card.innerText()).slice(0, 200));
  await card.getByRole("button", { name: "Dismiss" }).click();
  await card.getByText("1 of 1").waitFor();
  rows = await requirements();
  check("Dismiss adds nothing", rows.length === 2 && (await waiting()).length === 1);
  await look("find-last");

  await page.goto(`${base}/c/${code}/suggestions`);
  await page.getByText(/stop work/).first().click();
  const decide = page.getByRole("button", { name: "Accept", exact: true }).filter({ visible: true }).last();
  await decide.waitFor();
  await settle();
  await page.screenshot({ path: `${out}/find-inbox.png` });
  const shown = await page.locator(".aqd-detail").innerText();
  check("the Inbox shows it in words, without ids", /Case plan order/.test(shown) && !/uuid|[0-9a-f]{8}-[0-9a-f]{4}/i.test(shown));
  await page.getByRole("button", { name: "Edit first" }).click();
  check("in the Inbox only who and the date can be changed", (await page.locator(".aqd-detail textarea").count()) === 3, String(await page.locator(".aqd-detail textarea").count()));
  await page.getByRole("button", { name: "Accept as edited" }).click();
  for (let i = 0; i < 40 && (rows = await requirements()).length < 3; i++) await page.waitForTimeout(500);
  check("accepted in the Inbox, it is in the list", rows.length === 3 && rows.some((r) => r.bound?.name.includes("Northgate") && r.place.page === 2));
  await page.goto(`${base}/c/${code}/applications?term=${rows[0].id}`);
  await panel.getByText("Made without an application").waitFor();
  check("its link opens it", true);

  if (process.env.PICTURES) {
    await send("POST", `${P}/order-requirements/find`, { version_id: (await send("GET", `${P}/order-documents`))[0].version_id });
    await page.evaluate(() => localStorage.setItem("caseorg:appearance", JSON.stringify({ theme: "dark", rows: "comfortable", motion: "system" })));
    await page.reload();
    await card.waitFor({ timeout: 240000 });
    await look("find-card-dark");
    await card.getByRole("button", { name: "Edit", exact: true }).click();
    await look("find-edit-dark");
  }
} } catch (e) {
  check("ran to the end", false, e.message.split("\n").slice(0, 3).join(" "));
  await page.screenshot({ path: `${out}/find-failed.png` }).catch(() => {});
} finally {
  if (profile) await send("DELETE", `ai/profiles/${profile.id}`).catch((e) => check("made-up AI profile removed", false, e.message));
  if (started) await send("POST", `${P}/move-to-trash`, { reason: "acceptance check" }).then(() => check("made-up case is in the Trash", true));
  await browser.close();
  server?.close();
}
// One refusal is asked for above: a date that the words do not give.
const refused = errors.findIndex((e) => /status of 400 .*\/ai\/proposals\/\d+\/accept$/.test(e));
if (refused >= 0) errors.splice(refused, 1);
check("no browser errors", errors.length === 0, [...new Set(errors)].slice(0, 5).join(" | "));
process.exit(failures ? 1 : 0);
