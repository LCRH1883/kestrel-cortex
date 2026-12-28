// Run against a fresh loopback stack with seed_demo, a disposable vault and a running Django Q worker.
// Set BASE, DEMO_USERNAME and DEMO_PASSWORD. Use the Playwright setup in acceptance.mjs
// or set PLAYWRIGHT_PATH to an absolute Playwright package path. CHROMIUM_PATH is optional.
// Set CHAT_FLAGS_SCREENSHOT to an output path to capture the reopened selection.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { setTimeout as delay } from "node:timers/promises";

const { BASE, DEMO_USERNAME, DEMO_PASSWORD, PLAYWRIGHT_PATH, CHROMIUM_PATH, CHAT_FLAGS_SCREENSHOT } = process.env;
assert.ok(BASE && DEMO_USERNAME && DEMO_PASSWORD, "Set BASE and the synthetic demo credentials");
assert.ok(["127.0.0.1", "localhost", "[::1]"].includes(new URL(BASE).hostname), "Use a disposable loopback stack");
const base = new URL(BASE).origin;
const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(PLAYWRIGHT_PATH || "playwright");
const code = "C1";
const claim = "A7";
const api = `${base}/api/proceedings/${code}`;
const evidence = `${base}/c/${code}/evidence`;
const flagsApi = `${api}/evidence-flags`;
const first = 24;
const last = 25;
const firstText = "Please send the revised work schedule.";
const lastText = "I will send it before noon.";
const passage = `${firstText} ${lastText}`;
const note = "Synthetic chat flag acceptance note";
const proposition = "The consultant asked for the revised work schedule.";
const description = "The consultant requested the revised schedule in chat.";
const explanation = "The messages record the request directly.";
const title = "Synthetic work schedule chat";
const viewport = { width: 1440, height: 900 };
const errors = [];

const button = (root, name) => root.getByRole("button", { name, exact: true });
const dialog = (page, name) => page.getByRole("dialog", { name, exact: true });
const rows = (page) => page.getByRole("region", { name: "Files and passages with importance" });
const message = (page, seq) => page.locator(`.ws-centre [data-seq="${seq}"]`);
const rangeBar = (page) => page.locator(".chat-rangebar");
/** The selection bar shows two actions; the others are under its ⋯. */
const rangeAction = async (page, name) => {
  await button(rangeBar(page), "More actions for the selected messages").click();
  await page.getByRole("menuitem", { name, exact: true }).click();
};
const words = (value) => value.trim().replace(/\s+/g, " ");

async function json(response, status = 200) {
  if (response.status() !== status) {
    const text = (await response.text()).slice(0, 800);
    assert.equal(response.status(), status, `${response.url()}: ${text}`);
  }
  if (status !== 204) return response.json();
}

async function posted(page, endpoint, action, status = 201) {
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url() === endpoint && r.request().method() === "POST"),
    action(),
  ]);
  return json(response, status);
}

async function read(context, url) {
  return json(await context.request.get(url));
}

async function openPage(context) {
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  page.setDefaultNavigationTimeout(90000);
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (entry) => {
    if (entry.type() === "error") errors.push(entry.text());
  });
  return page;
}

async function csrfHeaders(context) {
  const csrf = (await context.cookies(base)).find(({ name }) => name === "csrftoken");
  assert.ok(csrf, "The browser login must provide a CSRF cookie");
  return { Referer: base, "X-CSRFToken": csrf.value };
}

async function waitForReading(context, url, previousGeneration = 0) {
  let detail;
  for (let attempt = 0; attempt < 90; attempt++) {
    detail = await read(context, url);
    if (detail.parse?.status === "ready" && detail.parse.generation > previousGeneration) {
      assert.equal(detail.message_count, 56);
      return detail.parse.generation;
    }
    if (detail.parses.some(({ status, generation }) => status === "failed" && generation > previousGeneration)) break;
    await delay(1000);
  }
  assert.fail(`Filed chat did not finish processing: ${JSON.stringify(detail.parses)}`);
}

async function fileFixture(context) {
  const fixture = Array.from({ length: 56 }, (_, index) => {
    const seq = index + 1;
    const time = `09:${String(index).padStart(2, "0")}`;
    // Duplicate the quoted text elsewhere so opening by text alone cannot prove the location.
    const text = seq === first || seq === 5 ? firstText : seq === last || seq === 6 ? lastText : `Synthetic message ${seq}.`;
    return `2024-10-13, ${time} - ${index % 2 ? "Demo Sender" : "Demo Recipient"}: ${text}`;
  }).join("\n");
  const response = await context.request.post(`${base}/api/chats/import`, {
    headers: await csrfHeaders(context),
    multipart: {
      proceeding: code,
      title,
      timezone: "America/Vancouver",
      timezone_confirmed: "true",
      profile_key: "whatsapp-android",
      files: { name: "WhatsApp Chat with Demo Recipient.txt", mimeType: "text/plain", buffer: Buffer.from(fixture) },
    },
  });
  const result = await json(response);
  assert.equal(result.proceeding, code);
  assert.equal(result.results.length, 1);
  const [file] = result.results;
  assert.equal(file.status, "imported", JSON.stringify(file));
  const { label, version } = file;
  assert.match(label, /^EV-/);
  assert.ok(Number.isSafeInteger(version) && version > 0);
  const url = `${api}/chats/${label}?v=${version}`;
  return { label, version, generation: await waitForReading(context, url) };
}

async function choose(page, root, name, option, search) {
  const select = root.getByRole("combobox", { name, exact: true });
  await select.click();
  if (search) await select.fill(search);
  await page.locator(".ant-select-dropdown:visible").getByText(option, { exact: typeof option === "string" }).click();
}

async function expectQuote(root) {
  assert.equal(words(await root.getByLabel("Quoted passage (as stored)", { exact: true }).innerText()), passage);
}

async function expectCount(page, label, count) {
  await page.getByText(`${count} ${count === 1 ? "marked item" : "marked items"}`, { exact: true }).waitFor();
  await page.locator('section[aria-label="Files and passages with importance"][aria-busy="false"]').waitFor();
  const links = rows(page).getByRole("link", { name: label, exact: true });
  if (count > 0) await links.nth(count - 1).waitFor();
  else await links.first().waitFor({ state: "hidden" });
  assert.equal(await links.count(), count);
}

async function expectPosition(page, chatPath, version, generation) {
  await page.waitForURL((url) => url.pathname === chatPath && url.searchParams.get("v") === String(version)
    && url.searchParams.get("gen") === String(generation) && url.searchParams.get("msg") === String(first), { timeout: 15000 });
  const selected = message(page, first).and(page.locator('[aria-current="true"]'));
  await selected.waitFor();
  assert.equal(await selected.locator(".chat-text").innerText(), firstText);
  assert.equal(await message(page, last).locator(".chat-text").innerText(), lastText);
}

async function expectCitedRange(page, chatPath, version, generation) {
  await expectPosition(page, chatPath, version, generation);
  await rangeBar(page).getByText(new RegExp(`messages ${first}–${last} in `)).waitFor();
  assert.deepEqual(await page.locator(".ws-centre .chat-in-range").evaluateAll(
    (elements) => elements.map((el) => Number(el.dataset.seq)),
  ), [first, last]);
}

const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
try {
  const context = await browser.newContext({ viewport });
  const page = await openPage(context);
  await page.goto(base);
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await button(page, "Sign in").click();
  await page.waitForURL(/\/c\//);
  assert.equal(await page.title(), "Cortex Case");
  const cases = await read(context, `${base}/api/proceedings`);
  assert.ok(cases.some((item) => item.code === code && item.is_synthetic === true), "Only write to synthetic C1");
  const { label, version, generation } = await fileFixture(context);
  const chatPath = `/c/${code}/chats/${label}`;
  const anchorApi = `${api}/chats/${label}/anchor?v=${version}`;
  const filterForLabel = `${flagsApi}?label=${label}`;
  assert.equal((await read(context, filterForLabel)).count, 0);
  const assertSource = (source, anchorId) => {
    assert.deepEqual([source.anchor_id, source.label, source.version, words(source.quote)], [anchorId, label, version, passage]);
  };

  await page.goto(`${base}${chatPath}?v=${version}&gen=${generation}&msg=${first}`);
  await expectPosition(page, chatPath, version, generation);
  await message(page, last).click({ modifiers: ["Shift"] });
  await rangeBar(page).getByText(new RegExp(`messages ${first}–${last} in ${label}`)).waitFor();
  const anchor = await posted(page, anchorApi, () => rangeAction(page, "Set importance"));
  assert.deepEqual([anchor.from_seq, anchor.to_seq], [first, last]);
  const { id: anchorId } = anchor;
  assert.ok(Number.isSafeInteger(anchorId) && anchorId > 0);
  const flagDialog = dialog(page, "Set importance");
  await expectQuote(flagDialog);
  const link = flagDialog.getByRole("link", { name: new RegExp(`^${label} v${version} ·`) });
  const sourceUrl = new URL(await link.getAttribute("href"), base);
  assert.equal(sourceUrl.pathname, chatPath);
  for (const [key, value] of Object.entries({ v: version, gen: generation, anchor: anchorId })) {
    assert.equal(sourceUrl.searchParams.get(key), String(value));
  }
  const options = (root) => button(root, `Importance options for passage in ${label}`);
  await options(flagDialog).click();
  await posted(page, flagsApi, () => page.getByRole("menuitemradio", { name: "Critical", exact: true }).click(), 204);
  await flagDialog.getByRole("button", { name: `Importance for passage in ${label}`, pressed: true })
    .getByText("Critical", { exact: true }).waitFor();
  await options(flagDialog).click();
  await page.getByRole("menuitem", { name: "Add importance note…", exact: true }).click();
  const noteDialog = dialog(page, "Add importance note");
  await noteDialog.getByLabel("Importance note (optional)").fill(note);
  await posted(page, flagsApi, () => button(noteDialog, "Save").click(), 204);
  await noteDialog.waitFor({ state: "hidden" });

  await page.reload();
  await expectPosition(page, chatPath, version, generation);
  const persistedFlags = await read(context, filterForLabel);
  assert.equal(persistedFlags.count, 1);
  const [storedFlag] = persistedFlags.results;
  assertSource(storedFlag, anchorId);
  assert.deepEqual([storedFlag.importance, storedFlag.note], ["critical", note]);
  console.log("PASS selected chat messages, flag and note persist after reload");

  // Publish a newer reading first, so a missing generation pin would be observable.
  const chatApi = `${api}/chats/${label}`;
  await json(await context.request.patch(`${chatApi}/settings?v=${version}`, {
    headers: await csrfHeaders(context),
    data: { reread: true },
  }));
  await waitForReading(context, `${chatApi}?v=${version}`, generation);

  await page.goto(`${evidence}?view=all`);
  await page.getByRole("tab", { name: /^Important \d+$/ }).click();
  await button(page, "Label or target").click();
  await page.getByLabel("File label", { exact: true }).fill(label);
  await button(page, "Apply filters").click();
  await button(page, "Add filter").click();
  await page.getByRole("checkbox", { name: /^Passage/ }).click();
  await button(page, "Remove filter Evidence kind: Passage").waitFor();
  await page.getByRole("checkbox", { name: /^Critical/ }).click();
  await button(page, "Remove filter Importance: Critical").waitFor();
  await button(page, "Add filter").click();
  await page.getByLabel("Search", { exact: true }).fill(note);
  const filters = { view: "flagged", kind: "passage", importance: "critical", label, q: note };
  await page.waitForURL((url) => Object.entries(filters).every(([key, value]) => url.searchParams.get(key) === value));
  const filteredUrl = page.url();
  await expectCount(page, label, 1);

  // Carry only session cookies, so opening the citation cannot depend on cached reader data.
  const cold = await browser.newContext({ viewport, storageState: { cookies: await context.cookies(), origins: [] } });
  const reopened = await openPage(cold);
  await reopened.goto(filteredUrl);
  await expectCount(reopened, label, 1);
  await rows(reopened).getByText(note, { exact: true }).waitFor();
  assert.equal(words(await rows(reopened).locator("q").innerText()), passage);
  await rows(reopened).getByRole("cell", { name: "Critical", exact: true }).waitFor();
  await rows(reopened).getByRole("link", { name: label, exact: true }).click();
  await expectPosition(reopened, chatPath, version, generation);
  await rangeBar(reopened).getByText(new RegExp(`messages ${first}–${last} in ${label}`)).waitFor();
  assert.deepEqual(await reopened.locator(".ws-centre .chat-in-range").evaluateAll(
    (elements) => elements.map((el) => Number(el.dataset.seq)),
  ), [first, last]);
  await reopened.waitForFunction(([from, to]) => {
    const timeline = document.querySelector(".ws-centre .chat-scroll");
    if (!timeline) return false;
    const viewport = timeline.getBoundingClientRect();
    return [from, to].every((seq) => {
      const message = timeline.querySelector(`[data-seq="${seq}"]`);
      if (!message) return false;
      const row = message.getBoundingClientRect();
      return row.top >= viewport.top && row.bottom <= viewport.bottom;
    });
  }, [first, last], { timeout: 15000 });
  if (CHAT_FLAGS_SCREENSHOT) await reopened.screenshot({ path: CHAT_FLAGS_SCREENSHOT });
  console.log("PASS filtered Importance reopens the exact two messages and pinned parse from a cold context");

  const openTool = async (name) => {
    const reused = await posted(reopened, anchorApi, () => rangeAction(reopened, name), 200);
    assert.equal(reused.id, anchorId);
    return reused;
  };
  await openTool("Create proposition");
  const propDialog = dialog(reopened, "Create factual proposition");
  await expectQuote(propDialog);
  await propDialog.getByLabel("Factual proposition").fill(proposition);
  const created = await posted(reopened, `${api}/analysis/propositions/from-passage`,
    () => button(propDialog, "Create proposition").click());
  await propDialog.waitFor({ state: "hidden" });

  await openTool("Link to claim or proposition…");
  const claimDialog = dialog(reopened, "Link a passage");
  await expectQuote(claimDialog);
  await choose(reopened, claimDialog, "Link to", /^A7 · /, claim);
  await claimDialog.getByLabel("Explanation").fill(explanation);
  const use = await posted(reopened, `${api}/evidence-uses`, () => button(claimDialog, "Link passage").click());
  await claimDialog.waitFor({ state: "hidden" });

  // Event creation resolves its source on submit.
  await rangeAction(reopened, "New event");
  const eventDialog = dialog(reopened, `Make an event from messages ${first}–${last}`);
  const preview = await eventDialog.getByLabel("The messages", { exact: true }).innerText();
  assert.deepEqual(preview.trim().split("\n").map((line) => line.replace(/^\[[^\]]+\] [^:]+: /, "")), [firstText, lastText]);
  await eventDialog.getByLabel("What happened (neutral description)").fill(description);
  await choose(reopened, eventDialog, "Allegation", /^A7 · /, claim);
  const [event, eventAnchor] = await Promise.all([
    posted(reopened, `${api}/events`, () => button(eventDialog, "Add event").click()),
    reopened.waitForResponse((r) => r.url() === anchorApi && r.request().method() === "POST").then((r) => json(r)),
  ]);
  assert.equal(eventAnchor.id, anchorId);
  await eventDialog.waitFor({ state: "hidden" });

  await reopened.reload();
  await expectPosition(reopened, chatPath, version, generation);
  const storedAnchor = await read(cold, `${api}/anchors/${anchorId}`);
  assert.deepEqual([storedAnchor.id, storedAnchor.label, storedAnchor.version, storedAnchor.version_kind,
    storedAnchor.run.generation, storedAnchor.segments.map(({ block_key }) => block_key), words(storedAnchor.quote)],
  [anchorId, label, version, "chat", generation, [`m${first}`, `m${last}`], passage]);
  const uses = await read(cold, `${api}/evidence-uses?anchors=${anchorId}`);
  const propositionUse = uses.find((item) => item.id === created.use.id);
  assertSource(propositionUse, anchorId);
  assert.equal(propositionUse.direction, "context");
  assert.deepEqual([propositionUse.proposition.local_id, propositionUse.proposition.text], [created.local_id, proposition]);
  const brief = await read(cold, `${api}/claims/${claim}/brief`);
  const claimUse = brief.evidence_uses.find((item) => item.id === use.id);
  assertSource(claimUse, anchorId);
  assert.deepEqual([claimUse.claim, claimUse.direction, claimUse.explanation], [claim, "supports", explanation]);
  const storedEvent = await read(cold, `${api}/events/${event.id}`);
  assert.equal(storedEvent.description, description);
  assert.equal(storedEvent.accounts.length, 1);
  assertSource(storedEvent.accounts[0].source, anchorId);
  const panel = reopened.locator(".ws-right");
  await panel.getByRole("list", { name: "Evidence uses of this message" }).getByRole("link", { name: claim }).waitFor();
  await panel.getByRole("list", { name: "Evidence uses of this message" }).getByRole("link", { name: created.local_id }).waitFor();
  await panel.getByRole("link", { name: description, exact: true }).waitFor();
  console.log("PASS proposition, claim link and chronology event share the pinned source anchor and reappear after reload");

  assert.ok(brief.events.some((row) => row.id === event.id), "The saved event must appear on the selected allegation");
  const claimPath = `${base}/c/${code}/claims/${claim}`;
  await reopened.goto(claimPath);
  const claimRow = reopened.locator(`[data-use-id="${use.id}"]`);
  const citation = claimRow.getByRole("link", { name: `${label}${version > 1 ? ` v${version}` : ""} messages ${first}–${last}`, exact: true });
  await citation.click();
  await expectCitedRange(reopened, chatPath, version, generation);
  await reopened.goBack();
  await button(claimRow, "Open passage").click();
  await expectCitedRange(reopened, chatPath, version, generation);
  await reopened.goBack();
  await citation.waitFor();

  const claimChronology = `${claimPath}?tab=chronology`;
  await reopened.goto(claimChronology);
  const claimEvent = reopened.locator(`article#event-${event.id}`);
  await button(claimEvent, `${label} messages ${first}–${last}`).click();
  await expectCitedRange(reopened, chatPath, version, generation);
  await reopened.goBack();
  await button(claimEvent, `${label} messages ${first}–${last}`).waitFor();

  await reopened.goto(`${base}/c/${code}/chronology?event=${event.id}`);
  await button(reopened.locator(".ws-right"), `Open ${label}, messages ${first}–${last}`).click();
  await expectCitedRange(reopened, chatPath, version, generation);
  console.log("PASS claim evidence and both chronology views reopen the exact pinned chat range");

  const propPath = `${base}/c/${code}/analysis/matrix?proposition=${created.local_id}`;
  await reopened.goto(propPath);
  const standalone = reopened.getByRole("region", { name: "Unlinked proposition" });
  await standalone.getByText(proposition, { exact: true }).waitFor();
  assert.equal(new URL(reopened.url()).searchParams.get("claim"), null);
  await standalone.getByRole("link", { name: `${label} messages ${first}–${last}` }).click();
  await expectCitedRange(reopened, chatPath, version, generation);
  await reopened.goBack();
  await choose(reopened, standalone, "Allegation", /^A7 · /, claim);
  await choose(reopened, standalone, "Role", "Supports");
  const linked = await posted(reopened, `${api}/analysis/propositions/${created.local_id}/links`,
    () => button(standalone, "Link to allegation").click());
  assert.deepEqual([linked.claim, linked.role, linked.element_id], [claim, "supports", null]);
  await reopened.waitForURL((url) => url.searchParams.get("claim") === claim);
  await reopened.locator(".ws-right").getByText(proposition, { exact: true }).waitFor();
  await reopened.goto(propPath);
  await reopened.locator(".ws-right").getByText(proposition, { exact: true }).waitFor();
  const saved = await read(cold, `${api}/analysis/propositions/${created.local_id}`);
  assert.deepEqual(saved.links.map((l) => l.claim), [claim]);
  assert.deepEqual(saved.evidence_uses.map((u) => [u.anchor_id, u.direction]), [[anchorId, "context"]]);
  console.log("PASS unlinked proposition opens its pinned source and links to the chosen allegation without duplicating evidence");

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
  assert.equal((await json(filteredResponse)).count, 1);
  await reopened.waitForURL(supportFilter);
  await expectCount(reopened, label, 1);
  await button(reopened, "Add filter").click();
  await reopened.getByRole("checkbox", { name: /^Contradicts/ }).click();
  await button(reopened, "Add filter").click();
  await reopened.getByText("No marked items match these filters.", { exact: true }).waitFor();
  await expectCount(reopened, label, 0);
  await reopened.goBack();
  await expectCount(reopened, label, 1);
  await reopened.reload();
  await expectCount(reopened, label, 1);
  assert.deepEqual(errors, [], "Browser errors during the workflow");
  console.log("PASS combined link filters match the saved claim link after Back and reload");
} finally {
  await browser.close();
}
