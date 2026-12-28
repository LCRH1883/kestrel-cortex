// Run against an isolated seed_demo --no-files development stack with the worker running.
// As in acceptance.mjs, install Playwright outside the repository. Set BASE, DEMO_USERNAME and
// DEMO_PASSWORD. In a fresh demo, prepare C1 with these commands in "python manage.py shell":
//   from django.contrib.auth import get_user_model
//   from caseorg_core.extraction.fixtures import statement_pdf, statement_xlsx
//   from caseorg_core.extraction.tests import ingest
//   actor = get_user_model().objects.get(username=__import__("os").environ["DEMO_USERNAME"])
//   ingest(actor, statement_pdf(), "statement.pdf")
//   ingest(actor, statement_xlsx(), "statement.xlsx")
// Optional third fixture for CHECK_STATEMENT_CSV=1:
//   ingest(actor, b"Date;Description;Debit;Currency\r\n\r\n01/02/2026;'Travel; rail\r\nreturn';12.34;CAD\r\n2026-02-20;Other;1.23;USD\r\n", "quotes.csv")
// Optional fourth fixture for CHECK_WORKBOOK_REVIEW=1:
//   ingest(actor, statement_xlsx(title="Workbook review"), "review-hidden.xlsx")
// Wait for both readings. This creates a run, accepts two synthetic transactions on the first
// pass and downloads an audited, temporary private CSV. Rerun to exercise the saved decisions.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFile } from "node:fs/promises";
import { setTimeout as delay } from "node:timers/promises";

const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require(process.env.PLAYWRIGHT_PATH || "playwright");
const { BASE, DEMO_USERNAME, DEMO_PASSWORD, CHROMIUM_PATH } = process.env;
assert(BASE && DEMO_USERNAME && DEMO_PASSWORD, "Set synthetic development URL and credentials");
assert(["127.0.0.1", "localhost"].includes(new URL(BASE).hostname), "Use a local development server");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(90000);
  // Vite can be live while the development API is still starting after a restart.
  const deadline = Date.now() + 90000;
  for (;;) {
    const ready = await page.request.get(BASE + "/api/health/ready", { timeout: 3000 }).catch(() => null);
    if (ready?.ok() && (await ready.json()).ok === true) break;
    assert(Date.now() < deadline && (!ready || [502, 503, 504].includes(ready.status())),
      "Development API is not ready for the walkthrough");
    await delay(1000);
  }
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (r) => {
    if (r.status() >= 500) errors.push(`HTTP ${r.status()} ${new URL(r.url()).pathname}`);
  });
  const button = (name) => page.getByRole("button", { name, exact: true });
  /** The run's documents are the second tab of the right panel. */
  const documents = () => page.getByRole("tab", { name: "Documents", exact: true }).click();
  const get = async (path) => {
    const response = await page.request.get(BASE + "/api/proceedings/C1" + path);
    assert(response.ok(), "Demo request failed");
    return response.json();
  };
  const waitForReading = async (reader, next) => {
    const deadline = Date.now() + 90000;
    let after = await get(reader);
    while (after.run?.generation !== next && Date.now() < deadline) {
      assert(["pending", "running"].includes(after.latest_run.status), "Reading did not complete");
      await delay(750);
      after = await get(reader);
    }
    assert.equal(after.run.generation, next);
    assert.equal(after.run.status, "ready");
    return after;
  };
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button("Sign in").click();
  await page.waitForURL(/\/c\//);
  assert.equal((await get("")).is_synthetic, true, "Use a synthetic case only");
  const path = "/intelligence/transactions";
  const initial = await get(path);
  assert([0, 2].includes(initial.count), "Start with the two synthetic fixtures");
  await page.goto(BASE + "/c/C1/evidence", { waitUntil: "domcontentloaded" });
  for (const label of ["EV-0001", "EV-0002"]) {
    await page.getByRole("checkbox", { name: "Select " + label, exact: true }).check();
  }
  // The jobs for the ticked items are in the ✦ AI view.
  await button("More actions for the selected files").click();
  await page.getByRole("menuitem", { name: "Ask AI…" }).click();
  await button("Read statements").click();
  await page.waitForURL(/analysis\/documents/);
  await page.getByRole("status").filter({ hasText: /^Completed$/ }).waitFor();
  await documents();
  await button("Adjust layout").first().click();
  const layout = page.getByRole("table", { name: "Statement sample" });
  await layout.getByText("Page 1", { exact: true }).waitFor();
  const footer = layout.getByRole("row").filter({ hasText: "Please check your statement" });
  assert.match(await footer.innerText(), /possible footer/);
  assert.equal(await footer.getByRole("button").count(), 0, "Loose page text cannot be a header");
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  const accepted = page.locator(".di-review [role=status]").filter({ hasText: /^Accepted$/ });
  await button("Repair").click();
  if (!initial.count) {
    await button("Needs more sources").click();
    await page.getByText("More sources needed. Verify this row before deciding.").waitFor();
    await button("Repair").focus();
    await page.keyboard.press("ArrowDown");
    await page.locator('input[value="Refund"]').waitFor();
    await button("Repair").click();
    await page.locator('input[value="Repair"]').waitFor();
    await page.getByPlaceholder("CAD").first().fill("CAD");
    await button("Accept transaction").click();
  }
  await accepted.waitFor();
  if (!initial.count) await page.getByText(DEMO_USERNAME, { exact: true }).and(page.locator("bdi")).waitFor();
  await page.getByRole("link", { name: /EV-0001 · v1 · Page/ }).last().click();
  await page.locator(".pdf-hl--focus").first().waitFor();
  await page.goBack();
  await accepted.waitFor();
  await button("Add filter").click();
  await page.getByRole("checkbox", { name: "EV-0002 · v1" }).click();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /승인/ }).first().click();
  if (!initial.count) await button("Accept transaction").click();
  await accepted.waitFor();
  await documents();
  await page.getByText("1 of 4 transactions", { exact: true }).waitFor();
  await page.getByText("1 of 2 transactions", { exact: true }).waitFor();
  await page.getByRole("button", { name: /^Review status: / }).click();
  await page.getByRole("menuitem", { name: /^Awaiting review/ }).click();
  await page.waitForURL(/status=pending/);
  await page.getByRole("button", { name: /승인/ }).first().waitFor({ state: "hidden" });
  await button("Refund").waitFor();

  // An alternative interpretation may change the proposal, never the existing decision.
  const priorJob = new URL(page.url()).searchParams.get("job");
  await documents();
  await button("Adjust layout").first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Default currency").fill("USD");
  await dialog.getByRole("button", { name: "Analyze with layout" }).click();
  await page.waitForURL((url) => url.searchParams.has("job") && url.searchParams.get("job") !== priorJob);
  await button("Repair").click();
  await accepted.waitFor();
  const changes = page.getByLabel("Changed proposal values");
  await changes.getByText("USD", { exact: true }).waitFor();
  await page.getByText("CAD", { exact: true }).waitFor();
  assert.equal(await button("Accept transaction").count(), 0);
  console.log("PASS adjusted layout shows a changed proposal and preserves the accepted currency");

  await page.getByRole("tab", { name: "Transactions" }).click();
  const table = page.getByRole("table", { name: "Accepted transactions" });
  await table.waitFor();
  await page.getByRole("group", { name: "Totals" }).getByText("220.25", { exact: true }).waitFor();
  const list = await get(path);
  assert.equal(list.count, 2);
  assert.deepEqual(list.rows.map((r) => r.position).sort(), ["PDF p. 1", "거래!C2"]);
  for (const record of list.rows) {
    if (!initial.count) assert.equal(record.reviewer, DEMO_USERNAME);
    await page.locator(`#transaction-row-${record.id}`).click();
    const stamp = page.locator(".ws-right .di-review-stamp");
    await stamp.locator(`time[datetime="${record.reviewed_at}"]`).waitFor();
    assert.equal(await stamp.locator("time").getAttribute("datetime"), record.reviewed_at);
    if (record.reviewer) assert.equal(await stamp.locator("bdi").innerText(), record.reviewer);
    else assert.match(await stamp.innerText(), /Reviewer unavailable/);
  }
  await button("More actions for found items").click();
  await page.getByRole("menuitem", { name: "Private CSV" }).click();
  const [download] = await Promise.all([page.waitForEvent("download"), button("Download CSV").click()]);
  assert.equal(download.suggestedFilename(), "private-transactions.csv");
  const csv = await readFile(await download.path(), "utf8");
  assert(!csv.split("\n")[0].includes('"reviewer"'), "Reviewer names must stay out of private CSV");
  for (const row of list.rows) {
    for (const key of ["amount", "position", "quote", "source_hash", "quote_hash"]) {
      assert(csv.includes('"' + row[key] + '"'), "Missing private CSV field " + key);
    }
  }
  await download.delete();
  await table.getByRole("link", { name: /EV-0002/ }).click();
  const cell = page.locator("mark.src-hl--focus").first();
  await cell.waitFor();
  assert.equal(await cell.innerText(), "10.25");
  // A linked cell must remain visible as the reader side panels and header reflow.
  for (const width of [390, 320, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.waitForFunction(() => {
      const mark = document.querySelector("mark.src-hl--focus");
      const visible = mark?.closest(".src-pane__body")?.getBoundingClientRect();
      const bounds = mark?.getBoundingClientRect();
      const title = document.querySelector(".page-title")?.getBoundingClientRect();
      const lead = document.querySelector(".page-lead")?.getBoundingClientRect();
      return bounds && visible && bounds.left >= visible.left && bounds.right <= visible.right &&
        title && lead && lead.left >= title.left && lead.right <= title.right;
    }, null, { timeout: 5000 });
  }
  const formula = page.getByRole("button", { name: "=10+5", exact: true });
  await formula.waitFor();
  const formulaCell = page.getByRole("cell").filter({ has: formula });
  await formulaCell.getByText("No stored result", { exact: true }).waitFor();
  assert.equal(await formula.innerText(), "=10+5", "Cache status must remain outside the citable text");

  // Both citation paths must pin the reading. Simulate a newer reading at save
  // time, without writing additional anchors or touching the system clipboard.
  const sheet = await get("/evidence/EV-0002/versions/1/reader");
  const anchors = BASE + "/api/proceedings/C1/anchors";
  await page.route(anchors, (route) => route.fulfill({
    status: 409, json: { detail: "This reading has changed. Reload and select the passage again." },
  }));
  async function checkCitation(units) {
    const [posted] = await Promise.all([
      page.waitForRequest((r) => r.url() === anchors && r.method() === "POST"),
      page.locator(".src-viewer").getByRole("button", { name: "Copy citation", exact: true }).click(),
    ]);
    const body = posted.postDataJSON();
    assert.equal(body.run_id, sheet.run.id);
    assert.equal(body.units, units);
    assert.equal(body.block, "s1:r2");
    assert.ok(body.end > body.start);
  }
  await cell.click();
  await checkCitation("codepoint");
  await button("Reading text").click();
  await page.locator(".src-block__text").filter({ hasText: "10.25" }).evaluate((element) => {
    window.getSelection().selectAllChildren(element);
  });
  await checkCitation("utf16");
  await page.unroute(anchors);
  await page.goBack();
  await table.waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  // The open transaction takes the whole narrow screen until the reviewer returns to the list.
  await button("Hide right panel").click();
  await table.waitFor();
  await button("Add filter").click();
  await page.getByRole("checkbox", { name: /^EV-0001/ }).click();
  await page.keyboard.press("Escape");
  await page.waitForURL(/version=/);
  await page.getByText("1 accepted", { exact: true }).waitFor();
  const showDetails = button("Show Transaction and totals");
  if (await showDetails.isVisible()) await showDetails.click();
  await page.getByRole("tab", { name: "Totals", exact: true }).click();
  await page.getByRole("region", { name: "Reconciled transaction totals by currency" })
    .getByText("210.00", { exact: true }).first().waitFor();
  await button("Hide right panel").click();
  assert.equal(await table.getByRole("link").count(), 1);
  await table.getByRole("link", { name: /EV-0001/ }).click();
  await page.locator(".pdf-hl--focus").first().waitFor();
  if (process.env.CHECK_STATEMENT_CSV === "1") {
    await page.setViewportSize({ width: 1280, height: 850 });
    const reader = "/evidence/EV-0003/versions/1/reader";
    const before = await get(reader);
    assert.equal(before.kind, "csv");
    const generation = before.latest_run.generation;
    await page.goto(BASE + "/c/C1/read/EV-0003?v=1");
    await button("CSV settings").click();
    const choose = async (name, option) => {
      await page.getByRole("combobox", { name, exact: true }).click();
      await page.getByText(option, { exact: true }).last().click();
    };
    await choose("Delimiter", "Semicolon");
    await choose("Quoting", "Single quotes");
    await button("Preview").click();
    const preview = page.getByRole("table", { name: "CSV preview" });
    await preview.getByText("Travel; rail return").waitFor();
    await preview.getByRole("rowheader", { name: "Record 3 Lines 3–4" }).waitFor();
    assert.equal(await preview.locator("mark").innerText(), "01/02/2026");
    await choose("Quoting", "No quoting");
    assert(await button("Apply settings").isDisabled(), "Changing quoting invalidates the preview");
    await choose("Quoting", "Single quotes");
    await button("Preview").click();
    await preview.getByText("Travel; rail return").waitFor();
    const [queued] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith("/EV-0003/versions/1/csv") && r.request().method() === "POST"),
      button("Apply settings").click(),
    ]);
    assert.equal(queued.status(), 202);
    const next = (await queued.json()).generation;
    assert.equal(next, generation + 1);
    const after = await waitForReading(reader, next);
    assert.equal(after.run.details.csv_options.quoting, "single");
    assert.equal(after.blocks[1].key, "s1:r3");
    assert.deepEqual([after.blocks[1].line_start, after.blocks[1].line_end], [3, 4]);
    assert.equal(after.blocks[1].text, "01/02/2026\tTravel; rail\r\nreturn\t12.34\tCAD");
    await page.getByText("Lines 3–4", { exact: true }).waitFor();
    console.log("PASS CSV quoting, multiline records, date warnings and signed re-reading");
  }
  if (process.env.CHECK_WORKBOOK_REVIEW === "1") {
    const reader = "/evidence/EV-0004/versions/1/reader";
    const before = await get(reader);
    assert.equal(before.original_name, "review-hidden.xlsx");
    assert.equal(before.kind, "xlsx");
    await page.setViewportSize({ width: 1280, height: 850 });
    await page.goto(BASE + "/c/C1/read/EV-0004?v=1");
    const changeVisibility = async (include) => {
      await button("Workbook settings").click();
      const dialog = page.getByRole("dialog");
      const rows = dialog.getByRole("checkbox", { name: /Hidden rows/ });
      assert.equal(await rows.isChecked(), !include);
      await rows.setChecked(include);
      await button("Review selection").click();
      const check = dialog.getByRole("checkbox", { name: /I reviewed these settings/ });
      await check.waitFor();
      assert(!((await dialog.innerText()).includes("Excluded row")), "Review must not preview hidden values");
      assert(await button("Start new reading").isDisabled());
      await check.check();
      const [queued] = await Promise.all([
        page.waitForResponse((r) => r.url().endsWith("/EV-0004/versions/1/workbook") && r.status() === 202),
        button("Start new reading").click(),
      ]);
      const after = await waitForReading(reader, (await queued.json()).generation);
      assert.equal(after.sha256, before.sha256);
      assert.deepEqual(after.run.details.included_hidden, include ? ["rows"] : []);
      assert(!JSON.stringify(after.blocks).includes("Excluded column"));
      assert(!JSON.stringify(after.blocks).includes("Excluded sheet"));
      await button("Excluded row").waitFor({ state: include ? "visible" : "hidden" });
      if (include) await page.getByText("Hidden in workbook", { exact: true }).first().waitFor();
    };
    // Recover the disposable fixture if a prior browser run stopped between the two readings.
    if (before.run.details.included_hidden.length) await changeVisibility(false);
    await changeVisibility(true);
    await page.setViewportSize({ width: 390, height: 844 });
    await button("Show Passages").waitFor();
    await button("Show Passage and details").waitFor();
    assert(await button("2025-03-01").evaluate((cell) => {
      const grid = cell.closest(".src-pane__body").getBoundingClientRect();
      const rect = cell.getBoundingClientRect();
      return rect.left >= grid.left && rect.right <= grid.right;
    }), "The first data column should fit next to the sheet name on a phone");
    await changeVisibility(false);
    await page.getByText(/Hidden content omitted/).waitFor();
    console.log("PASS reviewed hidden rows, explicit confirmation and mobile return to visible cells");
  }
  assert.deepEqual(errors, []);
  console.log("PASS statement review, source highlights, private CSV and mobile filtering");
} finally {
  await browser.close();
}
