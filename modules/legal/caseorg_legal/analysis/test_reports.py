"""Reports (Print & share → Reports): Word, Excel and PDF files of chosen chronology events.

Uses the synthetic world of ``test_snapshots`` (C1: ES 10 Mar, E1 12 Mar, EH 13 Mar on the privileged EV-0901,
E2 14 Mar, a sealed-only event 15 Mar; allegation A12 links E1, E2, EH, ES). As in every other export, the sealed-only
event is out of case work entirely, so no report shows it (the list still shows it, with its account hidden).
"""

import io
import json
import zipfile

import docx
import pytest
from openpyxl import load_workbook
from rest_framework.test import APIClient

from caseorg_legal.binders.models import CourtExhibit
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.chronology import services as chronology

from .models import GraphSnapshot
from .services import export_jobs, report_render, reports
from .test_snapshots import M_HIDDEN_EVENT, M_PRIV_QUOTE, PASSWORD, w  # noqa: F401  (fixture)

EXPORTS = "/api/proceedings/{code}/analysis/exports"
PREVIEW = "/api/proceedings/{code}/analysis/reports/preview"


@pytest.fixture
def api(w, monkeypatch):  # noqa: F811
    monkeypatch.setattr(export_jobs, "enqueue", export_jobs.freeze)
    client = APIClient()
    assert client.login(username="exporter", password=PASSWORD)
    return client


def make(w, kind, audience="private", filters=None, options=None, formats=None):
    req = reports.clean_request(w["c1"], w["user"], {
        "kind": kind, "audience": audience, "filters": filters or {}, "options": options or {},
        **({"formats": formats} if formats else {}),
    })
    data, omitted, documents = reports.collect(w["c1"], w["user"], req)
    files = report_render.render(data, req["formats"], documents)
    return data, omitted, {name: content for name, _mt, content in files}


def docx_text(content: bytes) -> str:
    d = docx.Document(io.BytesIO(content))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts += [c.text for c in row.cells]
    for s in d.sections:
        parts += [p.text for p in s.header.paragraphs]
    return "\n".join(parts)


# ------------------------------------------------------------------ rows = the chronology list


def test_rows_equal_the_chronology_list_for_the_same_filters(w, api):
    for filters, query in (({}, "?mode=strict"), ({"claim": "A12"}, "?claim=A12&mode=strict")):
        listed = api.get(f"/api/proceedings/C1/chronology{query}").json()["events"]
        data, omitted, _ = make(w, "detailed_chronology", filters=filters)
        # The list still shows an event whose only source is sealed (its account hidden); reports, like every export,
        # leave it out entirely. Everything else is the same rows in the same order.
        assert [r["description"] for r in data["rows"]] == [
            e["description"] for e in listed if e["description"] != "Sealed-only event"]
        assert omitted == 0


def test_date_range_and_text_filters(w):
    data, _, _ = make(w, "chronology_table", filters={"date_from": "2024-03-12", "date_to": "2024-03-13"})
    assert [r["description"] for r in data["rows"]] == ["Stop-work instruction given on site",
                                                        f"Meeting {M_HIDDEN_EVENT}"]
    data, _, _ = make(w, "chronology_table", filters={"text": "crane"})
    assert [r["description"] for r in data["rows"]] == ["Crane booking confirmed", "Crane hire cancelled"]


def test_saved_chronology_view_gives_the_grids_rows(w, api):
    from caseorg_core.platform import saved_views

    definition = {"filters": [{"field": "issue", "op": "any", "values": ["A12"]}], "q": "CRANE", "sort": "-date"}
    view, _ = saved_views.create_view(w["user"], w["c1"], "events", title="Crane issues", definition=definition)
    data, _, _ = make(w, "chronology_table", filters={"view_id": view.pk, "text": "ignored when a view is chosen"})
    assert [r["description"] for r in data["rows"]] == ["Crane hire cancelled", "Crane booking confirmed"]
    assert data["filters"] == ["Saved view “Crane issues”"]
    grid = api.get("/api/proceedings/C1/chronology", {"mode": "strict", "sort": "-date",
                                                      "filters": json.dumps(definition["filters"])}).json()["events"]
    assert [r["description"] for r in data["rows"]] == [e["description"] for e in grid if "crane" in e["description"].lower()]
    # The stored request keeps the view's definition as it was when the report was made.
    req = reports.clean_request(w["c1"], w["user"], {"kind": "chronology_table", "audience": "private",
                                                         "filters": {"view_id": view.pk}})
    assert req["filters"]["view"] == {"name": "Crane issues", "filters": definition["filters"], "q": "CRANE", "sort": "-date"}


def test_a_report_follows_a_views_own_order(w):
    from caseorg_core.platform import saved_views

    by_date = {r["description"]: r["id"] for r in chronology.timeline(w["c1"], mode="strict")["events"]}
    wanted = ["Crane hire cancelled", "Crane booking confirmed"]
    view, _ = saved_views.create_view(w["user"], w["c1"], "events", title="Mine", definition={
        "q": "crane", "sort": "custom", "order": [by_date[name] for name in wanted]})
    assert [d for d in by_date if d in wanted] == wanted[::-1]
    data, _, _ = make(w, "chronology_table", filters={"view_id": view.pk})
    assert [r["description"] for r in data["rows"]] == wanted


def test_unknown_or_other_persons_view_is_not_found(w):
    from django.contrib.auth import get_user_model

    from caseorg_core.platform import saved_views
    from caseorg_legal.analysis.services.common import AnalysisError

    other = get_user_model().objects.create_user("someone-else", password=PASSWORD)
    view, _ = saved_views.create_view(other, w["c1"], "events", title="Theirs", definition={"q": "crane"})
    for view_id in (view.pk, 999999):
        with pytest.raises(AnalysisError) as err:
            make(w, "chronology_table", filters={"view_id": view_id})
        assert err.value.status == 404


# ------------------------------------------------------------------ every kind builds


@pytest.mark.parametrize("kind", list(reports.REPORT_KINDS))
def test_each_kind_builds_and_its_files_open(w, kind):
    CourtExhibit.objects.create(proceeding=w["c1"], designation="Exhibit 12", evidence_item=w["a42"].version.evidence_item,
                                status=CourtExhibit.Status.MARKED, hearing="Trial")
    data, _, files = make(w, kind)
    assert set(files) == {f"{kind}.{f}" for f in reports.REPORT_KINDS[kind]}
    for name, content in files.items():
        if name.endswith(".docx"):
            text = docx_text(content)  # reopens with python-docx
            assert "PRIVATE — DO NOT DISTRIBUTE" in text
        elif name.endswith(".xlsx"):
            wb = load_workbook(io.BytesIO(content))
            assert "PRIVATE" in wb.active["A1"].value
        elif name.endswith(".pdf"):
            assert content.startswith(b"%PDF")
    assert data["rows"] and data["kind"] == kind
    if kind == "exhibit_list":
        assert [e["designation"] for e in data["exhibits"]] == ["Exhibit 12"]
    if kind == "document_list":
        assert {d["evidence_label"] for d in data["documents"]} >= {"EV-0042", "EV-0043"}


def test_issue_order_follows_claim_order_and_empty_issues(w):
    ClaimIssue.objects.filter(id=w["a12"].id).update(order=5)
    ClaimIssue.objects.create(proceeding=w["c1"], local_id="A13", title="Crane delay", order=1)
    data, _, files = make(w, "events_by_issue")
    assert [i["local_id"] for i in data["issues"]] == ["A13", "A12"]
    assert data["issues"][0]["rows"] == []
    text = docx_text(files["events_by_issue.docx"])
    assert text.index("A13 Crane delay") < text.index("A12 Contractor told to stop work")
    data, _, _ = make(w, "events_by_issue", options={"empty_issues": False})
    assert [i["local_id"] for i in data["issues"]] == ["A12"]


def test_people_with_events_lists_each_person(w):
    from caseorg_core.chronology.models import EventRole

    from caseorg_core.cases.models import Party

    lee = Party.objects.get(name="Pat Lee")
    EventRole.objects.create(event=w["e1"], party=lee, role="actor")
    data, _, files = make(w, "people_with_events")
    assert [p["name"] for p in data["people"]] == ["Pat Lee"]
    assert "Pat Lee" in docx_text(files["people_with_events.docx"])


# ------------------------------------------------------------------ audience


def test_shareable_leaves_out_not_for_court_items_and_counts_them(w):
    data, omitted, files = make(w, "detailed_chronology", audience="shareable")
    assert omitted == 1  # the event on the privileged source (the sealed-only event is never in any report)
    text = json.dumps(data) + docx_text(files["detailed_chronology.docx"])
    for marker in (M_HIDDEN_EVENT, M_PRIV_QUOTE, "EV-0901", "Sealed-only event"):
        assert marker not in text
    assert "omitted" not in text.lower()
    assert "SHAREABLE COURT EDITION" in text and "PRIVATE" not in text
    private, p_omitted, _ = make(w, "detailed_chronology")
    assert p_omitted == 0 and M_HIDDEN_EVENT in json.dumps(private)


def test_shareable_drops_notes_even_when_asked(w):
    from caseorg_core.chronology.models import EventAccount

    EventAccount.objects.filter(event=w["e1"]).update(notes="ZQX-ACCOUNT-NOTE")
    data, _, _ = make(w, "detailed_chronology", audience="shareable", options={"include_notes": True})
    assert data["options"]["include_notes"] is False and "ZQX-ACCOUNT-NOTE" not in json.dumps(data)
    data, _, files = make(w, "detailed_chronology", options={"include_notes": True})
    assert "ZQX-ACCOUNT-NOTE" in docx_text(files["detailed_chronology.docx"])


def test_header_line_on_every_page_and_quotes_in_brackets(w):
    _, _, files = make(w, "events_by_issue", options={"header_line": "Privileged and confidential"})
    d = docx.Document(io.BytesIO(files["events_by_issue.docx"]))
    assert all("Privileged and confidential · PRIVATE" in s.header.paragraphs[0].text for s in d.sections)
    assert "(“Stop all work on the east wall.”)" in docx_text(files["events_by_issue.docx"])
    _, _, files = make(w, "events_by_issue", options={"quote_sources": False})
    assert "Stop all work on the east wall." not in docx_text(files["events_by_issue.docx"])


def test_cites_link_to_their_documents_and_zip_holds_them(w):
    _, _, files = make(w, "events_by_issue", options={"zip_documents": True})
    rels = docx.Document(io.BytesIO(files["events_by_issue.docx"])).part.rels.values()
    targets = {r.target_ref for r in rels if r.reltype.endswith("/hyperlink")}
    assert "documents/EV-0042-v1.pdf" in targets
    with zipfile.ZipFile(io.BytesIO(files["events_by_issue-pack.zip"])) as z:
        names = z.namelist()
        manifest = json.loads(z.read("manifest.json"))
    assert "events_by_issue.docx" in names and "manifest.json" in names
    # Synthetic blobs have no bytes on disk: listed as not available rather than failing the report.
    assert "documents/EV-0042-v1.pdf" in names or "documents/EV-0042-v1.pdf" in manifest["not_available"]
    _, _, files = make(w, "events_by_issue", options={"link_cites": False})
    rels = docx.Document(io.BytesIO(files["events_by_issue.docx"])).part.rels.values()
    assert not [r for r in rels if r.reltype.endswith("/hyperlink")]


# ------------------------------------------------------------------ spreadsheet safety


def test_xlsx_cells_are_formula_safe(w):
    w["e1"].description = '=HYPERLINK("http://example.invalid","x")'
    w["e1"].save()
    _, _, files = make(w, "events_spreadsheet", options={"header_line": "@risk +1 -2"})
    ws = load_workbook(io.BytesIO(files["events_spreadsheet.xlsx"])).active
    values = [c for row in ws.iter_rows() for c in row if c.value is not None]
    assert all(c.data_type == "s" for c in values)
    assert not any(str(c.value).startswith(("=", "+", "-", "@")) for c in values)
    assert any(c.value == "'=HYPERLINK(\"http://example.invalid\",\"x\")" for c in values)


# ------------------------------------------------------------------ requests and API


def test_bad_requests_are_refused(w):
    from .services.common import AnalysisError

    for raw, status in (
        ({"kind": "events_spreadsheet", "audience": "private", "formats": ["docx"]}, 400),
        ({"kind": "events_by_issue", "audience": "court"}, 400),
        ({"kind": "events_by_issue", "audience": "private", "filters": {"claim": "A99"}}, 404),
        ({"kind": "events_by_issue", "audience": "private", "filters": {"date_from": "12/03/2024"}}, 400),
        ({"kind": "chronology_table", "audience": "private", "options": {"columns": ["secret"]}}, 400),
    ):
        with pytest.raises(AnalysisError) as exc:
            reports.clean_request(w["c1"], w["user"], raw)
        assert exc.value.status == status, raw


def test_make_report_through_exports_and_download(w, api, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        resp = api.post(EXPORTS.format(code="C1"), {
            "kind": "exhibit_list", "audience": "shareable", "filters": {"claim": "A12"},
            "formats": ["xlsx"],
        }, format="json")
    assert resp.status_code == 202, resp.content
    snap = GraphSnapshot.objects.get(local_id=resp.json()["local_id"])
    assert snap.status == "ready"
    detail = api.get(f"{EXPORTS.format(code='C1')}/{snap.local_id}").json()
    assert detail["kind_label"] == "Exhibit list" and detail["omitted_count"] == 1
    assert detail["request"]["filters"]["claim"] == "A12"
    names = [f["name"] for f in detail["files"]]
    assert names == ["exhibit_list.xlsx"]
    got = api.get(detail["files"][0]["href"])
    assert got.status_code == 200 and got.content[:2] == b"PK"


def test_preview_shows_first_page_and_counts(w, api):
    resp = api.post(PREVIEW.format(code="C1"), {
        "kind": "events_by_issue", "audience": "shareable", "filters": {},
        "options": {"header_line": "<b>Draft</b>"},
    }, format="json")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["omitted_count"] == 1 and body["row_count"] == 3
    assert "&lt;b&gt;Draft&lt;/b&gt;" in body["html"] and "<b>Draft</b>" not in body["html"]
    assert M_HIDDEN_EVENT not in body["html"]
    assert api.post(PREVIEW.format(code="NOPE"), {}, format="json").status_code == 404


def test_preview_table_shows_its_first_columns_and_the_report_keeps_all(w, api):
    columns = ["date", "event", "kind", "issues", "sources"]
    body = api.post(PREVIEW.format(code="C1"), {
        "kind": "chronology_table", "audience": "private", "filters": {}, "options": {"columns": columns},
    }, format="json").json()
    head = body["html"].split("<thead>")[1].split("</thead>")[0]
    assert head == "<tr><th>Date</th><th>Event</th><th>Kind</th></tr>"
    assert "The preview shows the first 3 of 5 columns; the report has them all." in body["html"]
    _, _, files = make(w, "chronology_table", options={"columns": columns})
    table = docx.Document(io.BytesIO(files["chronology_table.docx"])).tables[0]
    assert [c.text for c in table.rows[0].cells] == ["Date", "Event", "Kind", "Issues", "Sources"]
    # Three or fewer columns: no note.
    short = api.post(PREVIEW.format(code="C1"), {
        "kind": "chronology_table", "audience": "private", "filters": {}, "options": {"columns": ["date", "event"]},
    }, format="json").json()
    assert "rp-cols" not in short["html"]
