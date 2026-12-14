import assert from "node:assert/strict";
import test from "node:test";
import { looksSentName, mailFolderOptions, nextSentFolders } from "./mailFolderOptions.ts";

const opaqueId = "synthetic_graph_id_".repeat(8);
const saved = `id:${opaqueId}`;

test("Outlook options display the discovered path and retain the exact reference", () => {
  const folder = { id: opaqueId, path: "Inbox/Client A", shared: true, total_count: 0, allowed: true };
  assert.deepEqual(mailFolderOptions([folder], [saved], true, false), [
    { value: saved, label: "Inbox/Client A (shared) · 0", disabled: false },
  ]);
});

test("saved Outlook references have a readable fallback when their names are unavailable", () => {
  assert.deepEqual(mailFolderOptions([], [saved], true, true), [
    { value: saved, label: "Saved Outlook folder 1", disabled: false },
  ]);
});

test("a legacy Inbox selection stays intact, and nested folders require their own selection", () => {
  const folders = [
    { id: "inbox-id", path: "Inbox", shared: true, total_count: null, allowed: true },
    { id: "nested-id", path: "Inbox/Subfolder", shared: true, total_count: null, allowed: false },
  ];
  assert.deepEqual(mailFolderOptions(folders, ["Inbox"], true, false), [
    { value: "Inbox", label: "Inbox (shared)", disabled: false },
    { value: "id:nested-id", label: "Inbox/Subfolder (shared) (not allowed)", disabled: true },
  ]);
  assert.equal(mailFolderOptions(folders, ["Inbox"], true, true)[1].disabled, false);
});

test("usual sent mail folder names are recognised", () => {
  for (const name of ["Sent", "Sent Items", "INBOX.Sent", "[Gmail]/Sent Mail", "sentitems"]) assert.ok(looksSentName(name), name);
  for (const name of ["Inbox", "Sent to court", "Consent"]) assert.ok(!looksSentName(name), name);
});

test("selecting a Sent folder ticks it once, and dropping a folder unticks it", () => {
  const folders = [
    { id: "in", path: "Inbox", shared: false, total_count: 1, allowed: true, looks_sent: false },
    { id: "out", path: "Sent Items", shared: false, total_count: 1, allowed: true, looks_sent: true },
  ];
  const seen = new Set<string>();
  assert.deepEqual(nextSentFolders(["id:in", "id:out"], [], folders, true, seen), ["id:out"]);
  // Unticked by the owner: it stays unticked.
  assert.deepEqual(nextSentFolders(["id:in", "id:out"], [], folders, true, seen), []);
  assert.deepEqual(nextSentFolders(["id:in"], ["id:out"], folders, true, seen), []);
  // Outlook folders wait for their names before they can be recognised.
  const waiting = new Set<string>();
  assert.deepEqual(nextSentFolders(["id:out"], [], [], true, waiting), []);
  assert.deepEqual(nextSentFolders(["id:out"], [], folders, true, waiting), ["id:out"]);
  assert.deepEqual(nextSentFolders(["INBOX", "Sent"], [], [], false, new Set()), ["Sent"]);
});
