"""Writes: reasoning steps, grouped premises, challenges.

Small synthetic world built here (no seed data):

- X1, X2: two proceedings. Lee (ours) and Northgate (opposing) in X1; Rivera in X2.
- X1 allegation A1 with element L1; propositions P1–P5 in X1; X2 allegation B1, element, proposition P1.
- EV-S1 (p. 5) is permitted in X1 and X2; EV-R (p. 5) in X1 only (its grant is revoked in one test);
  EV-X in X2 only.
- X1 uses: ``use1`` EV-S1 → P1 supports, ``use2`` EV-R → P2 contradicts. X2 use: EV-X → B1.
- X1 arguments: ours (Lee) and opposing (Northgate). One authority pinpoint.
"""

import hashlib

import pytest
from django.contrib.auth import get_user_model
from django.forms.models import model_to_dict
from rest_framework.test import APIClient

from caseorg_legal.arguments.models import Argument, EvidenceUse
from caseorg_legal.authorities.models import Authority, AuthorityPinpoint, PinpointUse
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant

from .models import (
    FactualProposition,
    InferenceChallenge,
    InferencePremise,
    InferenceStep,
    LegalElement,
    ReasoningSource,
)

PASSWORD = "a-long-test-password"
GENERIC = "No such record in this proceeding."
BASE = "/api/proceedings/{code}/analysis"


def _source(user, label: str, grants: list[Proceeding]):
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
                                   quote=f"Passage of {label}", created_by=user)
    return item, acq, anchor


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("reasoner", password=PASSWORD)
    x1, x2 = (
        Proceeding.objects.create(code=f"X{i}", court_file_number=f"S-X{i}", court="Test", title=f"Test case {i}",
                                  is_synthetic=True)
        for i in (1, 2)
    )
    lee = ProceedingParty.objects.create(proceeding=x1, party=Party.objects.create(name="Pat Lee", kind="person"),
                                         role="plaintiff", side="ours")
    northgate = ProceedingParty.objects.create(
        proceeding=x1, party=Party.objects.create(name="Northgate Construction Ltd", kind="organization",
                                                  short_name="Northgate"),
        role="defendant", side="opposing")
    rivera = ProceedingParty.objects.create(proceeding=x2, party=Party.objects.create(name="Sam Rivera", kind="person"),
                                            role="plaintiff", side="ours")
    a1 = ClaimIssue.objects.create(proceeding=x1, local_id="A1", title="Wrongful stop-work instruction", advanced_by=lee)
    l1 = LegalElement.objects.create(claim=a1, label="Causation", created_by=user)
    b1 = ClaimIssue.objects.create(proceeding=x2, local_id="B1", title="Unpaid invoice", advanced_by=rivera)
    lx2 = LegalElement.objects.create(claim=b1, label="Breach", created_by=user)
    texts = ["Site access was suspended on March 12.", "Crane orders were cancelled on March 18.",
             "The supplier was told to stop work.", "The project had a busy schedule.",
             "The suspension contributed to the loss."]
    props = {f"P{i}": FactualProposition.objects.create(proceeding=x1, local_id=f"P{i}", text=t, created_by=user)
             for i, t in enumerate(texts, 1)}
    qx2 = FactualProposition.objects.create(proceeding=x2, local_id="P1", text="Invoice unpaid.", created_by=user)
    s_item, s_acq, s_anchor = _source(user, "EV-S1", [x1, x2])
    r_item, r_acq, r_anchor = _source(user, "EV-R", [x1])
    x_item, x_acq, x_anchor = _source(user, "EV-X", [x2])
    use1 = EvidenceUse.objects.create(proceeding=x1, proposition=props["P1"], evidence_item=s_item, acquisition=s_acq,
                                      anchor=s_anchor, direction="supports", explanation="Notice of suspension",
                                      author=user)
    use2 = EvidenceUse.objects.create(proceeding=x1, proposition=props["P2"], evidence_item=r_item, acquisition=r_acq,
                                      anchor=r_anchor, direction="contradicts", explanation="Order log", author=user)
    use_x2 = EvidenceUse.objects.create(proceeding=x2, claim=b1, evidence_item=x_item, acquisition=x_acq,
                                        anchor=x_anchor, direction="supports", author=user)
    ours = Argument.objects.create(proceeding=x1, claim=a1, side="ours", party=lee, title="Suspension caused loss",
                                   author=user)
    theirs = Argument.objects.create(proceeding=x1, claim=a1, side="opposing", party=northgate,
                                     title="Inventory shortage explains the loss", author=user)
    arg_x2 = Argument.objects.create(proceeding=x2, claim=b1, side="ours", party=rivera, title="X2 argument",
                                     author=user)
    authority = Authority.objects.create(style_of_cause="Synthetic v. Example", neutral_citation="2001 BCSC 1",
                                         is_synthetic=True, created_by=user)
    pin = AuthorityPinpoint.objects.create(authority=authority, start="12", proposition="Causation test",
                                           created_by=user)
    client = APIClient()
    assert client.login(username="reasoner", password=PASSWORD)
    return {
        "user": user, "client": client, "x1": x1, "x2": x2, "lee": lee, "northgate": northgate, "rivera": rivera,
        "a1": a1, "l1": l1, "b1": b1, "lx2": lx2, "qx2": qx2, **props, "s_anchor": s_anchor, "r_anchor": r_anchor,
        "x_anchor": x_anchor, "r_acq": r_acq, "use1": use1, "use2": use2, "use_x2": use_x2, "ours": ours,
        "theirs": theirs, "arg_x2": arg_x2, "pin": pin,
    }


def call(client, method, url, body=None, status=None):
    resp = getattr(client, method)(url, body, format="json") if body is not None else getattr(client, method)(url)
    if status is not None:
        assert resp.status_code == status, (resp.status_code, resp.content)
    return resp


def step_body(w, **over):
    body = {
        "conclusion": {"kind": "element", "id": w["l1"].id},
        "argument_id": w["ours"].id,
        "reasoning": "Access was suspended and orders were cancelled; together these contributed to the loss.",
        "proponent_id": w["lee"].id,
        "groups": [
            {"label": "A", "kind": "joint", "premises": [{"kind": "prop", "id": w["P1"].id},
                                                         {"kind": "prop", "id": "P2", "note": "Per order log"}]},
            {"label": "B", "kind": "alternative", "premises": [{"kind": "use", "id": w["use1"].id},
                                                               {"kind": "prop", "id": w["P3"].id}]},
            {"label": "C", "kind": "context", "premises": [{"kind": "prop", "id": w["P4"].id}]},
        ],
        "sources": [{"evidence_use_id": w["use1"].id, "direction": "supports", "explanation": "Notice"},
                    {"anchor_id": w["s_anchor"].id, "direction": "qualifies"}],
    }
    body.update(over)
    return body


def create_step(w, code="X1", status=201, **over):
    return call(w["client"], "post", f"{BASE.format(code=code)}/inferences", step_body(w, **over), status).json()


def simple_step(w, conclusion, premises, **over):
    return create_step(w, conclusion=conclusion, groups=[{"label": "A", "kind": "joint", "premises": premises}],
                       sources=[], **over)


def premise_id(step, label):
    return next(p["id"] for g in step["groups"] for p in g["premises"] if p["label"].startswith(label))


def snapshot(w):
    return {
        "uses": [model_to_dict(u) for u in EvidenceUse.objects.order_by("id")],
        "anchors": [model_to_dict(a) for a in Anchor.objects.order_by("id")],
        "props": [model_to_dict(p) for p in FactualProposition.objects.order_by("id")],
        "elements": [model_to_dict(e) for e in LegalElement.objects.order_by("id")],
        "claims": [model_to_dict(c) for c in ClaimIssue.objects.order_by("id")],
        "arguments": [model_to_dict(a) for a in Argument.objects.order_by("id")],
    }


# ------------------------------------------------------------------ create and read


def test_source_backed_step_with_joint_and_alternative_groups(w):
    step = create_step(w)
    assert step["local_id"] == "I1" and step["revision"] == 1 and step["review_status"] == "proposed"
    assert step["argument"] == {"id": w["ours"].id, "title": "Suspension caused loss", "side": "ours"}
    assert step["conclusion"] == {"kind": "element", "id": w["l1"].id, "local_id": None, "label": "Causation",
                                  "claim": "A1"}
    assert step["proponent"]["id"] == w["lee"].id and step["proponent"]["name"] == "Pat Lee"
    assert [(g["label"], g["kind"], g["kind_label"]) for g in step["groups"]] == [
        ("A", "joint", "Jointly required"), ("B", "alternative", "Alternatives (any one)"), ("C", "context", "Context")]
    a, b, _ = step["groups"]
    assert [p["label"] for p in a["premises"]] == ["P1 · Site access was suspended on March 12.",
                                                   "P2 · Crane orders were cancelled on March 18."]
    assert a["premises"][1]["note"] == "Per order log" and a["premises"][1]["ref_id"] == w["P2"].id
    assert [(p["kind"], p["label"]) for p in b["premises"]] == [
        ("use", "EV-S1 p. 5 · supports"), ("prop", "P3 · The supplier was told to stop work.")]
    assert [(s["direction"], s["label"], s["evidence_use_id"], s["anchor_id"], s["page_start"]) for s in step["sources"]] == [
        ("supports", "EV-S1 p. 5 · supports", w["use1"].id, None, 5),
        ("qualifies", "EV-S1 p. 5", None, w["s_anchor"].id, 5)]
    assert step["sources"][1]["source"] == {"label": "EV-S1", "version": 1, "page": 5, "anchor": w["s_anchor"].id}
    assert step["pinpoints"] == [] and step["challenges"] == [] and isinstance(step["flags"], list)
    url = f"{BASE.format(code='X1')}/inferences"
    got = call(w["client"], "get", f"{url}/I1", status=200).json()
    assert got == step
    for query in (f"element={w['l1'].id}", "claim=A1", f"argument={w['ours'].id}", "proposition=P1",
                  f"proposition={w['P4'].id}"):
        assert [s["local_id"] for s in call(w["client"], "get", f"{url}?{query}", status=200).json()] == ["I1"], query
    assert call(w["client"], "get", f"{url}?proposition=P5", status=200).json() == []
    # The other proceeding sees nothing.
    assert call(w["client"], "get", BASE.format(code="X2") + "/inferences", status=200).json() == []
    assert call(w["client"], "get", BASE.format(code="X2") + "/inferences/I1", status=404).json()["detail"] == GENERIC


def test_second_step_to_same_conclusion_is_a_separate_line(w):
    first = create_step(w)
    second = create_step(w, reasoning="Northgate's own log shows the stoppage.", argument_id=None, proponent_id=None,
                         groups=[{"label": "A", "kind": "joint", "premises": [{"kind": "prop", "id": w["P3"].id}]}],
                         sources=[])
    assert second["local_id"] == "I2" and second["argument"] is None and second["proponent"] is None
    assert second["conclusion"]["id"] == first["conclusion"]["id"]
    listed = call(w["client"], "get", f"{BASE.format(code='X1')}/inferences?element={w['l1'].id}", status=200).json()
    assert [s["local_id"] for s in listed] == ["I1", "I2"]
    # I1 is untouched: I2 is not an extra premise of I1.
    again = call(w["client"], "get", f"{BASE.format(code='X1')}/inferences/I1", status=200).json()
    assert again == first


def test_chain_step_as_premise_and_conclusion_kinds(w):
    create_step(w)
    chained = simple_step(w, {"kind": "claim", "id": "A1"}, [{"kind": "inference", "id": "I1"},
                                                              {"kind": "prop", "id": w["P5"].id}])
    assert chained["conclusion"]["kind"] == "claim" and chained["conclusion"]["local_id"] == "A1"
    assert chained["conclusion"]["label"] == "A1 · Wrongful stop-work instruction"
    prem = chained["groups"][0]["premises"][0]
    assert prem["kind"] == "inference" and prem["label"].startswith("I1 · Access was suspended")
    prop_concl = simple_step(w, {"kind": "prop", "id": "P5"}, [{"kind": "inference", "id": chained["id"]}])
    assert prop_concl["conclusion"]["label"].startswith("P5 · The suspension")
    # A cycle across steps is allowed (flagged at read time, never refused).
    i1 = InferenceStep.objects.get(proceeding=w["x1"], local_id="I1")
    group_a = i1.groups.get(label="A")
    resp = call(w["client"], "post", f"{BASE.format(code='X1')}/premise-groups/{group_a.id}/premises",
                {"kind": "inference", "id": "I3"}, 201).json()
    assert resp["revision"] == 2 and any(p["kind"] == "inference" for p in resp["groups"][0]["premises"])
    # Deleting a step another step relies on is refused, naming it.
    resp = call(w["client"], "delete", f"{BASE.format(code='X1')}/inferences/I1", status=409).json()
    assert "I2" in resp["detail"] and resp["code"] == "has_dependents"


# ------------------------------------------------------------------ challenges


def test_challenges_leave_target_and_evidence_unchanged(w):
    client = w["client"]
    step = create_step(w)
    reviewed = call(client, "patch", f"{BASE.format(code='X1')}/inferences/I1",
                    {"revision": 1, "review_status": "reviewed"}, 200).json()
    assert reviewed["review_status"] == "reviewed" and reviewed["revision"] == 2
    before = snapshot(w)
    p2 = premise_id(step, "P2")
    contrary = call(client, "post", f"{BASE.format(code='X1')}/challenges", {
        "target": "I1", "target_premise_id": p2, "kind": "contrary_premise",
        "by": {"kind": "argument", "id": w["theirs"].id}, "proponent_id": w["northgate"].id,
        "reasoning": "The order log shows the orders were rescheduled, not cancelled.",
        "sources": [{"evidence_use_id": w["use2"].id, "direction": "challenges"}],
    }, 201).json()
    assert contrary["kind"] == "contrary_premise" and contrary["kind_label"] == "Contrary premise"
    assert contrary["target"]["local_id"] == "I1" and contrary["target_premise"]["id"] == p2
    assert contrary["by"] == {"kind": "argument", "id": w["theirs"].id,
                              "label": "Inventory shortage explains the loss", "side": "opposing"}
    assert contrary["sources"][0]["label"] == "EV-R p. 5 · contradicts" and contrary["revision"] == 1
    undercut = call(client, "post", f"{BASE.format(code='X1')}/challenges", {
        "target": "I1", "kind": "undercutting", "by": {"kind": "prop", "id": "P4"},
        "reasoning": "A busy schedule alone would not link the suspension to the loss.",
    }, 201).json()
    assert undercut["target_premise"] is None and undercut["by"]["label"].startswith("P4 · ")
    after = call(client, "get", f"{BASE.format(code='X1')}/inferences/I1", status=200).json()
    # The target keeps its review state and revision; nothing about evidence or propositions changes.
    assert after["review_status"] == "reviewed" and after["revision"] == 2
    assert [(c["id"], c["kind"], c["target_premise"]) for c in after["challenges"]] == [
        (contrary["id"], "contrary_premise", p2), (undercut["id"], "undercutting", None)]
    assert snapshot(w) == before
    listed = call(client, "get", f"{BASE.format(code='X1')}/challenges?target=I1", status=200).json()
    assert [c["id"] for c in listed] == [contrary["id"], undercut["id"]]
    assert call(client, "get", f"{BASE.format(code='X1')}/challenges?target=I9", status=404).json()["detail"] == GENERIC
    # Challenge updates check revisions too.
    url = f"{BASE.format(code='X1')}/challenges/{undercut['id']}"
    upd = call(client, "patch", url, {"revision": 1, "review_status": "reviewed"}, 200).json()
    assert upd["revision"] == 2 and upd["review_status"] == "reviewed"
    assert call(client, "patch", url, {"revision": 1, "reasoning": "x"}, 409).json()["code"] == "stale_revision"
    src = call(client, "post", f"{url}/sources", {"anchor_id": w["s_anchor"].id, "direction": "qualifies"}, 201).json()
    assert src["revision"] == 3 and len(src["sources"]) == 1
    removed = call(client, "delete", f"{BASE.format(code='X1')}/reasoning-sources/{src['sources'][0]['id']}",
                   status=200).json()
    assert removed["id"] == undercut["id"] and removed["sources"] == [] and removed["revision"] == 4
    # A challenged premise cannot be removed silently.
    resp = call(client, "delete", f"{BASE.format(code='X1')}/premises/{p2}", status=409).json()
    assert f"#{contrary['id']}" in resp["detail"]
    group_a = step["groups"][0]["id"]
    assert call(client, "delete", f"{BASE.format(code='X1')}/premise-groups/{group_a}", status=409)
    call(client, "delete", url, status=204)
    assert not InferenceChallenge.objects.filter(id=undercut["id"]).exists()


def test_challenge_rules(w):
    client = w["client"]
    step = create_step(w)
    other = simple_step(w, {"kind": "prop", "id": "P5"}, [{"kind": "prop", "id": "P3"}])
    p1 = premise_id(step, "P1")
    url = f"{BASE.format(code='X1')}/challenges"
    base = {"target": "I1", "reasoning": "Because."}
    for kind in ("contrary_premise", "credibility"):
        assert call(client, "post", url, {**base, "kind": kind}, 400)
    for kind in ("rebuttal", "undercutting", "competing_cause"):
        assert call(client, "post", url, {**base, "kind": kind, "target_premise_id": p1}, 400)
    # A premise of another step is refused; a step cannot challenge itself.
    resp = call(client, "post", url, {**base, "kind": "credibility",
                                      "target_premise_id": other["groups"][0]["premises"][0]["id"]}, 400).json()
    assert "another reasoning step" in resp["detail"]
    assert call(client, "post", url, {**base, "kind": "rebuttal", "by": {"kind": "inference", "id": "I1"}}, 400)
    assert call(client, "post", url, {**base, "kind": "rebuttal", "reasoning": "  "}, 400)
    ok = call(client, "post", url, {**base, "kind": "competing_cause", "by": {"kind": "inference", "id": "I2"}},
              201).json()
    assert ok["by"]["local_id"] == "I2"
    # Kind change to a premise kind needs the premise.
    assert call(client, "patch", f"{url}/{ok['id']}", {"revision": 1, "kind": "credibility"}, 400)
    moved = call(client, "patch", f"{url}/{ok['id']}", {"revision": 1, "kind": "credibility",
                                                        "target_premise_id": p1}, 200).json()
    assert moved["target_premise"]["id"] == p1
    # Deleting I2 is refused while it is the challenger.
    resp = call(client, "delete", f"{BASE.format(code='X1')}/inferences/I2", status=409).json()
    assert "challenger" in resp["detail"] and f"#{ok['id']}" in resp["detail"]
    # Other proceeding's records → generic 404.
    for by in ({"kind": "argument", "id": w["arg_x2"].id}, {"kind": "prop", "id": w["qx2"].id},
               {"kind": "use", "id": w["use_x2"].id}):
        assert call(client, "post", url, {**base, "kind": "rebuttal", "by": by}, 404).json()["detail"] == GENERIC
    assert call(client, "post", url, {**base, "kind": "rebuttal", "proponent_id": w["rivera"].id}, 404)
    assert call(client, "post", BASE.format(code="X2") + "/challenges", {**base, "kind": "rebuttal"}, 404)
    assert call(client, "get", BASE.format(code="X2") + f"/challenges/{ok['id']}", status=404).json()["detail"] == GENERIC


# ------------------------------------------------------------------ rules


def test_step_rules(w):
    client = w["client"]
    url = f"{BASE.format(code='X1')}/inferences"
    # A premise equal to the conclusion.
    resp = call(client, "post", url, step_body(w, conclusion={"kind": "prop", "id": "P1"}), 400).json()
    assert "conclusion" in resp["detail"]
    # Context-only premises are not enough.
    ctx = [{"label": "A", "kind": "context", "premises": [{"kind": "prop", "id": "P4"}]}]
    assert "context" in call(client, "post", url, step_body(w, groups=ctx), 400).json()["detail"]
    assert call(client, "post", url, step_body(w, groups=[]), 400)
    dup = [{"label": "A", "kind": "joint", "premises": [{"kind": "prop", "id": "P1"}, {"kind": "prop", "id": "P1"}]}]
    assert call(client, "post", url, step_body(w, groups=dup), 400)
    assert call(client, "post", url, step_body(w, groups=[{"label": "A", "premises": [{"kind": "event", "id": 1}]}]), 400)
    assert call(client, "post", url, step_body(w, conclusion={"kind": "event", "id": 1}), 400)
    assert call(client, "post", url, step_body(w, reasoning=""), 400)
    # Other proceeding ids → generic 404.
    x2 = [
        {"conclusion": {"kind": "element", "id": w["lx2"].id}},
        {"conclusion": {"kind": "claim", "id": "B1"}},
        {"conclusion": {"kind": "prop", "id": w["qx2"].id}},
        {"argument_id": w["arg_x2"].id},
        {"proponent_id": w["rivera"].id},
        {"groups": [{"label": "A", "kind": "joint", "premises": [{"kind": "use", "id": w["use_x2"].id}]}]},
        {"groups": [{"label": "A", "kind": "joint", "premises": [{"kind": "prop", "id": w["qx2"].id}]}]},
        {"groups": [{"label": "A", "kind": "joint", "premises": [{"kind": "inference", "id": "I7"}]}]},
        {"sources": [{"evidence_use_id": w["use_x2"].id}]},
        {"sources": [{"anchor_id": w["x_anchor"].id}]},
    ]
    for over in x2:
        resp = call(client, "post", url, step_body(w, **over))
        assert resp.status_code == 404 and resp.json()["detail"] == GENERIC, over
    assert not InferenceStep.objects.exists()
    step = create_step(w)
    group_a = step["groups"][0]["id"]
    premises = f"{BASE.format(code='X1')}/premise-groups/{group_a}/premises"
    # A step as its own premise; the conclusion as a premise.
    assert "own premise" in call(client, "post", premises, {"kind": "inference", "id": "I1"}, 400).json()["detail"]
    i1 = InferenceStep.objects.get(local_id="I1")
    i1.conclusion_element = None
    i1.conclusion_proposition = w["P5"]
    i1.save()
    assert call(client, "post", premises, {"kind": "prop", "id": "P5"}, 400)
    # Changing the conclusion to one of its premises is refused.
    resp = call(client, "patch", f"{url}/I1", {"revision": 1, "conclusion": {"kind": "prop", "id": "P1"}}, 400)
    assert "premise" in resp.json()["detail"]
    # X1's groups, premises and sources are not reachable from X2.
    for path in (f"premise-groups/{group_a}", f"premises/{step['groups'][0]['premises'][0]['id']}",
                 f"reasoning-sources/{step['sources'][0]['id']}"):
        resp = call(client, "delete", f"{BASE.format(code='X2')}/{path}", status=404)
        assert resp.json()["detail"] == GENERIC


def test_revoked_grant_hides_step_and_refuses_the_use(w):
    client = w["client"]
    url = f"{BASE.format(code='X1')}/inferences"
    step = simple_step(w, {"kind": "prop", "id": "P5"}, [{"kind": "use", "id": w["use2"].id}])
    assert step["local_id"] == "I1"
    chained = simple_step(w, {"kind": "claim", "id": "A1"}, [{"kind": "inference", "id": "I1"}])
    UseGrant.objects.filter(acquisition=w["r_acq"], proceeding=w["x1"]).update(status=UseGrant.Status.REVOKED)
    # The step that relies on the use, and the step relying on that step, are no longer shown.
    assert call(client, "get", f"{url}/I1", status=404).json()["detail"] == GENERIC
    assert call(client, "get", f"{url}/{chained['local_id']}", status=404).json()["detail"] == GENERIC
    assert call(client, "get", url, status=200).json() == []
    # The use can no longer be relied on or cited.
    body = step_body(w, groups=[{"label": "A", "kind": "joint", "premises": [{"kind": "use", "id": w["use2"].id}]}],
                     sources=[])
    assert call(client, "post", url, body, 404).json()["detail"] == GENERIC
    assert call(client, "post", url, step_body(w, sources=[{"evidence_use_id": w["use2"].id}]), 404)
    other = create_step(w)
    assert call(client, "post", f"{BASE.format(code='X1')}/challenges",
                {"target": other["local_id"], "kind": "rebuttal", "reasoning": "x",
                 "by": {"kind": "use", "id": w["use2"].id}}, 404).json()["detail"] == GENERIC
    assert call(client, "post", f"{url}/{other['local_id']}/sources", {"anchor_id": w["r_anchor"].id}, 404)


def test_stale_revision_and_every_change_bumps(w):
    client = w["client"]
    step = create_step(w)
    url = f"{BASE.format(code='X1')}/inferences/I1"
    assert call(client, "patch", url, {"reasoning": "No revision sent."}, 400).json()["code"] == "revision_required"
    out = call(client, "patch", url, {"revision": 1, "reasoning": "Revised reasoning."}, 200).json()
    assert out["revision"] == 2 and out["reasoning"] == "Revised reasoning."
    resp = call(client, "patch", url, {"revision": 1, "reasoning": "Late edit."}, 409).json()
    assert resp["code"] == "stale_revision"
    out = call(client, "post", f"{url}/groups", {"label": "D", "kind": "alternative"}, 201).json()
    assert out["revision"] == 3 and out["groups"][-1]["label"] == "D" and out["groups"][-1]["premises"] == []
    group_d = out["groups"][-1]["id"]
    assert call(client, "post", f"{url}/groups", {"label": "D"}, 409)
    assert call(client, "post", f"{url}/groups", {"label": "E", "revision": 2}, 409).json()["code"] == "stale_revision"
    out = call(client, "post", f"{BASE.format(code='X1')}/premise-groups/{group_d}/premises",
               {"kind": "prop", "id": "P5", "note": "Fallback"}, 201).json()
    assert out["revision"] == 4
    p5 = premise_id(out, "P5")
    out = call(client, "patch", f"{BASE.format(code='X1')}/premises/{p5}", {"note": "Changed", "revision": 4}, 200).json()
    assert out["revision"] == 5 and out["groups"][-1]["premises"][0]["note"] == "Changed"
    out = call(client, "patch", f"{BASE.format(code='X1')}/premise-groups/{group_d}", {"kind": "joint"}, 200).json()
    assert out["revision"] == 6 and out["groups"][-1]["kind"] == "joint"
    out = call(client, "post", f"{url}/sources", {"anchor_id": w["r_anchor"].id, "direction": "challenges"}, 201).json()
    assert out["revision"] == 7 and out["sources"][-1]["label"] == "EV-R p. 5"
    out = call(client, "delete", f"{BASE.format(code='X1')}/reasoning-sources/{out['sources'][-1]['id']}",
               status=200).json()
    assert out["revision"] == 8 and len(out["sources"]) == 2
    out = call(client, "delete", f"{BASE.format(code='X1')}/premises/{p5}", status=200).json()
    assert out["revision"] == 9
    out = call(client, "delete", f"{BASE.format(code='X1')}/premise-groups/{group_d}", status=200).json()
    assert out["revision"] == 10 and [g["label"] for g in out["groups"]] == ["A", "B", "C"]
    assert step["id"] == out["id"]


def test_delete_guards(w):
    client = w["client"]
    step = simple_step(w, {"kind": "prop", "id": "P5"}, [{"kind": "prop", "id": "P1"}])
    url = f"{BASE.format(code='X1')}"
    group_a = step["groups"][0]["id"]
    only = step["groups"][0]["premises"][0]["id"]
    # Removing the last needed premise, or turning its group into context, is refused.
    assert "needs at least one premise" in call(client, "delete", f"{url}/premises/{only}", status=400).json()["detail"]
    assert call(client, "patch", f"{url}/premise-groups/{group_a}", {"kind": "context"}, 400)
    assert call(client, "delete", f"{url}/premise-groups/{group_a}", status=400)
    # A context premise added alongside can go; then moving the needed premise into context is refused.
    out = call(client, "post", f"{url}/inferences/I1/groups", {"label": "B", "kind": "context"}, 201).json()
    group_b = out["groups"][1]["id"]
    assert call(client, "patch", f"{url}/premises/{only}", {"group_id": group_b}, 400)
    assert InferencePremise.objects.get(id=only).group_id == group_a
    # Deleting a step cascades its groups, premises, sources and challenges, but never the records they name.
    create_step(w)
    call(client, "post", f"{url}/challenges", {"target": "I2", "kind": "rebuttal", "reasoning": "No."}, 201)
    call(client, "delete", f"{url}/inferences/I2", status=204)
    assert not InferenceChallenge.objects.exists() and not ReasoningSource.objects.exists()
    assert FactualProposition.objects.filter(proceeding=w["x1"]).count() == 5
    assert EvidenceUse.objects.filter(id=w["use1"].id).exists()
    assert create_step(w)["local_id"] == "I2"  # next_local_id: the highest existing id plus one


# ------------------------------------------------------------------ authority pinpoints on a step


def test_pinpoint_distinguishes_one_step_and_supports_another(w):
    client = w["client"]
    first = create_step(w)
    second = simple_step(w, {"kind": "prop", "id": "P5"}, [{"kind": "prop", "id": "P3"}])
    url = f"/api/proceedings/X1/pinpoints/{w['pin'].id}/uses"
    dist = call(client, "post", url, {"inference_id": first["id"], "role": "distinguishing"}, 201).json()
    assert dist["inference"] == {"id": first["id"], "local_id": "I1"} and dist["role"] == "distinguishing"
    assert dist["claim"] == "A1"  # the step concludes on an element of A1
    sup = call(client, "post", url, {"inference_id": second["id"], "role": "supporting"}, 201).json()
    assert sup["inference"]["local_id"] == "I2" and sup["claim"] is None
    assert call(client, "post", url, {"inference_id": first["id"], "role": "supporting"}, 409)
    assert call(client, "post", url, {"inference_id": first["id"], "argument_id": w["ours"].id}, 400)
    got1 = call(client, "get", f"{BASE.format(code='X1')}/inferences/I1", status=200).json()
    got2 = call(client, "get", f"{BASE.format(code='X1')}/inferences/I2", status=200).json()
    assert got1["pinpoints"] == [{"id": dist["id"], "role": "distinguishing", "label": "Synthetic v. Example, para. 12"}]
    assert [p["role"] for p in got2["pinpoints"]] == ["supporting"]
    # Another proceeding cannot attach to X1's step.
    resp = call(client, "post", f"/api/proceedings/X2/pinpoints/{w['pin'].id}/uses",
                {"inference_id": first["id"]}, 404)
    assert resp.json()["detail"] == GENERIC
    assert PinpointUse.objects.filter(inference__isnull=False).count() == 2


# ------------------------------------------------------------------ source-backed step and challenge, evidence untouched


def test_exit_source_backed_step_and_challenge_without_touching_evidence(w):
    """A user creates a source-backed inference and a challenge; original evidence uses and anchors are unchanged
    and nothing resembling a court finding is created."""
    client = w["client"]
    before = snapshot(w)
    step = create_step(w)
    assert step["sources"] and all(s["direction"] in ("supports", "qualifies") for s in step["sources"])
    challenge = call(client, "post", f"{BASE.format(code='X1')}/challenges", {
        "target": step["local_id"], "kind": "competing_cause", "by": {"kind": "argument", "id": w["theirs"].id},
        "proponent_id": w["northgate"].id, "reasoning": "An inventory shortage offers another explanation.",
        "sources": [{"anchor_id": w["r_anchor"].id, "direction": "challenges", "explanation": "Stock report"}],
    }, 201).json()
    assert challenge["review_status"] == "proposed" and challenge["sources"][0]["anchor_id"] == w["r_anchor"].id
    after = call(client, "get", f"{BASE.format(code='X1')}/inferences/{step['local_id']}", status=200).json()
    assert after["review_status"] == "proposed" and after["revision"] == step["revision"]
    assert snapshot(w) == before
    # Field-by-field on the cited rows, for clarity.
    for model, obj in ((EvidenceUse, w["use1"]), (EvidenceUse, w["use2"]), (Anchor, w["s_anchor"]),
                       (Anchor, w["r_anchor"])):
        assert model_to_dict(model.objects.get(id=obj.id)) == model_to_dict(obj)
