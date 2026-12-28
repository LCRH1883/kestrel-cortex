"""``POST exports/check``: the numbers of step 3 are those of the export really made, and nothing is stored.

Synthetic world of ``test_snapshots``; ``api`` and ``prepare`` are those of ``test_exports_api``.
"""

import json

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django_q.models import OrmQ

from caseorg_core.audit.models import AuditEvent
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount
from caseorg_core.citations.models import Anchor
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review.models import Restriction

from .models import FactualProposition, GraphSnapshot, GraphSnapshotFile
from .services import snapshots
from .test_exports_api import BASE, GENERIC, api, detail, json_only, prepare  # noqa: F401  (fixtures)
from .test_snapshots import M_SEALED_QUOTE, _event, _source, w  # noqa: F401  (fixture)

A12 = {"kind": "claim", "id": "A12"}
CASE = {"kind": "case"}
INCIDENT = {"kind": "incident", "id": "INC-1"}


def check(api, body, code="C1", status=200):  # noqa: F811
    resp = api.post(f"{BASE.format(code=code)}/check", body, format="json")
    assert resp.status_code == status, resp.content
    return resp.json()


def held(data):
    """The records an export holds, counted from its own frozen data."""
    kind = data["kind"]
    if kind in ("chronology", "key_events"):
        return len(data[kind]["rows"])
    if kind == "matrix":
        return len({p["local_id"] for c in data["matrix"]["claims"] for e in c["elements"] for p in e["propositions"]})
    if kind == "relationship":
        return len({n["id"] for d in data["relationship"]["diagrams"] for n in d["nodes"] if n["kind"] == "event"})
    return len(data["proof"]["steps"] if kind == "proof" else data["worksheet"]["arguments"])


@pytest.mark.parametrize("audience,kind,scope", [
    *[(a, k, s) for a in ("private", "shareable") for k, s in (
        ("chronology", CASE), ("chronology", A12), ("matrix", A12), ("relationship", CASE), ("relationship", INCIDENT),
        ("proof", A12))],
    ("private", "key_events", CASE), ("private", "worksheet", A12),
])
def test_the_check_equals_the_export_really_made(
    w, api, json_only, django_capture_on_commit_callbacks, audience, kind, scope,  # noqa: F811
):
    body = {"kind": kind, "audience": audience, "scope": scope, "binder_edition_id": w["ed1"].id}
    said = check(api, body)
    made = detail(api, prepare(api, django_capture_on_commit_callbacks, body)["local_id"])
    assert made["status"] == "ready"
    assert said["included"]["count"] == held(made["data"])
    assert said["included"]["sources"] == len(made["data"]["sources"])
    assert said["left_out"] == made["omitted_count"] == len(said["left_out_rows"])
    assert [(s["label"], s["page"]) for s in said["no_paper_place"]] == [
        (s["evidence_label"], s["page_start"]) for s in made["data"]["sources"] if s["paper_missing"]]
    if audience == "shareable":
        assert said["left_out"] > 0


def test_what_is_left_out_is_named_and_can_be_opened(w, api):  # noqa: F811
    said = check(api, {"kind": "chronology", "audience": "shareable", "scope": A12, "binder_edition_id": w["ed1"].id})
    assert said["included"] == {"unit": "event", "count": 3, "sources": 2}
    (row,) = said["left_out_rows"]
    assert row["what"] == "Event" and row["title"] == w["eh"].description and row["label"]
    assert row["url"] == f"/c/C1/chronology?event={w['eh'].id}"
    (place,) = said["no_paper_place"]
    assert place["label"] == "EV-0043" and place["where"] == "p. 5" and place["version"] == 1
    # Nothing is missing from paper when no edition was chosen.
    assert check(api, {"kind": "chronology", "audience": "shareable", "scope": A12})["no_paper_place"] == []

    rows = check(api, {"kind": "proof", "audience": "shareable", "scope": A12})["left_out_rows"]
    assert {(r["what"], r["label"]) for r in rows} == {
        ("Reasoning step", "I2"), ("Reasoning step", "I3"), ("Challenge", "I1")}
    rows = check(api, {"kind": "matrix", "audience": "shareable", "scope": A12})["left_out_rows"]
    assert [(r["what"], r["label"], r["url"]) for r in rows] == [
        ("Proposition", "P2", "/c/C1/analysis/matrix?proposition=P2")]
    rows = check(api, {"kind": "relationship", "audience": "shareable", "scope": INCIDENT})["left_out_rows"]
    assert {r["what"] for r in rows} == {"Event", "Link between events"}


@pytest.mark.parametrize("kind", ["chronology", "matrix", "relationship", "proof"])
def test_a_hidden_source_is_neither_named_nor_hinted_at(w, api, kind):  # noqa: F811
    body = {"kind": kind, "audience": "shareable", "scope": A12}
    before = check(api, body)
    assert before["left_out"] > 0
    assert "Sealed" not in json.dumps(before) and M_SEALED_QUOTE not in json.dumps(before)
    assert "EV-0904" not in json.dumps(before)
    # The source behind a left-out record is sealed too: its record is no longer spoken of.
    for label in ("EV-0901", "EV-0902", "EV-0903"):
        anchor = Anchor.objects.get(version__evidence_item__label=label)
        seal = Restriction.objects.create(item=anchor.version.evidence_item, category=Restriction.Category.SEALED,
                                          created_by=w["user"], basis="Synthetic order")
        seal.proceedings.add(w["c1"])
    after = check(api, body)
    assert after["left_out"] == 0 and after["left_out_rows"] == []


def test_nothing_is_stored(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    def stored():
        return [m.objects.count() for m in (GraphSnapshot, GraphSnapshotFile, AuditEvent, OrmQ, Event, Anchor)]

    before = stored()
    with django_capture_on_commit_callbacks() as later, CaptureQueriesContext(connection) as seen:
        for kind in ("chronology", "matrix", "relationship", "proof"):
            check(api, {"kind": kind, "audience": "shareable", "scope": A12})
    assert stored() == before and later == []
    written = [q["sql"] for q in seen if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
    assert [sql for sql in written if "session" not in sql] == []
    # The next export is still the first.
    assert prepare(api, django_capture_on_commit_callbacks,
                   {"kind": "chronology", "audience": "private", "scope": A12})["local_id"] == "EX1"


def test_it_refuses_what_making_the_export_refuses(w, api):  # noqa: F811
    good = {"kind": "chronology", "audience": "private", "scope": A12}
    for change in (
        {"kind": "nonsense"}, {"audience": "everyone"}, {"kind": "worksheet", "audience": "shareable"},
        {"scope": {"kind": "claim", "id": "A99"}}, {"binder_edition_id": w["c2ed1"].id},
        {"binder_edition_id": w["draft"].id}, {"date_from": "2024-05-02", "date_to": "2024-05-01"},
        {"formats": ["exe"]},
    ):
        made = api.post(BASE.format(code="C1"), {**good, **change}, format="json")
        checked = api.post(f"{BASE.format(code='C1')}/check", {**good, **change}, format="json")
        assert made.status_code >= 400, change
        assert (checked.status_code, checked.json()) == (made.status_code, made.json()), change
    assert check(api, {"kind": "exhibit_list", "audience": "private"}, status=400)
    assert check(api, good, code="C9", status=404) == GENERIC
    assert api.get(f"{BASE.format(code='C1')}/check").status_code == 405


def test_a_passage_read_again_since_it_was_cited_is_to_check(w, api):  # noqa: F811
    body = {"kind": "chronology", "audience": "shareable", "scope": A12}
    assert check(api, body)["to_check"] == []
    first, _newer = (ExtractionRun.objects.create(version=w["v42"], generation=n, profile=f"made-up-{n}", page_count=5,
                                                  status=ExtractionRun.Status.READY) for n in (1, 2))
    Anchor.objects.filter(id=w["a42"].id).update(run=first)
    (row,) = check(api, body)["to_check"]
    assert (row["label"], row["anchor"], row["version"], row["page"]) == ("EV-0042", w["a42"].id, 1, 5)


def test_what_the_check_adds_costs_the_same_however_long_the_list(w, api, monkeypatch):  # noqa: F811
    from .services import export_check

    def add(n):
        _item, _acq, _version, anchor = _source(w["user"], f"EV-1{n:03}", [], quote="Not here")
        event = _event(w["user"], f"Made-up event {n}", [w["c1"]], n + 1)
        ClaimEvent.objects.create(claim=w["a12"], event=event)
        EventAccount.objects.create(event=event, anchor=w["a43"], precision="day", date_start=event.date_start,
                                    created_by=w["user"])
        fact = FactualProposition.objects.create(proceeding=w["c1"], local_id=f"P{n + 20}", text="A fact.",
                                                 created_by=w["user"])
        return event.id, fact.id

    def count(ids):
        left_out = {"event": [e for e, _ in ids], "proposition": [f for _, f in ids]}
        with CaptureQueriesContext(connection) as seen:
            assert len(export_check._named(w["c1"], left_out)) == 2 * len(ids)
        return len(seen)

    ids = [add(0)]
    few = count(ids)
    ids += [add(n) for n in range(1, 8)]
    assert count(ids) == few
    monkeypatch.setattr(export_check, "ROW_LIMIT", 3)
    assert len(export_check._named(w["c1"], {"event": [e for e, _ in ids]})) == 3


def test_the_file_never_says_what_the_check_says(w):  # noqa: F811
    data, ctx = snapshots.run(w["c1"], w["user"], {"kind": "chronology", "audience": "shareable", "scope": A12})
    assert ctx.omitted_count == 1
    assert w["eh"].description not in json.dumps(data) and "omitted" not in json.dumps(data)
