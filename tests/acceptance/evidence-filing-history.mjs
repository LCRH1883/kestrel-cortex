// Run against the workspace Vite server with BASE set, using the Playwright setup in acceptance.mjs.
// The drawer section uses a synthetic API fixture, so no backend or database writes are needed.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { unlink, writeFile } from "node:fs/promises";

const { chromium } = createRequire("/tmp/caseorg-acc/package.json")(process.env.PLAYWRIGHT_PATH || "playwright");
const { BASE, CHROMIUM_PATH } = process.env;
assert.ok(BASE, "Set BASE to the Vite development server");
const browser = await chromium.launch(CHROMIUM_PATH ? { executablePath: CHROMIUM_PATH } : {});
const fixtureName = `filing-history-fixture-${process.pid}.tsx`;
const fixture = new URL(`../../apps/legal/web/${fixtureName}`, import.meta.url);

try {
  const page = await browser.newPage();
  page.on("pageerror", error => console.error(error));
  page.setDefaultTimeout(8000);
  const recorded = "2020-03-01T18:00:00Z";
  const item = {
    label: "EV-0001", versions: [{ kind: "email" }],
    filing_record: { placement: "working", events: [{ id: 77, action: "evidence.moved", at: recorded, actor_label: "Reviewer" }] },
    acquisitions: [
      { id: 11, original_filename: "Message.eml", received_on: "2020-02-28", created_at: recorded, grants: [] },
      { id: 12, original_filename: "Message.eml", received_on: "2020-02-28", created_at: recorded, grants: [] },
    ],
  };
  await writeFile(fixture, `
    import { MemoryRouter } from "react-router-dom";
    import { createRoot } from "react-dom/client";
    import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
    import { FilingHistory } from "../../../core/web/src/features/evidence/FilingHistory";
    createRoot(document.getElementById("root")).render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter><FilingHistory code="C1" item={${JSON.stringify(item)}} /></MemoryRouter>
      </QueryClientProvider>);
  `, { flag: "wx" });

  await page.route("**/filing-history-fixture", route => route.fulfill({
    contentType: "text/html",
    body: `<div id="root"></div><script type="module">
      import RefreshRuntime from "/@react-refresh";
      RefreshRuntime.injectIntoGlobalHook(window);
      window.$RefreshReg$ = () => {};
      window.$RefreshSig$ = () => (type) => type;
      window.__vite_plugin_react_preamble_installed__ = true;
      await import("/${fixtureName}");
    </script>`,
  }));
  let discoveries = 0;
  let attempts = 0;
  let previews = 0;
  const candidate = { parent_receipt_id: 12, locator: "1.2", status: "eligible", reason: "Exact attachment source" };
  await page.route("**/api/proceedings/C1/evidence/EV-0001/attachment-repair", async route => {
    if (route.request().method() === "GET") {
      discoveries += 1;
      const ambiguous = { parent_receipt_id: 11, locator: "1.1", status: "ambiguous", reason: "More than one occurrence matches." };
      const corrections = attempts < 2 ? [] : [{
        id: "22", parent_receipt_id: 12, locator: "1.2", child_label: "EV-0002", child_version: 1,
        at: recorded, actor_label: "Reviewer", reason: "Verified the attachment against its message.",
        current: true, sources: { parent_version: 1, family_occurrence: 2 },
      }];
      return route.fulfill({ json: { candidates: corrections.length ? [ambiguous] : [ambiguous, candidate], corrections } });
    }
    const body = route.request().postDataJSON();
    assert.equal(body.parent_receipt_id, 12);
    assert.equal(body.locator, "1.2");
    if (body.action === "preview") {
      previews += 1;
      return route.fulfill({ json: { ...candidate, status: "eligible", token: `preview-${previews}`, association: { child_label: "EV-0002", child_version: 1 }, sources: { parent_version: 1 } } });
    }
    attempts += 1;
    assert.equal(body.token, `preview-${attempts}`);
    assert.equal(body.reason, "Verified the attachment against its message.");
    if (attempts === 1) return route.fulfill({ status: 400, json: { detail: "The preview is stale. Preview the correction again." } });
    return route.fulfill({ json: { status: "applied", correction_id: "22" } });
  });

  await page.goto(new URL("/filing-history-fixture", BASE).href);
  await page.getByText("In working now", { exact: true }).waitFor();
  assert.equal(await page.getByText("Current placement in C1 · working").isVisible(), false);
  await page.getByText("Full history", { exact: true }).click();
  await page.getByText("Current placement in C1 · working").waitFor();
  await page.getByText("Item history", { exact: true }).click();
  await page.getByText(/Move recorded.*Audit record 77/).waitFor();
  assert.equal(discoveries, 0);
  await page.getByText("Receipt 11 · Message.eml").click();
  const first = page.locator("summary").filter({ hasText: "Receipt 11 · Message.eml" }).locator("..");
  await first.getByText("Earlier filing activity unknown.").waitFor();
  await first.getByText(/More than one occurrence matches/).waitFor();
  assert.equal(await first.getByRole("button", { name: "Preview attachment correction", exact: true }).count(), 0);
  await page.getByText("Receipt 12 · Message.eml").click();
  const preview = page.getByRole("button", { name: "Preview attachment correction", exact: true });
  const apply = page.getByRole("button", { name: "Apply attachment correction", exact: true });
  for (let attempt = 0; attempt < 2; attempt++) {
    await preview.click();
    await apply.waitFor();
    await page.getByRole("link", { name: "EV-0002 v1" }).waitFor();
    assert.ok(await apply.isDisabled());
    await page.getByLabel("Correction reason").fill("Verified the attachment against its message.");
    await apply.click();
    if (attempt === 0) await page.getByText("The preview is stale. Preview the correction again.").waitFor();
  }
  await page.getByText(/Current attachment correction.*Reviewer/).waitFor();
  await page.getByText("Decision 22", { exact: true }).waitFor();
  assert.equal(attempts, 2);
} finally {
  await browser.close();
  await unlink(fixture).catch(error => { if (error.code !== "ENOENT") throw error; });
}
