// Disposable demo only. Seed with seed-evidence-linking.py before this walkthrough.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { BASE, CHROMIUM_PATH, DEMO_USERNAME, DEMO_PASSWORD, PLAYWRIGHT_PATH } = process.env;
assert(BASE && DEMO_USERNAME && DEMO_PASSWORD && ["localhost", "127.0.0.1"].includes(new URL(BASE).hostname));
const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(PLAYWRIGHT_PATH || "playwright");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const page = await browser.newPage({ viewport: { width: 1520, height: 1024 } });
page.setDefaultTimeout(20000);
const button = (name) => page.getByRole("button", { name, exact: true });
const claim = BASE + "/c/C1/claims/A1709";
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
try {
  await page.goto(BASE);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button("Sign in").click();
  await page.waitForURL(/\/c\//);
  const proceeding = await page.request.get(BASE + "/api/proceedings/C1");
  assert(proceeding.ok() && (await proceeding.json()).is_synthetic);
  await page.goto(claim + "?link_fact=P1709");
  const region = page.getByRole("region", { name: "Find evidence" });
  const findButton = region.getByRole("button", { name: "Search", exact: true });
  const research = region.getByRole("link", { name: "Search words and meaning" });
  assert.equal(await research.getAttribute("href"), "/c/C1/search?mode=hybrid&kinds=evidence_passage&notes=0");
  let automaticSearches = 0;
  const trackSearch = (request) => {
    if (new URL(request.url()).pathname === "/api/proceedings/C1/search") automaticSearches++;
  };
  page.on("request", trackSearch);
  await research.click();
  await page.getByRole("heading", { name: "Search", exact: true }).waitFor();
  assert.equal(automaticSearches, 0);
  page.off("request", trackSearch);
  await page.goBack();
  await page.waitForURL((url) => url.searchParams.get("link_fact") === "P1709");
  console.log("PASS scoped research opens without sending fact text or running a search");
  const cutoff = region.getByLabel("Available by");
  await cutoff.fill("2026-05-08");
  await findButton.click();
  await region.getByText(/0 candidates/).waitFor();
  await cutoff.fill("2026-05-09");
  await findButton.click();
  await region.getByText(/First documented receipt .*(May|2026-05-09)/).waitFor();
  assert.equal(await region.getByRole("link", { name: /Review link ·/ }).count(), 0);
  await cutoff.fill("");
  console.log("PASS receipt cutoff excludes future copies and creates no proposal");
  await findButton.click();
  await region.getByText(/11:32/).waitFor();
  await page.evaluate(() => {
    navigator.clipboard.writeText = async (text) => { window.researchClipboard = text; };
  });
  await region.getByRole("button", { name: /Copy reference R-1709/i }).click();
  assert.match(await page.evaluate(() => window.researchClipboard), /^R-1709$/i);
  assert.doesNotMatch(await region.innerText(), /R-1710|13:47/);
  const original = await region.locator('a[href*="anchor="]').getAttribute("href");
  const anchor = new URL(original, BASE).searchParams.get("anchor");
  assert(anchor);
  const firstReview = region.getByRole("link", { name: /Review link ·/ });
  const firstReviewHref = await firstReview.getAttribute("href");
  await firstReview.click();
  await page.locator(".aqd-quote").filter({ hasText: /11:32/ }).waitFor();
  const accept = page.locator(".aqd-detail").getByRole("button", { name: "Accept", exact: true });
  if (await accept.count()) await accept.click();
  await page.locator('.aqd-detail a[href*="A1709?use="]').click();
  await page.waitForURL((url) => url.searchParams.get("anchor") === anchor);
  await page.locator('.cl-row[data-use-id] a[href*="/read/"]').click();
  await page.locator("mark.src-hl--focus").filter({ hasText: /11:32/ }).first().waitFor();
  await page.goBack();
  console.log("PASS receipt proposition, Inbox review and exact original credit row");
  await button("Propose credit event").click();
  await page.getByText(/Ledger reports first credit for R-1709/).first().waitFor();
  const decide = page.locator(".sg-review").getByRole("button", { name: "Accept", exact: true });
  const [decision] = await Promise.all([
    page.waitForResponse((response) => response.request().method() === "POST"
      && /\/analysis\/suggestions\/[^/]+\/review$/.test(new URL(response.url()).pathname)),
    decide.click(),
  ]);
  assert.equal(decision.status(), 200);
  await decision.finished();
  await page.goto(claim + "?tab=chronology");
  await page.getByText("Ledger reports first credit for R-1709").first().waitFor();
  await page.getByText(/11:32/).first().waitFor();
  console.log("PASS separate timeline review and claim chronology");

  await page.goto(new URL(original, BASE).href);
  await page.getByRole("button", { name: /^Related claims/ }).waitFor();
  await page.getByRole("button", { name: /^Related propositions/ }).waitFor();
  await page.getByText("Related events", { exact: true }).click();
  const relatedEvent = page.getByRole("link", { name: "Ledger reports first credit for R-1709", exact: true });
  await relatedEvent.click();
  await page.waitForURL((url) => url.pathname === "/c/C1/chronology" && url.searchParams.has("event"));
  console.log("PASS selected passage links to its reviewed timeline event");

  const casePath = BASE + "/c/C1";
  const matrixUrl = casePath + "/analysis/matrix?claim=A1709";
  const matrixApi = BASE + "/api/proceedings/C1/analysis/issue-matrix?claim=A1709";
  const activePleading = async () => {
    const response = await page.request.get(matrixApi);
    assert(response.ok());
    const [allegation] = (await response.json()).claims;
    const operative = allegation.register_pleaded.filter((paragraph) => paragraph.family_title === "Orchard receipt pleading");
    assert.equal(operative.length, 1);
    const [paragraph] = operative;
    return paragraph;
  };

  const pleadingRow = page.getByRole("row").filter({ has: page.getByRole("link", { name: "A1709", exact: true }) });
  await page.goto(matrixUrl);
  const before = await activePleading();
  assert.equal(before.label, "7");
  assert.match(before.text, /before noon/);
  await pleadingRow.getByText(before.text, { exact: true }).waitFor();

  await page.goto(casePath + "/documents/" + before.family_id);
  await button("Compare versions").click();
  const comparison = page.getByRole("dialog", { name: /^What changed/ });
  await comparison.getByText(/before noon on 8 May 2026/).waitFor();
  await comparison.getByText(/by 10:00 on 8 May 2026/).waitFor();
  await comparison.getByRole("checkbox", { name: /Make the amended version the current one/ }).check();
  await comparison.getByRole("button", { name: /^Apply/ }).click();
  await comparison.waitFor({ state: "hidden" });

  await page.goto(matrixUrl);
  const after = await activePleading();
  assert.equal(after.label, "8(b)");
  assert.match(after.text, /by 10:00/);
  await pleadingRow.getByText(after.text, { exact: true }).waitFor();
  assert.equal(await pleadingRow.getByText(before.text, { exact: true }).count(), 0);

  await page.goto(claim + "?link_fact=P1709");
  await region.getByText("This fact is unavailable. Choose a current target.").waitFor();
  assert.equal(await findButton.isEnabled(), false);
  await page.goto(claim + "?link_fact=P1710");
  await findButton.click();
  await region.getByText(/11:32/).waitFor();
  const amendedReview = region.getByRole("link", { name: /Review link · pending/i });
  await amendedReview.waitFor();
  assert.notEqual(await amendedReview.getAttribute("href"), firstReviewHref);
  assert.equal(new URL(await region.locator('a[href*="anchor="]').getAttribute("href"), BASE).searchParams.get("anchor"), anchor);

  const resumedReview = await amendedReview.getAttribute("href");
  let automaticEvidenceSearches = 0;
  const trackEvidenceSearch = (request) => {
    if (new URL(request.url()).pathname.endsWith("/intelligence/find-evidence")) automaticEvidenceSearches++;
  };
  page.on("request", trackEvidenceSearch);
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await region.getByText(/11:32/).waitFor({ state: "hidden" });
  await findButton.waitFor();
  assert.equal(await region.getByText(/candidates ·/).count(), 0);
  assert.equal(automaticEvidenceSearches, 0);
  page.off("request", trackEvidenceSearch);

  await page.goto(new URL(resumedReview, BASE).href);
  const inboxLink = page.locator(".aqd-quote").filter({ hasText: /11:32/ });
  await inboxLink.waitFor();
  let finishRead;
  const pausedRead = new Promise((resolve) => { finishRead = resolve; });
  const inboxPath = "**/api/proceedings/C1/inbox/suggestions?**";
  await page.route(inboxPath, async (route) => {
    await pausedRead;
    await route.continue();
  });
  const readStarted = page.waitForRequest((request) => {
    const url = new URL(request.url());
    return url.pathname.endsWith("/inbox/suggestions") && url.searchParams.has("link_claim");
  });
  try {
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await readStarted;
    await inboxLink.waitFor({ state: "hidden" });
    assert.equal(await page.getByRole("list", { name: "AI suggestions" }).count(), 0);
  } finally {
    finishRead();
  }
  await inboxLink.waitFor();
  await page.unroute(inboxPath);
  console.log("PASS foreground access checks hide stale search results and review rows without resubmitting Find evidence");

  await page.goto(claim + "?tab=chronology");
  await page.getByText("Ledger reports first credit for R-1709").first().waitFor();
  await page.goto(new URL(original, BASE).href);
  await page.locator("mark.src-hl--focus").filter({ hasText: /11:32/ }).first().waitFor();
  assert.deepEqual(errors, []);
  console.log("PASS amendment switches the current paragraph and fact while the original citation stays pinned");
} catch (error) {
  console.error(page.url(), (await page.locator("body").innerText()).slice(-1400));
  throw error;
} finally {
  await browser.close();
}
