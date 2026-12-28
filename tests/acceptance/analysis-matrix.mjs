// Analysis browser check: the claim matrix.
// C1 A12 → P1 → EV-0042 p.5 → paper (leaves 143/157); C2 A8 → own explanation, leaf 88; search deep
// link; add an element through the UI, then remove it again.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-matrix.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { createRequire } from "node:module";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2];
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 950 } });
const page = await ctx.newPage();
const errors = [];
page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
const log = (...a) => console.log(...a);

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/c\//, { timeout: 30000 });

await page.goto(base + "/c/C1/analysis/matrix?claim=A12");
await page.locator(".an-matrix").waitFor({ timeout: 20000 });
await page.getByText("Northgate's approval request was still pending").first().waitFor();
await page.screenshot({ path: `${out}/1-matrix.png` });
log("rail has Analysis:", await page.getByRole("link", { name: "Analysis" }).count());
log("rows:", await page.locator(".an-matrix tbody tr").count());

await page.getByText("Northgate's approval request was still pending").first().click();
await page.waitForURL(/proposition=P1/);
await page.locator(".item-top", { hasText: "Proposition" }).getByRole("link", { name: "P1", exact: true }).waitFor();
await page.screenshot({ path: `${out}/2-p1-details.png` });

await page.locator(".an-matrix button.an-use", { hasText: "EV-0042" }).first().click();
await page.waitForURL(/source=EV-0042/);
await page.waitForTimeout(2500);
await page.screenshot({ path: `${out}/3-source.png` });
log("url:", page.url());
const paperCell = await page.locator(".an-matrix .an-paper").allInnerTexts();
log("paper cells:", JSON.stringify(paperCell));

await page.goto(base + "/c/C2/analysis/matrix?claim=A8");
await page.getByText("Not every approval had been issued").first().waitFor();
log("C2 paper:", JSON.stringify(await page.locator(".an-matrix .an-paper").allInnerTexts()));
log("C2 shows C1 text:", await page.getByText("Northgate's own email").count());
await page.screenshot({ path: `${out}/4-c2.png` });

// Search deep link: ?proposition=P2 alone opens its allegation.
await page.goto(base + "/c/C1/analysis/matrix?proposition=P2");
await page.waitForURL(/claim=A12/, { timeout: 15000 });
log("deep link ok:", page.url());

// Add an element through the UI.
await page.goto(base + "/c/C1/analysis/matrix?claim=A12");
await page.locator(".an-matrix").waitFor();
await page.getByRole("button", { name: "Add element" }).click();
await page.getByLabel("Element", { exact: true }).fill("Browser-check element");
await page.getByRole("button", { name: "Add element" }).last().click();
await page.getByText("Browser-check element").first().waitFor();
log("element added via UI");
await page.screenshot({ path: `${out}/5-added.png` });

// Remove what this check added.
const csrf = (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
const m = await (await ctx.request.get(`${base}/api/proceedings/C1/analysis/issue-matrix?claim=A12`)).json();
for (const e of m.claims[0].elements.filter((e) => e.label === "Browser-check element")) {
  await ctx.request.delete(`${base}/api/proceedings/C1/analysis/elements/${e.id}`, { headers: { "X-CSRFToken": csrf } });
}
log("console errors:", JSON.stringify(errors.slice(0, 10)));
await browser.close();
