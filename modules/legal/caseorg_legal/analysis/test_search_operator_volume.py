"""Opt-in timing of the search filters over 10,000 synthetic pages; never a CI timing gate.

``CASEORG_BENCHMARK_SEARCH=1``, the same corpus and 2-second target as ``core/caseorg_core/search/test_search_volume.py``.
"""

import json
import os
from datetime import date, timedelta
from math import ceil
from statistics import median
from time import perf_counter

import pytest
from django.db import connection

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import ClaimEvent, Event, EventLink, EventRelation, EventRole
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.drafts.testing import client_for, make_text_source, setup_proceedings
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.binders.models import Binder, BinderEdition, BinderLeaf

from .models import (
    ElementProposition, FactualProposition, LegalElement, PatternHypothesis, PatternMember, SourceOriginGroup,
    SourceOriginMember,
)

DOCUMENTS, PAGES, EVENTS, FACTS = 100, 100, 3000, 1000
WORDS = ("terrace inspection", "warehouse shipment", "orchard ledger", "station handover")


def build(user):
    case = Proceeding.objects.get(code="C1")
    party = Party.objects.create(name="Example Company", kind="organization")
    role = ProceedingParty.objects.create(proceeding=case, party=party, role="defendant", side="opposing")
    versions = [
        make_text_source(user, case, f"EV-{8000 + n}", [
            f"The {WORDS[(n + p) % 4]} describes the day's activities. The staff recorded the work {n}/{p}."
            for p in range(PAGES)])
        for n in range(DOCUMENTS)
    ]
    for n, version in enumerate(versions):
        version.evidence_item.document_date = date(2024, 1, 1) + timedelta(days=n)
        version.evidence_item.save(update_fields=["document_date"])
    claim = ClaimIssue.objects.create(proceeding=case, local_id="V1", title="Volume", advanced_by=role)
    element = LegalElement.objects.create(claim=claim, label="Causation", created_by=user)
    events = Event.objects.bulk_create([
        Event(description=f"{WORDS[n % 4]} event {n}", precision="day", created_by=user,
              date_start=date(2020, 1, 1) + timedelta(days=n % 1500)) for n in range(EVENTS)])
    EventLink.objects.bulk_create([EventLink(event=e, proceeding=case) for e in events])
    EventRole.objects.bulk_create([EventRole(event=e, party=party, role="actor") for e in events[::2]])
    ClaimEvent.objects.bulk_create([ClaimEvent(claim=claim, event=e) for e in events[::3]])
    EventRelation.objects.bulk_create([
        EventRelation(from_event=a, to_event=b, kind="precedes", created_by=user) for a, b in zip(events, events[1:501])])
    facts = FactualProposition.objects.bulk_create([
        FactualProposition(proceeding=case, local_id=f"VP{n}", text=f"{WORDS[n % 4]} fact {n}", created_by=user)
        for n in range(FACTS)])
    ElementProposition.objects.bulk_create([
        ElementProposition(claim=claim, element=element, proposition=f, created_by=user) for f in facts])
    acquisitions = {v.id: v.evidence_item.acquisitions.get() for v in versions}
    for n, fact in enumerate(facts):
        version = versions[n % DOCUMENTS]
        page = n % PAGES + 1
        anchor = Anchor.objects.create(version=version, kind="pages", page_start=page, page_end=page, quote="q", created_by=user)
        EvidenceUse.objects.create(
            proceeding=case, proposition=fact, evidence_item=version.evidence_item, acquisition=acquisitions[version.id],
            anchor=anchor, direction="contradicts" if n % 2 else "supports", author=user)
    pattern = PatternHypothesis.objects.create(proceeding=case, local_id="PAT-1", label="Volume", proposition="x", created_by=user)
    PatternMember.objects.bulk_create([PatternMember(pattern=pattern, event=e, created_by=user) for e in events[:500]])
    for n in range(0, DOCUMENTS, 2):
        group = SourceOriginGroup.objects.create(proceeding=case, local_id=f"SO{n}", label="x", review_status="reviewed", created_by=user)
        for version in versions[n:n + 2]:
            SourceOriginMember.objects.create(group=group, evidence_item=version.evidence_item)
    edition = BinderEdition.objects.create(binder=Binder.objects.create(proceeding=case, title="Trial binder"), number=1)
    BinderLeaf.objects.bulk_create([
        BinderLeaf(edition=edition, volume=1, leaf=n * PAGES + p, version=version, source_page=p)
        for n, version in enumerate(versions) for p in range(1, PAGES + 1)])
    assert DocumentVersion.objects.filter(evidence_item__label__startswith="EV-8").count() == DOCUMENTS


@pytest.mark.skipif(os.environ.get("CASEORG_BENCHMARK_SEARCH") != "1", reason="opt-in 10,000-page benchmark")
@pytest.mark.django_db
def test_search_filter_volume(monkeypatch):
    user = setup_proceedings(monkeypatch)
    client = client_for(user)
    build(user)
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE")
    filters = [
        'person:"Example Company"', "date:2021", "date:2024-01..2024-03", "after:2020", "date:statement", "claim:V1",
        "element:causation", "element:causation has:gap", "claim:V1 relation:contradicts", "relation:precedes",
        "pattern:PAT-1", "has:shared-source", 'binder:"Trial binder"', 'binder:"Trial binder" page:4321',
        "-has:shared-source date:2024", 'person:"Example Company" date:2021 -pattern:PAT-1',
    ]
    def measure(query, **params):
        samples = []
        for _ in range(5):
            start = perf_counter()
            body = client.get("/api/proceedings/C1/search", {"q": query, **params}).json()
            samples.append(perf_counter() - start)
            assert not body["provider_errors"] and not body["ignored_operators"], query
        return {"median": round(median(samples), 3), "max": round(max(samples), 3), "total": body["total"]}

    passages = {"kinds": "evidence_passage"}
    timing = {
        "filter alone": {f: measure(f) for f in filters},
        "words, passages": {q: measure(q, **passages) for q in ["terrace", *(f"terrace {f}" for f in filters)]},
        "words, everything": {q: measure(q) for q in ["terrace", *(f"terrace {f}" for f in filters),
                                                      "date:2024 NOT terrace"]},
    }
    print("Search filter benchmark", json.dumps(timing, indent=1))
    # The existing keyword target covers passages; "everything" is printed next to the same search with no filter.
    for part in ("filter alone", "words, passages"):
        times = sorted(row["median"] for row in timing[part].values())
        assert times[ceil(len(times) * 0.95) - 1] < 2.0, f"{part}: over the 2s keyword target"
