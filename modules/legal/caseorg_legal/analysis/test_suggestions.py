"""Suggestions: candidate schema, server-side resolution, idempotency, the review queue and its history.

Own synthetic world (no seed data), rows created with the ORM:

- X1 (ours: Pat Lee) and X2 (another proceeding).
- Claim A1 with element L1; propositions P1, P2; incident INC-1; events E1, E2 (linked to X1), E9 (X2 only).
- EV-OPEN (permitted in X1), EV-CONF (permitted in X1 but restricted for shared outputs and hosted AI),
  EV-SEAL (permitted in X1, sealed), EV-OTHER (permitted in X2 only). One anchor each.
- Step I1 concludes on P1 from P2; step I2 rests on an evidence use of EV-CONF (hidden from hosted AI).
"""

import datetime
import hashlib

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import Event, EventLink, EventRelation
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction

from .models import (
    FactualProposition, GraphSuggestion, Incident, InferencePremise, InferenceStep, KeyEventReview, LegalElement,
    PremiseGroup, SuggestionReview,
)
from .services import suggestions as svc
from .services.common import AnalysisError

PASSWORD = "a-long-test-password"
GENERIC = {"detail": "No such record in this proceeding."}


def _source(user, label, grants, *, quote=None):
    sha = hashlib.sha256(label.encode()).hexdigest()
    blob = Blob.objects.create(sha256=sha, size=10, media_type="application/pdf", relative_path=f"t/{sha}")
    item = EvidenceItem.objects.create(label=label, title=f"Synthetic {label}", is_synthetic=True, created_by=user)
    DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.pdf",
                                   kind="pdf", created_by=user)
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.pdf",
                                     request_id=f"req-{label}", created_by=user)
    for p in grants:
        UseGrant.objects.create(acquisition=acq, proceeding=p, status=UseGrant.Status.APPROVED)
    anchor = Anchor.objects.create(version=item.versions.get(), kind="pages", page_start=5, page_end=5,
                                   quote=quote or f"Passage of {label}", created_by=user)
    return item, acq, anchor


def _event(user, desc, day, *proceedings):
    e = Event.objects.create(description=desc, precision="day", date_start=datetime.date(2024, 3, day),
                             created_by=user, is_synthetic=True)
    for p in proceedings:
        EventLink.objects.create(event=e, proceeding=p)
    return e


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("suggester", password=PASSWORD)
    x1, x2 = (
        Proceeding.objects.create(code=f"X{i}", court_file_number=f"S-{i}", court="Test", title=f"Case {i}",
                                  is_synthetic=True)
        for i in (1, 2)
    )
    lee = ProceedingParty.objects.create(proceeding=x1, party=Party.objects.create(name="Pat Lee", kind="person"),
                                         role="plaintiff", side="ours")
    a1 = ClaimIssue.objects.create(proceeding=x1, local_id="A1", title="Wrongful suspension", advanced_by=lee)
    l1 = LegalElement.objects.create(claim=a1, label="Causation of loss", created_by=user)
    p1 = FactualProposition.objects.create(proceeding=x1, local_id="P1", text="The memo was sent", created_by=user)
    p2 = FactualProposition.objects.create(proceeding=x1, local_id="P2", text="The site was closed", created_by=user)
    FactualProposition.objects.create(proceeding=x2, local_id="P7", text="Other case", created_by=user)
    inc = Incident.objects.create(proceeding=x1, local_id="INC-1", label="Site closure", created_by=user)
    e1 = _event(user, "Site meeting held", 1, x1)
    e2 = _event(user, "Stop memo issued", 4, x1)
    e9 = _event(user, "Other case event", 2, x2)
    open_item, open_acq, open_anchor = _source(user, "EV-OPEN", [x1], quote="The meeting was on 1 March.")
    conf_item, conf_acq, conf_anchor = _source(user, "EV-CONF", [x1])
    Restriction.objects.create(item=conf_item, category=Restriction.Category.PERSONAL_SENSITIVE,
                               audience=Restriction.Audience.SHARED, created_by=user)
    seal_item, _, seal_anchor = _source(user, "EV-SEAL", [x1])
    r = Restriction.objects.create(item=seal_item, category=Restriction.Category.SEALED, created_by=user)
    r.proceedings.add(x1)
    other_item, _, other_anchor = _source(user, "EV-OTHER", [x2])
    use_open = EvidenceUse.objects.create(proceeding=x1, proposition=p1, evidence_item=open_item, acquisition=open_acq,
                                          anchor=open_anchor, direction="supports", author=user)
    use_conf = EvidenceUse.objects.create(proceeding=x1, proposition=p2, evidence_item=conf_item, acquisition=conf_acq,
                                          anchor=conf_anchor, direction="supports", author=user)
    i1 = InferenceStep.objects.create(proceeding=x1, local_id="I1", conclusion_proposition=p1, reasoning="Because",
                                      created_by=user)
    InferencePremise.objects.create(group=PremiseGroup.objects.create(inference=i1, label="A"), proposition=p2)
    i2 = InferenceStep.objects.create(proceeding=x1, local_id="I2", conclusion_proposition=p2, reasoning="Use based",
                                      created_by=user)
    InferencePremise.objects.create(group=PremiseGroup.objects.create(inference=i2, label="A"), evidence_use=use_conf)
    client = APIClient()
    assert client.login(username="suggester", password=PASSWORD)
    return {"user": user, "client": client, "x1": x1, "x2": x2, "a1": a1, "l1": l1, "p1": p1, "p2": p2, "inc": inc,
            "e1": e1, "e2": e2, "e9": e9, "open": open_anchor, "conf": conf_anchor, "seal": seal_anchor,
            "other": other_anchor, "open_item": open_item, "conf_item": conf_item, "seal_item": seal_item,
            "other_item": other_item, "use_open": use_open, "use_conf": use_conf, "i1": i1, "i2": i2}


def relation(w, **over):
    c = {"kind": "event_relation",
         "payload": {"from_event": f"event:{w['e1'].id}", "to_event": f"event:{w['e2'].id}",
                     "relation_type": "precedes"},
         "rationale": "The meeting came before the memo.",
         "unresolved_questions": ["What connects these events, if anything?"],
         "citations": [{"ref": f"anchor:{w['open'].id}", "role": "describes"}]}
    c.update(over)
    return c


def propose(w, candidate, **kw):
    kw.setdefault("origin", "ai")
    return svc.propose(w["x1"], w["user"], candidate, **kw)


def url(w, tail="", code="X1"):
    return f"/api/proceedings/{code}/analysis/suggestions{tail}"


def detail(w, local_id, code="X1", status=200):
    resp = w["client"].get(url(w, f"/{local_id}", code))
    assert resp.status_code == status, resp.content
    return resp.json()


def act(w, local_id, body, status=200):
    resp = w["client"].post(url(w, f"/{local_id}/review"), body, format="json")
    assert resp.status_code == status, resp.content
    return resp.json()


# ------------------------------------------------------------------ schema per kind


def valid_candidates(w):
    e1, e2 = f"event:{w['e1'].id}", f"event:{w['e2'].id}"
    cite = [{"ref": f"anchor:{w['open'].id}", "role": "describes"}]
    return [
        {"kind": "event", "payload": {"description": "Crew left the site", "date": {"precision": "month",
                                                                                  "date_start": "2024-03-17"},
                                      "claim": "claim:A1", "incident": "incident:INC-1", "incident_role": "aftermath"},
         "citations": cite},
        {"kind": "date_assertion", "payload": {"event": e1, "date": {"precision": "day", "date_start": "2024-03-01"},
                                               "date_text": "1 March"}, "citations": cite},
        relation(w),
        {"kind": "proposition", "payload": {"text": "The crew left", "event": e1, "element": f"element:{w['l1'].id}"}},
        {"kind": "incident_link", "payload": {"incident": "incident:INC-1", "event": e2, "role": "core"}},
        {"kind": "inference", "payload": {"conclusion": {"kind": "prop", "id": "P1"},
                                          "groups": [{"kind": "joint", "premises": [{"kind": "prop", "id": "P2"},
                                                                                    {"kind": "inference", "id": "I2"}]}],
                                          "reasoning": "If the site was closed, the memo was sent"}},
        {"kind": "common_origin", "payload": {"items": ["item:EV-OPEN", "item:EV-CONF"], "basis": "Same header"}},
        {"kind": "inconsistency", "payload": {"a": f"anchor:{w['open'].id}", "b": f"anchor:{w['conf'].id}",
                                              "note": "Dates differ", "alternative_explanations": ["Typo"]}},
        {"kind": "key_event", "payload": {"event": e2, "explanation": "Starts the suspension",
                                          "elements": [f"element:{w['l1'].id}"]}},
        {"kind": "search_term", "payload": {"term": "stop memo", "kind": "alias", "target": e2}},
    ]


def test_every_kind_validates_and_normalises(w):
    for c in valid_candidates(w):
        s, created = propose(w, c)
        assert created and s.status == "proposed", c["kind"]
        assert s.problems == [] and s.citations_ok, (c["kind"], s.problems)
        assert s.local_id.startswith("SG")
    ev = GraphSuggestion.objects.get(proceeding=w["x1"], kind="event")
    assert ev.payload["date"]["date_start"] == "2024-03-01"  # month precision stored on the first day
    assert ev.payload["claim"] == "claim:A1" and ev.payload["incident"] == "incident:INC-1"
    prop = GraphSuggestion.objects.get(proceeding=w["x1"], kind="proposition")
    assert prop.payload["claim"] == "claim:A1"  # derived from the element
    inf = GraphSuggestion.objects.get(proceeding=w["x1"], kind="inference")
    assert inf.payload["groups"][0]["label"] == "A"
    assert sorted(GraphSuggestion.objects.filter(proceeding=w["x1"]).values_list("local_id", flat=True)) == sorted(
        f"SG{i}" for i in range(1, 11))


@pytest.mark.parametrize("mutate, fragment", [
    (lambda c: c.update(extra=1), "Unknown field"),
    (lambda c: c["payload"].update(colour="red"), "Unknown field"),
    (lambda c: c["payload"].update(relation_type="loves"), "relation_type"),
    (lambda c: c["payload"].pop("to_event"), "to_event"),
    (lambda c: c["payload"].update(to_event="banana"), "References look like"),
    (lambda c: c["payload"].update(to_event="spaceship:4"), "Unknown reference"),
    (lambda c: c["payload"].update(to_event=c["payload"]["from_event"]), "two different events"),
    (lambda c: c["payload"].update(relation_type="causes") or c.update(citations=[]), "causal"),
    (lambda c: c.update(citations=[{"ref": "anchor:1", "role": "proves"}]), "role"),
    (lambda c: c.update(rationale="x" * 20000), "rationale"),
    (lambda c: c.update(kind="verdict"), "kind"),
])
def test_shape_errors_reject(w, mutate, fragment):
    c = relation(w)
    mutate(c)
    with pytest.raises(AnalysisError) as exc:
        propose(w, c)
    assert exc.value.status == 400 and fragment in str(exc.value)
    assert not GraphSuggestion.objects.exists()


def test_event_shape_rules(w):
    base = valid_candidates(w)[0]
    for payload_change, fragment in [
        ({"date": {"precision": "day"}}, "Enter a date"),
        ({"date": {"precision": "day", "date_start": "2024-02-30"}}, "date like"),
        ({"date": {"precision": "day", "date_start": "2024-03-02", "date_end": "2024-03-01"}}, "before its start"),
        ({"date": {"precision": "year", "date_start": "2024-01-01", "time": "10:00"}}, "time of day"),
        ({"incident": None, "incident_role": "core"}, "needs an 'incident'"),
        ({"description": ""}, "description"),
    ]:
        c = {**base, "payload": {**base["payload"], **payload_change}}
        c["payload"] = {k: v for k, v in c["payload"].items() if v is not None}
        with pytest.raises(AnalysisError) as exc:
            propose(w, c)
        assert fragment in str(exc.value), (payload_change, str(exc.value))
    with pytest.raises(AnalysisError, match="describes or supports"):
        propose(w, {**base, "citations": [{"ref": f"anchor:{w['open'].id}", "role": "context"}]})


# ------------------------------------------------------------------ citations and references


def test_quote_is_the_anchors_text_not_the_proposers(w):
    c = relation(w, citations=[{"ref": f"anchor:{w['open'].id}", "role": "describes", "quote": "Invented words"}])
    s, _ = propose(w, c)
    cit = s.citations.get()
    assert cit.quote == "The meeting was on 1 March." and cit.resolved and cit.anchor_id == w["open"].id
    d = detail(w, s.local_id)
    row = d["citations"][0]
    assert row["quote"] == "The meeting was on 1 March." and "Invented" not in str(d)
    assert row["item_label"] == "EV-OPEN" and row["page_start"] == 5
    assert row["reader_href"] == f"/c/X1/read/EV-OPEN?v=1&page=5&anchor={w['open'].id}"
    # A use resolves to its passage.
    s2, _ = propose(w, relation(w, citations=[{"ref": f"use:{w['use_open'].id}", "role": "supports"}]))
    assert s2.citations.get().anchor_id == w["open"].id


def test_unknown_hidden_and_foreign_references_get_one_generic_problem(w):
    refs = {
        "unknown": "anchor:999999",
        "sealed": f"anchor:{w['seal'].id}",
        "foreign": f"anchor:{w['other'].id}",
    }
    messages = {}
    for name, ref in refs.items():
        s, _ = propose(w, relation(w, citations=[{"ref": ref, "role": "describes"}]))
        assert not s.citations_ok and s.status == "proposed"
        assert [p["code"] for p in s.problems] == ["unavailable"]
        cit = s.citations.get()
        assert cit.quote == "" and cit.anchor_id is None and not cit.resolved
        messages[name] = s.problems[0]["message"].replace(ref, "REF")
        d = detail(w, s.local_id)
        assert d["citations"][0]["quote"] == "" and d["citations"][0]["anchor_id"] is None
        assert "Passage of" not in str(d)
    assert len(set(messages.values())) == 1, messages
    # Foreign / unknown records in the payload: stored with problems, not refused.
    s, _ = propose(w, relation(w, payload={"from_event": f"event:{w['e9'].id}", "to_event": "event:999999",
                                           "relation_type": "precedes"}))
    assert {p["message"].split(" ", 1)[1] for p in s.problems} == {"is not available to this proceeding."}
    assert "Other case event" not in str(detail(w, s.local_id))
    s, _ = propose(w, {"kind": "proposition", "payload": {"text": "x", "claim": "prop:P1"}})
    assert s.problems[0]["code"] == "wrong_kind"
    s, _ = propose(w, relation(w, citations=[{"ref": f"event:{w['e1'].id}"}]))
    assert s.problems[0]["code"] == "wrong_kind" and not s.citations_ok


def test_destination_denied_sources_are_problems_under_hosted_ai_only(w):
    conf = [{"ref": f"anchor:{w['conf'].id}", "role": "describes"}]
    s_ui, _ = propose(w, relation(w, citations=conf), destination="ui")
    s_local, _ = propose(w, relation(w, citations=conf), destination="local_ai")
    s_hosted, _ = propose(w, relation(w, citations=conf), destination="hosted_ai")
    assert s_ui.citations_ok and s_local.citations_ok
    assert not s_hosted.citations_ok and s_hosted.problems[0]["code"] == "unavailable"
    assert s_hosted.destination == "hosted_ai" and s_hosted.citations.get().quote == ""
    # Derived records resting on a denied source are unavailable too (step I2 rests on the EV-CONF use).
    inf = {"kind": "inference", "payload": {"conclusion": {"kind": "prop", "id": "P1"},
                                            "groups": [{"premises": [{"kind": "inference", "id": "I2"}]}],
                                            "reasoning": "r"}}
    assert propose(w, inf, destination="local_ai")[0].problems == []
    hosted = propose(w, {**inf, "payload": {**inf["payload"], "reasoning": "r2"}}, destination="hosted_ai")[0]
    assert [p["message"] for p in hosted.problems] == ["inference:I2 is not available to this proceeding."]
    item = propose(w, {"kind": "common_origin", "payload": {"items": ["item:EV-OPEN", "item:EV-CONF"]}},
                   destination="hosted_ai")[0]
    assert item.problems[0]["message"] == "item:EV-CONF is not available to this proceeding."
    assert propose(w, {"kind": "common_origin", "payload": {"items": ["item:EV-OPEN", "item:EV-SEAL"]}})[0].problems


def test_citation_that_becomes_hidden_reads_as_unresolved(w):
    s, _ = propose(w, relation(w))
    assert detail(w, s.local_id)["citations_ok"]
    r = Restriction.objects.create(item=w["open_item"], category=Restriction.Category.SEALED, created_by=w["user"])
    r.proceedings.add(w["x1"])
    d = detail(w, s.local_id)
    assert d["citations_ok"] is False and d["problem_count"] == 1
    row = d["citations"][0]
    assert row == {**row, "resolved": False, "quote": "", "anchor_id": None, "item_label": None, "reader_href": None}
    assert "1 March" not in str(d)
    listed = w["client"].get(url(w)).json()["results"][0]
    assert listed["citations_ok"] is False and listed["problem_count"] == 1
    # And it cannot be accepted.
    act(w, s.local_id, {"revision": s.revision, "action": "accept"}, status=400)


# ------------------------------------------------------------------ idempotency, list, API create


def test_idempotency_returns_the_existing_suggestion(w):
    s1, c1 = propose(w, relation(w, idempotency_key="rule:shared_passage:1-2"))
    s2, c2 = propose(w, relation(w, idempotency_key="rule:shared_passage:1-2", rationale="different"))
    assert c1 and not c2 and s1.id == s2.id and s2.rationale == "The meeting came before the memo."
    body = relation(w, idempotency_key="imp-1")
    r1 = w["client"].post(url(w), body, format="json")
    r2 = w["client"].post(url(w), body, format="json")
    assert r1.status_code == 201 and r1.json()["created"] is True and r1.json()["origin"] == "import"
    assert r2.status_code == 200 and r2.json()["created"] is False and r2.json()["local_id"] == r1.json()["local_id"]
    assert GraphSuggestion.objects.filter(proceeding=w["x1"]).count() == 2


def test_api_create_rejects_shape_errors_and_hides_other_proceedings(w):
    resp = w["client"].post(url(w), {"kind": "event_relation", "payload": {}}, format="json")
    assert resp.status_code == 400 and resp.json()["code"] == "invalid"
    s, _ = propose(w, relation(w))
    assert w["client"].get(url(w, f"/{s.local_id}", "X2")).json() == GENERIC
    assert w["client"].get(url(w, f"/{s.local_id}", "X2")).status_code == 404
    assert w["client"].get(url(w, "/SG999")).json() == GENERIC
    assert w["client"].get(url(w, code="NOPE")).status_code == 404


def test_list_filters_counts_and_payload(w):
    s1, _ = propose(w, relation(w))
    s2, _ = propose(w, valid_candidates(w)[-1], origin="rule", rule="shared_passage")
    act(w, s2.local_id, {"revision": 1, "action": "reject", "note": "Not useful"})
    data = w["client"].get(url(w)).json()
    assert [r["local_id"] for r in data["results"]] == [s1.local_id]
    assert data["counts"]["proposed"] == 1 and data["counts"]["rejected"] == 1 and data["truncated"] is False
    row = data["results"][0]
    assert row["title"] == "Site meeting held (March 1, 2024) precedes Stop memo issued (March 4, 2024)"
    assert row["origin_label"] == "AI: unnamed provider" and row["kind_label"] == "Event relationship"
    all_rows = w["client"].get(url(w, "?status=all")).json()["results"]
    assert {r["local_id"] for r in all_rows} == {s1.local_id, s2.local_id}
    rejected = w["client"].get(url(w, "?status=rejected&origin=rule")).json()["results"]
    assert rejected[0]["origin_label"] == "Rule: shared passage"
    assert w["client"].get(url(w, "?kind=search_term")).json()["results"] == []
    assert w["client"].get(url(w, "?status=maybe")).status_code == 400
    d = detail(w, s1.local_id)
    assert d["preview"][0]["label"] == "Creates" and any(p["label"] == "Relationship" for p in d["preview"])
    assert d["unresolved_questions"] == ["What connects these events, if anything?"]
    assert d["editable_fields"] == ["relation_type", "dispute_state", "rationale"]
    assert d["provenance"]["destination"] == "ui" and d["accepted"] is None


# ------------------------------------------------------------------ edit


def test_patch_revalidates_sets_edited_and_checks_revision(w):
    s, _ = propose(w, relation(w, citations=[{"ref": "anchor:999999", "role": "describes"}]))
    assert not s.citations_ok
    resp = w["client"].patch(url(w, f"/{s.local_id}"), {"revision": 5, "rationale": "x"}, format="json")
    assert resp.status_code == 409 and resp.json()["code"] == "stale_revision"
    resp = w["client"].patch(url(w, f"/{s.local_id}"), {"rationale": "x"}, format="json")
    assert resp.status_code == 400 and resp.json()["code"] == "revision_required"
    resp = w["client"].patch(url(w, f"/{s.local_id}"), {
        "revision": 1, "rationale": "Edited reason", "payload": {"relation_type": "causes"},
        "citations": [{"ref": f"anchor:{w['open'].id}", "role": "supports"}]}, format="json")
    assert resp.status_code == 200, resp.content
    d = resp.json()
    assert d["edited"] and d["revision"] == 2 and d["citations_ok"] and d["problems"] == []
    assert d["payload"]["relation_type"] == "causes" and d["rationale"] == "Edited reason"
    assert d["reviews"][-1]["changes"]["relation_type"] == ["precedes", "causes"]
    resp = w["client"].patch(url(w, f"/{s.local_id}"), {"revision": 2, "payload": {"colour": 1}}, format="json")
    assert resp.status_code == 400


# ------------------------------------------------------------------ review


def test_review_transitions_and_history(w):
    s, _ = propose(w, relation(w))
    lid = s.local_id
    assert act(w, lid, {"revision": 1, "action": "needs_sources"}, status=400)["code"] == "note_required"
    assert act(w, lid, {"revision": 9, "action": "reject", "note": "n"}, status=409)["code"] == "stale_revision"
    d = act(w, lid, {"revision": 1, "action": "needs_sources", "note": "Find the memo"})
    assert d["status"] == "needs_sources" and d["status_label"] == "More sources requested" and d["revision"] == 2
    d = act(w, lid, {"revision": 2, "action": "unresolved", "note": "Unclear"})
    assert d["status"] == "unresolved"
    assert act(w, lid, {"revision": 3, "action": "accept"}, status=409)["code"] == "invalid_transition"
    d = act(w, lid, {"revision": 3, "action": "reject", "note": "Wrong events"})
    assert d["status"] == "rejected" and d["editable_fields"] == []
    resp = w["client"].patch(url(w, f"/{lid}"), {"revision": 4, "rationale": "x"}, format="json")
    assert resp.status_code == 409 and resp.json()["code"] == "read_only"
    d = act(w, lid, {"revision": 4, "action": "reopen"})
    assert d["status"] == "proposed" and d["revision"] == 5
    assert act(w, lid, {"revision": 5, "action": "reopen"}, status=409)["code"] == "invalid_transition"
    assert [(r["from_status"], r["to_status"], r["note"]) for r in d["reviews"]] == [
        ("proposed", "needs_sources", "Find the memo"), ("needs_sources", "unresolved", "Unclear"),
        ("unresolved", "rejected", "Wrong events"), ("rejected", "proposed", ""),
    ]
    assert d["reviews"][0]["reviewer"] == "suggester"
    assert act(w, lid, {"revision": 5, "action": "maybe"}, status=400)["code"] == "invalid"
    assert act(w, lid, {"revision": 5, "action": "reject", "note": "n", "edits": {}}, status=400)


@pytest.fixture
def fake_accept(monkeypatch):
    calls = []

    def accept(suggestion, user):
        calls.append((suggestion.local_id, dict(suggestion.payload), suggestion.rationale))
        return "relation", 4242, "Site meeting held precedes Stop memo issued", "/c/X1/analysis/map?sel=rel:4242"

    monkeypatch.setattr(svc, "_accept", accept)
    return calls


def test_accept_refuses_problems(w, fake_accept):
    s, _ = propose(w, relation(w, citations=[{"ref": f"anchor:{w['seal'].id}", "role": "describes"}]))
    d = act(w, s.local_id, {"revision": 1, "action": "accept"}, status=400)
    assert d["code"] == "has_problems" and f"anchor:{w['seal'].id} is not available" in d["detail"]
    assert fake_accept == [] and GraphSuggestion.objects.get(id=s.id).status == "proposed"
    KeyEventReview.objects.create(proceeding=w["x1"], event=w["e1"], priority="high", created_by=w["user"],
                                  reviewed_by=w["user"])
    k, _ = propose(w, {"kind": "key_event", "payload": {"event": f"event:{w['e1'].id}"}})
    assert k.problems[0]["code"] == "exists"
    assert act(w, k.local_id, {"revision": 1, "action": "accept"}, status=400)["code"] == "has_problems"


def test_accept_with_edits_records_history_and_becomes_read_only(w, fake_accept):
    s, _ = propose(w, relation(w))
    d = act(w, s.local_id, {"revision": 1, "action": "accept",
                            "edits": {"dispute_state": "disputed", "rationale": "Checked"}})
    assert fake_accept == [(s.local_id, {**s.payload, "dispute_state": "disputed"}, "Checked")]
    assert d["status"] == "accepted" and d["edited"] and d["revision"] == 2
    assert d["accepted"] == {"kind": "relation", "id": 4242, "label": "Site meeting held precedes Stop memo issued",
                             "href": "/c/X1/analysis/map?sel=rel:4242"}
    rev = d["reviews"][-1]
    assert rev["to_status"] == "accepted" and rev["changes"]["dispute_state"] == ["unknown", "disputed"]
    assert "accepted" not in rev["changes"]
    row = GraphSuggestion.objects.get(id=s.id)
    assert row.accepted_kind == "relation" and row.accepted_id == 4242 and row.reviewed_by == w["user"]
    for body in ({"revision": 2, "action": "reopen"}, {"revision": 2, "action": "reject", "note": "n"},
                 {"revision": 2, "action": "accept"}):
        assert act(w, s.local_id, body, status=409)["code"] == "invalid_transition"
    resp = w["client"].patch(url(w, f"/{s.local_id}"), {"revision": 2, "rationale": "x"}, format="json")
    assert resp.status_code == 409 and resp.json()["code"] == "read_only"
    assert act(w, s.local_id, {"revision": 2, "action": "accept"}, status=409)
    # Edits outside editable_fields, or invalid edits, refuse and change nothing.
    t, _ = propose(w, relation(w, rationale="other"))
    assert act(w, t.local_id, {"revision": 1, "action": "accept", "edits": {"from_event": "event:1"}}, status=400)
    assert act(w, t.local_id, {"revision": 1, "action": "accept", "edits": {"relation_type": "x"}}, status=400)
    assert GraphSuggestion.objects.get(id=t.id).status == "proposed" and len(fake_accept) == 1


def test_accept_failure_rolls_back(w, monkeypatch):
    def boom(suggestion, user):
        raise AnalysisError("Something this suggestion refers to has changed; reopen it to edit.", 409, "changed")

    monkeypatch.setattr(svc, "_accept", boom)
    s, _ = propose(w, relation(w))
    d = act(w, s.local_id, {"revision": 1, "action": "accept", "edits": {"dispute_state": "disputed"}}, status=409)
    assert d["code"] == "changed"
    row = GraphSuggestion.objects.get(id=s.id)
    assert row.status == "proposed" and row.revision == 1 and not row.edited
    assert row.payload["dispute_state"] == "unknown" and not SuggestionReview.objects.filter(suggestion=row).exists()


def test_accept_with_the_real_accept_service(w):
    try:
        from .services import suggestion_accept  # noqa: F401
    except ImportError:
        pytest.skip("ACCEPT service not installed yet")
    s, _ = propose(w, relation(w))
    d = act(w, s.local_id, {"revision": 1, "action": "accept"})
    assert d["status"] == "accepted" and d["accepted"]["id"]
    rel = EventRelation.objects.filter(from_event=w["e1"], to_event=w["e2"]).first()
    assert rel is not None and rel.review_status == "proposed"
