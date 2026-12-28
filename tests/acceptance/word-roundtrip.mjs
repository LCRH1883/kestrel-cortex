// Import the synthetic fidelity_fixture() from core/caseorg_core/drafts/test_word.py
// on a disposable installation. Save the browser-generated DOCX for OOXML inspection.
// Usage: node tests/acceptance/word-roundtrip.mjs <fixture.docx> <export.docx>
// For the LibreOffice resave check, point CASEORG_WORD_BROWSER_EXPORT at the downloaded file and
// run core/caseorg_core/drafts/test_word.py::test_libreoffice_docx_resave_retains_notes_and_numbering.
// Set BASE, DEMO_USERNAME, DEMO_PASSWORD and optionally CASE_CODE, PLAYWRIGHT_PACKAGE,
// CHROMIUM_PATH, and WORD_SCREENSHOT.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";

const [fixture, exported] = process.argv.slice(2);
assert(fixture && exported, "Specify the synthetic fixture and export paths.");
const require = createRequire(process.env.PLAYWRIGHT_PACKAGE ?? "/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");
const base = process.env.BASE ?? "http://127.0.0.1:5173";
const code = process.env.CASE_CODE ?? "C1";
const draftPath = `/c/${code}/drafts`;
const browser = await chromium.launch(
  process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
);
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
page.setDefaultTimeout(30_000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (message) => {
  if (message.type() === "error") console.error("Browser console:", message.text());
});

async function verifyExport(path, headingText) {
  const names = ["document.xml", "numbering.xml", "styles.xml", "footnotes.xml", "_rels/document.xml.rels"];
  const parts = names.map((name) => execFileSync("unzip", ["-p", path, `word/${name}`], { encoding: "utf8" }));
  const actual = await page.evaluate(({ parts, headingText }) => {
    const w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    const [document, numbering, styles, footnotes, relationships] = parts.map((text) =>
      new DOMParser().parseFromString(text, "application/xml"),
    );
    const nodes = (parent, tag) => [...(parent?.getElementsByTagNameNS(w, tag) ?? [])];
    const value = (node, attr = "val") => node?.getAttributeNS(w, attr);
    const text = (node) => nodes(node, "t").map((part) => part.textContent).join("").trim();
    const paragraphs = nodes(document, "p");
    const styleById = new Map(nodes(styles, "style").map((style) => [value(style, "styleId"), style]));
    const listId = (item) => {
      const paragraph = paragraphs.find((node) => text(node) === item);
      const style = styleById.get(value(nodes(paragraph, "pStyle")[0]));
      return value(nodes(paragraph, "numId")[0] ?? nodes(style, "numId")[0]);
    };
    const alphaIds = ["Alpha item one", "Alpha item two", "Alpha item three"].map(listId);
    const restartIds = ["Restart item one", "Restart item two"].map(listId);
    const lists = new Map(nodes(numbering, "num").map((num) => [value(num, "numId"), num]));
    const notes = new Map(nodes(footnotes, "footnote").map((note) => [value(note, "id"), text(note)]));
    const noteRelationship = [...relationships.getElementsByTagNameNS("*", "Relationship")].some((rel) =>
      rel.getAttribute("Type")?.endsWith("/footnotes") && rel.getAttribute("Target") === "footnotes.xml",
    );
    return {
      editedText: paragraphs.some((paragraph) => text(paragraph) === headingText),
      sections: nodes(document, "sectPr").length,
      originalList: lists.has(alphaIds[0]) && alphaIds.every((id) => id === alphaIds[0]),
      restartedList: restartIds[0] !== alphaIds[0] && restartIds[0] === restartIds[1]
        && nodes(lists.get(restartIds[0]), "startOverride").some((node) => value(node) === "1"),
      noteRelationship,
      linkedFootnotes: nodes(document, "footnoteReference").map((ref) => notes.get(value(ref, "id"))),
    };
  }, { parts, headingText });
  assert.deepEqual(actual, {
    editedText: true,
    sections: 2,
    originalList: true,
    restartedList: true,
    noteRelationship: true,
    linkedFootnotes: [
      "First section first footnote.",
      "First section second footnote.",
      "Second section first footnote.",
    ],
  }, "Exported DOCX must retain the edit, numbered list restart, sections and linked footnotes");
}

try {
  await page.goto(base);
  await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
  await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/c\//);
  await page.goto(base + draftPath);

  await page.getByRole("button", { name: "New draft" }).click();
  const chooserReady = page.waitForEvent("filechooser");
  await page.getByRole("menuitem", { name: "Import a Word file…" }).click();
  const importReady = page.waitForResponse((response) =>
    new URL(response.url()).pathname === `/api/proceedings/${code}/drafts`
    && response.request().method() === "POST",
  );
  await (await chooserReady).setFiles(fixture);
  const imported = await importReady;
  assert.equal(imported.status(), 201, "Word import must create a draft");
  const { id } = await imported.json();
  await page.waitForURL((url) => url.pathname === `${draftPath}/${id}`);
  await page.getByLabel("Draft title").waitFor();
  console.log("Imported synthetic Word draft", new URL(page.url()).pathname);

  const host = page.locator(".word-host");
  const primary = page.getByRole("link", { name: "Download .docx to edit" });
  await primary.waitFor();
  assert.equal(await host.count(), 0, "Word content is loaded only after a browser action");
  assert.match(await primary.getAttribute("href"), new RegExp(`/drafts/${id}/revisions/1/download`));
  await page.getByRole("button", { name: "Quick view" }).click();
  for (const text of [
    "Statement of facts (synthetic)",
    "Alpha item two",
    "Restart item one",
  ]) {
    await host.getByText(text, { exact: true }).first().waitFor();
  }
  await page.getByRole("button", { name: "Mode: Viewing" }).waitFor();
  assert.equal(await page.getByRole("button", { name: "Save", exact: true }).isDisabled(), true);
  assert.equal(await page.getByText("Word could not display part of this document.").count(), 0);

  const headingText = "Statement of facts (synthetic)";
  await page.reload();
  await page.getByRole("button", { name: "Edit in browser" }).click();
  await page.getByRole("button", { name: "Mode: Editing" }).waitFor();
  const paragraph = host.getByText(headingText, { exact: true }).first();
  const edit = " (Browser edit)";
  await paragraph.click();
  await page.keyboard.press("End");
  await page.keyboard.type(edit);
  const waitForEdit = () => page.waitForFunction((text) =>
    document.querySelector(".word-host")?.textContent.includes(text), headingText + edit);
  await waitForEdit();

  await page.getByRole("status").filter({ hasText: /Saved .*\(rev (?:[2-9]|\d{2,})\)/ }).waitFor();
  await page.getByRole("tab", { name: "Details", exact: true }).click();
  const details = page.getByRole("tabpanel", { name: "Details", exact: true });
  const downloadReady = page.waitForEvent("download");
  await details.getByRole("button", { name: "Download .docx", exact: true }).click();
  await (await downloadReady).saveAs(exported);

  await page.reload();
  await page.getByRole("button", { name: "Quick view" }).click();
  await waitForEdit();
  assert.deepEqual(errors, [], "Uncaught browser errors");
  if (process.env.WORD_SCREENSHOT) await page.screenshot({ path: process.env.WORD_SCREENSHOT });
  console.log("Saved, downloaded and reopened edited Word draft", exported);
  await verifyExport(exported, headingText + edit);
  console.log("Verified DOCX numbering, sections and linked footnotes");
} catch (error) {
  if (process.env.WORD_SCREENSHOT) await page.screenshot({ path: process.env.WORD_SCREENSHOT });
  throw error;
} finally {
  await browser.close();
}
