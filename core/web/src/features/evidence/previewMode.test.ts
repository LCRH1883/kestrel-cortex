import assert from "node:assert/strict";
import test from "node:test";
import type { RunSummary, VersionSummary } from "@caseorg/api-client/api";
import { previewMode } from "./previewMode.ts";

function version(kind: string, run?: Partial<RunSummary>, offline = false) {
  return {
    kind,
    storage: offline ? { drive: "Test", status: "offline", status_label: "Offline" } : null,
    extraction: run ? { status: "ready", generation: 1, ...run } as RunSummary : null,
  } satisfies Pick<VersionSummary, "kind" | "storage" | "extraction">;
}

test("raw bytes are used only for PDFs and images, even before processing", () => {
  assert.equal(previewMode(undefined), "missing");
  assert.equal(previewMode(version("image")), "image");
  assert.equal(previewMode(version("pdf", { status: "failed" })), "pdf");
  assert.equal(previewMode(version("image", {}, true)), "offline");
  assert.equal(previewMode(version("pdf", {}, true)), "offline");
  assert.equal(previewMode(version("chat")), "chat");
  assert.equal(previewMode(version("other")), "unsupported");
});

test("a ready PDF reading copy is usable even while the original drive is offline", () => {
  for (const kind of ["docx", "email", "pdf"]) {
    assert.equal(previewMode(version(kind, { has_reading_copy: true }, true)), "reading");
  }
  assert.equal(previewMode(version("docx", { has_reading_copy: true, status: "running" })), "pending");
});

test("use scoped excerpts for readable text, including earlier readings during reprocessing", () => {
  for (const kind of ["csv", "xlsx", "markdown", "html", "docx", "email"]) {
    assert.equal(previewMode(version(kind)), "unavailable");
    assert.equal(previewMode(version(kind, { status: "failed" })), "unavailable");
    assert.equal(previewMode(version(kind, { status: "pending" })), "pending");
    assert.equal(previewMode(version(kind, {})), "sample");
    assert.equal(previewMode(version(kind, { generation: 2, status: "failed" })), "sample");
  }
});

test("verified OpenDocument and Rich Text files preview only their stored readings", () => {
  for (const reader_kind of ["ods", "odt", "rtf"]) {
    assert.equal(previewMode({ ...version("other", {}, true), reader_kind }), "sample");
    assert.equal(previewMode({ ...version("other", { status: "running" }), reader_kind }), "pending");
    assert.equal(previewMode({ ...version("other", { status: "failed" }), reader_kind }), "unavailable");
  }
  assert.equal(previewMode(version("other", {})), "unsupported");
});
