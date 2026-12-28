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
  visibleConflictRows,
  type SyncConflict,
} from "./sync.ts";
import { conflictCopy, mergeLeft } from "./syncConflictCopy.ts";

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
    assert.equal(pillLabel("server_restored"), "Sync stopped");
    assert.match(statusLabel("server_restored"), /restored from a backup/);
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

it("distinguishes a withheld conflict from a deleted record", () => {
  assert.equal(conflictLine({ op: "U", device: "Desktop", changed_fields: ["payload"], server_fields: {}, withheld: true }),
    "The source is unavailable. Conflict details are hidden.");
});


describe("linked sync conflict rows", () => {
  const linked = {
    ids: [1, 2],
    token: "review-token",
    label: "Linked review",
    server: "Accepted",
    desktop: "Rejected",
  };
  const primary: SyncConflict = {
    id: 1,
    model: "reviews.Decision",
    model_name: "Decision",
    table: "reviews_decision",
    row_uuid: "decision",
    proceeding_uuid: null,
    device: "Laptop",
    op: "U",
    changed_fields: ["status"],
    server_fields: { status: "accepted" },
    desktop_fields: { status: "rejected" },
    protected_review: true,
    linked_review: linked,
    status: "pending",
    created_at: "2026-01-01T00:00:00Z",
    resolved_at: null,
    resolved_by: null,
  };
  const secondary = { ...primary, id: 2, row_uuid: "linked-record" };

  it("presents both decisions on the primary row regardless of list order", () => {
    assert.deepEqual(visibleConflictRows([secondary, primary]), [{ conflict: primary, review: linked }]);
  });

  it("preserves individual rows when a linked record is missing or withheld", () => {
    assert.deepEqual(visibleConflictRows([secondary]), [{ conflict: secondary, review: undefined }]);
    assert.deepEqual(visibleConflictRows([primary]), [{ conflict: primary, review: undefined }]);
    const withheld = { ...secondary, withheld: true };
    assert.deepEqual(visibleConflictRows([primary, withheld]), [
      { conflict: primary, review: undefined },
      { conflict: withheld, review: undefined },
    ]);
  });

  it("preserves ordinary conflict rows", () => {
    const ordinary = { ...primary, linked_review: undefined, protected_review: false };
    assert.deepEqual(visibleConflictRows([ordinary]), [{ conflict: ordinary, review: undefined }]);
  });
});

describe("conflict words for each kind", () => {
  const base: SyncConflict = {
    id: 7,
    kind: "edited_both",
    model: "tasks.Task",
    model_name: "Task",
    table: "tasks_task",
    row_uuid: "row",
    proceeding_uuid: null,
    case_code: "C1",
    evidence_label: null,
    device: "Laptop",
    op: "U",
    changed_fields: ["title"],
    server_fields: { title: "Server" },
    desktop_fields: { title: "Desktop" },
    can_keep_server: true,
    can_apply_desktop: true,
    status: "pending",
    created_at: "2026-01-01T00:00:00Z",
    resolved_at: null,
    resolved_by: null,
  };
  const internal = /depends:|same_link|\bop\b|tasks\.Task|cases\.|arguments\./;
  const all = (copy: ReturnType<typeof conflictCopy>) =>
    [copy.title, copy.explanation, ...copy.actions.flatMap((a) => [a.label, a.effect, a.reason ?? ""])].join(" ");

  it("explains a server delete that waits for this computer's work and offers only the server version", () => {
    const deferred: SyncConflict = {
      ...base, kind: "deferred_delete", model_name: "Proceeding party", device: null, op: "D",
      changed_fields: [], server_fields: {}, can_keep_server: false, can_apply_desktop: false,
      blocking: [{ record: "evidence use", case_code: "C1", evidence_label: "EV-0001" }],
    };
    const copy = conflictCopy(deferred);
    assert.equal(copy.title, "Proceeding party was deleted on the server");
    assert.match(copy.explanation, /has not been sent yet and still uses it \(evidence use\)/);
    assert.deepEqual(copy.actions.map((a) => [a.choice, a.enabled]), [["keep_server", false]]);
    assert.match(copy.actions[0].reason ?? "", /remove or change the work/);
    assert.deepEqual(copy.links[0], { label: "Open EV-0001", href: "/c/C1/evidence/EV-0001" });
    assert.doesNotMatch(all(copy), internal);
    const ready = conflictCopy({ ...deferred, blocking: [], can_keep_server: true });
    assert.deepEqual(ready.actions.map((a) => [a.label, a.enabled]), [["Keep server version", true]]);
  });

  it("says a pulled record waits for the record it belongs to, with no choice to make", () => {
    const held: SyncConflict = {
      ...base, kind: "waiting_parent", model_name: "Production delivery", device: null, op: "U",
      changed_fields: [], server_fields: {}, desktop_fields: {}, can_keep_server: false, can_apply_desktop: false,
      waiting_for: "production edition",
    };
    const copy = conflictCopy(held);
    assert.equal(copy.title, "Production delivery is waiting for its production edition");
    assert.match(copy.explanation, /^Waiting for its production edition from the server\. It is added automatically when that arrives\./);
    assert.deepEqual(copy.actions, []);
    assert.deepEqual(copy.links, [{ label: "Open case C1", href: "/c/C1" }]);
    assert.doesNotMatch(all(copy), /waits:|internal|\bop\b/);
    const unnamed = conflictCopy({ ...held, waiting_for: null, withheld: true });
    assert.equal(unnamed.title, "Production delivery is waiting for the record it belongs to");
    assert.deepEqual(unnamed.links, []);
  });

  it("lets a desktop change that points at a deleted record be discarded, not applied", () => {
    const missing: SyncConflict = {
      ...base, kind: "missing_target", server_fields: {}, changed_fields: ["proceeding"], can_apply_desktop: false,
      targets: [{ field: "proceeding", record: "proceeding", state: "deleted", conflict_id: null }],
    };
    const copy = conflictCopy(missing);
    assert.equal(copy.title, "Task from Laptop refers to something the server no longer has");
    assert.match(copy.explanation, /the proceeding it belongs to was deleted on the server/);
    assert.deepEqual(copy.actions.map((a) => a.label), ["Discard the desktop's change"]);
    assert.match(copy.actions[0].effect, /stays only on Laptop/);
    const held = conflictCopy({ ...missing, targets: [{ ...missing.targets![0], state: "held", conflict_id: 3 }] });
    assert.deepEqual(held.links[0], { label: "Go to the conflict for the proceeding", href: "#sync-conflict-3" });
    const back = conflictCopy({ ...missing, can_apply_desktop: true,
      targets: [{ ...missing.targets![0], state: "present" }] });
    assert.deepEqual(back.actions.map((a) => a.choice), ["keep_server", "apply_desktop"]);
    assert.doesNotMatch(all(copy), internal);
  });

  it("offers a person the merge of two links only when they agree", () => {
    const review = {
      kind: "duplicate_link" as const, ids: [7], token: "t", label: "Two links to the same passage",
      server: "Supports", desktop: "Supports", case_code: "C1", evidence_label: "EV-8001", page: 2,
      target: "proposition P-1", target_path: "analysis/matrix?proposition=P-1", merge_problem: null,
      links: [],
    };
    const row: SyncConflict = { ...base, kind: "duplicate_link", model_name: "Evidence use", device: null,
      changed_fields: [], can_apply_desktop: false, linked_review: review };
    const copy = conflictCopy(row, review);
    assert.match(copy.explanation, /connect page 2 of EV-8001 to proposition P-1/);
    assert.deepEqual(copy.actions.map((a) => [a.label, a.enabled]),
      [["These are the same link", true], ["Keep both", true]]);
    assert.match(copy.actions[0].effect, /older link is kept/);
    assert.match(copy.actions[1].effect, /every computer keeps both/);
    assert.deepEqual(copy.links.map((l) => l.href), ["/c/C1/evidence/EV-8001", "/c/C1/analysis/matrix?proposition=P-1"]);
    const differ = conflictCopy(row, { ...review, merge_problem: "These links point in different directions." });
    assert.deepEqual(differ.actions.map((a) => a.enabled), [false, true]);
    assert.equal(differ.actions[0].reason, "These links point in different directions.");
    assert.deepEqual(visibleConflictRows([row]), [{ conflict: row, review }]);
    assert.doesNotMatch(all(copy), internal);
  });

  it("explains a link this computer keeps aside while the server decides, with nothing to choose", () => {
    const review = {
      kind: "waiting_link" as const, ids: [9], token: "", label: "Two links to the same passage", server: "",
      desktop: "", case_code: "C1", evidence_label: "EV-8001", page: 2, target: "proposition P-1",
      target_path: "analysis/matrix?proposition=P-1",
    };
    const row: SyncConflict = { ...base, id: 9, kind: "waiting_link", model_name: "Evidence use", device: null,
      changed_fields: [], can_apply_desktop: false, linked_review: review };
    const copy = conflictCopy(row, review);
    assert.equal(copy.title, "Two links to the same passage are waiting for a decision on the server");
    assert.match(copy.explanation, /page 2 of EV-8001 to proposition P-1/);
    assert.deepEqual(copy.actions, []);
    assert.equal(copy.links.length, 2);
    assert.doesNotMatch(all(copy), internal);
    const hidden = conflictCopy({ ...row, linked_review: null, withheld: true, linked_review_required: true });
    assert.equal(hidden.explanation, "The source is unavailable. Conflict details are hidden.");
  });

  it("offers a merge by detail and a second record only when the server says so", () => {
    const yes = (key: "keep_server" | "apply_desktop" | "merge" | "keep_both") => ({ key, allowed: true, reason: "", choice: key });
    const details = [
      { key: "date_start", label: "Date and time", server: "8 May 2024", desktop: "9 May 2024" },
      { key: "title", label: "Title", server: "Server", desktop: "" },
    ];
    const choices = [yes("keep_server"), yes("apply_desktop"), yes("merge"), yes("keep_both")];
    const copy = conflictCopy({ ...base, choices, merge_details: details });
    assert.equal(copy.merge?.label, "Save merged task");
    assert.deepEqual(copy.actions.map((a) => a.label), ["Keep all from the server", "Keep all from Laptop", "Keep both"]);
    assert.deepEqual(copy.refused, []);
    assert.match(all(copy), /becomes a second task/);
    assert.equal(mergeLeft(details, { title: "server" }), "Still to pick: date and time.");
    assert.equal(mergeLeft(details, { title: "server", date_start: "desktop" }), "");
    const single = conflictCopy({ ...base, merge_details: [],
      choices: [yes("keep_server"), yes("apply_desktop"), { key: "merge", allowed: false, reason: "Only one.", choice: null }, yes("keep_both")] });
    assert.equal(single.merge, undefined);
    assert.deepEqual(single.actions.map((a) => a.label), ["Keep server version", "Use desktop version", "Keep both"]);
    assert.deepEqual(single.refused, [{ label: "Merge", reason: "Only one." }]);
  });

  it("says why each choice without a button is not possible, one line for each reason", () => {
    const no = (key: "apply_desktop" | "merge" | "keep_both", reason: string) =>
      ({ key, allowed: false, reason, choice: null });
    const keep = { key: "keep_server" as const, allowed: true, reason: "", choice: "keep_server" as const };
    const use = { key: "apply_desktop" as const, allowed: true, reason: "", choice: "apply_desktop" as const };
    const edited = conflictCopy({ ...base, choices: [keep, use, no("merge", "Not yet."), no("keep_both", "One record.")] });
    assert.deepEqual(edited.refused, [{ label: "Merge", reason: "Not yet." }, { label: "Keep both", reason: "One record." }]);
    const hidden = conflictCopy({ ...base, withheld: true, can_apply_desktop: false,
      choices: [keep, no("apply_desktop", "Hidden."), no("merge", "Hidden."), no("keep_both", "Hidden.")] });
    assert.deepEqual(hidden.refused, [{ label: "Use desktop version, Merge and Keep both", reason: "Hidden." }]);
    const both = conflictCopy({ ...base, kind: "deleted_on_desktop", op: "D", server_gone: true, server_fields: {} });
    assert.deepEqual(both.actions.map((a) => a.label), ["Close"]);
    assert.deepEqual(conflictCopy(base).refused, []); // an older server sends no choices
  });

  it("hides details and blocks a linked choice once clearance is lost", () => {
    const hidden = conflictCopy({ ...base, kind: "duplicate_link", withheld: true, linked_review_required: true,
      server_fields: {}, desktop_fields: {}, changed_fields: [] });
    assert.equal(hidden.explanation, "The source is unavailable. Conflict details are hidden.");
    assert.deepEqual(hidden.actions, []);
  });

  it("keeps the ordinary kinds' choices and says what each does", () => {
    const edited = conflictCopy(base);
    assert.equal(edited.title, "Task was changed in two places");
    assert.deepEqual(edited.actions.map((a) => a.label), ["Keep server version", "Use desktop version"]);
    const deleted = conflictCopy({ ...base, kind: "deleted_on_desktop", op: "D", changed_fields: [] });
    assert.deepEqual(deleted.actions.map((a) => a.label), ["Keep server version", "Delete as on the desktop"]);
    const gone = conflictCopy({ ...base, kind: "deleted_on_server", server_fields: {} });
    assert.equal(gone.title, "Task was deleted on the server");
    const reviewed = conflictCopy({ ...base, protected_review: true, can_apply_desktop: false });
    assert.deepEqual(reviewed.actions.map((a) => a.choice), ["keep_server"]);
    // An older server without kinds still gets sensible words.
    const older = conflictCopy({ ...base, kind: undefined, can_keep_server: undefined, can_apply_desktop: undefined });
    assert.equal(older.kind, "edited_both");
    assert.deepEqual(edited.links, [{ label: "Open case C1", href: "/c/C1" }]);
  });
});
