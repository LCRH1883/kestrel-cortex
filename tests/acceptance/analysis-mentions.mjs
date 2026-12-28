// Desktop and mobile walkthrough for M3 Names and dates review against a synthetic dev stack.
// Run against an isolated seed_demo --no-files stack with the worker running. Synthetic data only.
// Seed the Kim/date fixture with alex@example.test, labelled 604-555-0123 and invoice AB-123
// in the first three Markdown sections, followed by a decomposed-text section.
// Set BASE, DEMO_USERNAME and DEMO_PASSWORD (and optional PLAYWRIGHT_PATH, CHROMIUM_PATH).
import assert from "node:assert/strict";
import { createRequire } from "node:module";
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
  const deadline = Date.now() + 90000;
  for (;;) {
    const ready = await page.request.get(BASE + "/api/health/ready", { timeout: 3000 }).catch(() => null);
    if (ready?.ok() && (await ready.json()).ok === true) break;
    assert(Date.now() < deadline && (!ready || [502, 503, 504].includes(ready.status())),
      "Development API is not ready");
    await delay(1000);
  }

  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (r) => {
    if (r.status() >= 500) errors.push(`HTTP ${r.status()} ${new URL(r.url()).pathname}`);
  });

  const button = (name) => page.getByRole("button", { name, exact: true });
  const group = async (name) => {
    await button("Add filter").click();
    await page.getByRole("checkbox", { name }).click();
    await page.keyboard.press("Escape");
  };
  const status = async (name) => {
    await page.getByRole("button", { name: /^Review status: / }).click();
    await page.getByRole("menuitem", { name }).click();
  };
  const get = async (path) => {
    const response = await page.request.get(BASE + "/api/proceedings/C1" + path);
    assert(response.ok(), `GET ${path} failed (${response.status()})`);
    return response.json();
  };

  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button("Sign in").click();
  await page.waitForURL(/\/c\//);
  assert.equal((await get("")).is_synthetic, true, "Use a synthetic case only");

  // 1. Launch Names and dates from Evidence for a synthetic Markdown file.
  await page.goto(BASE + "/c/C1/evidence", { waitUntil: "domcontentloaded" });
  const evidence = await get("/evidence");
  const notes = evidence.find((e) => e.version?.kind === "markdown");
  assert(notes, "Seed a synthetic markdown notes file first");
  await page.getByRole("checkbox", { name: "Select " + notes.label, exact: true }).check();
  // The jobs for the ticked items are in the ✦ AI view.
  await button("More actions for the selected files").click();
  await page.getByRole("menuitem", { name: "Ask AI…" }).click();
  assert(await button("Read statements").isDisabled(), "Statements button must be disabled for markdown");
  assert(!(await button("Find names and dates").isDisabled()), "Mentions button must be enabled for markdown");
  await button("Find names and dates").click();
  await page.waitForURL(/analysis\/documents\?view=names&job=/);
  await page.getByText(/Finds only names already approved in this case, not unknown people or who sent or received an email/).waitFor();
  for (const secret of ["Kim", "Alex", "Jordan", "박서연"]) {
    assert(!page.url().includes(secret), "Written names must never appear in the URL");
  }
  await page.getByRole("status").filter({ hasText: /^Completed$/ }).waitFor();

  // Preview other candidates without changing the saved name/date review.
  await button("More actions for found items").click();
  await page.getByRole("menuitem", { name: "Preview other candidates" }).click();
  await page.getByText("Unverified candidates", { exact: true }).waitFor();
  await page.getByRole("combobox", { name: "Identifier source" }).click();
  await page.locator(".ant-select-item-option-content").filter({ hasText: `${notes.label} · v1` }).click();
  await page.locator("mark").getByText("alex@example.test", { exact: true }).waitFor();
  await page.getByText(`${notes.label} · Section L1`, { exact: true }).waitFor();
  await page.getByRole("link", { name: "Open document", exact: true }).waitFor();
  await button("Next block").click();
  await page.locator("mark").getByText("604-555-0123", { exact: true }).waitFor();
  await button("Next block").click();
  await page.locator("mark").getByText("AB-123", { exact: true }).waitFor();
  await button("Previous block").click();
  await page.locator("mark").getByText("604-555-0123", { exact: true }).waitFor();
  await button("Back to names and dates").click();

  // 2. Shared-surname group: never bulk-eligible, supports link + rule-out of the other person.
  await group(/Shared name \(Alex Kim \/ Jordan Kim\)/);
  await page.waitForURL(/group=s[0-9a-f]{8}/);
  assert(!page.url().includes("Kim"), "Shared group key must be an opaque hash");
  assert.equal(await page.getByRole("region", { name: "Bulk review for single person" }).count(), 0);
  await page.getByLabel("Source passage").getByText("Kim", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Rule out this name in this case" }).click();
  await page.getByRole("checkbox", { name: /Never match .* to Jordan Kim/ }).check();
  assert(await button("This is Jordan Kim").isDisabled(), "Cannot link to a person checked for rule-out");
  await button("This is Alex Kim").click();
  await page.getByText("This group no longer has any matches under the current name rules.").waitFor();
  await button("Show all groups").click();

  // Inspect the decided row, open its cited passage in Reader, come back, and withdraw the rule-out.
  await status("Decided");
  await page.getByText("This is the person", { exact: true }).waitFor();
  await page.getByText(DEMO_USERNAME, { exact: true }).and(page.locator("bdi")).waitFor();
  await page.getByRole("link", { name: new RegExp(`${notes.label} · v1`) }).last().click();
  await page.waitForURL(new RegExp(`/c/C1/read/${notes.label}.*anchor=`));
  await page.goBack();
  await page.getByText("This is the person", { exact: true }).waitFor();
  await button("Allow again").click();
  await page.getByText("This name can be offered for this person again.").waitFor();
  await button("Add filter").click();
  await page.getByRole("checkbox", { name: /Shared name \(Alex Kim \/ Jordan Kim\)/ }).waitFor();
  await page.keyboard.press("Escape");

  // 3. Single-person group: bulk review links both occurrences of Jordan Kim in one step.
  await status("To review");
  await group(/^Jordan Kim/);
  const bulkRegion = page.getByRole("region", { name: "Bulk review for single person" });
  await bulkRegion.waitFor();
  await bulkRegion.getByRole("checkbox").check();
  await button("This is Jordan Kim (2)").click();
  await page.getByText("No matching rows for this filter").waitFor();

  // 4. Ambiguous date: keep wording to decide later, then finalize the reading from Decide later.
  await group(/^Ambiguous dates/);
  await page.getByText(/Ambiguous date wording/).waitFor();
  await button("Keep wording, decide later").click();
  await page.getByText("No matching rows for this filter").waitFor();
  await status("Decide later");
  await page.getByText("Wording kept to decide later", { exact: true }).waitFor();
  await button("Use 3 Apr 2025").click();
  await page.getByText("No matching rows for this filter").waitFor();

  // 5. Next to review jumps across groups to a remaining undecided item.
  await button("Next to review").click();
  await page.waitForURL(/row=/);
  await page.getByLabel("Source passage").waitFor();

  // 6. Unread text group explains why the unnormalized block was skipped with no write buttons.
  await group(/^Not read/);
  await page.getByText("This block was not scanned", { exact: true }).waitFor();
  await page.getByText(/unnormalized characters/i).waitFor();
  assert.equal(await button("Not a person's name").count(), 0);

  // 7. Mobile viewport (390x844): drill into a remaining date and decide it cleanly.
  await page.setViewportSize({ width: 390, height: 844 });
  await button("More actions for found items").click();
  await page.getByRole("menuitem", { name: "Preview other candidates" }).click();
  await page.getByRole("combobox", { name: "Identifier source" }).click();
  await page.locator(".ant-select-item-option-content").filter({ hasText: `${notes.label} · v1` }).click();
  await page.locator("mark").getByText("alex@example.test", { exact: true }).waitFor();
  await button("Next block").click();
  await page.locator("mark").getByText("604-555-0123", { exact: true }).waitFor();
  await button("Back to names and dates").click();
  await group(/^Dates/);
  await page.getByRole("button", { name: /^4 March 2025/ }).click();
  await button("Back to list").waitFor();
  await button("Use 4 Mar 2025").click();
  await page.getByRole("button", { name: "2025년 3월 4일", exact: true }).waitFor();

  // 8. Cross-case isolation: the same scan id is denied in another proceeding.
  const jobId = new URL(page.url()).searchParams.get("job");
  assert(jobId, "Expected job id in URL");
  const cross = await page.request.get(`${BASE}/api/proceedings/C2/intelligence/jobs/${jobId}/mentions`);
  assert.equal(cross.status(), 404, "Cross-case mention access must return 404");

  assert.deepEqual(errors, [], "Unexpected browser or server errors: " + errors.join("; "));
  console.log("PASS Names and dates review (shared surname, rule-out/withdraw, bulk, ambiguous date, next, unread, mobile)");
} finally {
  await browser.close();
}
