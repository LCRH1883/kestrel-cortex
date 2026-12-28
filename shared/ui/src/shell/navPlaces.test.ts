import assert from "node:assert/strict";
import { test } from "node:test";
import { ALL_PLACES, activeNav, NAV_GROUPS, subHref } from "./navPlaces.ts";

const where = (path: string) => {
  const hit = activeNav(path);
  return hit ? `${hit.place.label} / ${hit.sub.label}` : null;
};

test("Overview and Inbox, then the three processes: Evidence, Investigation, Court case; plus Settings", () => {
  assert.equal(NAV_GROUPS.flatMap((g) => g.places).length, 10);
  assert.deepEqual(NAV_GROUPS.map((g) => g.label), [null, "Evidence", "Investigation", "Court case"]);
  assert.deepEqual(NAV_GROUPS[0].places.map((p) => p.label), ["Overview", "Inbox"]);
  // Correspondence is messaging about the court case, not evidence.
  assert.deepEqual(NAV_GROUPS[3].places.map((p) => p.label), ["Court case", "Correspondence", "Law", "Drafts & binders"]);
  assert.equal(ALL_PLACES.at(-1)?.label, "Settings");
});

test("every screen has exactly one home", () => {
  const screens: Record<string, string> = {
    "/c/C1": "Overview / Home",
    "/c/C1/case": "Overview / Home",
    "/c/C1/case/": "Overview / Home",
    "/c/C1/case/notes": "Overview / Notes",
    "/c/C1/case/linked": "Overview / Linked cases",
    "/c/C1/case/details": "Court case / Details",
    "/c/C1/case/relief": "Court case / Details",
    "/c/C1/case/parties": "People & things / Parties & groups",
    "/c/C1/case/groups": "People & things / Parties & groups",
    "/c/C1/case/lawyers": "Court case / Lawyers",
    "/c/C1/case/people": "People & things / Witnesses & others",
    "/c/C1/tasks": "Overview / Tasks",
    "/c/C1/inbox": "Inbox / Files",
    "/inbox": "Inbox / Files",
    "/correspondence/inbox": "Inbox / Mail",
    "/c/C1/ai": "Inbox / AI suggestions",
    "/c/C1/suggestions": "Inbox / AI suggestions",
    "/c/C1/agents": "Inbox / Agent runs",
    "/c/C1/document-checks": "Court case / Document checks",
    "/c/C1/productions": "Court case / Productions",
    "/c/C1/evidence/EV-0001": "Evidence / Files",
    "/c/C1/read/EV-0001": "Evidence / Files",
    "/c/C1/evidence-emails": "Evidence / Email",
    "/c/C1/evidence-emails/MSG-001": "Evidence / Email",
    "/c/C1/chats": "Evidence / Chats",
    "/c/C1/chats/timeline": "Evidence / Chats",
    "/c/C1/chats/compare": "Evidence / Chats",
    "/c/C1/transcripts": "Evidence / Transcripts",
    "/c/C1/correspondence/COR-1": "Correspondence / Correspondence",
    "/c/C1/letters/4": "Correspondence / Correspondence",
    "/c/C1/chronology": "Chronology / List",
    "/c/C1/analysis/timeline": "Chronology / Timeline",
    "/c/C1/analysis/storyline": "Chronology / Timeline",
    "/c/C1/analysis/map": "Chronology / Map",
    "/c/C1/analysis/key-events": "Chronology / Key events",
    "/c/C1/analysis/incidents/INC-1": "Chronology / Incidents",
    "/c/C1/people": "People & things / Everyone",
    "/people": "People & things / Everyone",
    "/c/C1/things": "People & things / Places & things",
    "/c/C1/claims/C-2": "Claims & proof / Claims",
    "/c/C1/analysis": "Claims & proof / Issue matrix",
    "/c/C1/analysis/matrix": "Claims & proof / Issue matrix",
    "/c/C1/analysis/proof": "Claims & proof / Proof map",
    "/c/C1/analysis/gaps": "Claims & proof / Missing evidence",
    "/c/C1/analysis/overview": "Overview / Home",
    "/c/C1/analysis/documents": "Evidence / Found in files",
    "/c/C1/analysis/suggestions": "Inbox / AI suggestions",
    "/c/C1/analysis/exports": "Drafts & binders / Print & share",
    "/c/C1/court-timeline": "Court case / Court timeline",
    "/c/C1/documents/12": "Court case / Documents",
    "/c/C1/applications/3": "Court case / Applications",
    "/c/C1/authorities": "Law / Case law",
    "/c/C1/legislation": "Law / Legislation",
    "/c/C1/notes": "Overview / Notes",
    "/c/C1/notes/4": "Overview / Notes",
    "/c/C1/drafts/9": "Drafts & binders / Drafts",
    "/c/C1/binders": "Drafts & binders / Binders",
    "/settings/sync": "Settings / Settings",
    "/health": "Settings / System health",
  };
  for (const [path, home] of Object.entries(screens)) {
    assert.equal(where(path), home, path);
    const homes = ALL_PLACES.flatMap((p) => p.subs.filter((s) => s.match.test(path)));
    assert.equal(homes.length, 1, `${path} matches ${homes.length} screens`);
  }
});

test("screens that collect waiting work can carry a count, each under its own id", () => {
  const ids = ALL_PLACES.flatMap((p) => p.subs.map((s) => s.id)).filter(Boolean);
  assert.deepEqual(ids, ["inbox-files", "inbox-mail", "inbox-ai", "court-checks"]);
  // Document checks are court work: they sit under Court case, with their count.
  assert.equal(ALL_PLACES.find((p) => p.subs.some((s) => s.id === "court-checks"))?.label, "Court case");
});

test("screens outside the navigation light up nothing", () => {
  assert.equal(where("/c/C1/search"), null);
  assert.equal(where("/capture"), null);
  assert.equal(where("/c/C1/correspondencex"), null);
  assert.equal(where("/c/C1/analysis/matrixes"), null);
  // All cases and Deleted cases open from the case menu in the top bar.
  assert.equal(where("/c/C1/case/all"), null);
  assert.equal(where("/c/C1/case/trash"), null);
});

test("links carry the open case, and need one for case screens", () => {
  const files = ALL_PLACES.find((p) => p.key === "inbox")!.subs[0];
  assert.equal(subHref(files, "C 1"), "/c/C%201/inbox");
  assert.equal(subHref(files, undefined), "/inbox");
  const claims = ALL_PLACES.find((p) => p.key === "claims")!.subs[0];
  assert.equal(subHref(claims, undefined), "/");
});
