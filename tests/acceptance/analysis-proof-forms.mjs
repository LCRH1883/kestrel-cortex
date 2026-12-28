// Analysis browser check: the proof map inspector and forms (a user creates a source-backed inference and challenge
// without modifying the original evidence or inventing court findings). Opens the C1 A12 proof map, selects an element, creates a reasoning step through the
// form (a jointly required group of two propositions plus one cited source), challenges one of its premises, checks
// the step now carries a review prompt in words, checks the cited evidence use is byte-identical before and after,
// then deletes what it created (also on failure).
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-proof-forms.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await ctx.newPage();
const errors = [];
page.on("console", (m) => { if (m.type() === "error") errors.push(`${m.text()} ${m.location()?.url ?? ""}`); });
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
const log = (...a) => console.log(...a);
let failures = 0;
const check = (name, ok, extra = "") => {
  log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? ` — ${extra}` : ""}`);
  if (!ok) failures++;
};

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/c\//, { timeout: 30000 });

const csrf = async () => (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
const getJson = async (path) => (await ctx.request.get(`${base}/api/${path}`)).json();
const getText = async (path) => (await ctx.request.get(`${base}/api/${path}`)).text();
const del = async (path) => ctx.request.delete(`${base}/api/${path}`, { headers: { "X-CSRFToken": await csrf() } });
const A = "proceedings/C1/analysis";

/** Pick an option in an antd Select by its aria-label, typing to filter. */
async function pick(scope, label, text) {
  const input = scope.getByLabel(label, { exact: true });
  await input.click();
  await input.fill(text);
  const opt = page.locator(".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option", { hasText: text }).first();
  await opt.waitFor({ timeout: 10000 });
  await opt.click();
}

// Fixtures, looked up at run time.
const proof = await getJson(`${A}/proof?claim=A12`);
const element = proof.nodes.find((n) => n.kind === "element");
check("fixture: A12 proof map has an element", !!element, element?.label);
const props = (await getJson(`${A}/propositions`)).filter((p) => proof.nodes.some((n) => n.id === `prop:${p.id}`));
check("fixture: two propositions on the map", props.length >= 2, props.map((p) => p.local_id).join(" "));
const uses = await getJson("proceedings/C1/evidence-uses");
const cited = uses.find((u) => u.page_start) ?? uses[0];
check("fixture: an evidence use to cite", !!cited, cited ? `${cited.label} p. ${cited.page_start}` : "");
if (!element || props.length < 2 || !cited) process.exit(1);
const [p1, p2] = props;
// GET evidence-uses/<id> is DELETE-only (405), so the byte check compares the full visible list and the cited row.
const usesBefore = await getText("proceedings/C1/evidence-uses");
const citedBefore = JSON.stringify(uses.find((u) => u.id === cited.id));
const stepsBefore = new Set((await getJson(`${A}/inferences`)).map((s) => s.local_id));

let created = null; // local id of the step this run created
let challengeId = null;

try {
  // 1. Open the map; the header offers "Add reasoning step" and the map says how it is read.
  await page.goto(`${base}/c/C1/analysis/proof?claim=A12`);
  await page.getByText("What this map shows").first().waitFor({ timeout: 30000 });
  await page.getByRole("button", { name: "How to read this map" }).click();
  check("the map explains its boxes and lines in words", (await page.locator(".pf-reading").innerText()).includes("Jointly required"));
  await page.getByRole("button", { name: "How to read this map" }).click();
  check("header offers Add reasoning step", (await page.getByRole("button", { name: "Add reasoning step" }).count()) === 1);
  check("no cards", (await page.locator(".ant-card").count()) === 0);
  await page.screenshot({ path: `${out}/proof-forms-1-overview.png` });

  // 2. Select the element on the canvas (fallback: the Table view).
  const flowNode = page.locator(`.react-flow__node[data-id="${element.id}"]`);
  await flowNode.waitFor({ timeout: 20000 }).catch(() => {});
  if (await flowNode.count()) {
    await flowNode.click();
    check("element selected on the canvas", true);
  }
  else {
    await page.getByRole("button", { name: "View: Map" }).click();
    await page.getByRole("menuitem", { name: "Table" }).click();
    await page.locator("tr", { hasText: element.label }).first().click();
  }
  const concludeHere = page.getByRole("button", { name: "Add a reasoning step concluding here" });
  await concludeHere.waitFor({ timeout: 15000 });
  check("element selected: inspector shows Legal element", (await page.getByText("Legal element").count()) > 0);
  await page.screenshot({ path: `${out}/proof-forms-2-element.png` });

  // 3. Create a step: conclusion prefilled, group A jointly required with two propositions, one cited source.
  await concludeHere.click();
  const form = page.getByRole("form", { name: "New reasoning step" });
  await form.waitFor();
  const prefilled = form.locator(".ant-select").filter({ hasText: element.label.slice(0, 30) }).first();
  check("conclusion prefilled with the element", await prefilled.waitFor({ timeout: 10000 }).then(() => true, () => false));
  check("form says it is saved as proposed, not a finding", (await form.getByText(/Saved as “proposed”.*not a finding/).count()) === 1);
  await form.getByLabel("Reasoning", { exact: true }).fill(`Acceptance check: ${p1.local_id} and ${p2.local_id} together lead to the element.`);
  await pick(form, "Add premise to group A", p1.local_id);
  await pick(form, "Add premise to group A", p2.local_id);
  await pick(form, "Cite a source", cited.label);
  check("two premises in group A", (await form.locator(".pfi-premise").count()) === 2);
  await page.screenshot({ path: `${out}/proof-forms-3-form.png` });
  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/inferences`) && r.request().method() === "POST"),
    form.getByRole("button", { name: "Create step" }).click(),
  ]);
  const body = await resp.json();
  check("POST inferences → 201", resp.status() === 201, `${resp.status()} ${body.local_id ?? JSON.stringify(body)}`);
  if (resp.status() !== 201) throw new Error("create failed");
  created = body.local_id;
  check("saved as proposed", body.review_status === "proposed");
  check("one joint group with both premises", body.groups.length === 1 && body.groups[0].kind === "joint" && body.groups[0].premises.length === 2);
  check("concludes on the selected element", body.conclusion.kind === "element" && `element:${body.conclusion.id}` === element.id);
  check("source cited", body.sources.length === 1 && body.sources[0].evidence_use_id === cited.id);

  // The new step is selected and shown.
  await page.locator(".item-top .id", { hasText: created }).waitFor({ timeout: 15000 });
  check("new step selected in the inspector", true, created);
  check("group shown in words", (await page.getByText("Jointly required").count()) > 0);
  await page.screenshot({ path: `${out}/proof-forms-4-step.png` });

  // 4. Challenge one premise (contrary premise), raised by nothing in particular, put forward by the defendant.
  await page.getByRole("button", { name: /^More actions for the premise/ }).first().click();
  await page.getByRole("menuitem", { name: "Challenge this premise…" }).click();
  const cform = page.getByRole("form", { name: `Challenge ${created}` });
  await cform.waitFor();
  check("challenge form explains it is not a finding", (await cform.getByText(/does not decide the claim/).count()) === 1);
  await cform.getByLabel("Reasoning", { exact: true }).fill("Acceptance check: the other side says this premise is not so.");
  await page.screenshot({ path: `${out}/proof-forms-5-challenge.png` });
  const [cresp] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/challenges`) && r.request().method() === "POST"),
    cform.getByRole("button", { name: "Record challenge" }).click(),
  ]);
  const cbody = await cresp.json();
  check("POST challenges → 201", cresp.status() === 201, `${cresp.status()} ${cbody.kind ?? JSON.stringify(cbody)}`);
  challengeId = cbody.id ?? null;

  // 5. The step now shows a review prompt in text; its review state is unchanged.
  const prompts = page.locator(".pfi-flag-text");
  await prompts.first().waitFor({ timeout: 15000 });
  const promptText = (await prompts.allInnerTexts()).join(" | ");
  check("step shows a review prompt in words", /jointly required premise/i.test(promptText) && promptText.includes(created), promptText);
  check("prompt does not adjudicate", !/\b(fails|failed|proved|wins|strong|weak)\b/i.test(promptText));
  const after = await getJson(`${A}/inferences/${created}`);
  check("challenge did not change the step's review state", after.review_status === "proposed");
  check("flag on the payload", after.flags.some((f) => f.code === "required_premise_challenged"), after.flags.map((f) => f.code).join(","));
  await page.screenshot({ path: `${out}/proof-forms-6-flagged.png` });

  // 6. The original evidence is untouched.
  const usesAfter = await getText("proceedings/C1/evidence-uses");
  const citedAfter = JSON.stringify((JSON.parse(usesAfter)).find((u) => u.id === cited.id));
  check("cited evidence use byte-identical", citedAfter === citedBefore);
  check("evidence-use list byte-identical", usesAfter === usesBefore);

  // 7. Delete through the inspector: the challenge first (select it from the step), then the step.
  if (challengeId) {
    await page.locator(".pfi-challenge-row button").first().click();
    await page.getByText("Contrary premise").first().waitFor();
    await page.getByRole("button", { name: "More actions for this challenge" }).click();
    await page.getByRole("menuitem", { name: "Delete…" }).click();
    await Promise.all([
      page.waitForResponse((r) => r.url().endsWith(`/api/${A}/challenges/${challengeId}`) && r.request().method() === "DELETE"),
      page.getByRole("dialog").getByRole("button", { name: "Delete", exact: true }).click(),
    ]);
    const gone = await ctx.request.get(`${base}/api/${A}/challenges/${challengeId}`);
    check("challenge deleted via inspector", gone.status() === 404, String(gone.status()));
    if (gone.status() === 404) challengeId = null;
  }
  await page.goto(`${base}/c/C1/analysis/proof?claim=A12&sel=${encodeURIComponent(`inference:${body.id}`)}`);
  await page.locator(".item-top .id", { hasText: created }).waitFor({ timeout: 20000 });
  await page.getByRole("button", { name: `More actions for ${created}`, exact: true }).click();
  await page.getByRole("menuitem", { name: "Delete…" }).click();
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/inferences/${created}`) && r.request().method() === "DELETE"),
    page.getByRole("dialog").getByRole("button", { name: "Delete", exact: true }).click(),
  ]);
  const goneStep = await ctx.request.get(`${base}/api/${A}/inferences/${created}`);
  check("step deleted via inspector", goneStep.status() === 404, String(goneStep.status()));
  if (goneStep.status() === 404) created = null;
  await page.screenshot({ path: `${out}/proof-forms-7-cleaned.png` });
} catch (e) {
  check("run completed", false, e.message);
  await page.screenshot({ path: `${out}/proof-forms-error.png` }).catch(() => {});
} finally {
  if (challengeId) await del(`${A}/challenges/${challengeId}`);
  if (created) await del(`${A}/inferences/${created}`);
  const stepsNow = new Set((await getJson(`${A}/inferences`)).map((s) => s.local_id));
  check("no steps left behind", [...stepsNow].every((s) => stepsBefore.has(s)), [...stepsNow].join(" "));
  check("evidence-use list unchanged at the end", (await getText("proceedings/C1/evidence-uses")) === usesBefore);
  const relevant = errors.filter((e) => !/favicon|ResizeObserver/.test(e));
  check("no console errors", relevant.length === 0, relevant.slice(0, 5).join(" || "));
  await browser.close();
  log(failures ? `${failures} check(s) failed` : "all checks passed");
  process.exit(failures ? 1 : 0);
}
