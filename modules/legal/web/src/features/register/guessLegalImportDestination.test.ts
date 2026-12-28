import assert from "node:assert/strict";
import { test } from "node:test";
import { guessLegalImportDestination } from "./guessLegalImportDestination.ts";

test("only clearly named PDF and DOCX pleadings suggest the register", () => {
  assert.equal(guessLegalImportDestination("2026-04-28 Response to Civil Claim.pdf"), "court");
  assert.equal(guessLegalImportDestination("Amended_Notice_of_Civil_Claim.docx"), "court");
  assert.equal(guessLegalImportDestination("Response-to-Counterclaim.PDF"), "court");
  assert.equal(guessLegalImportDestination("Claim expense invoice.pdf"), undefined);
  assert.equal(guessLegalImportDestination("Response to Civil Claim.eml"), undefined);
});
