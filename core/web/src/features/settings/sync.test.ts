// Run: node --test core/web/src/features/settings/sync.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  canCreatePairingCode,
  casesLine,
  conflictLine,
  deviceLine,
  fieldValue,
  formatPairingCode,
  isPairingCodeComplete,
  lastSyncedLine,
  pillLabel,
  pullSummary,
  serverUrlProblem,
  serverUrlWarning,
  statusLabel,
  statusTone,
  toneColor,
} from "./sync.ts";

const iso = (s: string) => `at ${s}`;

describe("sync words", () => {
  it("requires explicit trust on shared sites and servers without account information", () => {
    assert.equal(canCreatePairingCode(false, false), true);
    for (const sharedSite of [true, undefined]) {
      assert.equal(canCreatePairingCode(sharedSite, false), false);
      assert.equal(canCreatePairingCode(sharedSite, true), true);
    }
  });

  it("names every status in plain words, with a tone", () => {
    assert.equal(statusLabel("synced"), "Up to date");
    assert.equal(statusLabel("offline"), "Waiting for the server");
    assert.equal(statusLabel("paused_update_desktop"), "Paused: update this desktop app");
    assert.equal(statusLabel("paused_update_server"), "Paused: the server needs updating");
    assert.equal(statusLabel("revoked"), "Access removed");
    assert.equal(statusTone("synced"), "ok");
    assert.equal(statusTone("syncing"), "busy");
    assert.equal(statusTone("paused_protocol"), "warning");
    assert.equal(statusTone("revoked"), "error");
    assert.equal(toneColor("warning"), "warning");
  });

  it("keeps the top-bar word short", () => {
    assert.equal(pillLabel("synced"), "Synced");
    assert.equal(pillLabel("syncing"), "Syncing…");
    assert.equal(pillLabel("offline"), "Waiting for server");
    assert.equal(pillLabel("paused_update_server"), "Sync paused");
    assert.equal(pillLabel("error"), "Sync stopped");
  });

  it("summarises a two-way sync", () => {
    assert.equal(
      pullSummary({ status: "synced", pushed: 2, applied: 3, blobs: 1, blobs_uploaded: 0 }),
      "Up to date: 2 changes sent, 3 changes received, 1 file transferred.",
    );
    assert.equal(pullSummary({ status: "synced", applied: 1, blobs: 3 }), "Up to date: 0 changes sent, 1 change received, 3 files transferred.");
    assert.match(
      pullSummary({
        status: "synced",
        pushed: 1,
        applied: 0,
        blobs_uploaded: 2,
        conflicts: [{ id: 1, model: "tasks.Task", uuid: "u", op: "U", changed_fields: ["title"] }],
        push_errors: [{}],
      }),
      /^Sync incomplete: 1 change sent, 0 changes received, 2 files transferred\. 1 item was also changed on the server: the server kept its version until someone there chooses which one to keep\. 1 change was not accepted by the server; it stays on this computer\.$/,
    );
    assert.match(
      pullSummary({ status: "synced", applied: 2, blobs: 0, integrity_alarms: [{}], errors: [{}, {}] }),
      /1 item differs from the server and was kept as on this computer\. 2 changes could not be saved\.$/,
    );
    assert.equal(pullSummary({ status: "offline", detail: "No route." }), "No route.");
    assert.equal(pullSummary({ status: "synced", busy: true, detail: "A sync is already running." }),
      "A sync is already running.");
    assert.equal(pullSummary({ status: "revoked" }), "Access removed");
    assert.match(pullSummary({ status: "unpaired" }), /not connected/);
  });

  it("describes sync conflicts in plain words", () => {
    assert.equal(conflictLine({ op: "U", device: "Laptop", changed_fields: ["title", "due_date"] }), "Changed on Laptop: title, due date");
    assert.equal(conflictLine({ op: "D", device: null, changed_fields: [] }), "Deleted on a desktop, but changed on the server");
    assert.equal(fieldValue(null), "(empty)");
    assert.equal(fieldValue({ username: "ada" }), "ada");
    assert.equal(fieldValue("x".repeat(200)).length, 118);
    assert.equal(fieldValue(true), "true");
  });

  it("formats pairing codes as they are typed", () => {
    assert.equal(formatPairingCode("abcd efgh-jk lm"), "ABCD-EFGH-JKLM");
    assert.equal(formatPairingCode("abcde"), "ABCD-E");
    assert.equal(isPairingCodeComplete("abcdefghjklm"), true);
    assert.equal(isPairingCodeComplete("ABCD-EFGH"), false);
  });

  it("checks server addresses like the server does", () => {
    assert.equal(serverUrlProblem("https://cases.example.org"), null);
    assert.equal(serverUrlProblem("http://localhost:8000"), null);
    assert.equal(serverUrlProblem("http://127.0.0.1:8000"), null);
    assert.equal(serverUrlProblem("http://192.168.1.50:8000"), null);
    assert.equal(serverUrlProblem("http://10.0.0.5:8000"), null);
    assert.equal(serverUrlProblem("http://100.64.1.2:8000"), null);
    assert.equal(serverUrlProblem("http://mac-mini.local:8000"), null);
    assert.equal(serverUrlProblem("http://office-server:8000"), null);
    assert.match(serverUrlProblem("http://cases.example.org") ?? "", /https:\/\//);
    assert.match(serverUrlProblem("http://8.8.8.8:8000") ?? "", /https:\/\//);
    assert.match(serverUrlProblem("cases.example.org") ?? "", /starting with https/);
    assert.equal(serverUrlProblem("  "), "Enter the server address.");
    assert.equal(serverUrlWarning("https://cases.example.org"), null);
    assert.equal(serverUrlWarning("http://127.0.0.1:8000"), null);
    assert.match(serverUrlWarning("http://192.168.1.50:8000") ?? "", /unencrypted http/i);
    assert.match(serverUrlWarning("http://mac-mini.local:8000") ?? "", /unencrypted http/i);
  });

  it("describes times, cases and devices", () => {
    assert.equal(lastSyncedLine(null, iso), "Not synced yet");
    assert.equal(lastSyncedLine("2026-12-08", iso), "Last synced at 2026-12-08");
    assert.equal(casesLine({ sync_all_cases: true, selected_proceeding_uuids: [] }), "All cases");
    assert.equal(casesLine({ sync_all_cases: false, selected_proceeding_uuids: ["a", "b"] }), "2 cases");
    assert.equal(casesLine({ sync_all_cases: false, selected_proceeding_uuids: [] }), "No cases");
    assert.equal(deviceLine({ active: false, last_seen_at: null }, iso), "Access removed");
    assert.equal(deviceLine({ active: true, last_seen_at: null }, iso), "Not seen yet");
    assert.equal(conflictLine({ op: "U", device: "Office laptop", changed_fields: ["title"], server_fields: {} }),
      "Deleted on the server, but changed on Office laptop");
    assert.equal(deviceLine({ active: true, last_seen_at: "x" }, iso), "Last seen at x");
  });
});
