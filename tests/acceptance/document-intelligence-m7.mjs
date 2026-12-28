// Use only a disposable stack seeded by seed-document-intelligence-m7.py.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";

const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require(process.env.PLAYWRIGHT_PATH || "playwright");
const { BASE, CHROMIUM_PATH, DEMO_USERNAME, DEMO_PASSWORD, M7_FIXTURE } = process.env;
assert(BASE && DEMO_USERNAME && DEMO_PASSWORD && M7_FIXTURE, "Set the isolated stack and fixture environment.");
assert(["127.0.0.1", "localhost"].includes(new URL(BASE).hostname), "Use a loopback development server.");
const fixture = JSON.parse(await readFile(M7_FIXTURE, "utf8"));
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 980 } });
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 500) errors.push(`HTTP ${response.status()} ${new URL(response.url()).pathname}`);
  });
  const button = (name, root = page) => root.getByRole("button", { name, exact: true });
  const check = (name, root = page) => root.getByRole("checkbox", { name });
  const link = (name, root = page) => root.getByRole("link", { name });
  const body = "/c/C1";
  const timeline = `${body}/analysis/timeline?event=${fixture.event}&account=${fixture.account}`;
  const documents = `${body}/analysis/documents`;
  const query = () => new URL(page.url()).searchParams;

  await page.goto(BASE);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button("Sign in").click();
  await page.waitForURL(/\/c\//);
  const response = await page.request.get(`${BASE}/api/proceedings/C1`);
  assert(response.ok() && (await response.json()).is_synthetic, "Use a synthetic case only.");

  await page.goto(BASE + timeline);
  await page.getByText("Reviewed source links", { exact: true }).waitFor();
  const [first, second] = fixture.statements;
  const source = page.getByRole("button", { name: new RegExp(`^Open ${first.label},`) }).first();
  await source.click();
  await page.waitForURL((url) => url.searchParams.get("source") === first.label);
  assert.equal(query().get("anchor"), String(first.anchor));
  const statementLine = page.locator(".md-source__line--focus").filter({ hasText: first.quote });
  await statementLine.waitFor();
  await page.goBack();
  const comparisonTask = link(`Open comparison task #${fixture.task}`);
  await comparisonTask.waitFor();
  await page.goForward();
  await statementLine.waitFor();
  await page.goBack();

  await comparisonTask.click();
  await page.waitForURL(`**/tasks?id=${fixture.task}`);
  for (const statement of [first, second]) {
    const ref = page.locator(`a[href^="${body}/read/${statement.label}?"][href$="anchor=${statement.anchor}"]`);
    await ref.waitFor();
    assert.match(await ref.innerText(), new RegExp(statement.label));
    await ref.click();
    await page.waitForURL((url) => url.pathname.endsWith(`/read/${statement.label}`) &&
      url.searchParams.get("anchor") === String(statement.anchor));
    await page.locator(".md-source__line--focus").filter({ hasText: statement.quote }).waitFor();
    await page.goBack();
  }
  await page.goBack();
  const payment = link("Accepted transaction · 2026-05-04 · CAD 50.0000");
  await payment.click();
  await page.waitForURL(`**/analysis/documents?view=accepted&decision=${fixture.payment}`);
  const ledger = page.getByRole("table", { name: "Accepted transactions" });
  const row = ledger.getByRole("row").filter({ hasText: "Synthetic payment INV-101" });
  await row.waitFor();
  await row.locator(`a[href*="anchor=${fixture.payment_anchor}"]`).click();
  await page.waitForURL((url) => url.pathname.includes("/read/") &&
    url.searchParams.get("anchor") === String(fixture.payment_anchor));
  await page.locator("mark.src-hl--focus").filter({ hasText: /^50$/ }).waitFor();
  await page.goBack();

  await check("Select for reconciliation", row).check();
  await button("Match to invoices (1 selected)").click();
  const reconciliation = page.getByRole("dialog", { name: "Reconcile reviewed transactions" });
  await button("Add reviewed invoice", reconciliation).click();
  await reconciliation.getByLabel("Invoice passage link").fill(String(fixture.invoice_anchor));
  await button("Review passage", reconciliation).click();
  await reconciliation.getByText("Invoice INV-101. Payable CAD 120.00.", { exact: false }).waitFor();
  await reconciliation.getByLabel("Invoice reference").fill("INV-101");
  await reconciliation.getByLabel("Invoice date").fill("2026-05-01");
  await reconciliation.getByLabel("Invoice amount").fill("120");
  await reconciliation.getByLabel("Currency").fill("CAD");
  assert.equal(await button("Record reviewed invoice", reconciliation).isEnabled(), false);
  await check("I checked these invoice details against the cited passage.", reconciliation).check();
  await button("Record reviewed invoice", reconciliation).click();
  await reconciliation.getByText("CAD 120.0000 unallocated", { exact: true }).waitFor();
  await check(/Synthetic payment INV-101/, reconciliation).check();
  await reconciliation.getByLabel("Amount to allocate").fill("50");
  await button("Preview amounts", reconciliation).click();
  const preview = reconciliation.getByRole("region", { name: "Allocation preview" });
  await preview.getByText("Invoice unallocated: CAD 120.0000 before, 70.0000 after.").waitFor();
  await preview.getByText(/Transaction unallocated: 50\.0000 before, 0\.0000 after/).waitFor();
  assert.equal(await button("Confirm allocations", preview).isEnabled(), false);
  await check("I reviewed the cited sources and the resulting balances.", preview).check();
  await button("Confirm allocations", preview).click();
  await reconciliation.getByText("CAD 70.0000 unallocated", { exact: true }).waitFor();
  await button("Undo", reconciliation).click();
  await button("Confirm undo", page.getByRole("dialog", { name: "Undo this allocation?" })).click();
  await reconciliation.getByText("CAD 120.0000 unallocated", { exact: true }).waitFor();
  await reconciliation.getByText(/Undone /).waitFor();
  await button("Close", reconciliation.locator(".ant-modal-footer")).click();
  console.log("PASS timeline to pinned statement, comparison task, payment, allocation preview and undo");

  await page.goto(BASE + timeline);
  await page.locator(`a[href="${documents}?view=references&anchor=${fixture.reference_anchor}"]`).click();
  await page.getByText("No named match in the reviewed material.").waitFor();
  assert.equal(await link(new RegExp(fixture.hidden_label)).count(), 0, "A foreign match must not be shown.");
  await button("Create linked search task").click();
  await button("Create search task").click();
  const openTask = link("Open search task");
  await openTask.waitFor();
  const taskUrl = await openTask.getAttribute("href");
  assert(taskUrl, "The unresolved reference has a linked task.");
  const intake = await context.newPage();
  let importedLabel;
  try {
    await intake.goto(`${BASE}${body}/evidence`);
    await button("Add files", intake).click();
    const addFiles = intake.getByRole("dialog", { name: /^Add to / });
    await addFiles.locator('.import-drop input[type="file"]').setInputFiles({
      name: "m7-delivery-packet.csv", mimeType: "text/csv", buffer: Buffer.from("date,note\n2026-05-06,reviewable fixture\n"),
    });
    const importResponse = intake.waitForResponse((response) =>
      new URL(response.url()).pathname === "/api/imports" && response.request().method() === "POST");
    await button("Add 1 file", addFiles).click();
    const uploaded = await importResponse;
    assert(uploaded.ok(), "The late synthetic attachment was imported.");
    importedLabel = (await uploaded.json()).label;
    await addFiles.getByText(/Added as/).waitFor();
  } finally {
    await intake.close();
  }
  await button("Recheck after import").click();
  await page.getByText("A named match is now available. Check it before completing the search task.").waitFor();
  await page.getByText(/Same filename/).waitFor();
  assert(importedLabel && importedLabel !== fixture.hidden_label);
  await link(`${importedLabel} · v1`).waitFor();
  assert.equal(await link(new RegExp(fixture.hidden_label)).count(), 0, "The other case's attachment remains hidden.");
  assert.equal(await openTask.getAttribute("href"), taskUrl);
  await openTask.click();
  await page.waitForURL((url) => url.pathname + url.search === taskUrl);
  await page.locator(`a[href^="${body}/read/"][href$="anchor=${fixture.reference_anchor}"]`).waitFor();
  await page.getByRole("region", { name: /^Task #/ })
    .getByRole("link", { name: "Recheck reviewed material", exact: true }).waitFor();
  const taskId = query().get("id");
  const task = await page.request.get(`${BASE}/api/proceedings/C1/tasks/${taskId}`);
  assert(task.ok());
  assert.equal((await task.json()).status, "todo");
  console.log("PASS scoped missing reference, import, recheck and retained linked task");

  await page.goto(`${BASE}${body}/read/${fixture.original}?v=1`);
  await button(`More actions for ${fixture.original}`).click();
  await page.getByRole("menuitem", { name: "Compare versions", exact: true }).click();
  const compare = page.getByRole("dialog", { name: "Compare evidence versions" });
  await compare.getByRole("combobox", { name: "Other evidence version" }).click();
  await page.locator(".ant-select-item-option").filter({ hasText: "m7-amended.pdf" }).click();
  const changes = compare.getByRole("list", { name: "Text differences" });
  await compare.getByText(/3 differences shown/).waitFor();
  await changes.getByText(/Numeric text differs/).waitFor();
  await changes.getByText("This paragraph was later removed.").waitFor();
  const repeated = changes.getByRole("listitem").filter({ hasText: "Repeated wording" });
  await repeated.getByText("The originally agreed conditions remain in effect.").waitFor();
  await link(new RegExp(fixture.amended), repeated).click();
  await page.waitForURL((url) => url.pathname.endsWith(`/read/${fixture.amended}`) &&
    url.searchParams.get("reading") === String(fixture.amended_reading) && url.searchParams.has("line"));
  await page.locator(".pdf-hl--focus").first().waitFor();
  await page.goBack();
  await compare.getByText(/3 differences shown/).waitFor();
  assert.deepEqual(errors, []);
  console.log("PASS version selector, amended document differences, pinned reading and Back");
} finally {
  await browser.close();
}
