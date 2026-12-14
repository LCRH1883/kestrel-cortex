// Run: node --test core/web/src/features/settings/storage.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { driveStateHelp, holdsLine, jobIsActive, jobLine, previewLine, spaceLine, storedOnLine } from "./storage.ts";

describe("storage words", () => {
  it("says what a drive's state means, in words", () => {
    assert.match(driveStateHelp({ status: "offline", blob_count: 3 }), /^Not connected\. Its files cannot be opened/);
    assert.equal(driveStateHelp({ status: "offline", blob_count: 0 }), "Not connected.");
    assert.match(driveStateHelp({ status: "read_only", blob_count: 1 }), /nothing can be written/);
    assert.equal(driveStateHelp({ status: "online", blob_count: 1 }), "Connected.");
  });

  it("writes sizes and space", () => {
    assert.equal(holdsLine(1, 2048), "1 file · 2.0 KB");
    assert.equal(holdsLine(12, 5 * 1024 * 1024), "12 files · 5.0 MB");
    assert.equal(spaceLine(1024 ** 3, 4 * 1024 ** 3), "1.00 GB free of 4.00 GB");
    assert.equal(spaceLine(null, null), "Free space not known");
    assert.match(spaceLine(null, null, false), /not connected/);
  });

  it("describes a move before it starts", () => {
    const base = { target: "Evidence-02", selected: 3, to_move: 2, already_there: 1, bytes: 1024, free_bytes: 1, fits: true };
    assert.equal(
      previewLine(base),
      "2 files (1.0 KB) will move to Evidence-02. 1 file already there; an old copy kept earlier is removed if a backup now includes it.",
    );
    assert.match(previewLine({ ...base, already_there: 0, fits: false }), /Not enough free space on Evidence-02\.$/);
    assert.equal(previewLine({ ...base, selected: 0 }), "Nothing matches this selection.");
  });

  it("says where an original is when it is on a drive", () => {
    assert.equal(storedOnLine(null), null);
    assert.equal(storedOnLine({ drive: "Evidence-02", status: "online" }), "Original stored on drive Evidence-02 (connected).");
    assert.match(storedOnLine({ drive: "Evidence-02", status: "offline" }) ?? "", /^Original stored on drive Evidence-02, not connected\./);
  });

  it("describes a job's progress", () => {
    const job = { status_label: "Running", done: 3, total: 10, moved: 3, kept_old: 1, failed: 0 };
    assert.equal(jobLine(job), "Running: 3 of 10 · 3 moved, 1 old copy kept, 0 not moved");
    assert.equal(jobIsActive({ status: "running" }), true);
    assert.equal(jobIsActive({ status: "done" }), false);
  });
});
