"""Overview dashboard and origin (provenance) gaps: visible rows only, compare/strict, fallbacks.

Uses the synthetic world of ``test_gaps`` (X1, X2, EV-OPEN / EV-RAW / sealed EV-SEAL / X2-only EV-OTHER).
"""

import sys
import types

import pytest

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.citations.models import Anchor
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation
from caseorg_core.tasks.models import Task

from .models import ElementProposition, KeyEventReview, SourceOriginGroup, SourceOriginMember
from .services import overview as overview_services
from .test_gaps import GENERIC, _source, _step, get as get_gaps, keys, post, w  # noqa: F401 - pytest fixture

ORDER = ["priority", "key_events", "multi_case", "bridges", "unsupported_elements", "disputed_chronology",
         "common_sources", "contradictions", "unreviewed", "missing_paper", "gaps"]


def ov(w, query="", code="X1", status=200):
    resp = w["client"].get(f"/api/proceedings/{code}/analysis/overview{'?' + query if query else ''}")
    assert resp.status_code == status, resp.content
    return resp.json()


def section(out, key):
    return next(s for s in out["sections"] if s["key"] == key)


def event(w, description, *codes, precision="day"):
    import datetime

    e = Event.objects.create(description=description, precision=precision,
                             date_start=None if precision == "unknown" else datetime.date(2025, 3, 1),
                             created_by=w["user"])
    for code in codes:
        EventLink.objects.create(event=e, proceeding=w[code.lower()])
    return e


def test_sections_shape_and_no_compare_note(w):
    out = ov(w)
    assert out["cases"] == ["X1"] and out["mode"] == "union"
    assert [s["key"] for s in out["sections"]] == ORDER
    assert set(out["coverage"]) == {"complete", "notes"}
    for s in out["sections"]:
        assert len(s["rows"]) <= 8
        assert s["href"].startswith("/c/X1/")
        assert s["truncated"] == (s["count"] > len(s["rows"]))
        for row in s["rows"]:
            assert set(row) == {"id", "label", "detail", "href"} and row["href"].startswith("/c/X1/")
    mc = section(out, "multi_case")
    assert mc["count"] == 0 and mc["note"] == "Compare cases to list events shared between them"
    assert section(out, "missing_paper")["note"] == "No binders yet in this proceeding"
    unsupported = section(out, "unsupported_elements")
    assert unsupported["count"] == 1 and unsupported["rows"][0]["label"] == "A1: Quantum"
    assert ov(w, code="NOPE", status=404) == GENERIC
    assert ov(w, "compare=NOPE", status=404) == GENERIC
    ov(w, "mode=bogus", status=400)


def test_background_does_not_count_as_support_in_overview(w):
    ElementProposition.objects.create(
        claim=w["a1"], element=w["l2"], proposition=w["P1"], role="background", created_by=w["user"],
    )
    unsupported = section(ov(w), "unsupported_elements")
    row, = unsupported["rows"]
    assert row["label"] == "A1: Quantum"
    assert row["detail"] == "No active link marked Supports or Necessary"
    gap, = [g for g in get_gaps(w)["rows"] if g["type"] == "unsupported_element"]
    assert gap["type_label"] == "Element has no supporting proposition"


def test_compare_union_and_strict(w):
    shared = event(w, "Shared inspection", "X1", "X2")
    only2 = event(w, "Other case only meeting", "X2")
    EventAccount.objects.create(event=only2, relation="competing", anchor=None, created_by=w["user"],
                                precision="day", date_start=only2.date_start, wording="A competing version")
    union = ov(w, "compare=X2")
    assert union["cases"] == ["X1", "X2"]
    mc = section(union, "multi_case")
    assert mc["count"] == 1 and mc["rows"][0]["id"] == f"event:{shared.id}"
    assert "X1, X2" in mc["rows"][0]["detail"] and "compare=X2" in mc["rows"][0]["href"]
    strict = ov(w, "compare=X2&mode=strict")
    assert strict["mode"] == "strict"
    assert "mode=strict" in section(strict, "multi_case")["href"]
    # The X2-only event (with its competing account) counts under union, never under strict.
    assert any(r["id"] == f"event:{only2.id}" for r in section(union, "contradictions")["rows"])
    assert not any(r["id"] == f"event:{only2.id}" for r in section(strict, "contradictions")["rows"])
    assert "Other case only" not in repr(strict) and "Other case only" not in repr(ov(w))


def test_counts_use_visible_rows_only(w):
    u = w["user"]
    page9 = Anchor.objects.create(version=w["open_anchor"].version, kind="pages", page_start=9, page_end=9,
                                  quote="Another passage", created_by=u)
    # P1: visible supporting and contradicting uses → a potential inconsistency.
    EvidenceUse.objects.create(proceeding=w["x1"], proposition=w["P1"], evidence_item=w["open_item"],
                               acquisition=w["open_item"].acquisitions.get(), anchor=page9,
                               direction="contradicts", explanation="Contrary reading", author=u)
    # P3: supported only by the sealed use, contradicted by a visible draft → nothing to compare.
    EvidenceUse.objects.create(proceeding=w["x1"], proposition=w["P3"], evidence_item=w["open_item"],
                               acquisition=w["open_item"].acquisitions.get(), anchor=w["open_anchor"],
                               direction="contradicts", explanation="Visible contrary", author=u)
    # A draft use on the sealed item is hidden and never counted as unreviewed.
    EvidenceUse.objects.create(proceeding=w["x1"], proposition=w["P4"], evidence_item=w["seal_item"],
                               acquisition=w["seal_item"].acquisitions.get(), anchor=w["seal_anchor"],
                               direction="supports", explanation="Hidden draft", author=u)
    # Events: one disputed by a visible competing account, one whose competing account rests on the sealed passage.
    seen = event(w, "Visible delivery", "X1")
    EventAccount.objects.create(event=seen, relation="competing", anchor=w["open_anchor"], created_by=u,
                                precision="day", date_start=seen.date_start)
    hidden = event(w, "Quiet delivery", "X1")
    EventAccount.objects.create(event=hidden, relation="competing", anchor=w["seal_anchor"], created_by=u,
                                precision="day", date_start=hidden.date_start)
    rel = EventRelation.objects.create(from_event=seen, to_event=hidden, kind="precedes", dispute_state="disputed",
                                       created_by=u)
    # Priorities: on a visible event and on an event X1 cannot see.
    other = event(w, "Other case event", "X2")
    KeyEventReview.objects.create(proceeding=w["x1"], event=seen, priority="high", explanation="Central to A1",
                                  created_by=u, reviewed_by=u)
    KeyEventReview.objects.create(proceeding=w["x1"], event=other, priority="high", created_by=u, reviewed_by=u)
    # Origin groups: one with a visible member, one whose only member is hidden.
    g1 = SourceOriginGroup.objects.create(proceeding=w["x1"], local_id="SO1", label="Same letter", created_by=u)
    SourceOriginMember.objects.create(group=g1, evidence_item=w["open_item"])
    SourceOriginMember.objects.create(group=g1, evidence_item=w["seal_item"])
    g2 = SourceOriginGroup.objects.create(proceeding=w["x1"], local_id="SO2", label="Sealed pair", created_by=u)
    SourceOriginMember.objects.create(group=g2, evidence_item=w["seal_item"])

    out = ov(w)
    contra = section(out, "contradictions")
    ids = [r["id"] for r in contra["rows"]]
    assert f"prop:{w['P1'].id}" in ids and f"prop:{w['P3'].id}" not in ids
    assert f"event:{seen.id}" in ids and f"event:{hidden.id}" not in ids
    assert all("potential" in r["detail"].lower() for r in contra["rows"])
    assert not any("contradiction found" in r["detail"].lower() for r in contra["rows"])

    disputed = section(out, "disputed_chronology")
    d_ids = {r["id"] for r in disputed["rows"]}
    assert d_ids == {f"event:{seen.id}", f"relation:{rel.id}"}

    prio = section(out, "priority")
    assert prio["count"] == 1 and prio["rows"][0]["label"] == "Visible delivery"
    assert prio["rows"][0]["detail"].startswith("High priority")

    common = section(out, "common_sources")
    group_rows = [r for r in common["rows"] if r["id"].startswith("origin:")]
    assert [r["id"] for r in group_rows] == ["origin:SO1"] and group_rows[0]["detail"].endswith("1 item")

    unreviewed = {r["id"]: r for r in section(out, "unreviewed")["rows"]}
    # draft uses: the two visible contradicting uses only (the use on EV-OPEN supporting P1 is reviewed)
    assert unreviewed["unreviewed:uses"]["label"] == "2 draft evidence links"
    assert unreviewed["unreviewed:relations"]["label"] == "1 event relationship"
    assert unreviewed["unreviewed:steps"]["label"] == "1 reasoning step"
    assert unreviewed["unreviewed:origins"]["label"] == "1 proposed source-origin group"
    assert section(out, "unreviewed")["count"] == 5
    text = repr(out)
    for leaked in ("Sealed pair", "Hidden draft", "Other case event", "EV-SEAL"):
        assert leaked not in text


def test_gaps_section_counts_open_gaps_only(w):
    before = section(ov(w), "gaps")
    key = f"element:{w['l2'].id}:missing_authority"
    assert post(w, {"key": key, "status": "not_pursued", "rationale": "Not needed"}).status_code == 201
    after = section(ov(w), "gaps")
    assert after["count"] == before["count"] - 1
    assert not any(r["id"] == "gap:missing_authority" for r in after["rows"])
    assert all(r["href"].startswith("/c/X1/analysis/gaps?type=") for r in after["rows"])


def test_metrics_sections(w, monkeypatch):
    e = event(w, "Suspension of access", "X1")
    ClaimEvent.objects.create(claim=w["a1"], event=e)
    out = ov(w)
    ke = section(out, "key_events")
    if "note" not in ke:  # the key-events metrics service is available
        assert any(r["id"] == f"event:{e.id}" for r in ke["rows"])
        assert all(word not in repr(ke).lower() for word in ("important", "strong", "decisive"))
    monkeypatch.setattr(overview_services, "_metrics", lambda *a, **k: None)
    out = ov(w)
    for key in ("key_events", "bridges"):
        s = section(out, key)
        assert s["count"] == 0 and s["rows"] == [] and s["note"]


# ------------------------------------------------------------------ provenance gaps (origins.candidates)


@pytest.fixture
def fake_origins(monkeypatch):
    """Stand-in for ``services.origins.candidates``."""
    import caseorg_legal.analysis.services as pkg

    module = types.ModuleType("caseorg_legal.analysis.services.origins")
    module.CANDIDATES = []
    module.candidates = lambda proceeding: list(module.CANDIDATES)
    monkeypatch.setitem(sys.modules, "caseorg_legal.analysis.services.origins", module)
    monkeypatch.setattr(pkg, "origins", module, raising=False)
    return module


def _item(i):
    return {"id": i.id, "label": i.label, "title": i.title}


def test_provenance_gaps_from_origin_candidates(w, fake_origins):
    second, _, _ = _source(w["user"], "EV-COPY", [w["x1"]], processed=True)
    SourceOriginGroup.objects.create(proceeding=w["x1"], local_id="SO1", label="Reviewed", review_status="reviewed",
                                     created_by=w["user"])
    SourceOriginGroup.objects.create(proceeding=w["x1"], local_id="SO2", label="Proposed", review_status="proposed",
                                     created_by=w["user"])
    base = {"reason": "repeated_attachment", "message": "Same attachment under two messages"}
    fake_origins.CANDIDATES = [
        {**base, "key": "family:1", "counted_once": False, "items": [_item(w["open_item"]), _item(second)], "group": None},
        {**base, "key": "family:2", "counted_once": False, "items": [_item(w["open_item"]), _item(second)], "group": "SO2"},
        {**base, "key": "family:3", "counted_once": False, "items": [_item(w["open_item"]), _item(second)], "group": "SO1"},
        {**base, "key": "bytes:4", "reason": "identical_bytes", "counted_once": True,
         "items": [_item(w["open_item"]), _item(second)], "group": None},
        {**base, "key": "family:5", "counted_once": False, "items": [_item(w["open_item"]), _item(w["seal_item"])],
         "group": None},
    ]
    out = get_gaps(w, "type=provenance&state=all")
    assert keys(out) == {"origin:family:1:provenance", "origin:family:2:provenance"}
    row = out["rows"][0]
    assert row["target"]["kind"] == "origin" and row["target"]["id"] == w["open_item"].id
    assert "EV-COPY" in row["message"] and "EV-SEAL" not in repr(out)
    resp = post(w, {"key": "origin:family:1:provenance"})
    assert resp.status_code == 201 and resp.json()["target_kind"] == "origin"
    assert post(w, {"key": "origin:family:5:provenance"}).status_code == 404
    assert post(w, {"key": "origin:bytes:4:provenance"}).status_code == 404

    common = section(ov(w), "common_sources")
    cand = [r["id"] for r in common["rows"] if r["id"].startswith("candidate:")]
    assert cand == ["candidate:family:1", "candidate:family:2"]


def test_provenance_without_origins_module(w, monkeypatch):
    import caseorg_legal.analysis.services as pkg

    monkeypatch.setitem(sys.modules, "caseorg_legal.analysis.services.origins", None)  # import fails
    monkeypatch.delattr(pkg, "origins", raising=False)
    out = get_gaps(w, "state=all")
    assert not any(r["type"] == "provenance" for r in out["rows"])
    common = section(ov(w), "common_sources")
    assert common["note"]
    assert Task.objects.count() == 0
