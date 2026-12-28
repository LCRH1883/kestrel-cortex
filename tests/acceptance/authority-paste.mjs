// Disposable demo only. Exercise the real offline parser without saving any records.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { BASE, CHROMIUM_PATH, DEMO_USERNAME, DEMO_PASSWORD, PLAYWRIGHT_PATH } = process.env;
assert(BASE && DEMO_USERNAME && DEMO_PASSWORD && ["localhost", "127.0.0.1"].includes(new URL(BASE).hostname));
const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(PLAYWRIGHT_PATH || "playwright");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const page = await browser.newPage({ viewport: { width: 320, height: 1024 } });
page.setDefaultTimeout(20000);
const button = (name) => page.getByRole("button", { name, exact: true });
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
  await page.goto(BASE + "/c/C1/authorities");
  await button("More case law actions").click();
  await page.getByText("New authority…", { exact: true }).first().click();
  const paste = page.locator("#au-paste-new");
  const name = page.getByPlaceholder("Case name");
  const cite = page.getByPlaceholder("Neutral citation", { exact: true });
  const id = page.locator("#canlii_case_id");
  const read = button("Read");
  const preview = async (text) => {
    await paste.fill(text);
    await read.click();
    await page.locator(".au-paste-result[role=status]").waitFor();
  };

  // Let the first real reply arrive after the paste has changed.
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  await page.route("**/authorities/parse-reference", async (route) => {
    const response = await route.fetch();
    await gate;
    await route.fulfill({ response });
  }, { times: 1 });
  await paste.fill("Ignored v. Outdated, 2021 SCC 89512");
  const request = page.waitForRequest("**/authorities/parse-reference");
  await read.click();
  await request;
  assert.equal(await read.getAttribute("aria-busy"), "true");
  await paste.fill("New draft");
  const reply = page.waitForResponse("**/authorities/parse-reference");
  release();
  await reply;
  await button("Add authority").click({ trial: true });
  assert.equal(await cite.inputValue(), "");

  await preview("Vale v. Stone, 2020 ONCA 97861");
  assert.equal(await id.inputValue(), "2020onca97861");
  await name.fill("Custom v. Name");
  await preview("2020 ONCA 97861 or 2019 FC 87543");
  assert.equal(await id.inputValue(), "");
  assert.equal(await cite.inputValue(), "");
  assert.equal(await name.inputValue(), "Custom v. Name");
  await preview("Review v. Example, 2019 FC 87543");
  assert.equal(await id.inputValue(), "");
  await button("Replace").click();
  assert.equal(await id.inputValue(), "2019fc87543");
  assert.equal(await name.inputValue(), "Review v. Example");
  await paste.fill("different");
  assert.equal(await name.inputValue(), "Custom v. Name");
  assert.equal(await id.inputValue(), "");
  assert.equal(await cite.inputValue(), "");
  await paste.fill("2020 ONCA 97861");
  await paste.press("Enter");
  await page.locator(".au-paste-result[role=status]").waitFor();
  assert.equal(await id.inputValue(), "2020onca97861");
  assert.equal(await read.getAttribute("aria-busy"), "false");
  assert.deepEqual(errors, []);
  console.log("PASS delayed, conflicting and replaced citations");
} finally {
  await browser.close();
}
