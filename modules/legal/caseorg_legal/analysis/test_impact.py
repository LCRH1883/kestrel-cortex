"""Review impact: a read-only listing of reasoning that relies on a target.

Seeded C1 reasoning (seed_proof + seed_key_events): I1 <- joint {P1, P2}; I2 <- alternative {P4, P5}, context {A12's
EV-0042 use}; I3 <- joint {I1, P6}; I4 <- joint {P2} citing sealed EV-0092 (hidden in C1); I5 <- joint
{I4, P6} (hidden); I6 <- joint {P6, P8}. Northgate's contrary-premise challenge aims at P2 in I1.
"""

import json

import pytest

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import EvidenceUse

from . import seed as analysis_seed
from .models import InferenceChallenge, InferencePremise, InferenceStep, PremiseGroup, ReasoningSource
from .services import impact as impact_services

URL = "/api/proceedings/{code}/analysis/impact"


@pytest.fixture
def iw(world):  # noqa: F811 - fixture reuse
    analysis_seed.seed(world["user"])
    return world


def _get(client, code="C1", **params):
    return client.get(URL.format(code=code), params)


def test_prop_lists_direct_and_dependent_steps_never_hidden(iw):
    body = _get(iw["client"], prop="P2").json()
    steps = {s["local_id"]: s for s in body["steps"]}
    assert set(steps) == {"I1", "I3"}, "I4 (sealed source) and I5 (relies on I4) stay hidden"
    assert steps["I1"]["depth"] == 1 and steps["I1"]["relation"] == "jointly required premise (group A)"
    assert steps["I3"]["depth"] == 2 and steps["I3"]["relation"] == "relies on I1"
    assert steps["I1"]["href"] == "/c/C1/analysis/proof?inference=I1"
    assert any(f["code"] == "required_premise_challenged" for f in steps["I1"]["flags"])
    assert {c["kind"] for c in body["conclusions"]} == {"element", "claim"}
    assert [a["side"] for a in body["arguments"]] == ["ours"]
    assert [c["kind_label"] for c in body["challenges"]] == ["contrary premise"]
    assert body["challenges"][0]["target"] == "P2 in I1 (group A)"
    assert body["note"] == "A listing only: nothing is changed, decided or deleted."
    assert body["target"]["kind"] == "prop" and body["target"]["label"] == "P2"
    raw = json.dumps(body)
    for hidden in ("I4", "I5", "EV-0092", "Lee's note of the call"):
        assert hidden not in raw


def test_shared_premise_and_unsupported_premise(iw):
    steps = {s["local_id"]: s for s in _get(iw["client"], prop="P6").json()["steps"]}
    assert set(steps) == {"I3", "I6"} and {s["depth"] for s in steps.values()} == {1}
    p8 = _get(iw["client"], prop="P8").json()
    assert [s["local_id"] for s in p8["steps"]] == ["I6"] and p8["challenges"] == []


def test_inference_and_use_targets(iw):
    client = iw["client"]
    body = _get(client, inference="I1").json()
    assert [(s["local_id"], s["relation"]) for s in body["steps"]] == [("I3", "relies on I1")]
    assert _get(client, inference="I4").status_code == 404, "a hidden step is not a target"
    use = EvidenceUse.objects.get(claim__local_id="A12", claim__proceeding__code="C1",
                                  anchor__version__evidence_item__label="EV-0042")
    body = _get(client, use=use.id).json()
    assert [(s["local_id"], s["relation"]) for s in body["steps"]] == [("I2", "context (group B)")]
    assert body["target"] == {"kind": "use", "id": use.id, "label": "EV-0042 p. 5"}


def test_cycle_is_listed_once(iw):
    i1 = InferenceStep.objects.get(proceeding__code="C1", local_id="I1")
    i3 = InferenceStep.objects.get(proceeding__code="C1", local_id="I3")
    group = PremiseGroup.objects.create(inference=i1, label="Z", kind=PremiseGroup.Kind.JOINT, order=9)
    InferencePremise.objects.create(group=group, inference=i3, order=0)
    steps = _get(iw["client"], prop="P1").json()["steps"]
    assert [(s["local_id"], s["depth"]) for s in steps] == [("I1", 1), ("I3", 2)]


def test_errors_and_other_proceeding(iw):
    client = iw["client"]
    assert _get(client).status_code == 400
    assert _get(client, prop="P1", inference="I1").status_code == 400
    resp = _get(client, code="C2", prop="P2")
    assert resp.status_code == 404 and resp.json() == {"detail": "No such record in this proceeding."}
    c1_use = EvidenceUse.objects.filter(proceeding__code="C1").first()
    assert _get(client, code="C2", use=c1_use.id).status_code == 404
    assert _get(client, code="C2", inference="I3").status_code == 404
    assert _get(client, use="abc").status_code == 404


def test_impact_changes_nothing(iw):
    models = (InferenceStep, PremiseGroup, InferencePremise, InferenceChallenge, ReasoningSource, EvidenceUse)
    before = {m.__name__: m.objects.count() for m in models}
    revisions = dict(InferenceStep.objects.values_list("id", "revision"))
    proceeding = InferenceStep.objects.get(proceeding__code="C1", local_id="I1").proceeding
    for kind, value in (("prop", "P2"), ("prop", "P6"), ("inference", "I1")):
        impact_services.impact(proceeding, kind, value)
        assert _get(iw["client"], **{kind: value}).status_code == 200
    assert {m.__name__: m.objects.count() for m in models} == before
    assert dict(InferenceStep.objects.values_list("id", "revision")) == revisions
