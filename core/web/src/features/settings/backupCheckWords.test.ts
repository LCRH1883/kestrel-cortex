import assert from "node:assert/strict";
import { test } from "node:test";
import { checkLines, checkTitle, checkTone, type BackupCheck } from "./backupCheckWords.ts";

const good: BackupCheck = {
  ok: true, problem: null, detail: "", records: 1234, files: 1, counts_compared: true, files_away: 0, files_missing: 0,
};

test("a good backup says what was read", () => {
  assert.equal(checkTitle(good), "This backup is good.");
  assert.equal(checkTone(good), "ok");
  assert.deepEqual(checkLines(good), [
    "Every file matches its fingerprint, and the whole database part can be read: 1,234 records, 1 file.",
  ]);
  assert.match(checkLines({ ...good, counts_compared: false })[1], /could not be compared/);
});

test("files that are not in it are never hidden behind 'good'", () => {
  const away = { ...good, files_away: 2 };
  assert.equal(checkTitle(away), "This backup is good, but not every file is in it.");
  assert.equal(checkTone(away), "warn");
  assert.match(checkLines(away)[1], /^2 files on an evidence drive are not in it/);
  assert.match(checkLines({ ...good, files_missing: 1 })[1], /^1 file listed in the database was already missing/);
});

test("a problem is said in the server's words, and damage says where", () => {
  const damaged: BackupCheck = {
    ok: false, problem: "damaged", part: "files", detail: "This backup is damaged. Nothing was changed.",
  };
  assert.equal(checkTitle(damaged), "This backup is damaged. Nothing was changed.");
  assert.equal(checkTone(damaged), "bad");
  assert.match(checkLines(damaged)[0], /evidence file/);
  const newer: BackupCheck = { ok: false, problem: "newer", detail: "Made by a newer version." };
  assert.equal(checkTone(newer), "warn");
  assert.deepEqual(checkLines(newer), []);
});
