"""Relief and court rulings on the proof map. Synthetic world from test_proof, plus relief R1/R2, an order (three
pages in the vault), a paper-only order, a draft order, and an application with recorded terms."""

import json

import pytest

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review.models import Restriction
from caseorg_legal.applications.models import Application, CourtDetermination, OrderTerm
from caseorg_legal.register.models import DocumentClass, DocumentFamily, DocumentFamilyVersion, DocumentType
from caseorg_legal.relief.models import ReliefClaim, ReliefSought

from .models import ReliefBasis, RulingLink
from .services import argdown, court, export_render, graph_views, snapshots
from .services.snapshot_clearance import cleared_data
from .test_proof import _source, node, proof, step, w  # noqa: F401  (w is the fixture)

pytestmark = pytest.mark.django_db
WORDS = "ZQX-COURT-WORDS the defendant suspended access"


def _order(w, label, *, version=None, status="active", proceeding=None):  # noqa: F811
    kind, _ = DocumentType.objects.get_or_create(
        code="test_order", defaults={"name": "Order", "home_class": DocumentClass.DECISIONS, "is_order": True})
    fam = DocumentFamily.objects.create(proceeding=proceeding or w["x1"], doc_type=kind, home_class=DocumentClass.DECISIONS,
                                        display_label=label, created_by=w["user"])
    return DocumentFamilyVersion.objects.create(family=fam, version_number=1, status=status, document_version=version,
                                                created_by=w["user"])


@pytest.fixture
def c(w):  # noqa: F811
    from caseorg_core.extraction.models import ExtractionRun

    item, _, _ = _source(w["user"], "EV-ORDER", [w["x1"]])
    dv = DocumentVersion.objects.get(evidence_item=item)
    ExtractionRun.objects.create(version=dv, generation=1, profile="test", page_count=3)
    r1 = ReliefSought.objects.create(proceeding=w["x1"], local_id="R1", wording="Damages for delay", amount="25000.00",
                                     currency="CAD", calculation="ZQX-CALC 10 weeks at 2500")
    app = Application.objects.create(proceeding=w["x1"], title="Summary trial", route="summary_trial_9_7",
                                     created_by=w["user"])
    det = CourtDetermination.objects.create(application=app, judicial_officer="Judge Sample", created_by=w["user"])

    def term(**kw):
        return OrderTerm.objects.create(determination=det, **{
            "term_number": OrderTerm.objects.count() + 1, "kind": "factual_finding", "exact_text": WORDS, **kw})

    order = _order(w, "Reasons for judgment", version=dv)
    paper = _order(w, "Paper order")
    step(w, "I9", w["l2"], [("A", "joint", [w["P5"]])])  # puts P5 on A1's map
    return {**w, "r1": r1, "app": app, "det": det, "term": term, "order": order, "paper": paper, "item": item,
            "good": term(source_version=order, source_page=2, source_paragraph="42", scope="Liability only")}


def call(c, method, path, body=None, status=None, code="X1"):
    resp = getattr(c["client"], method)(f"/api/proceedings/{code}/{path}", body, format="json")
    if status:
        assert resp.status_code == status, resp.content
    return resp.json() if resp.content else None


def link(c, term, kind="prop", obj=None, status=201, **extra):
    return call(c, "post", "analysis/ruling-links",
                {"term_id": term.id, "target": {"kind": kind, "id": (obj or c["P5"]).id}, **extra}, status)


def ids(out, kind):
    return [n["id"] for n in out["nodes"] if n["kind"] == kind]


# ------------------------------------------------------------------ a ruling needs its place


@pytest.mark.parametrize("gap", [
    {"source_version": None, "source_page": None, "source_paragraph": ""},
    {"source_page": None, "source_paragraph": ""}, {"scope": "  "}, {"kind": "observation"},
])
def test_a_ruling_without_its_place_or_scope_is_refused(c, gap):
    bad = c["term"](**{"source_version": c["order"], "source_page": 2, "source_paragraph": "", "scope": "All", **gap})
    assert link(c, bad, status=400)["code"] == "pinpoint_required"
    assert not RulingLink.objects.exists()
    # Even a link that got in another way (sync, a script) does not put it on a map.
    RulingLink.objects.create(term=bad, proposition=c["P5"], created_by=c["user"], review_status="reviewed")
    shown = proof(c, "claim=A1")
    assert ids(shown, "ruling") == [] and node(shown, f"prop:{c['P5'].id}")


def test_the_place_is_checked_when_it_is_saved(c):
    bare = c["term"]()
    path = f"applications/{c['app'].id}/terms/{bare.id}"
    draft = _order(c, "Proposed order", status="proposed")
    other = _order(c, "Other case order", proceeding=c["x2"])
    where = {"source_page": 2, "scope": "All"}
    for body in ({"source_version_id": draft.id, **where}, {"source_version_id": other.id, **where},
                 {"source_version_id": c["order"].id, "source_page": 9, "scope": "All"},
                 {"source_version_id": c["order"].id, "scope": "All"}, {"source_page": 2}):
        call(c, "patch", path, body, 400)
    out = call(c, "patch", path, {"source_version_id": c["order"].id, **where}, 200)
    assert out["pinpoint"] == "p. 2" and out["pinpoint_missing"] is None
    listed = {d["version_id"] for d in call(c, "get", "order-documents", status=200)}
    assert listed == {c["order"].id, c["paper"].id}
    link(c, bare)
    # On a map it must keep its place.
    call(c, "patch", path, {"source_version_id": None, "source_page": None}, 400)
    call(c, "patch", path, {"scope": ""}, 400)
    call(c, "patch", path, {"status": "complied"}, 200)


def test_a_ruling_can_be_recorded_with_its_place(c):
    body = {"terms": [{"kind": "legal_ruling", "exact_text": "The clause is void", "source_version_id": c["paper"].id,
                       "source_paragraph": "7(a)", "scope": "Clause 4"}]}
    out = call(c, "post", f"applications/{c['app'].id}/determinations", body, 201)
    term = OrderTerm.objects.get(id=out["determination"]["terms"][0]["id"])
    link(c, term, "claim", c["a1"])
    n = node(proof(c, "claim=A1"), f"ruling:{term.id}")
    assert n["source"] is None and "Paper order" in n["sublabel"] and "para. 7(a)" in n["sublabel"]


# ------------------------------------------------------------------ a link is not a finding


def test_reviewing_a_link_changes_only_the_link(c):
    s, _ = step(c, "I1", c["l1"], [("A", "joint", [c["P5"]])])
    before = (OrderTerm.objects.filter(id=c["good"].id).values().get(), type(c["P5"]).objects.filter(id=c["P5"].id).values().get())
    row = link(c, c["good"])
    link(c, c["good"], "inference", s)
    assert row["review_status"] == "proposed"
    out = call(c, "patch", f"analysis/ruling-links/{row['id']}", {"revision": row["revision"], "review_status": "reviewed"}, 200)
    assert out["review_status"] == "reviewed"
    assert before == (OrderTerm.objects.filter(id=c["good"].id).values().get(),
                      type(c["P5"]).objects.filter(id=c["P5"].id).values().get())
    data = proof(c, "claim=A1")
    ruling = node(data, f"ruling:{c['good'].id}")
    assert ruling["review_status"] is None
    assert ruling["sublabel"] == "Made by the court · Reasons for judgment (version 1), p. 2, para. 42"
    assert ruling["detail"]["scope"] == "Liability only" and "Summary trial" in ruling["detail"]["context"]
    assert ruling["href"] == f"/c/X1/applications/{c['app'].id}?term={c['good'].id}"
    assert ruling["source"] == {"label": "EV-ORDER", "version": 1, "page": 2, "anchor": None}
    edge = next(e for e in data["edges"] if e["id"] == f"ruling:{row['id']}")
    assert edge["review_status"] == "reviewed" and edge["kind"] == "RULING_ON"
    # No other box ever reads as the court's.
    others = json.dumps([n for n in data["nodes"] if n["kind"] != "ruling"]).lower()
    assert "made by the court" not in others and "court finding" not in others
    call(c, "patch", f"analysis/ruling-links/{row['id']}", {"revision": row["revision"], "note": "x"}, 409)
    call(c, "delete", f"analysis/ruling-links/{row['id']}", status=204)
    assert OrderTerm.objects.filter(id=c["good"].id).exists()


def test_a_hidden_order_takes_its_ruling_off_the_map(c):
    link(c, c["good"])
    assert ids(proof(c, "claim=A1"), "ruling") == [f"ruling:{c['good'].id}"]
    seal = Restriction.objects.create(item=c["item"], category=Restriction.Category.SEALED, created_by=c["user"], basis="Synthetic")
    seal.proceedings.add(c["x1"])
    assert ids(proof(c, "claim=A1"), "ruling") == []
    records = json.dumps(call(c, "get", "analysis/court-records", status=200))
    assert "ZQX-COURT-WORDS" not in records
    assert "ZQX-COURT-WORDS" not in "".join(argdown.export(c["x1"], "claim", "A1"))


def test_other_cases_and_duplicates_are_refused(c):
    link(c, c["good"], "claim", c["b1"], status=404)
    link(c, c["good"], "element", c["l_other"], status=404)
    call(c, "post", "analysis/ruling-links", {"term_id": c["good"].id, "target": {"kind": "claim", "id": c["b1"].id}}, 404, "X2")
    call(c, "post", "analysis/relief-bases", {"relief": "R1", "target": {"kind": "element", "id": c["l_other"].id}}, 404)
    row = link(c, c["good"])
    link(c, c["good"], status=409)
    call(c, "patch", f"analysis/ruling-links/{row['id']}", {"note": "x"}, 404, "X2")
    call(c, "delete", f"analysis/ruling-links/{row['id']}", status=404, code="X2")


# ------------------------------------------------------------------ relief


def _with_relief(c):
    ReliefClaim.objects.create(relief=c["r1"], claim=c["a1"])
    for kind, obj in (("element", c["l2"]), ("prop", c["P5"])):
        call(c, "post", "analysis/relief-bases", {"relief": "R1", "target": {"kind": kind, "id": obj.id}, "note": "ZQX-NOTE"}, 201)


def test_relief_shows_its_claims_legal_and_factual_basis_apart_from_the_calculation(c):
    _with_relief(c)
    data = proof(c, "claim=A1")
    n = node(data, f"relief:{c['r1'].id}")
    assert n["record"]["local_id"] == "R1" and "CAD 25,000.00" in n["sublabel"]
    assert "ZQX-CALC" not in json.dumps(data)
    edges = {(e["source"], e["role"]) for e in data["edges"] if e["target"] == n["id"]}
    assert edges == {(f"claim:{c['a1'].id}", None), (f"element:{c['l2'].id}", "legal"), (f"prop:{c['P5'].id}", "factual")}
    row = call(c, "get", "analysis/court-records", status=200)["relief"][0]
    assert row["calculation"].startswith("ZQX-CALC") and {b["kind"] for b in row["bases"]} == {"legal", "factual"}


def test_an_outcome_marked_by_the_user_never_reads_as_the_courts(c):
    _with_relief(c)
    ReliefSought.objects.filter(id=c["r1"].id).update(status="granted")
    n = node(proof(c, "claim=A1"), f"relief:{c['r1'].id}")
    assert "Marked granted in this app" in n["sublabel"]


def test_relief_a_ruling_is_linked_to_is_kept(c):
    link(c, c["good"], "relief", c["r1"])
    assert c["client"].delete("/api/proceedings/X1/relief/R1").status_code in (400, 409)
    assert ReliefSought.objects.filter(id=c["r1"].id).exists()


# ------------------------------------------------------------------ saved views and exports


def test_saved_views_keep_their_places(c):
    _with_relief(c)
    link(c, c["good"])
    view = graph_views.create_view(proceeding=c["x1"], user=c["user"], data={
        "name": "Court", "kind": "proof", "config": {"scope": {"kind": "claim", "id": "A1"}}})
    places = [f"relief:{c['r1'].id}", f"ruling:{c['good'].id}"]
    graph_views.replace_positions(view=view, positions=[{"node_id": x, "x": 5, "y": 6, "pinned": True} for x in places])
    assert set(proof(c, f"claim=A1&view={view.id}")["positions"]) == set(places)


def _snap(c, audience="private", scope=None):
    data, _ = snapshots.build(c["x1"], c["user"], {"kind": "proof", "audience": audience, "scope": scope or {"kind": "claim", "id": "A1"}})
    return data


@pytest.mark.parametrize("scope", [{"kind": "case"}, {"kind": "claim", "id": "A1"}])
def test_exports_carry_relief_and_rulings(c, scope):
    _with_relief(c)
    link(c, c["good"])
    p = _snap(c, scope=scope)["proof"]
    assert [r["local_id"] for r in p["relief"]] == ["R1"] and p["relief"][0]["calculation"].startswith("ZQX-CALC")
    assert len(p["relief"][0]["legal"]) == len(p["relief"][0]["factual"]) == 1
    assert p["rulings"][0]["where"].endswith("p. 2, para. 42") and p["rulings"][0]["links"][0]["review"] == "link proposed"


def test_a_shareable_export_leaves_out_private_work_and_uncleared_orders(c):
    _with_relief(c)
    link(c, c["good"], note="ZQX-NOTE")
    paper = c["term"](exact_text="Paper ruling", source_version=c["paper"], source_page=1, scope="All")
    link(c, paper, "claim", c["a1"], note="ZQX-NOTE")
    text = json.dumps(_snap(c, "shareable"))
    for hidden in ("ZQX-CALC", "ZQX-NOTE", "ZQX-COURT-WORDS", "link proposed"):
        assert hidden not in text
    assert "Paper ruling" in text and "Damages for delay" in text


def test_a_frozen_export_is_withheld_once_its_order_is_sealed(c):
    link(c, c["good"])
    data = _snap(c)
    assert data["proof"]["rulings"] and ("order_term", c["good"].id) in {(r["kind"], r["id"]) for r in data["revisions"]["records"]}
    assert cleared_data(c["x1"], c["user"], "private", data)
    Restriction.objects.create(item=c["item"], category=Restriction.Category.SEALED, created_by=c["user"],
                               basis="Synthetic").proceedings.add(c["x1"])
    assert not cleared_data(c["x1"], c["user"], "private", data)


def test_files_say_what_the_court_made(c):
    _with_relief(c)
    link(c, c["good"])
    data = _snap(c)
    page = export_render.render_html(data).decode()
    assert "Findings and rulings made by the court" in page and "ZQX-COURT-WORDS" in page and "How R1 is worked out" in page
    assert export_render.render_pdf(data).startswith(b"%PDF")


def test_argdown_lists_them_and_reads_back_without_new_findings(c):
    _with_relief(c)
    link(c, c["good"])
    body = max(argdown.export(c["x1"], "claim", "A1"), key=len)
    text = body
    assert "# Relief sought" in text and "# Findings and rulings made by the court" in text and "[R1]:" in text
    assert "R1 legal basis" in text and "R1 factual basis" in text
    before = (ReliefSought.objects.count(), OrderTerm.objects.count(), RulingLink.objects.count(), ReliefBasis.objects.count())
    argdown.import_text(c["x1"], c["user"], body)
    assert before == (ReliefSought.objects.count(), OrderTerm.objects.count(), RulingLink.objects.count(), ReliefBasis.objects.count())


def test_words_for_every_kind_the_court_decides():
    from caseorg_legal.applications import pinpoints

    assert set(court.RULING_WORDS) == set(pinpoints.DECIDED)


def test_new_tables_are_synced():
    from caseorg_core.sync.registry import MUTABLE, REGISTRY

    assert REGISTRY["analysis.ReliefBasis"] == REGISTRY["analysis.RulingLink"] == MUTABLE
