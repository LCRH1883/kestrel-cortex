import assert from "node:assert/strict";
import { test } from "node:test";
import { attentionRows, dueWithin, homeSteps, nextStep, pleadingState } from "./homeSteps.ts";

const fresh = { code: "C1", evidence: 0, inboxWaiting: 0, claims: 0, events: 0, pleading: { kind: "none" as const } };

test("a new case: numbered steps, all not started, add files first", () => {
  const steps = homeSteps(fresh);
  assert.deepEqual(
    steps.map((s) => s.title),
    [
      "1. Add your evidence",
      "2. Sort what is in the Inbox",
      "3. Record the claims",
      "4. Build the chronology",
      "5. Link evidence to each claim",
      "6. Answer or draft the pleadings",
    ],
  );
  assert.equal(steps[0].action, "add");
  assert.equal(steps[0].stateText, "Not started");
  assert.equal(steps[4].stateText, "After the claims");
  assert.equal(steps[5].link?.to, "/c/C1/documents?add=1");
});

test("a case under way says what is done and what is waiting, in words", () => {
  const steps = homeSteps({
    code: "C 1",
    evidence: 142,
    inboxWaiting: 7,
    claims: 3,
    events: 40,
    unproved: { count: 2, to: "/c/C 1/analysis/matrix" },
    pleading: { kind: "missing", title: "Response to civil claim", count: 1 },
  });
  const by = Object.fromEntries(steps.map((s) => [s.key, s]));
  assert.equal(by.evidence.stateText, "Done");
  assert.equal(by.evidence.detail, "142 items");
  assert.equal(by.inbox.stateText, "7 waiting");
  assert.equal(by.inbox.link?.to, "/c/C%201/inbox");
  assert.equal(by.claims.detail, "3 claims");
  assert.equal(by.chronology.state, "progress");
  assert.equal(by.proof.stateText, "2 not linked yet");
  assert.equal(by.pleadings.detail, "Response to civil claim: 1 item still missing");
});

test("counts still loading say so instead of guessing", () => {
  const steps = homeSteps({ code: "C1", claims: 1 });
  assert.ok(steps.filter((s) => s.key !== "claims").every((s) => s.stateText === "Checking…"));
});

test("a pleading served on us comes before finishing our own draft", () => {
  const served = { label: "NOCC", can_answer: true, responses: [] };
  const draft = { title: "Our claim", filed: false, form: "nocc", gaps: [1] };
  assert.deepEqual(pleadingState([served], [draft]), { kind: "answer", label: "NOCC" });
  assert.deepEqual(pleadingState([], [draft, { title: "Response", filed: false, form: "response", gaps: [1, 2] }]), {
    kind: "missing",
    title: "Response",
    count: 2,
  });
  assert.deepEqual(pleadingState([], [{ ...draft, filed: true, gaps: [] }]), { kind: "filed" });
  assert.deepEqual(pleadingState([], []), { kind: "none" });
});

test("needs your attention: overdue tasks first, then the rest, nothing when all is well", () => {
  const empty = { code: "C1", overdue: [], overdueCount: 0, dueSoon: 0, failed: 0, sections: {} };
  assert.deepEqual(attentionRows(empty), []);
  const overdue = [1, 2, 3, 4].map((id) => ({ id, title: `Task ${id}`, due_date: "2026-12-01" }));
  const rows = attentionRows({
    ...empty,
    overdue,
    overdueCount: 5,
    dueSoon: 1,
    failed: 2,
    unprotected: 2,
    suggested: 3,
    sections: {
      contradictions: { count: 1, to: "/c/C1/analysis/contradictions" },
      gaps: { count: 0, to: "/x" },
      unreviewed: { count: 4, to: "/c/C1/analysis/graph" },
    },
  });
  assert.deepEqual(
    rows.map((r) => r.text),
    [
      "Task 1, overdue since 1 Dec 2026",
      "Task 2, overdue since 1 Dec 2026",
      "Task 3, overdue since 1 Dec 2026",
      "2 more overdue tasks",
      "1 task due in the next 7 days",
      "2 files could not be read",
      "2 copies without their originals’ privilege tag or restriction",
      "3 AI suggestions to accept or reject",
      "1 possible inconsistency to review",
      "4 suggested links to review",
    ],
  );
  assert.equal(rows[0].link.to, "/c/C1/tasks?id=1");
});

test("due within a week counts today and the seventh day", () => {
  assert.equal(dueWithin("2026-12-16", "2026-12-16", 7), true);
  assert.equal(dueWithin("2026-12-23", "2026-12-16", 7), true);
  assert.equal(dueWithin("2026-12-24", "2026-12-16", 7), false);
  assert.equal(dueWithin("2026-12-15", "2026-12-16", 7), false);
  assert.equal(dueWithin(null, "2026-12-16", 7), false);
});

test("what to do next is the first step not done, and nothing while that one is still being counted", () => {
  assert.equal(nextStep(homeSteps(fresh))?.key, "evidence");
  assert.equal(nextStep(homeSteps({ ...fresh, evidence: 5, claims: 2, events: 3 }))?.key, "chronology");
  assert.equal(nextStep(homeSteps({ code: "C1", claims: 1 })), undefined);
  assert.equal(nextStep(homeSteps({ ...fresh, evidence: undefined })), undefined);
});
