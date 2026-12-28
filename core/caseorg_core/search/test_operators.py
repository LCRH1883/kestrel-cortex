"""Search operators: parsing, filters with and without free text, visibility.

Uses the synthetic X1/X2 world of analysis.test_ai_tools (claim A1 with element L1, incident INC-1 = E1-E3,
proposition P1 about E1, steps I1/I2 on L1, EV-SEAL sealed in X1). Adds a step I3 that rests on the sealed source,
so it is hidden everywhere and must never be listed or counted.
"""

import pytest

from caseorg_legal.analysis.models import FactualProposition, InferencePremise, InferenceStep, PremiseGroup
from caseorg_legal.analysis.test_ai_tools import w  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.chronology.models import Event, EventLink
from caseorg_core.documents.models import Acquisition

from . import operators, service

KINDS = set(service.KINDS) | {"event", "proposition", "inference", "incident", "argument", "analysis_term"}


def keys(res, kind=None):
    return {r["key"] for r in res["results"] if kind is None or r["kind"] == kind}


def run(w, q, proceeding=None, **kw):
    return service.search(w["user"], proceeding or w["x1"], q, limit=100, **kw)


def test_person_filter_expands_each_group_once_across_claims(w):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from caseorg_core.cases.models import ClaimIssue, ClaimParty, Party, PartyGroup, PartyGroupMember, ProceedingParty

    p = w["x1"]
    role = ProceedingParty.objects.create(proceeding=p, party=Party.objects.create(name="Robin Vale"), role="defendant")
    team = PartyGroup.objects.create(proceeding=p, name="Site team")
    claims = [ClaimIssue.objects.create(proceeding=p, local_id=f"B{i}", title="Delivery", advanced_by=w["lee"])
              for i in range(12)]
    for claim in claims:
        ClaimParty.objects.create(claim=claim, relation="against", group=team)
    assert not keys(run(w, "person:Vale kind:claim"))
    PartyGroupMember.objects.create(group=team, party=role)
    with CaptureQueriesContext(connection) as queries:
        selected = keys(run(w, "person:Vale kind:claim"))
    assert selected == {f"claim:{c.id}" for c in claims}
    assert sum(f'FROM "{ClaimParty._meta.db_table}"' in q["sql"] for q in queries) < len(claims)
    role.status = ProceedingParty.Status.REMOVED
    role.save(update_fields=["status"])
    assert not keys(run(w, "person:Vale kind:claim"))


@pytest.fixture
def ow(w):  # noqa: F811 - fixture reuse
    seal_item = w["seal_a"].version.evidence_item
    use_seal = EvidenceUse.objects.create(
        proceeding=w["x1"], proposition=FactualProposition.objects.get(local_id="P1"), evidence_item=seal_item,
        acquisition=Acquisition.objects.get(evidence_item=seal_item), anchor=w["seal_a"], direction="supports",
        explanation="Sealed order", author=w["user"],
    )
    i3 = InferenceStep.objects.create(proceeding=w["x1"], local_id="I3", conclusion_element=w["l1"],
                                      reasoning="Reasoning I3 hidden", created_by=w["user"])
    g3 = PremiseGroup.objects.create(inference=i3, label="A", kind="joint", order=0)
    InferencePremise.objects.create(group=g3, order=0, evidence_use=use_seal)
    undated = Event.objects.create(description="Undated phone call", precision="unknown", created_by=w["user"])
    EventLink.objects.create(event=undated, proceeding=w["x1"])
    return {**w, "i3": i3, "undated": undated, "p1": FactualProposition.objects.get(local_id="P1"),
            "i2": InferenceStep.objects.get(local_id="I2")}


# ------------------------------------------------------------------ parsing (no database)


def test_parse_splits_operators_and_keeps_unknown_ones_as_words():
    p = operators.parse('access claim:A1  has:gap "kind:event inside quotes" unknown:contradicts', KINDS)
    assert p.text == 'access "kind:event inside quotes" unknown:contradicts'
    assert p.applied == [{"name": "claim", "value": "A1"}, {"name": "has", "value": "gap"}]
    assert p.ignored == ["unknown:contradicts"] and p.kinds is None

    p = operators.parse("kind:allegation kind:step review:Proposed case:X1 incident:\"INC-1\" event:event:12", KINDS)
    assert p.text == "" and p.kinds == {"claim", "inference"} and p.case == "X1"
    assert p.scopes == [("review", "proposed"), ("incident", "INC-1"), ("event", "12")]

    # A known operator with a value it does not take is not an operator; typos never broaden.
    p = operators.parse("has:gaps review:maybe kind:nonsense event:EVT-1", KINDS)
    assert p.applied == [] and p.ignored == ["has:gaps", "review:maybe", "kind:nonsense", "event:EVT-1"]
    assert p.text == "has:gaps review:maybe kind:nonsense event:EVT-1"


def test_correspondence_header_operators_pass_through_unreported():
    p = operators.parse("from:alice has:attachment after:2025-01-01 invoice", KINDS)
    assert p.applied == [{"name": "after", "value": "2025-01-01"}] and p.ignored == []  # dates cover every record
    assert p.text == "from:alice has:attachment invoice"


# ------------------------------------------------------------------ filters


def test_claim_and_incident_filters_list_related_visible_records(ow):
    res = run(ow, "claim:A1")
    assert res["text"] == "" and res["operators"] == [{"name": "claim", "value": "A1"}]
    assert res["notice"] is None and res["ignored_operators"] == [] and "filter" in res["effective_modes"]
    assert f"claim:{ow['a1'].id}" in keys(res) and f"event:{ow['e1'].id}" in keys(res)
    assert f"proposition:{ow['p1'].id}" in keys(res) and f"inference:{ow['i2'].id}" in keys(res)
    assert f"event:{ow['e2'].id}" not in keys(res)  # not linked to A1
    assert f"inference:{ow['i3'].id}" not in keys(res)  # rests on a sealed source
    assert res["total"] == len(res["results"]) and res["counts"].get("inference", 0) == len(keys(res, "inference"))

    res = run(ow, "incident:inc-1")
    assert keys(res) == {f"incident:{ow['inc'].id}", f"event:{ow['e1'].id}", f"event:{ow['e2'].id}",
                         f"event:{ow['e3'].id}", f"proposition:{ow['p1'].id}"}
    assert all(r["match"] == ["filter"] and r["url"] for r in res["results"])

    res = run(ow, f"event:{ow['e3'].id}")
    assert keys(res) == {f"event:{ow['e3'].id}"}


def test_operators_combine_with_free_text_and_kind(ow):
    plain = run(ow, "suspended")
    assert f"event:{ow['e1'].id}" in keys(plain) and f"proposition:{ow['p1'].id}" in keys(plain)
    res = run(ow, "suspended claim:A1 kind:event")
    assert res["text"] == "suspended" and keys(res) == {f"event:{ow['e1'].id}"}
    res = run(ow, "meeting incident:INC-1")
    assert keys(res) == {f"event:{ow['e3'].id}"}
    # and-ed: E3 is in INC-1 but not linked to A1
    assert run(ow, "meeting incident:INC-1 claim:A1")["total"] == 0
    # kind: narrows the kinds parameter, never widens it
    res = run(ow, "kind:event claim:A1", kinds=["proposition"])
    assert res["total"] == 0 and "kind:" in res["notice"]


def test_has_gap_and_review_filters(ow):
    res = run(ow, "has:gap")
    assert f"event:{ow['undated'].id}" in keys(res)  # unknown date
    assert f"claim:{ow['a1'].id}" in keys(res)  # element L1 has no authority pinpoint
    assert f"event:{ow['e1'].id}" not in keys(res)
    assert f"inference:{ow['i3'].id}" not in keys(res)
    assert keys(run(ow, "phone has:gap")) == {f"event:{ow['undated'].id}"}

    proposed = run(ow, "review:proposed")
    assert {f"proposition:{ow['p1'].id}", f"inference:{ow['i2'].id}"} <= keys(proposed)
    assert f"inference:{ow['i3'].id}" not in keys(proposed)
    assert proposed["counts"].get("inference") == len(keys(proposed, "inference"))
    FactualProposition.objects.filter(id=ow["p1"].id).update(review_status="reviewed")
    assert keys(run(ow, "review:reviewed")) == {f"proposition:{ow['p1'].id}"}
    assert f"proposition:{ow['p1'].id}" not in keys(run(ow, "review:proposed"))
    # A rejected proposition is never surfaced by a filter.
    FactualProposition.objects.filter(id=ow["p1"].id).update(review_status="rejected")
    assert f"proposition:{ow['p1'].id}" not in keys(run(ow, "claim:A1"))
    assert run(ow, "review:reviewed")["total"] == 0


def test_hidden_and_foreign_records_are_never_selected(ow):
    # The sealed step's own words find nothing, with or without a filter.
    assert run(ow, "hidden")["total"] == 0
    assert run(ow, "hidden review:proposed")["total"] == 0
    # Another proceeding's records: same notice as an unknown one, nothing listed.
    foreign = run(ow, f"event:{ow['ex'].id}")
    unknown = run(ow, "event:999999")
    assert foreign["total"] == unknown["total"] == 0
    assert foreign["notice"].replace(str(ow["ex"].id), "N") == unknown["notice"].replace("999999", "N")
    res = run(ow, "claim:A1", proceeding=ow["x2"])
    assert res["total"] == 0 and res["notice"] == "No allegation A1 in this case."
    # case: never reaches another proceeding.
    res = run(ow, "case:X2 claim:A1")
    assert res["total"] == 0 and "X1 only" in res["notice"]
    assert keys(run(ow, "case:x1 claim:A1")) == keys(run(ow, "claim:A1"))


def test_unknown_operator_is_searched_as_words_and_reported(ow):
    res = run(ow, "related:contradicts")
    assert res["ignored_operators"] == ["related:contradicts"] and res["operators"] == []
    assert res["total"] == 0 and "related:contradicts" in res["notice"]
    res = run(ow, "suspended after:2025-01-01 unknown:2")
    assert res["ignored_operators"] == ["unknown:2"]
    assert run(ow, "suspended")["total"] >= 1


def test_operators_work_offline_through_the_api(ow, monkeypatch):
    from caseorg_core.ai.services import providers

    def no_model(*a, **k):
        raise AssertionError("search must not reach a model")

    monkeypatch.setattr(providers, "adapter_for", no_model)
    body = ow["client"].get("/api/proceedings/X1/search", {"q": "has:gap kind:event"}).json()
    assert body["query"] == "has:gap kind:event" and body["text"] == ""
    assert {r["kind"] for r in body["results"]} == {"event"} and body["total"] >= 1
    assert body["operators"] == [{"name": "has", "value": "gap"}, {"name": "kind", "value": "event"}]
    body = ow["client"].get("/api/proceedings/X1/search", {"q": "kind:event"}).json()
    assert body["total"] == 0 and "filter such as" in body["notice"]
