// Use the Playwright setup in acceptance.mjs and a fresh disposable stack with seed_demo loaded.
// BASE=http://127.0.0.1:<port> DEMO_USERNAME=<demo> DEMO_PASSWORD=<password> node tests/acceptance/evidence-flags.mjs
// PLAYWRIGHT_PATH and CHROMIUM_PATH are optional overrides. Reset the disposable seed before rerunning.
// This walk-through writes flags, a proposition, an event and an evidence use to synthetic C1.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { BASE: base, DEMO_USERNAME, DEMO_PASSWORD, CHROMIUM_PATH } = process.env;
assert.ok(base && DEMO_USERNAME && DEMO_PASSWORD, "Set BASE and the synthetic demo credentials");
assert.ok(["127.0.0.1", "localhost", "[::1]"].includes(new URL(base).hostname), "Use a disposable loopback stack");
const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const code = "C1";
const label = "EV-0042";
const claim = "A7";
const pdfPage = 3;
const evidence = `${base}/c/${code}/evidence`;
const reader = `${base}/c/${code}/read/${label}?v=1&page=${pdfPage}`;
const api = `${base}/api/proceedings/${code}`;
const note = "Acceptance passage classification";
const proposition = "The consultant requested a revised work schedule.";
const description = "The consultant asked for the revised schedule to be sent.";
const explanation = "Synthetic acceptance link from the selected lines.";
const words = (value) => value.trim().replace(/\s+/g, " ");
const errors = [];
const viewport = { width: 1440, height: 900 };

async function openPage(context) {
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  page.setDefaultNavigationTimeout(90000);
  page.on("pageerror", (error) => errors.push(error.message));
  return page;
}

const button = (root, name) => root.getByRole("button", { name, exact: true });
const quoted = (root) => root.getByLabel("Quoted passage (as stored)", { exact: true });
const passageFlag = (root) => button(root, `Importance for passage in ${label}`);
const flaggedRows = (page) => page.getByRole("region", { name: "Files and passages with importance" });

async function read(context, url) {
  const response = await context.request.get(url);
  assert.equal(response.status(), 200, `GET ${url}`);
  return response.json();
}

async function posted(page, endpoint, action, status = 201) {
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url() === endpoint && r.request().method() === "POST"),
    action(),
  ]);
  if (response.status() !== status) {
    assert.equal(response.status(), status, `POST ${endpoint}: ${await response.text()}`);
  }
  if (status !== 204) return response.json();
}

async function selectLines(page) {
  await page.locator(".textLayer span").first().waitFor({ state: "attached" });
  const picker = page.getByRole("group", { name: /Stored text lines/ });
  if (!(await picker.isVisible())) await button(page, "Passages on this page").click();
  const lines = picker.getByRole("checkbox");
  for (const index of [0, 1]) {
    const line = lines.nth(index);
    if (!(await line.isChecked())) {
      await line.focus();
      await page.keyboard.press("Space");
    }
  }
  await page.getByRole("button", { name: /Use lines 1–2/ }).click();
  const bar = page.locator(".pdf-reader__selection");
  const quote = words(await bar.locator(".preview").getAttribute("title"));
  assert.ok(quote.length > 10, "Expected the fixture's first two stored lines");
  return { bar, quote };
}

async function choose(root, page, name, option, search) {
  const select = root.getByRole("combobox", { name, exact: true });
  await select.click();
  if (search) await select.fill(search);
  await page.locator(".ant-select-dropdown:visible").getByText(option, { exact: typeof option === "string" }).click();
}

async function expectCount(page, count) {
  await page.getByText(`${count} marked ${count === 1 ? "item" : "items"}`, { exact: true }).waitFor();
  await flaggedRows(page).and(page.locator('[aria-busy="false"]')).waitFor();
  const links = flaggedRows(page).getByRole("link", { name: label, exact: true });
  if (count > 0) await links.nth(count - 1).waitFor();
  else await links.first().waitFor({ state: "hidden" });
  assert.equal(await links.count(), count);
}

function assertPassage(record, anchorId, quote) {
  assert.deepEqual(
    [record.anchor_id, record.label, record.version, record.page_start, words(record.quote)],
    [anchorId, label, 1, pdfPage, quote],
  );
}

try {
  const context = await browser.newContext({ viewport });
  const page = await openPage(context);
  await page.goto(base);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button(page, "Sign in").click();
  await page.waitForURL(/\/c\//);
  const cases = await read(context, `${base}/api/proceedings`);
  assert.ok(cases.find((item) => item.code === code)?.is_synthetic === true, "Only run against synthetic C1");
  const flagsApi = `${api}/evidence-flags`;
  assert.equal((await read(context, `${flagsApi}?label=${label}`)).count, 0, "Start with a fresh seed");

  await page.goto(`${evidence}?view=all&q=${label}`);
  const evidenceRow = page.locator(`tr[data-row-key="${label}"]`);
  const setImportance = page.getByRole("menuitem", { name: "Set importance…", exact: true });
  const fileDialog = page.getByRole("dialog", { name: "Set importance", exact: true });
  const fileNote = "Synthetic file importance note";
  assert.equal(await evidenceRow.getByRole("button", { name: /importance/i }).count(), 0);
  await button(evidenceRow, `Actions for ${label}`).click();
  await setImportance.click();
  assert.equal(await fileDialog.getByRole("radio", { name: "Important", exact: true }).isChecked(), true);
  await fileDialog.getByRole("radio", { name: "Potential", exact: true }).check();
  await fileDialog.getByLabel("Importance note (optional)", { exact: true }).fill(fileNote);
  await posted(page, flagsApi, () => button(fileDialog, "Save").click(), 204);
  await evidenceRow.getByText("Potential", { exact: true }).waitFor();
  assert.equal(await evidenceRow.getByRole("button", { name: /importance/i }).count(), 0);

  await evidenceRow.getByRole("link", { name: label, exact: true }).click({ button: "right" });
  await setImportance.click();
  assert.equal(await fileDialog.getByLabel("Importance note (optional)", { exact: true }).inputValue(), fileNote);
  await button(fileDialog, "Clear importance…").click();
  const clearDialog = page.getByRole("dialog", { name: "Clear importance?", exact: true });
  await clearDialog.getByText("Clearing importance will also delete its note.", { exact: true }).waitFor();
  await button(clearDialog, "Cancel").click();
  assert.equal(await fileDialog.getByLabel("Importance note (optional)", { exact: true }).inputValue(), fileNote);
  assert.equal((await read(context, `${flagsApi}?label=${label}&kind=file`)).count, 1);
  await button(fileDialog, "Clear importance…").click();
  await posted(page, flagsApi, () => button(clearDialog, "Clear importance").click(), 204);
  await evidenceRow.getByText("Potential", { exact: true }).waitFor({ state: "hidden" });
  await button(evidenceRow, `Actions for ${label}`).click();
  await setImportance.click();
  await posted(page, flagsApi, () => button(fileDialog, "Save").click(), 204);
  await evidenceRow.getByText("Important", { exact: true }).waitFor();

  await page.goto(reader);
  const selected = await selectLines(page);
  await selected.bar.getByRole("button", { name: /\bSet importance$/ }).click();
  const flagDialog = page.getByRole("dialog", { name: "Set importance", exact: true });
  assert.equal(words(await quoted(flagDialog).innerText()), selected.quote);
  const sourceLink = flagDialog.getByRole("link", { name: new RegExp(`^${label} v1`) });
  const anchorId = Number(new URL(await sourceLink.getAttribute("href"), base).searchParams.get("anchor"));
  assert.ok(anchorId > 0, "The passage has a stored anchor");
  const options = button(flagDialog, `Importance options for passage in ${label}`);
  await options.click();
  await posted(page, flagsApi, () => page.getByRole("menuitemradio", { name: "Critical", exact: true }).click(), 204);
  await passageFlag(flagDialog).getByText("Critical", { exact: true }).waitFor();
  await options.click();
  await page.getByRole("menuitem", { name: "Add importance note…", exact: true }).click();
  const noteDialog = page.getByRole("dialog", { name: "Add importance note", exact: true });
  await noteDialog.getByLabel("Importance note (optional)", { exact: true }).fill(note);
  await posted(page, flagsApi, () => button(noteDialog, "Save").click(), 204);
  await noteDialog.waitFor({ state: "hidden" });
  const saved = (await read(context, `${flagsApi}?label=${label}`)).results;
  assert.equal(saved.find((item) => item.anchor_id === null)?.importance, "important");
  const flaggedPassage = saved.find((item) => item.anchor_id === anchorId);
  assertPassage(flaggedPassage, anchorId, selected.quote);
  assert.deepEqual([flaggedPassage.importance, flaggedPassage.note], ["critical", note]);
  console.log("PASS file and passage flags are independent, with quote and note persisted");

  await page.goto(`${evidence}?view=all`);
  const totalImportance = await read(context, `${flagsApi}?page_size=1`);
  await page.getByRole("tab", { name: new RegExp(`^Important ${totalImportance.count}$`) }).click();
  await button(page, "Label or target").click();
  await page.getByLabel("File label", { exact: true }).fill(label);
  await button(page, "Apply filters").click();
  await expectCount(page, 2);
  await button(page, "Add filter").click();
  await page.getByRole("checkbox", { name: /^Passage/ }).click();
  await button(page, "Remove filter Evidence kind: Passage").waitFor();
  await page.getByRole("checkbox", { name: /^Critical/ }).click();
  await button(page, "Remove filter Importance: Critical").waitFor();
  await button(page, "Add filter").click();
  await page.getByLabel("Search", { exact: true }).fill(note);
  await expectCount(page, 1);
  const filteredUrl = page.url();
  const params = new URL(filteredUrl).searchParams;
  for (const [key, value] of Object.entries({ view: "flagged", kind: "passage", importance: "critical", label, q: note })) {
    assert.equal(params.get(key), value, `URL filter ${key}`);
  }

  // Open the persisted URL with an empty app cache, carrying only the authenticated session.
  const cold = await browser.newContext({ viewport, storageState: { cookies: await context.cookies(), origins: [] } });
  const reopened = await openPage(cold);
  await reopened.goto(filteredUrl);
  await expectCount(reopened, 1);
  await flaggedRows(reopened).getByText(note, { exact: true }).waitFor();
  assert.equal(words(await flaggedRows(reopened).locator("q").innerText()), selected.quote);
  await flaggedRows(reopened).getByRole("link", { name: label, exact: true }).click();
  await reopened.waitForURL((url) => url.pathname.endsWith(`/read/${label}`) &&
    url.searchParams.get("anchor") === String(anchorId) && url.searchParams.get("page") === String(pdfPage) &&
    url.searchParams.get("v") === "1");
  assert.equal(words(await quoted(reopened).innerText()), selected.quote);
  await passageFlag(reopened).getByText("Critical", { exact: true }).waitFor();
  console.log("PASS combined filters persist in the URL and the flagged passage opens from a cold cache");

  const reselected = await selectLines(reopened);
  assert.equal(reselected.quote, selected.quote);
  await reselected.bar.getByRole("button", { name: /\bLink to claim$/ }).click();
  const linkDialog = reopened.getByRole("dialog", { name: "Link a passage", exact: true });
  assert.equal(words(await quoted(linkDialog).innerText()), selected.quote);
  await choose(linkDialog, reopened, "Link to", /^A7 · /, claim);
  await linkDialog.getByLabel("Explanation").fill(explanation);
  const use = await posted(reopened, `${api}/evidence-uses`, () => button(linkDialog, "Link passage").click());
  await linkDialog.waitFor({ state: "hidden" });
  assertPassage(use, anchorId, selected.quote);
  const brief = await read(cold, `${api}/claims/${claim}/brief`);
  const claimUse = brief.evidence_uses.find((item) => item.id === use.id);
  assertPassage(claimUse, anchorId, selected.quote);
  assert.deepEqual([claimUse.claim, claimUse.direction, claimUse.explanation], [claim, "supports", explanation]);

  const draftingSelection = await selectLines(reopened);
  assert.equal(draftingSelection.quote, selected.quote);
  await draftingSelection.bar.getByRole("button", { name: /\bCreate proposition$/ }).click();
  const propDialog = reopened.getByRole("dialog", { name: "Create factual proposition", exact: true });
  assert.equal(words(await quoted(propDialog).innerText()), selected.quote);
  await propDialog.getByLabel("Factual proposition").fill(proposition);
  const created = await posted(reopened, `${api}/analysis/propositions/from-passage`,
    () => button(propDialog, "Create proposition").click());
  await propDialog.waitFor({ state: "hidden" });
  const propositionLink = reopened.getByRole("link", { name: `Open proposition ${created.local_id}`, exact: true });
  await propositionLink.waitFor();
  assert.equal(new URL(await propositionLink.getAttribute("href"), base).searchParams.get("proposition"), created.local_id);
  const uses = await read(cold, `${api}/evidence-uses?anchors=${anchorId}`);
  const contextUse = uses.find((item) => item.id === created.use.id);
  assertPassage(contextUse, anchorId, selected.quote);
  assert.equal(contextUse.direction, "context");
  assert.equal(contextUse.proposition.local_id, created.local_id);
  assert.equal(contextUse.proposition.text, proposition);
  console.log("PASS the proposition persists with context from the selected passage");

  await reopened.goto(reader);
  const eventSelection = await selectLines(reopened);
  assert.equal(eventSelection.quote, selected.quote);
  // New event opens in the reader's right panel, so the document stays readable.
  await eventSelection.bar.getByRole("button", { name: /\bNew event$/ }).click();
  const eventForm = reopened.locator(".capture-panel");
  await eventForm.waitFor();
  assert.equal(words(await eventForm.getByLabel("Wording (the quote)", { exact: true }).innerText()), selected.quote);
  await eventForm.getByRole("switch", { name: "Use my own wording" }).click();
  await eventForm.getByLabel("Wording", { exact: true }).fill(description);
  await choose(eventForm, reopened, "Issue", /^A7 · /, claim);
  const event = await posted(reopened, `${api}/events`, () => button(eventForm, "Save event").click());
  await eventForm.waitFor({ state: "hidden" });
  const storedEvent = await read(cold, `${api}/events/${event.id}`);
  assert.equal(storedEvent.description, description);
  assert.ok(storedEvent.claims.some((item) => item.case === code && item.claim === claim));
  assert.equal(storedEvent.accounts.length, 1);
  assertPassage(storedEvent.accounts[0].source, anchorId, selected.quote);
  console.log("PASS the event retains the selected passage and links to the allegation");

  await reopened.goto(filteredUrl);
  await button(reopened, "Add filter").click();
  await reopened.getByRole("checkbox", { name: /^Linked/ }).click();
  await button(reopened, "Remove filter Link status: Linked").waitFor();
  await reopened.getByRole("checkbox", { name: /^Supports/ }).click();
  await button(reopened, "Remove filter Link direction: Supports").waitFor();
  await button(reopened, "Add filter").click();
  await button(reopened, "Label or target").click();
  await reopened.getByLabel("Target ID").fill(claim);
  const supportFilter = (url) => url.searchParams.get("target") === claim && url.searchParams.get("label") === label
    && url.searchParams.get("linked") === "yes" && url.searchParams.get("direction") === "supports";
  const [filteredResponse] = await Promise.all([
    reopened.waitForResponse((response) => response.request().method() === "GET"
      && response.url().startsWith(`${flagsApi}?`) && supportFilter(new URL(response.url()))),
    button(reopened, "Apply filters").click(),
  ]);
  assert.equal(filteredResponse.status(), 200);
  assert.equal((await filteredResponse.json()).count, 1);
  await reopened.waitForURL(supportFilter);
  await expectCount(reopened, 1);
  await button(reopened, "Add filter").click();
  await reopened.getByRole("checkbox", { name: /^Contradicts/ }).click();
  await button(reopened, "Add filter").click();
  await reopened.getByText("No marked items match these filters.", { exact: true }).waitFor();
  await expectCount(reopened, 0);
  await reopened.goBack();
  await expectCount(reopened, 1);
  console.log("PASS reselecting and linking the same anchor changes the workspace link-filter matches");
  assert.deepEqual(errors, [], "The workflow should complete without browser errors");
} finally {
  await browser.close();
}
