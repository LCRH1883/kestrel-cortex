// Analysis browser check: the suggestions review queue (AI proposes source-backed relationships; accepted terms work
// in ordinary search offline from the model). Uses the seeded suggestion fixtures on C1 (an AI event_relation with a resolvable citation, an AI event with a
// citation problem, a search_term candidate, a rejected suggestion, and the accepted search term "site meeting").
//
// Steps: the queue lists the seeded candidates with citation state in words; Ask AI explains why it is off when no AI
// profile is enabled; the event_relation shows its server-resolved quote, opens the passage in the Source tab and is
// accepted → a relation appears on the map as "proposed"; the event with a citation problem shows the problem and
// Accept is refused; reject needs a note (refused without, recorded with) and Reopen returns it; rules run twice and
// the second run creates nothing new; a search term is added and removed in the Search terms tab; ordinary search
// finds the seeded event by "site meeting"; the analysis tab switch fits at 1440px.
//
// Leaves the database as it found it: the accepted relation is deleted through the API, and suggestions this run
// touched are put back (status, revision, review fields, review rows added by this run) and suggestions, review rows
// and search terms this run created are deleted, through a Django shell in the app container (there is no API to
// un-accept or delete a suggestion). Nothing it did not create or touch is changed.
//
// Setup as in acceptance.mjs (Playwright in /tmp/caseorg-acc), then from the repo root:
//   set -a; . ./.env; set +a
//   node tests/acceptance/analysis-suggestions.mjs <screenshot-dir>      # CHROMIUM_PATH optional
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
const require = createRequire("/tmp/caseorg-acc/package.json");
const { chromium } = require("playwright");

const base = process.env.BASE ?? "http://127.0.0.1:5173";
const out = process.argv[2] ?? ".";
const repo = fileURLToPath(new URL("../..", import.meta.url));
const log = (...a) => console.log(...a);
let failures = 0;
const check = (name, ok, extra = "") => {
  log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? ` — ${extra}` : ""}`);
  if (!ok) failures++;
};

/** Runs Python in the app container's Django shell; the last stdout line is JSON. */
function django(code) {
  // Compose file of the legal server stack (the repository root has none since the monorepo layout).
  const compose = process.env.COMPOSE_FILE ?? path.join(repo, "apps/legal/server/compose.yaml");
  const res = execFileSync("docker", ["compose", "-f", compose, "exec", "-T", "app", "python", "manage.py", "shell"], {
    cwd: repo,
    input: code,
    encoding: "utf8",
    stdio: ["pipe", "pipe", "inherit"],
  });
  const lines = res.trim().split("\n");
  return JSON.parse(lines[lines.length - 1]);
}

const SNAPSHOT = `
import json
from caseorg_legal.analysis.models import GraphSuggestion, SuggestionReview, SearchTerm, SuggestionRun
from caseorg_core.cases.models import Proceeding
p = Proceeding.objects.get(code="C1")
cite = lambda c: {"anchor_id": c.anchor_id, "reference": c.reference, "role": c.role, "quote": c.quote,
                  "resolved": c.resolved, "problem": c.problem, "order": c.order}
rows = {}
for s in GraphSuggestion.objects.filter(proceeding=p):
    rows[s.id] = {"status": s.status, "revision": s.revision, "rationale": s.rationale, "payload": s.payload,
                  "edited": s.edited, "accepted_kind": s.accepted_kind, "accepted_id": s.accepted_id,
                  "reviewed_by_id": s.reviewed_by_id, "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
                  "citations_ok": s.citations_ok, "problems": s.problems, "unresolved_questions": s.unresolved_questions,
                  "citations": [cite(c) for c in s.citations.order_by("order", "id")],
                  "updated_at": s.updated_at.isoformat()}
mx = lambda m: (m.objects.order_by("-id").values_list("id", flat=True).first() or 0)
print(json.dumps({"suggestions": rows, "max_suggestion": mx(GraphSuggestion), "max_review": mx(SuggestionReview),
                  "max_term": mx(SearchTerm), "max_run": mx(SuggestionRun)}))
`;

const restore = (snap) => `
import json
from django.db import transaction
from django.utils.dateparse import parse_datetime
from caseorg_legal.analysis.models import GraphSuggestion, SuggestionReview, SearchTerm, SuggestionRun, SuggestionCitation
from caseorg_core.cases.models import Proceeding
snap = json.loads(${JSON.stringify(JSON.stringify(snap))})
p = Proceeding.objects.get(code="C1")
out = {"restored": [], "deleted_suggestions": 0, "deleted_reviews": 0, "deleted_terms": 0, "deleted_runs": 0}
with transaction.atomic():
    out["deleted_terms"] = SearchTerm.objects.filter(proceeding=p, id__gt=snap["max_term"]).delete()[0]
    out["deleted_reviews"] = SuggestionReview.objects.filter(suggestion__proceeding=p, id__gt=snap["max_review"]).delete()[0]
    out["deleted_runs"] = SuggestionRun.objects.filter(proceeding=p, id__gt=snap["max_run"]).delete()[0]
    out["deleted_suggestions"] = GraphSuggestion.objects.filter(proceeding=p, id__gt=snap["max_suggestion"]).delete()[0]
    for sid, f in snap["suggestions"].items():
        s = GraphSuggestion.objects.filter(id=int(sid), proceeding=p).first()
        if s is None:
            continue
        if s.revision == f["revision"] and s.status == f["status"]:
            continue
        now = [{"anchor_id": c.anchor_id, "reference": c.reference, "role": c.role, "quote": c.quote, "resolved": c.resolved,
                "problem": c.problem, "order": c.order} for c in s.citations.order_by("order", "id")]
        if now != f["citations"]:
            s.citations.all().delete()
            for c in f["citations"]:
                SuggestionCitation.objects.create(suggestion=s, **c)
        GraphSuggestion.objects.filter(id=s.id).update(
            citations_ok=f["citations_ok"], problems=f["problems"], unresolved_questions=f["unresolved_questions"],
            status=f["status"], revision=f["revision"], rationale=f["rationale"], payload=f["payload"], edited=f["edited"],
            accepted_kind=f["accepted_kind"], accepted_id=f["accepted_id"], reviewed_by_id=f["reviewed_by_id"],
            reviewed_at=parse_datetime(f["reviewed_at"]) if f["reviewed_at"] else None,
            updated_at=parse_datetime(f["updated_at"]))
        out["restored"].append(s.local_id)
print(json.dumps(out))
`;

const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {});
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await ctx.newPage();
const errors = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(`${m.text()} ${m.location()?.url ?? ""}`);
});
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));

await page.goto(base + "/");
await page.getByLabel("Username").fill(process.env.DEMO_USERNAME);
await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/\/c\//, { timeout: 30000 });

const csrf = async () => (await ctx.cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
const getJson = async (path) => (await ctx.request.get(`${base}/api/${path}`)).json();
const del = async (path) => ctx.request.delete(`${base}/api/${path}`, { headers: { "X-CSRFToken": await csrf() } });
const A = "proceedings/C1/analysis";
const Q = `${base}/c/C1/analysis/suggestions`;
const rows = (d) => (Array.isArray(d) ? d : d?.results ?? []);

// Fixtures, looked up at run time.
const all = await getJson(`${A}/suggestions?status=all`);
const list = all.results ?? [];
const sg1 = list.find((s) => s.kind === "event_relation" && s.status === "proposed" && s.citations_ok);
const sg2 = list.find((s) => s.kind === "event" && s.status === "proposed" && !s.citations_ok);
const sg3 = list.find((s) => s.kind === "search_term" && s.status === "proposed");
const sg4 = list.find((s) => s.status === "rejected");
check("fixture: resolvable event_relation", !!sg1, sg1?.local_id);
check("fixture: event with a citation problem", !!sg2, sg2?.local_id);
check("fixture: search_term candidate", !!sg3, sg3?.local_id);
check("fixture: a rejected suggestion", !!sg4, sg4?.local_id);
const terms = rows(await getJson(`${A}/search-terms`));
const siteMeeting = terms.find((t) => t.term.toLowerCase() === "site meeting");
check("fixture: accepted search term “site meeting”", !!siteMeeting, siteMeeting?.target?.label);
const profiles = await getJson("ai/profiles");
const aiOff = !profiles.some((p) => p.enabled);
if (!sg1 || !sg2) {
  await browser.close();
  process.exit(1);
}
const snap = django(SNAPSHOT);
check("snapshot taken", Object.keys(snap.suggestions).length >= list.length, `${Object.keys(snap.suggestions).length} suggestions`);
let relationId = null;

try {
  // 1. The queue: seeded candidates, citation state in words, no cards, Ask AI off with a reason.
  await page.goto(Q);
  await page.locator(`tr[data-key="${sg1.local_id}"]`).waitFor({ timeout: 30000 });
  check("no cards", (await page.locator(".ant-card").count()) === 0);
  check("proposed rows listed", (await page.locator(`tr[data-key="${sg2.local_id}"]`).count()) === 1);
  check("SG1 row says all citations resolved", (await page.locator(`tr[data-key="${sg1.local_id}"]`).innerText()).includes("All citations resolved"));
  const sg2Row = await page.locator(`tr[data-key="${sg2.local_id}"]`).innerText();
  check("SG2 row names its citation problem in words", /citation problem/.test(sg2Row), sg2Row.replace(/\s+/g, " "));
  check("status filter shows counts", (await page.getByRole("button", { name: /Proposed\s*\d+/ }).count()) === 1);
  if (aiOff) {
    check("Ask AI explains it is off", (await page.getByText("Ask AI is off: no AI profile is enabled.").count()) === 1);
    check("Ask AI button disabled", await page.getByRole("button", { name: "Ask AI" }).isDisabled());
  } else log("SKIP Ask AI disabled check — an AI profile is enabled");
  await page.screenshot({ path: `${out}/suggestions-1-queue.png` });

  // 2. SG1: resolved quote, open passage, accept → relation on the map as proposed.
  const d1 = await getJson(`${A}/suggestions/${sg1.local_id}`);
  await page.locator(`tr[data-key="${sg1.local_id}"]`).click();
  const pane = page.locator(`.sg-pane[data-suggestion="${sg1.local_id}"]`);
  await pane.waitFor({ timeout: 15000 });
  const quote = d1.citations.find((c) => c.resolved)?.quote ?? "";
  check("SG1 has a server-resolved quote", !!quote, quote.slice(0, 60));
  check("SG1 quote shown verbatim", (await pane.locator(".sg-quote").first().innerText()).trim() === quote.trim());
  check(
    "accept statement shown",
    (await pane.getByText("Accepting adds this to your private working analysis. It is not a finding and does not change who may see anything.").count()) === 1,
  );
  check("preview of what accepting adds", (await pane.getByText("What accepting would add").count()) === 1 && d1.preview.length > 0);
  await page.screenshot({ path: `${out}/suggestions-2-sg1.png` });
  await pane.getByRole("button", { name: "Open passage" }).first().click();
  await page.waitForURL(/[?&]anchor=\d+/, { timeout: 10000 });
  const opened = await page.locator(".src-empty").waitFor({ state: "detached", timeout: 10000 }).then(() => true, () => false);
  const wantLabel = d1.citations.find((c) => c.resolved).item_label;
  check("passage opens in the Source tab", opened && new URL(page.url()).searchParams.get("source") === wantLabel, wantLabel);
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${out}/suggestions-3-source.png` });
  await page.getByRole("tab", { name: "Details" }).click();
  const [acc] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/suggestions/${sg1.local_id}/review`) && r.request().method() === "POST"),
    pane.getByRole("button", { name: "Accept", exact: true }).click(),
  ]);
  const accBody = await acc.json();
  check("accept → 200 accepted", acc.status() === 200 && accBody.status === "accepted", `${acc.status()} ${accBody.status ?? JSON.stringify(accBody)}`);
  relationId = accBody.accepted?.id ?? null;
  check("accepted record is an event relation", accBody.accepted?.kind === "event_relation" || /relation/i.test(accBody.accepted?.kind ?? ""), accBody.accepted?.kind);
  await pane.getByText(/Accepted\. Added to the private working analysis/).waitFor({ timeout: 10000 });
  check("UI links the created record", (await pane.locator(".sg-done a").count()) === 1);
  await page.screenshot({ path: `${out}/suggestions-4-accepted.png` });
  const fromEvent = d1.payload.from_event;
  const fromId = typeof fromEvent === "object" && fromEvent ? fromEvent.id : String(fromEvent).replace(/^event:/, "");
  const graph = await getJson(`${A}/graph?root=event:${fromId}&mode=union&depth=1&review=all&include_rejected=0`);
  const edge = (graph.edges ?? []).find((e) => e.id === `rel:${relationId}`);
  check("relation on the map as proposed", edge?.review_status === "proposed", edge ? `${edge.label} ${edge.review_status}` : `no rel:${relationId} from event:${fromId}`);
  await page.goto(`${base}/c/C1/analysis/map?root=event:${fromId}`);
  await page.getByText("Table", { exact: true }).click();
  await page.locator(".mp-table").first().waitFor({ timeout: 20000 });
  await page.screenshot({ path: `${out}/suggestions-5-map.png` });

  // 3. SG2: problem shown, Accept refused.
  const d2bad = (await getJson(`${A}/suggestions/${sg2.local_id}`)).citations.find((c) => !c.resolved)?.reference ?? "";
  await page.goto(`${Q}?sel=${sg2.local_id}`);
  const pane2 = page.locator(`.sg-pane[data-suggestion="${sg2.local_id}"]`);
  await pane2.waitFor({ timeout: 20000 });
  check("SG2 lists its problems", (await pane2.locator(".sg-problems li").count()) > 0);
  check("SG2 shows an unresolved citation", (await pane2.locator(".sg-cite-bad").count()) > 0);
  check("SG2 says it cannot be accepted", (await pane2.getByText(/cannot be accepted while it has problems/).count()) === 1);
  const [ref] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/suggestions/${sg2.local_id}/review`) && r.request().method() === "POST"),
    pane2.getByRole("button", { name: "Accept", exact: true }).click(),
  ]);
  check("SG2 accept refused by the server", ref.status() === 400 || ref.status() === 409, String(ref.status()));
  await pane2.locator(".sg-error[role=alert]").waitFor({ timeout: 10000 });
  check("refusal shown in words", (await pane2.locator(".sg-error[role=alert]").innerText()).length > 10, await pane2.locator(".sg-error[role=alert]").innerText());
  check("SG2 still waiting for review", (await getJson(`${A}/suggestions/${sg2.local_id}`)).status === "proposed");
  await page.screenshot({ path: `${out}/suggestions-6-sg2-refused.png` });

  // 4. Reject: refused without a note (no request), recorded with one; Reopen returns it.
  let posts = 0;
  const count = (r) => {
    if (r.url().includes(`/suggestions/${sg2.local_id}/review`) && r.method() === "POST") posts++;
  };
  page.on("request", count);
  await pane2.getByRole("button", { name: "Reject", exact: true }).click();
  await pane2.getByText("Add a note: say why").waitFor({ timeout: 5000 });
  check("reject without a note refused in the form", posts === 0);
  page.off("request", count);
  await pane2.getByLabel("Note (required)").fill("Acceptance check: the second citation does not resolve.");
  const [rej] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/suggestions/${sg2.local_id}/review`) && r.request().method() === "POST"),
    pane2.getByRole("button", { name: "Reject", exact: true }).click(),
  ]);
  const rejBody = await rej.json();
  check("reject with a note → rejected", rej.status() === 200 && rejBody.status === "rejected", `${rej.status()} ${rejBody.status ?? JSON.stringify(rejBody)}`);
  await pane2.getByText("Rejected: nothing was added.").waitFor({ timeout: 10000 });
  check("history shows the note", (await pane2.locator(".sg-history").innerText()).includes("the second citation does not resolve"));
  await page.screenshot({ path: `${out}/suggestions-7-rejected.png` });
  const [reo] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/suggestions/${sg2.local_id}/review`) && r.request().method() === "POST"),
    pane2.getByRole("button", { name: "Reopen" }).click(),
  ]);
  check("reopen → proposed", reo.status() === 200 && (await reo.json()).status === "proposed");

  // 4b. Fix SG2's bad citation in the edit form (save without accepting): the server re-checks and the problem goes.
  await pane2.getByRole("button", { name: "Edit then accept" }).click();
  const edit = page.getByRole("form", { name: `Edit ${sg2.local_id}` });
  await edit.waitFor({ timeout: 10000 });
  const refs = edit.locator('input[aria-label$="reference"]');
  const nRefs = await refs.count();
  let bad = -1;
  for (let i = 0; i < nRefs; i++) if ((await refs.nth(i).inputValue()) === d2bad) bad = i;
  check("edit form lists the unresolved reference", bad >= 0, d2bad);
  await edit.getByRole("button", { name: `Remove citation ${bad + 1}` }).click();
  await page.screenshot({ path: `${out}/suggestions-7b-edit.png` });
  const [pat] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/suggestions/${sg2.local_id}`) && r.request().method() === "PATCH"),
    edit.getByRole("button", { name: "Save without accepting" }).click(),
  ]);
  const patBody = await pat.json();
  check("PATCH citations → re-checked, no problems", pat.status() === 200 && patBody.citations_ok && patBody.problems.length === 0, `${pat.status()} ${JSON.stringify(patBody.problems ?? patBody)}`);
  check("still proposed after the edit", patBody.status === "proposed" && patBody.edited === true);
  await pane2.getByText("This cannot be accepted while it has problems").waitFor({ state: "detached", timeout: 10000 });
  const rowOk = await page.locator(`tr[data-key="${sg2.local_id}"]`, { hasText: "All citations resolved" }).waitFor({ timeout: 10000 }).then(() => true, () => false);
  check("row now says all citations resolved", rowOk);

  // 5. Rules twice: the second run creates nothing new.
  const runRules = async () => {
    const [r] = await Promise.all([
      page.waitForResponse((x) => x.url().endsWith(`/api/${A}/suggestions/rules`) && x.request().method() === "POST"),
      page.getByRole("button", { name: "Run rules" }).click(),
    ]);
    return { status: r.status(), body: await r.json() };
  };
  const r1 = await runRules();
  check("first rules run → 200", r1.status === 200, JSON.stringify(r1.body.rules?.map((r) => [r.name, r.created, r.existing])));
  await page.getByRole("list", { name: "Rule results" }).waitFor({ timeout: 10000 });
  const r2 = await runRules();
  const created2 = (r2.body.rules ?? []).reduce((a, r) => a + r.created, 0);
  check("second rules run creates 0", r2.status === 200 && created2 === 0, JSON.stringify(r2.body.rules?.map((r) => [r.name, r.created, r.existing])));
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/suggestions-8-rules.png` });

  // 6. Search terms tab: the seeded term is listed; add one and remove it again.
  await page.getByRole("tab", { name: "Search terms" }).click();
  const termsTable = page.getByRole("table", { name: "Search terms" });
  await termsTable.waitFor({ timeout: 15000 });
  check("Search terms lists “site meeting”", (await termsTable.locator('tr[data-term="site meeting"]').count()) === 1);
  const form = page.getByRole("form", { name: "Add a search term" });
  const newTerm = "acceptance alias";
  await form.getByLabel("Term", { exact: true }).fill(newTerm);
  const target = form.getByLabel("Record the term finds");
  await target.click();
  const opt = page.locator(".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option").first();
  await opt.waitFor({ timeout: 10000 });
  await page.screenshot({ path: `${out}/suggestions-9a-target-picker.png` });
  await opt.click();
  const [add] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/${A}/search-terms`) && r.request().method() === "POST"),
    form.getByRole("button", { name: "Add term" }).click(),
  ]);
  check("add search term → 201", add.status() === 201 || add.status() === 200, String(add.status()));
  await termsTable.locator(`tr[data-term="${newTerm}"]`).waitFor({ timeout: 10000 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${out}/suggestions-9-terms.png` });
  await termsTable.getByRole("button", { name: `Remove search term ${newTerm}` }).click();
  const [rm] = await Promise.all([
    page.waitForResponse((r) => /\/search-terms\/\d+$/.test(r.url()) && r.request().method() === "DELETE"),
    page.locator(".ant-popconfirm-buttons .ant-btn-primary").click(),
  ]);
  check("remove search term", rm.status() === 204 || rm.status() === 200, String(rm.status()));

  // 7. Ordinary search finds the event by the accepted term.
  await page.goto(`${base}/c/C1/search?q=${encodeURIComponent("site meeting")}`);
  const group = page.getByRole("region", { name: "Search terms" });
  await group.waitFor({ timeout: 20000 }).catch(() => {});
  const groupText = (await group.count()) ? await group.innerText() : "";
  const label = siteMeeting?.target?.label ?? "";
  check("search for “site meeting” finds the event via Search terms", !!label && groupText.includes(label.slice(0, 40)), groupText.replace(/\s+/g, " ").slice(0, 160));
  await page.screenshot({ path: `${out}/suggestions-10-search.png` });

  // 8. The analysis tab bar fits at 1440px: every tab is visible, none scrolled or cut off.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(Q);
  await page.locator(".an-tabbar").first().waitFor({ timeout: 20000 });
  const fit = await page.evaluate(() => {
    const tabs = document.querySelector(".an-tabbar-tabs");
    const present = document.querySelector(".an-tabbar-present");
    if (!tabs || !present) return null;
    const last = [...tabs.querySelectorAll(".an-tab")].pop();
    return {
      tabs: tabs.querySelectorAll(".an-tab").length,
      lastRight: Math.round(last?.getBoundingClientRect().right ?? 0),
      presentLeft: Math.round(present.getBoundingClientRect().left),
      overflow: tabs.scrollWidth > tabs.clientWidth + 1,
      current: document.querySelector('.an-tab[aria-current="page"]')?.textContent,
    };
  });
  check("tab bar fits at 1440px", !!fit && fit.tabs === 9 && !fit.overflow && fit.lastRight <= fit.presentLeft && fit.current === "Suggestions", JSON.stringify(fit));
  await page.screenshot({ path: `${out}/suggestions-11-1440.png` });
} catch (e) {
  check("run completed", false, e.message);
  await page.screenshot({ path: `${out}/suggestions-error.png` }).catch(() => {});
} finally {
  if (relationId) {
    const r = await del(`${A}/event-relations/${relationId}`);
    check("accepted relation deleted", r.status() === 204 || r.status() === 200, String(r.status()));
  }
  const res = django(restore(snap));
  log("restore:", JSON.stringify(res));
  const after = django(SNAPSHOT);
  const same = JSON.stringify(after.suggestions) === JSON.stringify(snap.suggestions) && after.max_term >= 0;
  check("suggestions back to their starting state", same);
  const termsAfter = rows(await getJson(`${A}/search-terms`)).map((t) => t.id).sort();
  check("search terms unchanged", JSON.stringify(termsAfter) === JSON.stringify(terms.map((t) => t.id).sort()));
  // The refused accept of SG2 is an expected 400; the browser logs it as a failed resource.
  const refused = sg2 ? new RegExp(`status of 400.*/suggestions/${sg2.local_id}/review`) : /^$/;
  const relevant = errors.filter((e) => !/favicon|ResizeObserver/.test(e) && !refused.test(e));
  check("no console errors", relevant.length === 0, relevant.slice(0, 5).join(" || "));
  await browser.close();
  log(failures ? `${failures} check(s) failed` : "all checks passed");
  process.exit(failures ? 1 : 0);
}
