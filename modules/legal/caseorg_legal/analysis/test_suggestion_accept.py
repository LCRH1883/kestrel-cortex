"""Accepting suggestions: each kind creates its record through the normal service, with the
normal defaults, and re-checks every reference at accept time.

Seeded C1 fixture (analysis.seed.seed_suggestions): SG1 AI event_relation request -> memo citing EV-0042 p.5 (anchor),
SG2 AI event with one unresolvable citation, SG3 search term "stop memo" -> memo event, SG4 rejected search
term "membrane standup", plus the hand-added term "site meeting" -> the routine site meeting.
"""

import pytest

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation
from caseorg_core.citations.seed import ev0042_anchor
from caseorg_core.documents.models import UseGrant

from . import seed as analysis_seed
from .models import (
    ElementProposition,
    FactualProposition,
    GraphSuggestion,
    Incident,
    IncidentEvent,
    InferenceStep,
    KeyEventReview,
    SearchTerm,
    SourceOriginGroup,
    SuggestionReview,
)
from .services import suggestion_accept
from .services.common import AnalysisError
from .services.suggestions import propose, validate

REVIEW = "/api/proceedings/{code}/analysis/suggestions/{sg}/review"
CHANGED = suggestion_accept.CHANGED


@pytest.fixture
def sw(world):  # noqa: F811 - fixture reuse
    analysis_seed.seed(world["user"])
    world["anchor"] = ev0042_anchor()
    world["memo"] = Event.objects.get(is_synthetic=True, description=analysis_seed.MEMO_TEXT)
    world["meeting"] = Event.objects.get(is_synthetic=True, description=analysis_seed.MEETING_TEXT)
    world["request"] = Event.objects.get(is_synthetic=True, description=analysis_seed.REQUEST_TEXT)
    return world


def sg(world, local_id) -> GraphSuggestion:
    return GraphSuggestion.objects.get(proceeding=world["C1"], local_id=local_id)


def make(world, candidate) -> GraphSuggestion:
    s, created = propose(world["C1"], world["user"], candidate, origin="import")
    assert created and not s.problems, s.problems
    return s


def cite(world, role="supports"):
    return [{"ref": f"anchor:{world['anchor'].id}", "role": role}]


def hide_ev0042(world):
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-0042", proceeding=world["C1"]).update(
        status=UseGrant.Status.REVOKED)


# ------------------------------------------------------------------ seed


def test_seed_suggestions_fixture_and_idempotent(sw):
    c1, anchor = sw["C1"], sw["anchor"]
    rows = {s.local_id: s for s in GraphSuggestion.objects.filter(proceeding=c1)}
    assert {"SG1", "SG2", "SG3", "SG4"} <= rows.keys()
    sg1 = rows["SG1"]
    assert sg1.kind == "event_relation" and sg1.status == "proposed" and sg1.citations_ok and not sg1.problems
    assert (sg1.origin, sg1.provider_name, sg1.model_id, sg1.run_id) == ("ai", "synthetic-fixture", "fixture",
                                                                         "fixture-run-1")
    [c] = sg1.citations.all()
    assert c.anchor_id == anchor.id and c.resolved and c.quote == anchor.quote
    # The stored payload is exactly what CORE's validation normalises it to.
    for local_id in ("SG1", "SG2", "SG3"):
        s = rows[local_id]
        v = validate(c1, sw["user"], {"kind": s.kind, "payload": s.payload,
                                      "citations": [{"ref": x.reference, "role": x.role} for x in s.citations.all()]})
        assert v.payload == s.payload, local_id
        assert v.problems == s.problems, local_id
    sg2 = rows["SG2"]
    assert not sg2.citations_ok and sg2.problems and [x.resolved for x in sg2.citations.all()] == [True, False]
    assert rows["SG3"].payload == {"term": "stop memo", "kind": "alias", "target": f"event:{sw['memo'].id}"}
    sg4 = rows["SG4"]
    assert sg4.status == "rejected"
    assert SuggestionReview.objects.get(suggestion=sg4).note == analysis_seed.REJECT_NOTE
    term = SearchTerm.objects.get(proceeding=c1, term="site meeting")
    assert (term.target_kind, term.target_id, term.suggestion_id) == ("event", sw["meeting"].id, None)

    counts = (GraphSuggestion.objects.count(), SearchTerm.objects.count(), SuggestionReview.objects.count())
    analysis_seed.seed(sw["user"])
    assert (GraphSuggestion.objects.count(), SearchTerm.objects.count(), SuggestionReview.objects.count()) == counts


def test_remove_synthetic_clears_suggestion_rows(sw):
    assert analysis_seed.remove_synthetic() > 0
    assert not GraphSuggestion.objects.filter(proceeding=sw["C1"]).exists()
    assert not SearchTerm.objects.filter(proceeding=sw["C1"]).exists()


# ------------------------------------------------------------------ per kind


def test_accept_relation_sg1_through_review_api(sw):
    client, s = sw["client"], sg(sw, "SG1")
    before = EventRelation.objects.count()
    resp = client.post(REVIEW.format(code="C1", sg="SG1"), {"revision": s.revision, "action": "accept"},
                       format="json")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["status"] == "accepted" and body["accepted"]["kind"] == "relation"
    rel = EventRelation.objects.get(id=body["accepted"]["id"])
    assert EventRelation.objects.count() == before + 1
    assert (rel.from_event_id, rel.to_event_id, rel.kind) == (sw["request"].id, sw["memo"].id, "contributed_to")
    # Normal defaults: proposed until reviewed on the map, analyst's own hypothesis, this case only.
    assert rel.review_status == "proposed" and rel.proponent_id is None and rel.proceeding_id == sw["C1"].id
    assert "From suggestion SG1." in rel.explanation
    [src] = rel.sources.all()
    assert src.anchor_id == sw["anchor"].id and src.direction == "supports"
    assert body["accepted"]["href"].startswith("/c/C1/analysis/map?root=event:")
    # Read-only afterwards.
    again = client.post(REVIEW.format(code="C1", sg="SG1"), {"revision": body["revision"], "action": "accept"},
                        format="json")
    assert again.status_code == 409 and EventRelation.objects.count() == before + 1


def test_sg2_with_citation_problem_cannot_be_accepted(sw):
    s = sg(sw, "SG2")
    events = Event.objects.count()
    with pytest.raises(AnalysisError) as exc:
        suggestion_accept.accept(s, sw["user"])
    assert exc.value.status == 400
    resp = sw["client"].post(REVIEW.format(code="C1", sg="SG2"), {"revision": s.revision, "action": "accept"},
                             format="json")
    assert resp.status_code == 400 and Event.objects.count() == events
    assert sg(sw, "SG2").status == "proposed"


def test_accept_event_with_claim_incident_and_accounts(sw):
    c1, anchor = sw["C1"], sw["anchor"]
    a12 = ClaimIssue.objects.get(proceeding=c1, local_id="A12")
    inc = Incident.objects.filter(proceeding=c1).first()
    s = make(sw, {
        "kind": "event", "payload": {
            "description": "Northgate's approvals desk logged the request as pending.",
            "date": {"precision": "day", "date_start": "2024-05-03", "date_text": "3 May"},
            "claim": "claim:A12", "incident": f"incident:{inc.local_id}", "incident_role": "contributing"},
        "citations": cite(sw, "describes"),
    })
    kind, event_id, label, href = suggestion_accept.accept(s, sw["user"])
    assert kind == "event" and href == f"/c/C1/chronology?event={event_id}"
    event = Event.objects.get(id=event_id)
    assert EventLink.objects.filter(event=event, proceeding=c1).count() == 1 and event.links.count() == 1
    assert event.precision == "day" and str(event.date_start) == "2024-05-03" and event.date_text == "3 May"
    [acc] = event.accounts.all()
    assert acc.anchor_id == anchor.id and acc.wording == anchor.quote[:500] and acc.relation == "original"
    assert acc.notes == f"From suggestion {s.local_id}." and acc.proceeding_id == c1.id
    assert ClaimEvent.objects.filter(claim=a12, event=event).exists()
    assert IncidentEvent.objects.get(incident=inc, event=event).role == "contributing"


def test_accept_date_assertion_adds_an_account_and_keeps_the_event_date(sw):
    event = sw["memo"]
    original = (event.precision, event.date_start)
    s = make(sw, {"kind": "date_assertion", "payload": {
        "event": f"event:{event.id}", "date": {"precision": "unknown"}, "date_text": "the morning of the stop"},
        "citations": cite(sw, "describes")})
    kind, acc_id, _, _ = suggestion_accept.accept(s, sw["user"])
    acc = EventAccount.objects.get(id=acc_id)
    assert kind == "account" and acc.event_id == event.id and acc.date_text == "the morning of the stop"
    assert acc.precision == "unknown" and acc.anchor_id == sw["anchor"].id
    event.refresh_from_db()
    assert (event.precision, event.date_start) == original


def test_accept_proposition_links_claim_element_and_supporting_use(sw):
    c1 = sw["C1"]
    a12 = ClaimIssue.objects.get(proceeding=c1, local_id="A12")
    element = a12.elements.order_by("order").first()
    s = make(sw, {"kind": "proposition", "payload": {
        "text": "Northgate had not decided the approval request by May 3, 2024.",
        "element": f"element:{element.id}"}, "citations": cite(sw)})
    kind, prop_id, _, href = suggestion_accept.accept(s, sw["user"])
    prop = FactualProposition.objects.get(id=prop_id)
    assert kind == "proposition" and prop.review_status == "proposed" and prop.notes.startswith("From suggestion")
    assert href == f"/c/C1/analysis/matrix?proposition={prop.local_id}"
    link = ElementProposition.objects.get(proposition=prop)
    assert (link.claim_id, link.element_id) == (a12.id, element.id)
    use = EvidenceUse.objects.get(proposition=prop)
    assert use.anchor_id == sw["anchor"].id and use.direction == "supports" and use.proceeding_id == c1.id


def test_accept_incident_link_inference_origin_inconsistency_and_key_event(sw):
    c1, user = sw["C1"], sw["user"]
    inc = Incident.objects.filter(proceeding=c1).first()
    s = make(sw, {"kind": "incident_link", "payload": {
        "incident": f"incident:{inc.local_id}", "event": f"event:{sw['meeting'].id}", "role": "context"}})
    kind, member_id, _, _ = suggestion_accept.accept(s, user)
    assert kind == "incident_membership" and IncidentEvent.objects.get(id=member_id).role == "context"

    p1, p7 = (FactualProposition.objects.get(proceeding=c1, local_id=x) for x in ("P1", "P7"))
    s = make(sw, {"kind": "inference", "payload": {
        "conclusion": {"kind": "prop", "id": "P2"},
        "groups": [{"label": "A", "kind": "joint", "premises": [{"kind": "prop", "id": p1.local_id},
                                                               {"kind": "prop", "id": p7.local_id}]}],
        "reasoning": "A pending request and a signed memo together suggest the instruction came from Northgate."},
        "citations": cite(sw)})
    kind, step_id, _, _ = suggestion_accept.accept(s, user)
    step = InferenceStep.objects.get(id=step_id)
    assert kind == "inference" and step.review_status == "proposed" and step.proponent_id is None
    assert step.reasoning.endswith(f"From suggestion {s.local_id}.")
    assert step.groups.get().premises.count() == 2 and step.sources.get().anchor_id == sw["anchor"].id

    s = make(sw, {"kind": "common_origin", "payload": {"items": ["item:EV-0042", "item:EV-0043"],
                                                       "basis": "Both mention the same approval request."}})
    kind, group_id, _, href = suggestion_accept.accept(s, user)
    group = SourceOriginGroup.objects.get(id=group_id)
    assert kind == "origin_group" and group.review_status == "proposed"
    assert {m.evidence_item.label for m in group.members.all()} == {"EV-0042", "EV-0043"}
    assert href == f"/c/C1/analysis/gaps?origin={group.local_id}"

    from caseorg_core.chronology.seed import ev0043_anchor
    from caseorg_core.tasks.models import Task

    b = ev0043_anchor()
    s = make(sw, {"kind": "inconsistency", "payload": {
        "a": f"anchor:{sw['anchor'].id}", "b": f"anchor:{b.id}", "note": "Different dates for the same request?",
        "alternative_explanations": ["The two passages describe different requests."]}})
    kind, task_id, _, _ = suggestion_accept.accept(s, user)
    task = Task.objects.get(id=task_id)
    assert kind == "task" and task.gap_type == "other" and task.title.startswith("Compare statements")
    assert "EV-0042 p. 5" in task.description and "EV-0043" in task.description
    assert "not a finding" in task.description and "different requests" in task.description

    first = make(sw, {"kind": "key_event", "payload": {"event": f"event:{sw['request'].id}",
                                                       "explanation": "Starts the approval timeline."}})
    second = make(sw, {"kind": "key_event", "payload": {"event": f"event:{sw['request'].id}",
                                                        "explanation": "Duplicate."}})
    kind, review_id, _, _ = suggestion_accept.accept(first, user)
    review = KeyEventReview.objects.get(id=review_id)
    assert kind == "key_event_review" and review.priority == "medium" and "Starts the approval" in review.explanation
    with pytest.raises(AnalysisError) as exc:
        suggestion_accept.accept(second, user)
    assert exc.value.status == 409 and exc.value.code == "exists"


def test_accept_search_term_links_the_suggestion(sw):
    s = sg(sw, "SG3")
    kind, term_id, label, href = suggestion_accept.accept(s, sw["user"])
    term = SearchTerm.objects.get(id=term_id)
    assert kind == "search_term" and term.suggestion_id == s.id and term.term == "stop memo"
    assert (term.target_kind, term.target_id) == ("event", sw["memo"].id)
    assert href == f"/c/C1/chronology?event={sw['memo'].id}"


# ------------------------------------------------------------------ accept-time re-checks


def test_hidden_cited_passage_refuses_accept_with_409(sw):
    s = sg(sw, "SG1")
    hide_ev0042(sw)
    before = EventRelation.objects.count()
    with pytest.raises(AnalysisError) as exc:
        suggestion_accept.accept(s, sw["user"])
    assert (exc.value.status, exc.value.code, str(exc.value)) == (409, "reference_changed", CHANGED)
    assert EventRelation.objects.count() == before
    # Through the review API the suggestion stays proposed and nothing is created either.
    resp = sw["client"].post(REVIEW.format(code="C1", sg="SG1"), {"revision": s.revision, "action": "accept"},
                             format="json")
    assert resp.status_code in (400, 409) and EventRelation.objects.count() == before
    assert sg(sw, "SG1").status == "proposed"
    assert "EV-0042" not in resp.content.decode() and sw["anchor"].quote not in resp.content.decode()


def test_deleted_or_unlinked_reference_refuses_accept_with_409(sw):
    c1 = sw["C1"]
    temp = Event.objects.create(description="Temporary synthetic event.", precision="unknown",
                                created_by=sw["user"], is_synthetic=True)
    EventLink.objects.create(event=temp, proceeding=c1)
    s = make(sw, {"kind": "search_term", "payload": {"term": "temporary", "kind": "tag",
                                                     "target": f"event:{temp.id}"}})
    EventLink.objects.filter(event=temp, proceeding=c1).delete()  # no longer in this proceeding
    with pytest.raises(AnalysisError) as exc:
        suggestion_accept.accept(s, sw["user"])
    assert (exc.value.status, str(exc.value)) == (409, CHANGED)
    temp.delete()  # deleted outright: the same answer
    with pytest.raises(AnalysisError) as exc:
        suggestion_accept.accept(s, sw["user"])
    assert (exc.value.status, str(exc.value)) == (409, CHANGED)
    assert not SearchTerm.objects.filter(term="temporary").exists()


def test_accept_never_widens_permission(sw):
    """Accepting a relation whose passage C2 may not see keeps it out of C2."""
    from .services.relations import list_relations

    s = sg(sw, "SG1")
    kind, rel_id, _, _ = suggestion_accept.accept(s, sw["user"])
    assert rel_id not in [r["id"] for r in list_relations(sw["C2"])]
    assert EventRelation.objects.get(id=rel_id).proceeding_id == sw["C1"].id


# ------------------------------------------------------------------ placeholders (prop:SG<n> / inference:SG<n>)

DETAIL = "/api/proceedings/{code}/analysis/suggestions/{sg}"
CHAIN = """<Chain>: The gate was locked, so the crew stood idle, which delayed the work.

(1) [Locked gate]: The site gate was locked on May 9, 2024.
(2) [P1]
----
(3) [Crew idle]: The crew could not start work that morning.
(4) [P2]
----
(5) [A12]
"""


def _review(sw, local_id, action, **extra):
    s = sg(sw, local_id)
    resp = sw["client"].post(REVIEW.format(code="C1", sg=local_id),
                             {"revision": s.revision, "action": action, **extra}, format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()


def _chain(sw):
    resp = sw["client"].post("/api/proceedings/C1/analysis/argdown/import", {"text": CHAIN}, format="json")
    assert resp.status_code == 201, resp.content
    return [p["local_id"] for p in resp.json()["proposed"]]


def test_accepting_replaces_placeholders_in_open_suggestions_only(sw):
    gate, idle, step1, step2 = _chain(sw)
    # An unrelated open suggestion referring to the same placeholder, set aside: it is updated, keeping its status.
    other = make(sw, {"kind": "search_term", "payload": {"term": "gate locked", "kind": "tag",
                                                         "target": f"event:{sw['memo'].id}"}})
    aside = propose(sw["C1"], sw["user"], {"kind": "inference", "payload": {
        "conclusion": {"kind": "claim", "id": "A12"},
        "groups": [{"premises": [{"kind": "prop", "id": gate, "note": "kept"}]}], "reasoning": "Aside."}},
        origin="import")[0]
    _review(sw, aside.local_id, "unresolved", note="Later.")
    rejected = propose(sw["C1"], sw["user"], {"kind": "inference", "payload": {
        "conclusion": {"kind": "claim", "id": "A12"},
        "groups": [{"premises": [{"kind": "prop", "id": gate}]}], "reasoning": "Rejected."}}, origin="import")[0]
    _review(sw, rejected.local_id, "reject", note="No.")
    s1_before = sg(sw, step1)
    assert [p["code"] for p in s1_before.problems] == ["placeholder", "placeholder"]
    steps_before = InferenceStep.objects.count()

    body = _review(sw, gate, "accept")
    prop = FactualProposition.objects.get(id=body["accepted"]["id"])
    s1 = sg(sw, step1)
    assert s1.payload["groups"][0]["premises"][0] == {"kind": "prop", "id": prop.local_id}
    assert s1.status == "proposed" and s1.revision == s1_before.revision + 1 and s1.edited
    assert [p["message"] for p in s1.problems] == [
        f"prop:{idle} stands for suggestion {idle}, which is not accepted yet; it is replaced by the new record's "
        f"reference when {idle} is accepted."]
    [row] = SuggestionReview.objects.filter(suggestion=s1)
    assert row.note == f"Reference prop:{gate} replaced by prop:{prop.local_id} when {gate} was accepted"
    assert (row.from_status, row.to_status) == ("proposed", "proposed") and "groups" in row.changes
    a = sg(sw, aside.local_id)
    assert a.status == "unresolved" and a.payload["groups"][0]["premises"][0] == {
        "kind": "prop", "id": prop.local_id, "note": "kept"}
    assert not a.problems
    assert sg(sw, rejected.local_id).payload["groups"][0]["premises"][0] == {"kind": "prop", "id": gate}
    assert sg(sw, other.local_id).revision == other.revision  # no placeholder: untouched
    # The rejected one now says what happened, in words.
    from .services.suggestions import ReadContext, detail_payload

    refs = detail_payload(sg(sw, rejected.local_id), ReadContext(sw["C1"], sw["user"]))["references"]
    assert refs[1]["problem"] == f"prop:{gate} stands for suggestion {gate}, which was accepted as " \
                                 f"prop:{prop.local_id}; choose prop:{prop.local_id}."

    _review(sw, idle, "accept")
    s1 = sg(sw, step1)
    assert not s1.problems and s1.status == "proposed"
    assert InferenceStep.objects.count() == steps_before  # nothing accepted automatically

    body = _review(sw, step1, "accept")
    step = InferenceStep.objects.get(id=body["accepted"]["id"])
    s2 = sg(sw, step2)
    assert s2.payload["groups"][0]["premises"][0] == {"kind": "inference", "id": step.local_id}
    assert s2.status == "proposed" and not s2.problems
    notes = list(SuggestionReview.objects.filter(suggestion=s2).values_list("note", flat=True))
    assert notes == [f"Reference inference:{step1} replaced by inference:{step.local_id} when {step1} was accepted"]
    assert InferenceStep.objects.count() == steps_before + 1
    # A stale edit of the replaced suggestion is refused with the usual revision conflict.
    resp = sw["client"].patch(DETAIL.format(code="C1", sg=step2), {"revision": 1, "rationale": "x"}, format="json")
    assert resp.status_code == 409 and resp.json()["code"] == "stale_revision"
    # Re-importing the same text proposes nothing new.
    again = sw["client"].post("/api/proceedings/C1/analysis/argdown/import", {"text": CHAIN}, format="json")
    assert [p["created"] for p in again.json()["proposed"]] == [False] * 4


def test_detail_lists_inference_references_with_labels_and_problems(sw):
    gate, idle, step1, step2 = _chain(sw)
    resp = sw["client"].get(DETAIL.format(code="C1", sg=step2))
    refs = resp.json()["references"]
    assert [(r["slot"], r["group"], r["index"], r["ref"]) for r in refs] == [
        ("conclusion", None, None, "claim:A12"), ("premise", 0, 0, f"inference:{step1}"),
        ("premise", 0, 1, "prop:P2")]
    concl, chained, p2 = refs
    assert concl["problem"] == "" and concl["href"].startswith("/c/C1/claims/")
    assert chained["label"].startswith(f"{step1} · ") and "(suggestion, proposed)" in chained["label"]
    assert chained["href"] == f"/c/C1/analysis/suggestions?status=all&sel={step1}"
    assert step1 in chained["problem"] and p2["label"].startswith("P2 · ") and p2["problem"] == ""
    # Repointing through PATCH: the user picks the accepted record; the server re-checks it.
    s = sg(sw, step2)
    payload = {**s.payload, "groups": [{**s.payload["groups"][0], "premises": [
        {"kind": "inference", "id": "I1"}, {"kind": "prop", "id": "P2"}]}]}
    resp = sw["client"].patch(DETAIL.format(code="C1", sg=step2), {"revision": s.revision, "payload": payload},
                              format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["problems"] == [] and resp.json()["references"][1]["label"].startswith("I1 · ")
    # Hidden and unknown records keep the one generic problem and label.
    payload["groups"][0]["premises"][0] = {"kind": "inference", "id": "I4"}
    resp = sw["client"].patch(DETAIL.format(code="C1", sg=step2), {"revision": resp.json()["revision"],
                                                                   "payload": payload}, format="json")
    ref = resp.json()["references"][1]
    assert ref["problem"] == "inference:I4 is not available to this proceeding."
    assert ref["label"] == "a record not available here" and ref["href"] == ""
