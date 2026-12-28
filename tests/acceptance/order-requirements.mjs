// Order requirements browser check, on a made-up case it starts itself. Through the screens it adds what an order
// requires (exact words, page and paragraph, who, a worked-out date), changes its notes, says a later order gave more
// time, marks one done, makes the task for the other side's duty, and opens one from its address (?term=).
// It checks the counts, that a changed one stops counting, that a missing order is refused in plain words, and that
// the Calendar window lists only dates still to be met. It also records an order made without an application, first from
// a note and then from a made-up two-page PDF, and opens that order in the reader at the page. The case is moved to the Trash and erased at the end, also on failure.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   DEMO_USERNAME=… DEMO_PASSWORD=… node tests/acceptance/order-requirements.mjs <screenshot-dir>
// Optional: BASE, CHROMIUM_PATH, PLAYWRIGHT_FROM (a package.json that has Playwright), AXE (path to axe.min.js),
// PICTURES=1 (also 1100x800 and dark).
// Erasing first makes a safety backup; where the server's pg_dump is older than its database the case stays in the Trash.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM ?? "/tmp/caseorg-acc/package.json")("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const code = `QA-ORDERS-${Date.now() % 100000}`;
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
    const stream = `BT /F1 14 Tf 72 700 Td (${text}) Tj ET`;
    objects.push(`<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents ${5 + i * 2} 0 R>>`,
      `<</Length ${stream.length}>>stream\n${stream}\nendstream`);
  });
  let body = "%PDF-1.4\n";
  const at = objects.map((o, i) => { const start = body.length; body += `${i + 1} 0 obj${o}endobj\n`; return start; });
  const xref = body.length;
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${at.map((n) => `${String(n).padStart(10, "0")} 00000 n \n`).join("")}`;
  return Buffer.from(`${body}trailer<</Size ${objects.length + 1}/Root 1 0 R>>\nstartxref\n${xref}\n%%EOF`);
}

let started = false;
try {
  // A made-up case with one application, its result, and two orders.
  await send("POST", "proceedings", { code, label, parties: [
    { name: "Jordan Lee (made up)", short_name: "Lee", kind: "person", role: "plaintiff", side: "ours", create_new: true },
    { name: "Northgate Property (made up)", short_name: "Northgate", kind: "organization", role: "defendant", side: "opposing", create_new: true },
  ] });
  started = true;
  const parties = (await send("GET", "proceedings")).find((p) => p.code === code).parties;
  const [lee, northgate] = ["Lee", "Northgate"].map((n) => parties.find((p) => p.short_name === n || p.name.includes(n)).id);
  const { today } = await send("GET", `${P}/order-requirements`);
  await page.goto(`${base}/c/${code}/applications`);
  await section.waitFor();
  check("a case with no application can still record an order", await section.getByRole("button", { name: "Add what an order requires" }).isEnabled());
  await look("orders-none");
  const order = async (display_label, doc_type_code, when) => (await send("POST", `${P}/documents`, { display_label, doc_type_code, meaningful_date: when, date_kind: "entered" })).id;
  const first = await order("Order for particulars", "order_after_application", day(today, -60));
  const second = await order("Consent order", "consent_order", day(today, -20));
  const versions = await send("GET", `${P}/order-documents`);
  const at = (family) => versions.find((v) => v.family_id === family).version_id;
  const app = await send("POST", `${P}/applications`, { title: "Application for particulars of the claim", applicant_id: northgate, brought_by_other_side: true, status: "heard" });
  const result = async (family, when) => (await send("POST", `${P}/applications/${app.id}/determinations`, { source_quality: "entered_order", order_family_id: family, pronounced_on: when })).determination.id;
  const r1 = await result(first, day(today, -60));
  const r2 = await result(second, day(today, -20));
  const term = (det, family, n, data) => send("POST", `${P}/applications/${app.id}/determinations/${det}/terms`,
    { source_version_id: at(family), source_page: 1, source_paragraph: String(n), ...data });
  await term(r1, first, 1, { exact_text: "The plaintiff shall give the address of each witness.", summary: "Give the address of each witness", party_bound_id: lee, due_basis: "court", due_date: day(today, -30) });
  await term(r1, first, 2, { exact_text: "The plaintiff shall file and serve an amended notice of civil claim stating the date of each request for approval.", summary: "File an amended claim", party_bound_id: lee, due_basis: "court", due_date: day(today, -35) });
  const later = await term(r2, second, 1, { exact_text: "The time for the plaintiff to file and serve the amended notice of civil claim is extended.", summary: "File the amended claim, later date", party_bound_id: lee, due_basis: "court", due_date: day(today, -14) });
  await term(r1, first, 3, { exact_text: "The plaintiff shall deliver a list of documents.", summary: "Deliver a list of documents", party_bound_id: lee, due_basis: "court", due_date: day(today, 14) });
  await term(r1, first, 5, { exact_text: "The plaintiff shall pay the costs of the application once assessed.", summary: "Pay the costs of the application", party_bound_id: lee, due_basis: "none", trigger_event: "After costs are assessed" });
  await term(r1, first, 6, { exact_text: "The defendant shall keep all messages about the balcony work.", summary: "Keep all messages about the balcony work", party_bound_id: northgate, due_basis: "none" });
  await term(r1, first, 7, { exact_text: "Costs of the application are reserved to the trial judge.", due_basis: "none" });

  await page.goto(`${base}/c/${code}/applications/${app.id}`);
  await section.waitFor();
  check("overdue counted in words", await section.getByText("3 overdue").isVisible());

  // Add, through the window.
  await section.getByRole("button", { name: "Add what an order requires" }).click();
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  check("an empty form says what is missing", await dialog.getByRole("alert").isVisible(), await dialog.getByRole("alert").innerText());
  await pick("Order", "Order for particulars");
  await dialog.getByLabel("Page", { exact: true }).fill("2");
  await dialog.getByLabel("Paragraph", { exact: true }).fill("4");
  await dialog.getByLabel("What the order says").fill("The defendant Northgate shall deliver to the plaintiff all photographs of the site inspection within 21 days after service of this order.");
  await dialog.getByLabel("In short (optional)").fill("Hand over the site inspection photographs");
  await pick("Who must do it", "Northgate");
  await dialog.getByLabel("I worked it out").check();
  await dialog.getByLabel("Due", { exact: true }).fill(day(today, -7));
  await dialog.getByLabel("Counted from").fill(day(today, -28));
  await dialog.getByLabel("How", { exact: true }).fill("21 days after the order was served");
  await look("orders-add");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
  await row("Hand over the site").waitFor();
  const photos = (await requirements()).find((r) => r.summary.startsWith("Hand over"));
  check("saved with place, person and working", photos.place.page === 2 && photos.place.paragraph === "4" && photos.bound?.side !== "ours"
    && photos.due_basis === "worked_out" && photos.due_counted_from === day(today, -28), JSON.stringify([photos.place.page, photos.due_basis]));
  check("the other side's says it is only not recorded", (await row("Hand over the site").innerText()).includes("Not recorded as done"));

  // Notes, in the same window.
  await row("Hand over the site").click();
  await panel.getByRole("button", { name: "Edit" }).click();
  await dialog.getByLabel("Notes (optional)").fill("Asked for them by letter.");
  await dialog.getByRole("button", { name: "Save" }).click();
  await dialog.waitFor({ state: "hidden" });
  await panel.getByText("Asked for them by letter.").waitFor();
  check("notes saved and shown", (await requirements()).find((r) => r.id === photos.id).notes === "Asked for them by letter.");

  // A task for the other side's duty is to check on them, and nobody's yet.
  await panel.getByRole("button", { name: "Create task" }).click();
  await panel.getByText("Check that").waitFor();
  const task = (await requirements()).find((r) => r.id === photos.id).task;
  check("task for the other side is to check on them", /^Check that .* has done this:/.test(task.title), task.title);

  // The later order gave more time.
  await row("File an amended claim").click({ button: "right" });
  await page.getByRole("menuitem", { name: /Changed by a later order/ }).click();
  await pick("What the later order requires", "File the amended claim, later date");
  await pick("What it did", "More time given");
  await look("orders-changed-window");
  await dialog.getByRole("button", { name: "Save" }).click();
  await dialog.waitFor({ state: "hidden" });
  await section.getByText("3 overdue").waitFor();

  // Done.
  await row("Give the address of each witness").click();
  await panel.getByRole("button", { name: "Mark as done…" }).click();
  await dialog.getByLabel("Day it was done").fill(day(today, -33));
  await look("orders-done-window");
  await dialog.getByRole("button", { name: "Mark as done" }).click();
  await dialog.waitFor({ state: "hidden" });
  await section.getByText("2 overdue").waitFor();
  check("done and changed stop counting", (await section.locator(".req-head").innerText()).replace(/\s+/g, " ").includes("5"), (await section.locator(".req-head").innerText()).replace(/\s+/g, " "));

  // An address opens its requirement; a changed one is shown among the past ones, with the way to the later order.
  await page.goto(`${base}/c/${code}/applications/${app.id}?term=${later.id}`);
  await panel.getByText("Changed an earlier order").waitFor();
  await look("orders-list");
  await panel.getByRole("link", { name: /Order for particulars, page 1, para. 2/ }).click();
  await panel.getByText("A later order changed this one.").waitFor();
  check("the changed one keeps its words", await panel.getByText("stating the date of each request for approval").isVisible());
  await look("orders-changed");

  // The app's own calendar lists only what is still to be met.
  await page.getByRole("button", { name: "Calendar", exact: true }).click();
  await dialog.getByRole("tab", { name: /Court and trial dates/ }).click();
  await dialog.getByRole("heading", { name: "From the orders" }).waitFor();
  const dates = dialog.getByRole("region", { name: "From the orders" });
  await look("orders-calendar");
  const listed = await dates.locator("tbody").innerText();
  check("calendar window leaves out done, changed and undated", ["Give the address", "File an amended claim", "Pay the costs"].every((t) => !listed.includes(t)) && listed.includes("Deliver a list"));
  await dates.getByRole("link", { name: "Deliver a list of documents" }).click();
  await settle();
  check("its link opens the requirement", page.url().includes("?term=") && await panel.getByText("The plaintiff shall deliver a list of documents.").isVisible()
    && await page.getByRole("dialog").filter({ visible: true }).count() === 0);

  // Keyboard: a row opens with Enter.
  await row("Pay the costs").focus();
  await page.keyboard.press("Enter");
  await panel.getByText("once assessed").waitFor();
  check("a row opens from the keyboard", true);

  // An order made without an application: from a note first.
  const add = async () => { await section.getByRole("button", { name: "Add what an order requires" }).click(); };
  await add();
  await pick("Result it belongs to", "made without an application");
  await dialog.getByLabel("What the order says").fill("The parties shall exchange witness lists.");
  await dialog.getByLabel("The order gives no date").check();
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  check("without a document the order needs a name", (await dialog.getByRole("alert").innerText()).includes("give its name"));
  await dialog.getByLabel("Name of the order").fill("Trial management direction");
  await pick("Who must do it", "Lee");
  await look("orders-direct-add");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
  await panel.getByText("Made without an application").waitFor();
  check("it opens by itself, under its own name", /\/applications\?term=\d+$/.test(page.url()) && (await row("exchange witness lists").innerText()).includes("Trial management direction"), page.url());

  // Then from the written order, with a file to read.
  const token = (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
  const added = await ctx.request.post(`${base}/api/imports`, { headers: { "X-CSRFToken": token }, multipart: {
    file: { name: "case-plan-order.pdf", mimeType: "application/pdf", buffer: pdf(["Made-up case plan order", "2. The plaintiff shall list the witnesses."]) },
    proceeding: code, request_id: `qa-orders-${Date.now()}`, batch: `qa-orders-${Date.now()}` } });
  check("made-up order file added", added.status() === 201, String(added.status()));
  await send("POST", `${P}/documents`, { display_label: "Case plan order", doc_type_code: "case_plan_order", meaningful_date: day(today, -3), date_kind: "entered", evidence_label: (await added.json()).label });
  await page.reload();
  await section.waitFor();
  await add();
  await pick("Result it belongs to", "made without an application");
  await pick("Order", "Case plan order");
  await dialog.getByLabel("Page", { exact: true }).fill("2");
  await dialog.getByLabel("Paragraph", { exact: true }).fill("2");
  await dialog.getByLabel("Made on (optional)").fill(day(today, -3));
  await dialog.getByLabel("What the order says").fill("The plaintiff shall list the witnesses.");
  await pick("Who must do it", "Lee");
  await dialog.getByLabel("It is written in the order").check();
  await dialog.getByLabel("Due", { exact: true }).fill(day(today, 5));
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
  await panel.getByRole("link", { name: /Case plan order, page 2, para. 2/ }).waitFor();
  await look("orders-direct");
  const ahead = (await send("GET", `${P}/court-ahead`)).next_deadline;
  check("it is the next deadline ahead", ahead?.source === "order_term" && ahead.application_id === null, ahead?.title);
  await panel.getByRole("link", { name: /Case plan order, page 2, para. 2/ }).click();
  await page.waitForURL(/\/read\//);
  await page.locator("canvas").first().waitFor({ timeout: 30000 });
  await settle();
  // The words are on page 2 only, so seeing them in view proves the page, not just the address.
  const words = page.getByText("2. The plaintiff shall list the witnesses.").first();
  await words.waitFor({ timeout: 15000 }).catch(() => {});
  const inView = await words.evaluate((el) => { const b = el.getBoundingClientRect(); return b.height > 0 && b.top >= 0 && b.bottom <= innerHeight; }).catch(() => false);
  check("the order opens in the reader at its page", /[?&]page=2\b/.test(page.url()) && inView, page.url().replace(base, ""));
  await page.screenshot({ path: `${out}/orders-reader.png` });
  await page.goBack();
  await panel.getByText("Made without an application").waitFor();
  check("back returns to the requirement", true);

  if (process.env.PICTURES) {
    await page.evaluate(() => localStorage.setItem("caseorg:appearance", JSON.stringify({ theme: "dark", rows: "comfortable", motion: "system" })));
    await page.goto(`${base}/c/${code}/applications/${app.id}?term=${later.id}`);
    await panel.getByText("Changed an earlier order").waitFor();
    await look("orders-list-dark");
    await section.getByRole("button", { name: "Add what an order requires" }).click();
    await dialog.getByLabel("I worked it out").check();
    await look("orders-add-dark");
  }
} catch (e) {
  check("ran to the end", false, e.message.split("\n").slice(0, 3).join(" "));
  await page.screenshot({ path: `${out}/orders-failed.png` }).catch(() => {});
} finally {
  if (started) {
    await send("POST", `${P}/move-to-trash`, { reason: "acceptance check" });
    await send("POST", `case-trash/${code}/erase`, { confirm: label }).then(() => check("made-up case erased", true),
      (e) => check("made-up case erased (it is in the Trash)", false, e.message));
  }
  await browser.close();
}
check("no browser errors", errors.length === 0, [...new Set(errors)].slice(0, 5).join(" | "));
process.exit(failures ? 1 : 0);
