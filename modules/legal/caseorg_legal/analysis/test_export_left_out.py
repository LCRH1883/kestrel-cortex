"""What an export says it left out: only records in its own scope, and only for a reason this case may see.

Synthetic world of ``test_snapshots``. EV-0904 is sealed in C1, so nothing may hint that a record rests on it.
"""

import pytest

from caseorg_core.cases.models import ClaimIssue
from caseorg_core.chronology.models import EventAccount
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition
from caseorg_legal.arguments.models import Argument, EvidenceUse

from .models import (
    ElementProposition, FactualProposition, InferencePremise, InferenceStep, LegalElement, PremiseGroup,
    PropositionPosition,
)
from .test_snapshots import build, w  # noqa: F401  (fixture)

INCIDENT = {"kind": "incident", "id": "INC-1"}


def sealed_use(w, proposition):  # noqa: F811
    acquisition = Acquisition.objects.get(evidence_item__label="EV-0904")
    return EvidenceUse.objects.create(
        proceeding=w["c1"], proposition=proposition, evidence_item=acquisition.evidence_item, acquisition=acquisition,
        anchor=Anchor.objects.get(version__evidence_item__label="EV-0904"), direction="supports", author=w["user"])


@pytest.mark.parametrize("kind", ["proof", "worksheet"])
def test_steps_of_another_allegation_are_not_called_left_out(w, kind, monkeypatch):  # noqa: F811
    other = ClaimIssue.objects.create(proceeding=w["c1"], local_id="A13", title="Another allegation")
    argument = Argument.objects.create(proceeding=w["c1"], claim=other, side="ours", title="Other", author=w["user"])
    InferenceStep.objects.create(proceeding=w["c1"], local_id="I9", argument=argument, conclusion_claim=other,
                                 reasoning="Stands alone.", created_by=w["user"])
    if kind == "worksheet":  # private only: let the privileged source fail there too
        from .services.snapshots import Gate

        cleared = Gate.version_ok
        monkeypatch.setattr(Gate, "version_ok",
                            lambda self, v: v.evidence_item.label != "EV-0901" and cleared(self, v))
    audience = "private" if kind == "worksheet" else "shareable"
    data, left_out = build(w, kind=kind, audience=audience, scope={"kind": "claim", "id": "A13"})
    body = data["proof"]["steps"] if kind == "proof" else data["worksheet"]["arguments"]
    assert len(body) == 1
    assert left_out == 0
    assert build(w, kind=kind, audience=audience, scope={"kind": "claim", "id": "A12"})[1] >= 2


def test_a_step_on_a_fact_with_a_sealed_source_is_not_counted(w):  # noqa: F811
    claim = ClaimIssue.objects.create(proceeding=w["c1"], local_id="A13", title="Another allegation")
    fact = FactualProposition.objects.create(proceeding=w["c1"], local_id="P7", text="A fact.", created_by=w["user"])
    sealed_use(w, fact)
    first = InferenceStep.objects.create(proceeding=w["c1"], local_id="I8", conclusion_claim=claim,
                                         reasoning="From P7.", created_by=w["user"])
    second = InferenceStep.objects.create(proceeding=w["c1"], local_id="I9", conclusion_claim=claim,
                                          reasoning="From I8.", created_by=w["user"])
    for step, premise in ((first, {"proposition": fact}), (second, {"inference": first})):
        InferencePremise.objects.create(
            group=PremiseGroup.objects.create(inference=step, label="A", kind="joint"), **premise)
    data, left_out = build(w, kind="proof", scope={"kind": "claim", "id": "A13"})
    assert data["proof"]["steps"] == []
    assert left_out == 0


def add_sealed_account(w):  # noqa: F811
    return EventAccount.objects.create(
        event=w["e2"], anchor=Anchor.objects.get(version__evidence_item__label="EV-0904"), precision="day",
        source_text="Sealed words", date_start=w["e2"].date_start, created_by=w["user"])


def test_a_shareable_copy_drops_an_event_with_a_sealed_account_and_does_not_count_it(w):  # noqa: F811
    before = build(w, kind="relationship", scope=INCIDENT, audience="shareable")[1]
    add_sealed_account(w)
    data, left_out = build(w, kind="relationship", scope=INCIDENT, audience="shareable")
    assert "Crane hire" not in str(data)
    assert left_out <= before


@pytest.mark.parametrize("kind", ["relationship", "chronology", "key_events"])
def test_a_private_copy_keeps_the_event_with_only_the_accounts_this_case_may_see(w, kind):  # noqa: F811
    scope = INCIDENT if kind == "relationship" else {"kind": "case"}
    before, count = build(w, kind=kind, scope=scope)
    sealed = add_sealed_account(w)
    data, left_out = build(w, kind=kind, scope=scope)
    assert "Crane hire" in str(before) and "Crane hire" in str(data)
    assert left_out == count
    assert "EV-0904" not in str(data) and "Sealed words" not in str(data)
    assert not any(r["kind"] == "event_account" and r["id"] == sealed.id for r in data["revisions"]["records"])


def test_a_private_copy_drops_an_event_when_none_of_its_accounts_may_be_seen(w):  # noqa: F811
    w["e2"].accounts.all().delete()
    add_sealed_account(w)
    data, left_out = build(w, kind="chronology", scope={"kind": "case"})
    assert "Crane hire" not in str(data)
    assert left_out == 0


def test_a_position_on_a_sealed_passage_is_not_counted(w):  # noqa: F811
    party = w["c1"].parties.first()
    fact = FactualProposition.objects.get(proceeding=w["c1"], local_id="P1")
    PropositionPosition.objects.create(proposition=fact, party=party, stance="denies", created_by=w["user"],
                                       anchor=Anchor.objects.get(version__evidence_item__label="EV-0904"))
    data, left_out = build(w, kind="matrix")
    assert data["matrix"]["claims"][0]["elements"][0]["propositions"][0]["positions"] == []
    assert left_out == 0


def test_a_fact_with_a_seen_and_a_sealed_reason_is_counted_for_the_seen_one(w):  # noqa: F811
    sealed_use(w, FactualProposition.objects.get(proceeding=w["c1"], local_id="P2"))
    assert build(w, kind="matrix", audience="shareable")[1] == 1
    fact = FactualProposition.objects.create(proceeding=w["c1"], local_id="P7", text="A fact.", created_by=w["user"])
    ElementProposition.objects.create(claim=w["a12"], element=LegalElement.objects.get(claim=w["a12"]),
                                      proposition=fact, created_by=w["user"])
    sealed_use(w, fact)
    assert build(w, kind="matrix", audience="shareable")[1] == 1
