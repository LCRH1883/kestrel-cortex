"""Analysis gaps: derivation, neutral wording, visibility, gap tasks and the state filter.

Own synthetic world (no seed data), rows created with the ORM:

- X1 (ours: Pat Lee, opposing: Northgate) and X2 (another proceeding).
- Claim A1 with elements L1 (established by P5, governed by a verified pinpoint) and L2 (nothing recorded).
- EV-OPEN (permitted in X1, processed), EV-RAW (permitted in X1, not processed), EV-SEAL (permitted in X1 but
  sealed after its use was made; not processed), EV-OTHER (permitted in X2 only, not processed).
- Step I1 concludes on L1 with joint group A = [P1 (supported by EV-OPEN), P2 (no support)] and context group
  C = [P4]. Step I9 has a premise resting on the sealed use, so it is hidden with everything about it.
"""

import datetime
import hashlib

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.authorities.models import Authority, AuthorityPinpoint, PinpointUse
from caseorg_legal.binders.models import Binder
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import Event, EventLink
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review.models import Restriction
from caseorg_core.tasks.models import Task

from .models import (
    ElementProposition, FactualProposition, InferenceChallenge, InferencePremise, InferenceStep, LegalElement,
    PremiseGroup,
)
from .services import gaps as gap_services

PASSWORD = "a-long-test-password"
GENERIC = {"detail": "No such record in this proceeding."}
FORBIDDEN = ("fails", "failed", "proved", "proven", "wins", "strong", "weak", "important", "decisive")


def _source(user, label, grants, *, processed=False):
    sha = hashlib.sha256(label.encode()).hexdigest()
    blob = Blob.objects.create(sha256=sha, size=10, media_type="application/pdf", relative_path=f"t/{sha}")
    item = EvidenceItem.objects.create(label=label, title=f"Synthetic {label}", is_synthetic=True, created_by=user)
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.pdf",
                                             kind="pdf", created_by=user)
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.pdf",
                                     request_id=f"req-{label}", created_by=user)
    for p in grants:
        UseGrant.objects.create(acquisition=acq, proceeding=p, status=UseGrant.Status.APPROVED)
    if processed:
        ExtractionRun.objects.create(version=version, generation=1, profile="test", status=ExtractionRun.Status.READY)
    anchor = Anchor.objects.create(version=version, kind="pages", page_start=5, page_end=5,
                                   quote=f"Passage of {label}", created_by=user)
    return item, acq, anchor


def _step(w, local_id, conclusion, groups, proceeding=None):
    s = InferenceStep.objects.create(proceeding=proceeding or w["x1"], local_id=local_id, conclusion_element=conclusion,
                                     reasoning=f"Reasoning of {local_id}", created_by=w["user"])
    prem = {}
    for order, (label, kind, items) in enumerate(groups):
        g = PremiseGroup.objects.create(inference=s, label=label, kind=kind, order=order)
        for i, obj in enumerate(items):
            field = {FactualProposition: "proposition", EvidenceUse: "evidence_use", InferenceStep: "inference"}[type(obj)]
            prem[obj] = InferencePremise.objects.create(group=g, order=i, **{field: obj})
    return s, prem


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("gapper", password=PASSWORD)
    x1, x2 = (
        Proceeding.objects.create(code=f"X{i}", court_file_number=f"S-{i}", court="Test", title=f"Gap case {i}",
                                  is_synthetic=True)
        for i in (1, 2)
    )
    lee = ProceedingParty.objects.create(proceeding=x1, party=Party.objects.create(name="Pat Lee", kind="person"),
                                         role="plaintiff", side="ours")
    northgate = ProceedingParty.objects.create(
        proceeding=x1, party=Party.objects.create(name="Northgate Construction Ltd", kind="organization"),
        role="defendant", side="opposing")
    lee2 = ProceedingParty.objects.create(proceeding=x2, party=lee.party, role="plaintiff", side="ours")
    a1 = ClaimIssue.objects.create(proceeding=x1, local_id="A1", title="Wrongful suspension", advanced_by=lee)
    b1 = ClaimIssue.objects.create(proceeding=x2, local_id="B1", title="Other case claim", advanced_by=lee2)
    l1 = LegalElement.objects.create(claim=a1, label="Causation of loss", order=1, created_by=user)
    l2 = LegalElement.objects.create(claim=a1, label="Quantum", order=2, created_by=user)
    lb = LegalElement.objects.create(claim=b1, label="Other element", created_by=user)
    props = {
        f"P{i}": FactualProposition.objects.create(proceeding=x1, local_id=f"P{i}", text=f"Synthetic proposition {i}",
                                                   created_by=user)
        for i in range(1, 7)
    }
    q1 = FactualProposition.objects.create(proceeding=x2, local_id="P1", text="Other case proposition", created_by=user)
    ElementProposition.objects.create(claim=a1, element=l1, proposition=props["P5"], role="supports", created_by=user)
    ElementProposition.objects.create(claim=b1, element=lb, proposition=q1, role="supports", created_by=user)
    open_item, open_acq, open_anchor = _source(user, "EV-OPEN", [x1], processed=True)
    raw_item, _, _ = _source(user, "EV-RAW", [x1])
    seal_item, seal_acq, seal_anchor = _source(user, "EV-SEAL", [x1])
    other_item, _, _ = _source(user, "EV-OTHER", [x2])
    use_open = EvidenceUse.objects.create(proceeding=x1, proposition=props["P1"], evidence_item=open_item,
                                          acquisition=open_acq, anchor=open_anchor, direction="supports",
                                          explanation="Access notice", author=user, review_status="reviewed")
    use_seal = EvidenceUse.objects.create(proceeding=x1, proposition=props["P3"], evidence_item=seal_item,
                                          acquisition=seal_acq, anchor=seal_anchor, direction="supports",
                                          explanation="Sealed reading", author=user, review_status="reviewed")
    seal = Restriction.objects.create(item=seal_item, category=Restriction.Category.SEALED, created_by=user,
                                      basis="Synthetic order")
    seal.proceedings.add(x1)
    authority = Authority.objects.create(style_of_cause="Synthetic v. Example", neutral_citation="2001 TEST 1",
                                         created_by=user, is_synthetic=True)
    pin_ok = AuthorityPinpoint.objects.create(authority=authority, start="10", proposition="Causation test",
                                              verified_on=datetime.date(2026, 1, 1), created_by=user)
    pin_new = AuthorityPinpoint.objects.create(authority=authority, start="22", proposition="Quantum rule",
                                               created_by=user)
    pin_x2 = AuthorityPinpoint.objects.create(authority=authority, start="30", proposition="Other", created_by=user)
    PinpointUse.objects.create(proceeding=x1, pinpoint=pin_ok, claim=a1, element=l1, created_by=user)
    PinpointUse.objects.create(proceeding=x1, pinpoint=pin_new, claim=a1, created_by=user)
    PinpointUse.objects.create(proceeding=x2, pinpoint=pin_x2, claim=b1, created_by=user)
    i1, prem = _step({"x1": x1, "user": user}, "I1", l1, [
        ("A", "joint", [props["P1"], props["P2"]]),
        ("C", "context", [props["P4"]]),
    ])
    client = APIClient()
    assert client.login(username="gapper", password=PASSWORD)
    return {
        "user": user, "client": client, "x1": x1, "x2": x2, "lee": lee, "northgate": northgate, "a1": a1, "b1": b1,
        "l1": l1, "l2": l2, "lb": lb, **props, "q1": q1, "open_item": open_item, "raw_item": raw_item,
        "seal_item": seal_item, "other_item": other_item, "use_open": use_open, "use_seal": use_seal,
        "open_anchor": open_anchor, "seal_anchor": seal_anchor, "pin_ok": pin_ok, "pin_new": pin_new,
        "pin_x2": pin_x2, "i1": i1, "prem": prem,
    }


def get(w, query="", code="X1", status=200):
    resp = w["client"].get(f"/api/proceedings/{code}/analysis/gaps{'?' + query if query else ''}")
    assert resp.status_code == status, resp.content
    return resp.json()


def post(w, body, code="X1"):
    return w["client"].post(f"/api/proceedings/{code}/analysis/gaps/tasks", body, format="json")


def keys(out):
    return {r["key"] for r in out["rows"]}


def assert_neutral(rows):
    for r in rows:
        text = r["message"].lower()
        assert not any(word in text for word in FORBIDDEN), r["message"]


def matrix_claim(w):
    resp = w["client"].get("/api/proceedings/X1/analysis/issue-matrix?claim=A1")
    assert resp.status_code == 200, resp.content
    claim, = resp.json()["claims"]
    return claim


# ------------------------------------------------------------------ derivation


def test_matrix_warns_about_visible_direct_draft_links(w):
    for source in (w["use_open"], w["use_seal"]):
        EvidenceUse.objects.create(
            proceeding=w["x1"], claim=w["a1"], evidence_item=source.evidence_item,
            acquisition=source.acquisition, anchor=source.anchor, direction=EvidenceUse.Direction.CONTEXT,
            author=w["user"], review_status=EvidenceUse.ReviewStatus.DRAFT,
        )
    claim = matrix_claim(w)
    context_use, = claim["evidence"]["context"]
    assert context_use["anchor_id"] == w["open_anchor"].id
    assert [gap["code"] for gap in claim["gaps"]].count("unreviewed_link") == 1

    EvidenceUse.objects.filter(pk=context_use["id"]).update(review_status=EvidenceUse.ReviewStatus.REVIEWED)
    assert "unreviewed_link" not in {gap["code"] for gap in matrix_claim(w)["gaps"]}


@pytest.mark.parametrize("role", [ElementProposition.Role.SUPPORTS, ElementProposition.Role.NECESSARY])
def test_rejected_proposition_link_is_visible_without_covering_element(w, role):
    link = ElementProposition.objects.get(element=w["l1"])
    link.role = role
    link.review_status = "rejected"
    link.save(update_fields=["role", "review_status"])
    gap_key = f"element:{link.element_id}:unsupported_element"

    element = next(row for row in matrix_claim(w)["elements"] if row["id"] == link.element_id)
    matrix_link, = element["propositions"]
    assert matrix_link["link_id"] == link.id and matrix_link["review_status"] == "rejected"
    assert "element_unsupported" in {gap["code"] for gap in element["gaps"]}
    assert gap_key in keys(get(w, "claim=A1"))

    link.review_status = "reviewed"
    link.save(update_fields=["review_status"])
    element = next(row for row in matrix_claim(w)["elements"] if row["id"] == link.element_id)
    assert "element_unsupported" not in {gap["code"] for gap in element["gaps"]}
    assert gap_key not in keys(get(w, "claim=A1"))


def test_each_gap_type_is_derived_with_neutral_wording(w):
    e_unknown = Event.objects.create(description="Undated site visit", precision="unknown", created_by=w["user"])
    EventLink.objects.create(event=e_unknown, proceeding=w["x1"])
    e_dated = Event.objects.create(description="Dated meeting", precision="day", date_start=datetime.date(2025, 3, 1),
                                   created_by=w["user"])
    EventLink.objects.create(event=e_dated, proceeding=w["x1"])
    challenge = InferenceChallenge.objects.create(
        proceeding=w["x1"], target=w["i1"], target_premise=w["prem"][w["P1"]], kind="contrary_premise",
        reasoning="The notice was never sent", proponent=w["northgate"], created_by=w["user"])
    Binder.objects.create(proceeding=w["x1"], title="Hearing binder")

    out = get(w, "state=all")
    k = keys(out)
    expected = {
        f"prop:{w['P2'].id}:unsupported_premise",
        f"premise:{w['prem'][w['P1']].id}:contested_premise",
        f"element:{w['l2'].id}:unsupported_element",
        f"element:{w['l2'].id}:missing_authority",
        f"pin:{w['pin_new'].id}:unverified_authority",
        f"event:{e_unknown.id}:unknown_date",
        f"item:{w['raw_item'].id}:unprocessed_document",
        f"anchor:{w['open_anchor'].id}:missing_binder",
    }
    assert expected <= k
    # supported, context-only, established, governed, verified and dated rows raise nothing
    assert f"prop:{w['P1'].id}:unsupported_premise" not in k
    assert f"prop:{w['P4'].id}:unsupported_premise" not in k  # context premise
    assert f"element:{w['l1'].id}:unsupported_element" not in k
    assert f"element:{w['l1'].id}:missing_authority" not in k
    assert f"pin:{w['pin_ok'].id}:unverified_authority" not in k
    assert f"event:{e_dated.id}:unknown_date" not in k
    assert f"item:{w['open_item'].id}:unprocessed_document" not in k

    rows = {r["key"]: r for r in out["rows"]}
    p2 = rows[f"prop:{w['P2'].id}:unsupported_premise"]
    assert p2["type"] == "unsupported_premise" and p2["type_label"]
    assert "not proof it is false" in p2["message"] and "I1" in p2["message"]
    assert p2["target"] == {"kind": "prop", "id": w["P2"].id, "local_id": "P2", "label": "P2 Synthetic proposition 2",
                            "href": "/c/X1/analysis/matrix?proposition=P2"}
    assert p2["claim"] == "A1" and p2["task"] is None
    contested = rows[f"premise:{w['prem'][w['P1']].id}:contested_premise"]
    assert contested["target"]["kind"] == "prop" and contested["target"]["id"] == w["P1"].id
    assert "contrary premise" in contested["message"] and "not a finding" in contested["message"]
    assert rows[f"element:{w['l2'].id}:missing_authority"]["claim"] == "A1"
    assert rows[f"pin:{w['pin_new'].id}:unverified_authority"]["target"]["href"] == f"/c/X1/authorities?id={w['pin_new'].authority_id}"
    assert rows[f"item:{w['raw_item'].id}:unprocessed_document"]["target"]["href"] == "/c/X1/read/EV-RAW"
    assert_neutral(out["rows"])
    # deterministic order: by type, then target
    types = [r["type"] for r in out["rows"]]
    assert types == sorted(types, key=gap_services.TYPE_ORDER.index)
    assert get(w, "state=all")["rows"] == out["rows"]
    assert out["counts"]["unsupported_premise"] == 1 and out["truncated"] is False
    # rejected challenges do not raise a contested-premise gap
    challenge.review_status = "rejected"
    challenge.save()
    assert f"premise:{w['prem'][w['P1']].id}:contested_premise" not in keys(get(w, "state=all"))


def test_no_binder_gaps_without_binders_and_coverage_notes(w):
    out = get(w)
    assert not any(r["type"] == "missing_binder" for r in out["rows"])
    cov = out["coverage"]
    assert cov["complete"] is False
    codes = {n["code"]: n["message"] for n in cov["notes"]}
    # EV-RAW only: the sealed and the other proceeding's unprocessed items are not counted
    assert codes["unprocessed_documents"].startswith("1 document is not processed yet")
    assert "no_binders" in codes


def test_coverage_complete_when_everything_processed_and_reviewed(w):
    ExtractionRun.objects.create(version=w["raw_item"].versions.get(), generation=1, profile="t", status="ready")
    InferenceStep.objects.filter(pk=w["i1"].pk).update(review_status="reviewed")
    from .services.coverage import coverage

    cov = coverage(w["x1"])
    assert cov["complete"] is True
    assert [n["code"] for n in cov["notes"]] == ["no_binders"]


def test_hidden_rows_never_produce_gaps_counts_or_labels(w):
    # A step resting on the sealed use is hidden, with its unsupported premise and the challenge against it.
    i9, prem9 = _step(w, "I9", w["l2"], [("A", "joint", [w["use_seal"], w["P6"]])])
    InferenceChallenge.objects.create(proceeding=w["x1"], target=i9, target_premise=prem9[w["P6"]],
                                      kind="credibility", reasoning="Hidden", created_by=w["user"])
    # P3's only support is sealed: it is unsupported here (the hidden source is not counted) when a shown step uses it.
    _step(w, "I2", w["l1"], [("A", "joint", [w["P3"]])])
    # The other proceeding's undated event, pinpoint and unprocessed item never appear in X1.
    e2 = Event.objects.create(description="Other case undated event", precision="unknown", created_by=w["user"])
    EventLink.objects.create(event=e2, proceeding=w["x2"])
    Binder.objects.create(proceeding=w["x1"], title="Hearing binder")

    out = get(w, "state=all")
    k = keys(out)
    assert f"prop:{w['P6'].id}:unsupported_premise" not in k
    assert not any(key.startswith("premise:") for key in k)
    assert f"prop:{w['P3'].id}:unsupported_premise" in k
    assert f"event:{e2.id}:unknown_date" not in k
    assert f"pin:{w['pin_x2'].id}:unverified_authority" not in k
    assert f"item:{w['other_item'].id}:unprocessed_document" not in k
    assert f"item:{w['seal_item'].id}:unprocessed_document" not in k
    assert f"anchor:{w['seal_anchor'].id}:missing_binder" not in k
    text = repr(out)
    for hidden in ("I9", "EV-SEAL", "EV-OTHER", "Other case undated", "Hidden"):
        assert hidden not in text
    assert sum(out["counts"].values()) == len(out["rows"])

    # X2 sees its own gaps only
    out2 = get(w, "state=all", code="X2")
    k2 = keys(out2)
    assert f"event:{e2.id}:unknown_date" in k2
    assert f"pin:{w['pin_x2'].id}:unverified_authority" in k2
    assert f"item:{w['other_item'].id}:unprocessed_document" in k2
    assert f"element:{w['l2'].id}:unsupported_element" not in k2
    assert "EV-RAW" not in repr(out2)


def test_filters_type_claim_and_unknowns(w):
    out = get(w, "type=missing_authority&state=all")
    assert {r["type"] for r in out["rows"]} == {"missing_authority"}
    # counts ignore the type filter (left-panel counts)
    assert out["counts"]["unsupported_element"] == 1
    claim = get(w, "claim=A1&state=all")
    assert claim["rows"] and all(r["claim"] == "A1" for r in claim["rows"])
    assert get(w, "claim=B1", status=404) == GENERIC  # another proceeding's claim
    assert get(w, "claim=ZZ", status=404) == GENERIC
    assert get(w, code="NOPE", status=404) == GENERIC
    get(w, "state=bogus", status=400)
    get(w, "type=bogus", status=400)


def test_derive_is_bounded(w, monkeypatch):
    monkeypatch.setattr(gap_services, "MAX_GAPS", 2)
    out = get(w, "state=all")
    assert len(out["rows"]) == 2 and out["truncated"] is True
    assert len(gap_services.derive(w["x1"], limit=1)) == 1


# ------------------------------------------------------------------ gap tasks


def test_post_gap_task_rederives_by_key(w):
    key = f"prop:{w['P2'].id}:unsupported_premise"
    resp = post(w, {"key": key, "title": "", "priority": "high", "message": "client text is ignored"})
    assert resp.status_code == 201, resp.content
    t = resp.json()
    assert t["title"] == "Find a supporting source for P2 (jointly required premise of I1)"
    assert t["gap_type"] == "unsupported_premise" and t["gap_type_label"] == Task.GapType.UNSUPPORTED_PREMISE.label
    assert t["gap_key"] == key and t["target_kind"] == "prop" and t["target_id"] == w["P2"].id
    assert t["source_kind"] == "analysis" and t["source_url"] == "/c/X1/analysis/matrix?proposition=P2"
    assert t["claim_local_id"] == "A1" and t["priority"] == "high" and t["status"] == "todo"

    # duplicate → 409 returning the task
    dup = post(w, {"key": key})
    assert dup.status_code == 409
    assert dup.json()["task"]["id"] == t["id"] and dup.json()["code"] == "exists"
    assert Task.objects.filter(gap_key=key).count() == 1


def test_post_gap_task_unknown_hidden_or_foreign_key_is_generic_404(w):
    i9, _ = _step(w, "I9", w["l2"], [("A", "joint", [w["use_seal"], w["P6"]])])
    for key in (
        f"prop:{w['P6'].id}:unsupported_premise",  # hidden step
        f"prop:{w['P1'].id}:unsupported_premise",  # supported: not a current gap
        f"element:{w['lb'].id}:unsupported_element",  # another proceeding's element
        f"item:{w['other_item'].id}:unprocessed_document",
        f"item:{w['seal_item'].id}:unprocessed_document",
        "nonsense",
    ):
        resp = post(w, {"key": key})
        assert resp.status_code == 404, key
        assert resp.json() == GENERIC
    assert not Task.objects.exists()
    assert post(w, {"key": f"element:{w['l2'].id}:missing_authority"}, code="NOPE").status_code == 404


def test_waiting_and_not_pursued_need_rationale(w):
    key = f"element:{w['l2'].id}:missing_authority"
    for status in ("waiting", "not_pursued"):
        resp = post(w, {"key": key, "status": status})
        assert resp.status_code == 400 and "rationale" in resp.json()
        resp = post(w, {"key": key, "status": status, "rationale": "   "})
        assert resp.status_code == 400
    assert post(w, {"key": key, "status": "done"}).status_code == 400
    ok = post(w, {"key": key, "status": "not_pursued", "rationale": "Settled law; no pinpoint needed here"})
    assert ok.status_code == 201
    assert ok.json()["status_label"] == "Not pursued" and ok.json()["rationale"].startswith("Settled law")


def test_state_filter_joins_tasks_by_gap_key(w):
    k_task = f"element:{w['l2'].id}:unsupported_element"
    k_np = f"element:{w['l2'].id}:missing_authority"
    k_done = f"pin:{w['pin_new'].id}:unverified_authority"
    k_free = f"prop:{w['P2'].id}:unsupported_premise"
    t = post(w, {"key": k_task}).json()
    post(w, {"key": k_np, "status": "not_pursued", "rationale": "Not needed"})
    done = post(w, {"key": k_done}).json()
    w["client"].patch(f"/api/proceedings/X1/tasks/{done['id']}", {"status": "done"}, format="json")

    open_ = get(w)
    assert k_task in keys(open_) and k_free in keys(open_)
    assert k_np not in keys(open_) and k_done not in keys(open_)
    row = next(r for r in open_["rows"] if r["key"] == k_task)
    assert row["task"] == {"id": t["id"], "status": "todo", "status_label": "To do", "priority": "normal",
                           "rationale": "", "title": t["title"]}
    assert next(r for r in open_["rows"] if r["key"] == k_free)["task"] is None
    assert keys(get(w, "state=tasked")) == {k_task}
    np_rows = get(w, "state=not_pursued")
    assert keys(np_rows) == {k_np} and np_rows["rows"][0]["task"]["rationale"] == "Not needed"
    assert np_rows["counts"] == {"missing_authority": 1}
    assert {k_task, k_np, k_done, k_free} <= keys(get(w, "state=all"))
