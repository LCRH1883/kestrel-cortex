// Run against Vite with Playwright. All API and source responses are synthetic.
import assert from "node:assert/strict";
import { chromium } from "playwright";

const origin = process.env.APP_URL || "http://localhost:5173";
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
try {
  const context = await browser.newContext();
  const uploads = [];
  await context.route("**/api/**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/imports") {
      uploads.push(request.postDataBuffer().toString());
      return route.fulfill({ json: { label: "EV-0001", area: "evidence" } });
    }
    const json = path === "/api/auth/session" ? { authenticated: true, username: "test" }
      : path === "/api/proceedings" ? [{ code: "SAMPLE", title: "Sample case" }] : [];
    return route.fulfill({ json });
  });
  await context.route("https://sample.invalid/**", route => route.fulfill({
    contentType: "text/html",
    body: '<title>Demo</title><p>Example text</p><input value="private"><script>document.body.append("Loaded text")</script>',
  }));
  const app = await context.newPage();
  await app.goto(origin + "/archive-page");
  await app.getByText("Import", { exact: true }).first().click();
  await app.getByText("Files and documents…").click();
  await app.getByText("Archive a webpage", { exact: true }).click();
  const href = await app.locator("a.cap-bookmarklet").first().getAttribute("href");
  const page = await context.newPage();
  await page.goto("https://sample.invalid/article");
  const opened = page.waitForEvent("popup");
  await page.evaluate(url => { location.href = url; }, href);
  const review = await opened;
  const drawer = review.getByRole("dialog");
  await drawer.getByText("https://sample.invalid/article", { exact: true }).first().waitFor();
  assert.equal(await review.evaluate(() => window.opener === null), true);
  await drawer.getByText("Inspect HTML before import").click();
  assert.match(await drawer.getByLabel("Snapshot HTML").inputValue(), /Loaded text/);
  assert.equal(uploads.length, 0);
  await drawer.locator("#proceeding").click();
  await review.getByText("SAMPLE · Sample case", { exact: true }).click();
  await drawer.getByRole("button", { name: "Import 1 file" }).click();
  await drawer.getByText("EV-0001").waitFor();
  assert.equal(uploads.length, 1);
  assert.match(uploads[0], /name="proceeding"\r\n\r\nSAMPLE/);
  assert.match(uploads[0], /Browser snapshot.*sample.invalid\/article/);
  assert.match(uploads[0], /Example text.*Loaded text/);
  assert.doesNotMatch(uploads[0], /private|<script/);

  // A source cannot pass off its snapshot as coming from another origin.
  const second = page.waitForEvent("popup");
  await page.evaluate(appOrigin => {
    const target = window.open(appOrigin + "/archive-page#" + encodeURIComponent(location.origin));
    window.addEventListener("message", event => {
      if (event.source === target && event.data === "archive-ready") {
        target.postMessage({
          url: "https://unrelated.invalid/", title: "Fake", time: new Date().toISOString(), html: "<html></html>",
        }, appOrigin);
      }
    });
  }, origin);
  await (await second).getByText("No page received").waitFor();
  assert.equal(uploads.length, 1);
} finally {
  await browser.close();
}
