"""Proof projection: scopes, depth, grouped-premise flags, cycles, visibility, saved proof views, matrix link.

Own synthetic world (no seed data); rows are created directly with the ORM:

- X1 (ours: Pat Lee, opposing: Northgate) and X2 (another proceeding).
- Claim A1 with elements L1 and L2; propositions P1..P6; P5 relates to L1.
- EV-OPEN is permitted in X1 (passage p. 5); EV-SEAL is permitted in X1 but sealed there after its use was made.
- Each test adds the reasoning steps and challenges it needs.
"""

import hashlib
import json

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_legal.arguments.models import Argument, EvidenceUse
from caseorg_legal.authorities.models import Authority, AuthorityPinpoint, PinpointUse
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction

from .models import (
    ElementProposition, FactualProposition, GraphLayoutPosition, GraphView, InferenceChallenge, InferencePremise,
    InferenceStep, LegalElement, PremiseGroup, ReasoningSource,
)
from .services import graph_views
from .services.common import AnalysisError
from .services.reasoning_flags import flags_for

PASSWORD = "a-long-test-password"
GENERIC = {"detail": "No such record in this proceeding."}
FORBIDDEN_WORDS = ("fails", "failed", "proved", "proven", "wins", "strong", "weak")


def _source(user, label, grants):
    sha = hashlib.sha256(label.encode()).hexdigest()
    blob = Blob.objects.create(sha256=sha, size=10, media_type="application/pdf", relative_path=f"t/{sha}")
    item = EvidenceItem.objects.create(label=label, title=f"Synthetic {label}", is_synthetic=True, created_by=user)
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.pdf",
                                             kind="pdf", created_by=user)
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.pdf",
                                     request_id=f"req-{label}", created_by=user)
    for p in grants:
        UseGrant.objects.create(acquisition=acq, proceeding=p, status=UseGrant.Status.APPROVED)
    anchor = Anchor.objects.create(version=version, kind="pages", page_start=5, page_end=5,
                                   quote=f"Passage of {label}", created_by=user)
    return item, acq, anchor


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("prover", password=PASSWORD)
    x1, x2 = (
        Proceeding.objects.create(code=f"X{i}", court_file_number=f"S-{i}", court="Test", title=f"Proof case {i}",
                                  is_synthetic=True)
        for i in (1, 2)
    )
    lee = ProceedingParty.objects.create(proceeding=x1, party=Party.objects.create(name="Pat Lee", kind="person"),
                                         role="plaintiff", side="ours")
    northgate = ProceedingParty.objects.create(
        proceeding=x1, party=Party.objects.create(name="Northgate Construction Ltd", kind="organization",
                                                  short_name="Northgate"),
        role="defendant", side="opposing")
    lee2 = ProceedingParty.objects.create(proceeding=x2, party=lee.party, role="plaintiff", side="ours")
    a1 = ClaimIssue.objects.create(proceeding=x1, local_id="A1", title="Wrongful suspension of access", advanced_by=lee)
    b1 = ClaimIssue.objects.create(proceeding=x2, local_id="B1", title="Other case claim", advanced_by=lee2)
    l1 = LegalElement.objects.create(claim=a1, label="Causation of loss", order=1, created_by=user)
    l2 = LegalElement.objects.create(claim=a1, label="Quantum", order=2, created_by=user)
    l_other = LegalElement.objects.create(claim=b1, label="Other element", created_by=user)
    props = {
        f"P{i}": FactualProposition.objects.create(proceeding=x1, local_id=f"P{i}", text=f"Synthetic proposition {i}",
                                                   created_by=user)
        for i in range(1, 7)
    }
    ElementProposition.objects.create(claim=a1, element=l1, proposition=props["P5"], created_by=user)
    open_item, open_acq, open_anchor = _source(user, "EV-OPEN", [x1])
    seal_item, seal_acq, seal_anchor = _source(user, "EV-SEAL", [x1])
    use_open = EvidenceUse.objects.create(proceeding=x1, proposition=props["P1"], evidence_item=open_item,
                                          acquisition=open_acq, anchor=open_anchor, direction="supports",
                                          explanation="Access notice", author=user)
    use_seal = EvidenceUse.objects.create(proceeding=x1, proposition=props["P3"], evidence_item=seal_item,
                                          acquisition=seal_acq, anchor=seal_anchor, direction="supports",
                                          explanation="Sealed reading", author=user)
    seal = Restriction.objects.create(item=seal_item, category=Restriction.Category.SEALED, created_by=user,
                                      basis="Synthetic order")
    seal.proceedings.add(x1)
    ours = Argument.objects.create(proceeding=x1, claim=a1, side="ours", party=lee, title="Suspension caused loss",
                                   author=user)
    theirs = Argument.objects.create(proceeding=x1, claim=a1, side="opposing", party=northgate,
                                     title="Inventory shortage explains loss", author=user)
    other_arg = Argument.objects.create(proceeding=x2, claim=b1, side="ours", party=lee2, title="Other", author=user)
    client = APIClient()
    assert client.login(username="prover", password=PASSWORD)
    return {
        "user": user, "client": client, "x1": x1, "x2": x2, "lee": lee, "northgate": northgate, "a1": a1, "b1": b1,
        "l1": l1, "l2": l2, "l_other": l_other, **props, "use_open": use_open, "use_seal": use_seal,
        "open_anchor": open_anchor, "seal_anchor": seal_anchor, "ours": ours, "theirs": theirs, "other_arg": other_arg,
    }


def step(w, local_id, conclusion, groups, *, argument=None, proponent=None, proceeding=None):
    """groups: [(label, kind, [prop | use | step, ...])]. Returns (step, {premise target: InferencePremise})."""
    kw = {"conclusion_proposition": conclusion} if isinstance(conclusion, FactualProposition) else (
        {"conclusion_element": conclusion} if isinstance(conclusion, LegalElement) else {"conclusion_claim": conclusion})
    s = InferenceStep.objects.create(proceeding=proceeding or w["x1"], local_id=local_id, argument=argument,
                                     proponent=proponent, reasoning=f"Reasoning of {local_id}", created_by=w["user"], **kw)
    prem = {}
    for order, (label, kind, items) in enumerate(groups):
        g = PremiseGroup.objects.create(inference=s, label=label, kind=kind, order=order)
        for i, obj in enumerate(items):
            field = {FactualProposition: "proposition", EvidenceUse: "evidence_use", InferenceStep: "inference"}[type(obj)]
            prem[obj] = InferencePremise.objects.create(group=g, order=i, **{field: obj})
    return s, prem


def add_premise(s, obj, label="Z", kind="joint"):
    g, _ = PremiseGroup.objects.get_or_create(inference=s, label=label, defaults={"kind": kind})
    field = {FactualProposition: "proposition", EvidenceUse: "evidence_use", InferenceStep: "inference"}[type(obj)]
    return InferencePremise.objects.create(group=g, **{field: obj})


def challenge(w, target, kind, *, premise=None, proponent=None, **by):
    return InferenceChallenge.objects.create(proceeding=w["x1"], target=target, target_premise=premise, kind=kind,
                                             reasoning=f"{kind} reasoning", proponent=proponent, created_by=w["user"], **by)


def proof(w, query, status=200, code="X1"):
    resp = w["client"].get(f"/api/proceedings/{code}/analysis/proof?{query}")
    assert resp.status_code == status, resp.content
    return resp.json()


def node(out, nid):
    return next(n for n in out["nodes"] if n["id"] == nid)


def edge(out, eid):
    return next(e for e in out["edges"] if e["id"] == eid)


def codes(flags):
    return [f["code"] for f in flags]


def neutral(flags):
    for f in flags:
        low = f["text"].lower()
        assert not any(word in low.split() for word in FORBIDDEN_WORDS), f["text"]


# ------------------------------------------------------------------ flags


def test_joint_premise_challenged_flags_the_step(w):
    i1, prem = step(w, "I1", w["P5"], [("A", "joint", [w["P1"], w["P2"]])], argument=w["ours"], proponent=w["lee"])
    c = challenge(w, i1, "contrary_premise", premise=prem[w["P2"]], proponent=w["northgate"])
    flags = flags_for(w["x1"])[i1.id]
    assert codes(flags) == ["required_premise_challenged"]
    text = flags[0]["text"]
    assert "P2" in text and "Northgate" in text and "contrary premise" in text and "Review I1" in text
    assert f"challenge:{c.id}" in flags[0]["refs"] and f"prop:{w['P2'].id}" in flags[0]["refs"]
    neutral(flags)

    out = proof(w, "inference=I1")
    n = node(out, f"inference:{i1.id}")
    assert codes(n["flags"]) == ["required_premise_challenged"]
    assert n["side"] == "ours" and n["proponent"] == "Pat Lee" and n["sublabel"] == "I1 · Pat Lee"
    e = edge(out, f"chal:{c.id}")
    assert e["kind"] == "CHALLENGES_PREMISE" and e["target"] == f"prop:{w['P2'].id}" and e["role"] == "contrary_premise"
    p_edge = edge(out, f"premise:{prem[w['P1']].id}")
    assert p_edge["kind"] == "PREMISE" and p_edge["group"]["kind"] == "joint" and p_edge["group"]["label"] == "A"
    assert out["groups"] == [{"id": p_edge["group"]["id"], "inference": f"inference:{i1.id}", "label": "A",
                              "kind": "joint", "kind_label": "Jointly required",
                              "premises": [f"prop:{w['P1'].id}", f"prop:{w['P2'].id}"]}]
    # Nothing about the claim or any evidence changed.
    assert ClaimIssue.objects.get(id=w["a1"].id).status == w["a1"].status
    assert InferenceStep.objects.get(id=i1.id).review_status == "proposed"


def test_alternatives_flag_only_when_every_alternative_is_challenged(w):
    i1, prem = step(w, "I1", w["P5"], [("A", "joint", [w["P1"]]), ("B", "alternative", [w["P3"], w["P4"]])])
    challenge(w, i1, "contrary_premise", premise=prem[w["P3"]], proponent=w["northgate"])
    assert flags_for(w["x1"])[i1.id] == []
    challenge(w, i1, "credibility", premise=prem[w["P4"]], proponent=w["northgate"])
    flags = flags_for(w["x1"])[i1.id]
    assert codes(flags) == ["all_alternatives_challenged"]
    assert "group B" in flags[0]["text"] and "P3, P4" in flags[0]["text"]
    neutral(flags)


def test_context_premise_never_flags(w):
    i1, prem = step(w, "I1", w["P5"], [("A", "joint", [w["P1"]]), ("C", "context", [w["P4"]])])
    challenge(w, i1, "contrary_premise", premise=prem[w["P4"]], proponent=w["northgate"])
    assert flags_for(w["x1"])[i1.id] == []
    # A step used only as context does not pass its prompts on either.
    challenge(w, i1, "undercutting", proponent=w["northgate"])
    i2, _ = step(w, "I2", w["l2"], [("A", "joint", [w["P6"]]), ("C", "context", [i1])])
    assert flags_for(w["x1"])[i2.id] == []


def test_dependent_reasoning_is_flagged_through_chains(w):
    i1, prem = step(w, "I1", w["P5"], [("A", "joint", [w["P1"], w["P2"]])])
    i3, _ = step(w, "I3", w["l1"], [("A", "joint", [i1])])
    i4, _ = step(w, "I4", w["a1"], [("A", "joint", [i3, w["P6"]])])
    flags = flags_for(w["x1"])
    assert flags[i3.id] == [] and flags[i4.id] == []
    challenge(w, i1, "contrary_premise", premise=prem[w["P2"]], proponent=w["northgate"])
    flags = flags_for(w["x1"])
    assert codes(flags[i3.id]) == ["relies_on_flagged_step"] and "I1" in flags[i3.id][0]["text"]
    assert codes(flags[i4.id]) == ["relies_on_flagged_step"] and "I3" in flags[i4.id][0]["text"]
    neutral(flags[i3.id] + flags[i4.id])


def test_rejected_challenge_is_shown_but_raises_no_prompt(w):
    i1, prem = step(w, "I1", w["P5"], [("A", "joint", [w["P1"], w["P2"]])])
    c = challenge(w, i1, "contrary_premise", premise=prem[w["P2"]], proponent=w["northgate"])
    c.review_status = "rejected"
    c.save()
    assert flags_for(w["x1"])[i1.id] == []
    assert node(proof(w, "inference=I1"), f"challenge:{c.id}")["review_status"] == "rejected"


def test_undercut_and_rebuttal(w):
    i1, _ = step(w, "I1", w["P5"], [("A", "joint", [w["P1"]])])
    under = challenge(w, i1, "undercutting", by_argument=w["theirs"])
    cause = challenge(w, i1, "competing_cause", by_proposition=w["P6"], proponent=w["northgate"])
    rebut = challenge(w, i1, "rebuttal", by_use=w["use_open"])
    flags = flags_for(w["x1"])[i1.id]
    assert codes(flags) == ["undercut", "conclusion_rebutted"]
    assert "Northgate (undercutting)" in flags[0]["text"] and "competing cause" in flags[0]["text"]
    assert "P5" in flags[1]["text"] and "EV-OPEN p. 5" in flags[1]["text"]
    neutral(flags)

    out = proof(w, "inference=I1")
    assert edge(out, f"chal:{under.id}")["kind"] == "UNDERCUTS"
    assert edge(out, f"chal:{under.id}")["target"] == f"inference:{i1.id}"
    assert edge(out, f"chal:{cause.id}")["kind"] == "UNDERCUTS"
    assert edge(out, f"chal:{cause.id}")["label"] == "Competing cause"
    assert edge(out, f"chal:{rebut.id}")["kind"] == "REBUTS"
    assert edge(out, f"chal:{rebut.id}")["target"] == f"prop:{w['P5'].id}"
    by = edge(out, f"by:{under.id}")
    assert by["kind"] == "RAISES" and by["source"] == f"argument:{w['theirs'].id}"
    assert node(out, f"argument:{w['theirs'].id}")["side"] == "opposing"
    assert node(out, f"challenge:{under.id}")["side"] == "opposing"
    assert edge(out, f"by:{rebut.id}")["source"] == f"use:{w['use_open'].id}"
    use = node(out, f"use:{w['use_open'].id}")
    assert use["source"] == {"label": "EV-OPEN", "version": 1, "page": 5, "anchor": w["open_anchor"].id}
    assert use["href"] == f"/c/X1/read/EV-OPEN?v=1&page=5&anchor={w['open_anchor'].id}"
    # The use of P1 is drawn into the proposition it bears on.
    assert edge(out, f"support:{w['use_open'].id}")["kind"] == "SUPPORTS"


def test_cycle_is_listed_and_flagged_and_both_edges_kept(w):
    i1, _ = step(w, "I1", w["P5"], [("A", "joint", [w["P1"]])])
    i2, _ = step(w, "I2", w["P6"], [("A", "joint", [i1])])
    back = add_premise(i1, i2, label="B")
    forward = InferencePremise.objects.get(group__inference=i2, inference=i1)
    flags = flags_for(w["x1"])
    assert "in_cycle" in codes(flags[i1.id]) and "in_cycle" in codes(flags[i2.id])
    assert "dependency loop" in next(f for f in flags[i1.id] if f["code"] == "in_cycle")["text"]
    # A loop alone does not make the members "rely on a flagged step".
    assert "relies_on_flagged_step" not in codes(flags[i1.id])

    out = proof(w, "inference=I1")
    assert out["cycles"] == [[f"inference:{i1.id}", f"inference:{i2.id}"]]
    assert edge(out, f"premise:{back.id}")["source"] == f"inference:{i2.id}"
    assert edge(out, f"premise:{forward.id}")["source"] == f"inference:{i1.id}"


# ------------------------------------------------------------------ visibility


def test_restricted_premise_hides_the_step_and_everything_derived(w):
    i1, prem = step(w, "I1", w["P5"], [("A", "joint", [w["P1"], w["P2"]])], argument=w["ours"])
    hidden, _ = step(w, "I5", w["l1"], [("A", "joint", [w["use_seal"]])], argument=w["ours"])
    dependent, _ = step(w, "I6", w["l1"], [("A", "joint", [hidden, w["P6"]])])
    # A loop through the hidden step must not be listed either.
    add_premise(hidden, dependent, label="B")
    # Challenges that rest on hidden material: by a sealed use, citing a sealed anchor, targeting a hidden step.
    by_sealed = challenge(w, i1, "contrary_premise", premise=prem[w["P2"]], by_use=w["use_seal"])
    cites_sealed = challenge(w, i1, "undercutting", proponent=w["northgate"])
    ReasoningSource.objects.create(challenge=cites_sealed, anchor=w["seal_anchor"], created_by=w["user"])
    on_hidden = challenge(w, hidden, "rebuttal", proponent=w["northgate"])
    # A step citing a sealed passage is hidden too.
    cited, _ = step(w, "I7", w["l2"], [("A", "joint", [w["P6"]])])
    ReasoningSource.objects.create(inference=cited, anchor=w["seal_anchor"], created_by=w["user"])
    # A step challenged by a hidden step: that challenge is hidden.
    by_hidden_step = challenge(w, i1, "rebuttal", by_inference=hidden)

    flags = flags_for(w["x1"])
    assert set(flags) == {i1.id}
    assert flags[i1.id] == []  # none of the hidden challenges raises a prompt

    for query in ("claim=A1", f"argument={w['ours'].id}", f"element={w['l1'].id}", "inference=I1"):
        out = proof(w, query)
        text = json.dumps(out)
        for secret in ("I5", "I6", "I7", "EV-SEAL", "Sealed reading", f"use:{w['use_seal'].id}",
                       f"challenge:{by_sealed.id}", f"challenge:{cites_sealed.id}", f"challenge:{on_hidden.id}",
                       f"challenge:{by_hidden_step.id}", f"inference:{hidden.id}", f"inference:{dependent.id}"):
            assert secret not in text, (query, secret)
        assert out["cycles"] == [] and out["truncated"] is False
    for local in ("I5", "I6", "I7"):
        assert proof(w, f"inference={local}", status=404) == GENERIC

    matrix = w["client"].get("/api/proceedings/X1/analysis/issue-matrix").json()
    assert "I5" not in json.dumps(matrix) and "I6" not in json.dumps(matrix) and "I7" not in json.dumps(matrix)


def test_other_proceedings_ids_answer_generic_404(w):
    step(w, "I9", w["b1"], [("A", "joint", [])], proceeding=w["x2"])
    assert proof(w, f"argument={w['other_arg'].id}", status=404) == GENERIC
    assert proof(w, f"element={w['l_other'].id}", status=404) == GENERIC
    assert proof(w, "claim=B1", status=404) == GENERIC
    assert proof(w, "inference=I9", status=404) == GENERIC
    assert proof(w, "argument=999999", status=404) == GENERIC
    assert proof(w, "argument=abc", status=404) == GENERIC
    assert proof(w, "claim=A1", status=404, code="NOPE") == GENERIC
    # Shape errors are 400, never a hint about records.
    assert proof(w, "claim=A1&inference=I1", status=400)["code"] == "invalid"
    assert proof(w, "", status=400)["code"] == "invalid"
    assert proof(w, "claim=A1&depth=9", status=400)["code"] == "invalid"
    assert proof(w, "claim=A1&challenges=maybe", status=400)["code"] == "invalid"


# ------------------------------------------------------------------ scopes, depth, challenges


def test_scopes(w):
    i1, _ = step(w, "I1", w["P5"], [("A", "joint", [w["P1"]])], argument=w["ours"])  # P5 relates to L1
    i2, _ = step(w, "I2", w["l2"], [("A", "joint", [w["P2"]])], argument=w["theirs"])
    i3, _ = step(w, "I3", w["a1"], [("A", "joint", [w["P3"]])])
    auth = Authority.objects.create(style_of_cause="Synthetic v. Example", created_by=w["user"])
    pin = AuthorityPinpoint.objects.create(authority=auth, start="12", proposition="Causation test",
                                           created_by=w["user"])
    pu = PinpointUse.objects.create(proceeding=w["x1"], pinpoint=pin, inference=i1, claim=w["a1"], role="supporting",
                                    created_by=w["user"])

    def steps_in(out):
        return {n["record"]["local_id"] for n in out["nodes"] if n["kind"] == "inference"}

    out = proof(w, f"argument={w['ours'].id}")
    assert steps_in(out) == {"I1"}
    assert out["scope"] == {"kind": "argument", "id": w["ours"].id, "local_id": None, "label": "Suspension caused loss",
                            "claim": {"local_id": "A1", "title": "Wrongful suspension of access"}}
    assert edge(out, f"inarg:{i1.id}")["target"] == f"argument:{w['ours'].id}"
    # Conclusion up to element and claim.
    assert edge(out, f"concl:{i1.id}")["target"] == f"prop:{w['P5'].id}"
    ep = next(e for e in out["edges"] if e["kind"] == "RELATES_TO_ISSUE")
    assert ep["source"] == f"prop:{w['P5'].id}" and ep["target"] == f"element:{w['l1'].id}"
    assert edge(out, f"partof:{w['l1'].id}")["target"] == f"claim:{w['a1'].id}"
    gov = edge(out, f"gov:{pu.id}")
    assert gov["source"] == f"pin:{pu.id}" and gov["target"] == f"inference:{i1.id}" and gov["role"] == "supporting"
    assert node(out, f"pin:{pu.id}")["href"] == f"/c/X1/authorities?id={auth.id}"
    assert node(out, f"claim:{w['a1'].id}")["href"] == "/c/X1/claims/A1"
    assert node(out, f"element:{w['l1'].id}")["href"] == f"/c/X1/analysis/matrix?claim=A1&element={w['l1'].id}"
    assert node(out, f"prop:{w['P5'].id}")["href"] == "/c/X1/analysis/matrix?claim=A1&proposition=P5"
    assert node(out, f"argument:{w['ours'].id}")["href"] == "/c/X1/claims/A1?tab=arguments"
    assert node(out, f"inference:{i1.id}")["href"] == "/c/X1/analysis/proof?inference=I1"

    assert steps_in(proof(w, "claim=A1")) == {"I1", "I2", "I3"}
    assert steps_in(proof(w, f"element={w['l1'].id}")) == {"I1"}
    assert steps_in(proof(w, f"element={w['l2'].id}")) == {"I2"}
    out = proof(w, "inference=I3")
    assert steps_in(out) == {"I3"} and out["scope"]["local_id"] == "I3" and out["scope"]["claim"]["local_id"] == "A1"
    assert out["limits"] == {"nodes": 300, "edges": 800, "depth": 6}
    # Inference scope also shows the steps that rely on it.
    i4, _ = step(w, "I4", w["l2"], [("A", "joint", [i3])])
    assert steps_in(proof(w, "inference=I3")) == {"I3", "I4"}


def test_depth_follows_premise_chains(w):
    i1, _ = step(w, "I1", w["P5"], [("A", "joint", [w["P1"]])])
    i2, _ = step(w, "I2", w["P6"], [("A", "joint", [i1])])
    i3, _ = step(w, "I3", w["l2"], [("A", "joint", [i2])])

    def steps_in(out):
        return {n["record"]["local_id"]: n["detail"]["collapsed"] for n in out["nodes"] if n["kind"] == "inference"}

    assert steps_in(proof(w, "inference=I3&depth=0")) == {"I3": False, "I2": True}
    assert steps_in(proof(w, "inference=I3&depth=1")) == {"I3": False, "I2": False, "I1": True}
    out = proof(w, "inference=I3")  # default depth 3
    assert steps_in(out) == {"I3": False, "I2": False, "I1": False}
    assert f"prop:{w['P1'].id}" in {n["id"] for n in out["nodes"]}


def test_challenges_can_be_hidden(w):
    i1, prem = step(w, "I1", w["P5"], [("A", "joint", [w["P1"], w["P2"]])])
    c = challenge(w, i1, "contrary_premise", premise=prem[w["P2"]], by_argument=w["theirs"])
    out = proof(w, "inference=I1&challenges=0")
    assert not any(n["kind"] == "challenge" for n in out["nodes"])
    assert not any(e["kind"] in ("RAISES", "CHALLENGES_PREMISE", "REBUTS", "UNDERCUTS") for e in out["edges"])
    assert f"argument:{w['theirs'].id}" not in {n["id"] for n in out["nodes"]}
    flag = node(out, f"inference:{i1.id}")["flags"][0]
    assert flag["code"] == "required_premise_challenged" and f"challenge:{c.id}" not in flag["refs"]
    assert f"challenge:{c.id}" in {n["id"] for n in proof(w, "inference=I1")["nodes"]}


def test_caps_truncate_visible_rows_only(w):
    from .services import proof as proof_services

    i1, _ = step(w, "I1", w["P5"], [("A", "joint", [w["P1"], w["P2"], w["P3"], w["P4"]])])
    out = proof_services.build(w["x1"], "inference", "I1", max_nodes=3)
    assert out["truncated"] is True and len(out["nodes"]) == 3
    full = proof_services.build(w["x1"], "inference", "I1")
    assert full["truncated"] is False


def test_queries_are_bounded(w):
    from .services import proof as proof_services

    def count():
        with CaptureQueriesContext(connection) as ctx:
            proof_services.build(w["x1"], "claim", "A1")
        return len(ctx.captured_queries)

    i1, prem = step(w, "I1", w["P5"], [("A", "joint", [w["P1"], w["use_open"]])], argument=w["ours"])
    challenge(w, i1, "contrary_premise", premise=prem[w["P1"]], by_argument=w["theirs"])
    base = count()
    for n in range(2, 8):
        s, p = step(w, f"I{n}", w["l1"], [("A", "joint", [w["P2"], i1]), ("B", "alternative", [w["P6"], w["use_open"]])],
                    argument=w["theirs"], proponent=w["northgate"])
        challenge(w, s, "rebuttal", by_argument=w["ours"], proponent=w["lee"])
        ReasoningSource.objects.create(inference=s, evidence_use=w["use_open"], created_by=w["user"])
    assert count() == base


# ------------------------------------------------------------------ saved proof views


def test_proof_view_positions_only_for_nodes_in_the_response(w):
    i1, _ = step(w, "I1", w["P5"], [("A", "joint", [w["P1"]])])
    hidden, _ = step(w, "I5", w["l1"], [("A", "joint", [w["use_seal"]])])
    view = graph_views.create_view(user=w["user"], proceeding=w["x1"], data={
        "name": "I1 map", "config": {"scope": {"kind": "inference", "id": "I1"}, "depth": 2}})
    assert view.kind == "proof"
    assert view.config == {"scope": {"kind": "inference", "id": "I1"}, "challenges": True, "depth": 2,
                           "direction": "DOWN"}
    graph_views.replace_positions(view=view, positions=[
        {"node_id": f"inference:{i1.id}", "x": 10, "y": 20},
        {"node_id": f"inference:{hidden.id}", "x": 1, "y": 2},
        {"node_id": f"prop:{w['P6'].id}", "x": 3, "y": 4, "pinned": False},
    ])
    out = proof(w, f"view={view.id}")
    assert out["scope"]["local_id"] == "I1"
    assert out["positions"] == {f"inference:{i1.id}": {"x": 10.0, "y": 20.0, "pinned": True}}
    # The query overrides the stored scope; positions still only for returned nodes.
    out = proof(w, f"view={view.id}&claim=A1")
    assert out["scope"]["kind"] == "claim" and f"inference:{hidden.id}" not in out["positions"]
    # Another user's view, a relationship view, or a missing view all look missing.
    other = get_user_model().objects.create_user("other", password=PASSWORD)
    theirs = GraphView.objects.create(owner=other, proceeding=w["x1"], name="x", kind="proof",
                                      config=view.config)
    rel = graph_views.create_view(user=w["user"], proceeding=w["x1"], data={"name": "Rel", "config": {}})
    assert rel.kind == "relationship"
    for vid in (theirs.id, rel.id, 999999):
        assert proof(w, f"view={vid}", status=404) == GENERIC
    # Nothing in the evidence or reasoning changed by saving positions.
    assert InferenceStep.objects.get(id=i1.id).revision == 1


def test_graph_views_kind_validation_and_filter(w):
    x1 = w["x1"]
    ok = graph_views.clean_config(x1, {"scope": {"kind": "element", "id": "12"}, "challenges": False,
                                       "direction": "RIGHT"}, "proof")
    assert ok == {"scope": {"kind": "element", "id": 12}, "challenges": False, "depth": 3, "direction": "RIGHT"}
    for bad in (None, {}, {"scope": {"kind": "event", "id": 1}}, {"scope": {"kind": "claim", "id": ""}},
                {"scope": {"kind": "argument", "id": "x"}}, {"scope": {"kind": "claim", "id": "A1"}, "depth": 7},
                {"scope": {"kind": "claim", "id": "A1"}, "direction": "UP"},
                {"scope": {"kind": "claim", "id": "A1"}, "roots": []},
                {"scope": {"kind": "claim", "id": "A1"}, "challenges": "yes"}):
        with pytest.raises(AnalysisError):
            graph_views.clean_config(x1, bad, "proof")
    # Relationship views are unchanged (default kind) and still refuse proof keys.
    assert graph_views.clean_config(x1, None)["depth"] == 1
    with pytest.raises(AnalysisError):
        graph_views.clean_config(x1, {"scope": {"kind": "claim", "id": "A1"}})
    with pytest.raises(AnalysisError):
        graph_views.create_view(user=w["user"], proceeding=x1, data={"name": "x", "kind": "pie", "config": {}})

    proof_view = graph_views.create_view(user=w["user"], proceeding=x1, data={
        "name": "B", "kind": "proof", "config": {"scope": {"kind": "claim", "id": "A1"}}})
    rel_view = graph_views.create_view(user=w["user"], proceeding=x1, data={"name": "A", "config": {"roots": []}})
    assert [v["name"] for v in graph_views.list_views(w["user"], x1)] == ["A", "B"]
    assert [v["kind"] for v in graph_views.list_views(w["user"], x1, "proof")] == ["proof"]
    assert [v["id"] for v in graph_views.list_views(w["user"], x1, "relationship")] == [rel_view.id]
    with pytest.raises(AnalysisError):
        graph_views.list_views(w["user"], x1, "bogus")
    # Proof node ids are accepted for proof views only.
    graph_views.replace_positions(view=proof_view, positions=[{"node_id": "inference:3", "x": 1, "y": 1},
                                                             {"node_id": "challenge:4", "x": 1, "y": 1}])
    assert set(GraphLayoutPosition.objects.filter(view=proof_view).values_list("node_id", flat=True)) == {
        "inference:3", "challenge:4"}
    with pytest.raises(AnalysisError):
        graph_views.replace_positions(view=rel_view, positions=[{"node_id": "inference:3", "x": 1, "y": 1}])
    # Updating keeps the kind and validates against it.
    updated = graph_views.update_view(view=proof_view, data={"revision": 1, "config": {
        "scope": {"kind": "inference", "id": "I1"}}})
    assert updated.kind == "proof" and updated.config["scope"] == {"kind": "inference", "id": "I1"}
    assert graph_views.view_payload(updated)["kind"] == "proof"
    # API listing and payloads carry the kind.
    listed = w["client"].get("/api/proceedings/X1/analysis/graph-views").json()
    assert {v["kind"] for v in listed} == {"proof", "relationship"}


# ------------------------------------------------------------------ matrix link


def test_matrix_lists_reasoning_steps_per_element_and_claim(w):
    i1, prem = step(w, "I1", w["l1"], [("A", "joint", [w["P1"], w["P2"]])])
    step(w, "I2", w["a1"], [("A", "joint", [w["P3"]])])
    step(w, "I3", w["l1"], [("A", "joint", [w["use_seal"]])])  # hidden: rests on a sealed use
    challenge(w, i1, "contrary_premise", premise=prem[w["P2"]], proponent=w["northgate"])
    auth = Authority.objects.create(style_of_cause="Synthetic v. Example", created_by=w["user"])
    pin = AuthorityPinpoint.objects.create(authority=auth, start="3", proposition="x", created_by=w["user"])
    PinpointUse.objects.create(proceeding=w["x1"], pinpoint=pin, inference=i1, claim=w["a1"], created_by=w["user"])

    out = w["client"].get("/api/proceedings/X1/analysis/issue-matrix?claim=A1").json()
    claim = out["claims"][0]
    assert [s["local_id"] for s in claim["inferences"]] == ["I2"]
    l1 = next(e for e in claim["elements"] if e["id"] == w["l1"].id)
    assert [s["local_id"] for s in l1["inferences"]] == ["I1"]
    row = l1["inferences"][0]
    assert row["reasoning"] == "Reasoning of I1" and row["review_status"] == "proposed"
    assert codes(row["flags"]) == ["required_premise_challenged"]
    assert next(e for e in claim["elements"] if e["id"] == w["l2"].id)["inferences"] == []
    # A pinpoint on a reasoning step stays with the step, not in the claim's own authority list.
    assert claim["authorities"] == []
