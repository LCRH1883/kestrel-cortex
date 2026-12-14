"""Citation API: format, picker search, table of authorities and inserting it. Synthetic data only."""

import io

import docx
import pytest
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from caseorg_legal.authorities.models import Authority, AuthorityNote, AuthorityPinpoint, PinpointUse
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.drafts.testing import client_for, setup_proceedings
from caseorg_legal.legislation import importer
from caseorg_legal.legislation.models import Instrument, Section, SectionNote, SectionUse
from caseorg_legal.research.models import CitingCaseReview


@pytest.fixture
def user(db, monkeypatch):
    return setup_proceedings(monkeypatch)


@pytest.fixture
def client(user):
    return client_for(user)


@pytest.fixture
def law(user):
    c1 = Proceeding.objects.get(code="C1")
    c2 = Proceeding.objects.get(code="C2")
    bhasin = Authority.objects.create(style_of_cause="Bhasin v. Hrynew (synthetic test)", neutral_citation="2099 SCC 71",
                                      reporter_citation="[2099] 3 S.C.R. 494", court="Supreme Court of Canada",
                                      year=2099, created_by=user)
    pin93 = AuthorityPinpoint.objects.create(authority=bhasin, start="93", proposition="Honest performance.",
                                             created_by=user)
    pin_page = AuthorityPinpoint.objects.create(authority=bhasin, kind="page", start="494",
                                                proposition="Page cite.", verified_on="2099-01-01", created_by=user)
    other = Authority.objects.create(style_of_cause="Aardvark v. Zebra (synthetic test)", neutral_citation="2099 ONCA 1",
                                     created_by=user)
    other_pin = AuthorityPinpoint.objects.create(authority=other, start="4", proposition="Other.", created_by=user)
    code = Instrument.objects.create(kind="act", code="X-46", short_title="Synthetic Criminal Code",
                                     citation="R.S.C. 1985, c. X-46")
    s718 = Section.objects.create(instrument=code, label="718", order=1, text="Purpose of sentencing.", text_sha="a")
    s7181 = Section.objects.create(instrument=code, label="718.1", order=2,
                                   text="A sentence must be proportionate to the gravity of the offence.",
                                   text_sha="b")
    gone = Section.objects.create(instrument=code, label="719", order=3, text="", repealed=True)
    rules = Instrument.objects.create(kind="regulation", code="194", short_title="Rules of Civil Procedure",
                                      citation="R.R.O. 1990, Reg. 194", source="user_file")
    r2004 = Section.objects.create(instrument=rules, label="20.04", order=1, text="Summary judgment.", text_sha="c")
    Section.objects.update(search=importer.search_vector())  # as the importer does
    claim = ClaimIssue.objects.filter(proceeding=c1).first()
    PinpointUse.objects.create(proceeding=c1, pinpoint=pin93, claim=claim, created_by=user)
    SectionUse.objects.create(proceeding=c1, section=s7181, claim=claim, proposition="Proportionality.",
                              text_snapshot="old", snapshot_sha="old-sha", created_by=user)
    AuthorityNote.objects.create(proceeding=c2, authority=other, body="C2 private note", created_by=user)
    SectionNote.objects.create(proceeding=c2, section=s718, body="C2 private", created_by=user)
    return locals()


def fmt(client, code="C1", **params):
    return client.get(f"/api/proceedings/{code}/cite/format", params)


# ------------------------------------------------------------------ format


def test_format_case_with_pinpoint_and_warnings(client, law, user):
    body = fmt(client, authority=law["bhasin"].id, pinpoint=law["pin93"].id).json()
    assert body["kind"] == "case"
    assert body["text"] == "Bhasin v Hrynew (synthetic test), 2099 SCC 71 at para 93"
    assert body["markdown"] == "*Bhasin v Hrynew (synthetic test)*, 2099 SCC 71 at para 93"
    assert body["segments"][0] == {"text": "Bhasin v Hrynew (synthetic test)", "italic": True}
    assert body["url"] == f"/c/C1/authorities?id={law['bhasin'].id}&pin={law['pin93'].id}"
    assert body["warnings"] == ["Pinpoint not verified against the text"]

    CitingCaseReview.objects.create(authority=law["bhasin"], citation="2100 SCC 1", treatment="overruled")
    body = fmt(client, authority=law["bhasin"].id, pinpoint=law["pin_page"].id).json()
    assert body["text"] == "Bhasin v Hrynew (synthetic test), 2099 SCC 71, [2099] 3 SCR 494 at 494"
    assert body["warnings"] == ["Negative treatment recorded (1)"]


def test_format_short_and_establish(client, law):
    a, p = law["bhasin"].id, law["pin93"].id
    assert fmt(client, authority=a, pinpoint=p, form="short").json()["text"] == "Bhasin at para 93"
    assert fmt(client, authority=a, form="short", short_name="Hrynew").json()["markdown"] == "*Hrynew*"
    body = fmt(client, authority=a, establish_short="1").json()
    assert body["text"].endswith("2099 SCC 71 [Bhasin]")
    assert body["markdown"].endswith("\\[*Bhasin*\\]")


def test_format_refuses_bad_input(client, law):
    assert fmt(client, authority=law["bhasin"].id, pinpoint=law["other_pin"].id).status_code == 404
    assert fmt(client, authority=999999).status_code == 404
    assert fmt(client, section=999999).status_code == 404
    assert fmt(client, authority=law["bhasin"].id, form="long").status_code == 400
    assert fmt(client).status_code == 400
    assert fmt(client, code="NOPE", authority=law["bhasin"].id).status_code == 404


def test_format_section(client, law):
    body = fmt(client, section=law["s7181"].id).json()
    assert body["kind"] == "legislation"
    assert body["text"] == "Synthetic Criminal Code, RSC 1985, c X-46, s 718.1"
    assert body["url"] == f"/c/C1/legislation?section={law['s7181'].id}"
    assert body["warnings"] == ["Section text changed since it was pinned"]
    # The change was pinned in C1; C2 has no use of it.
    assert fmt(client, code="C2", section=law["s7181"].id).json()["warnings"] == []
    assert fmt(client, section=law["s7181"].id, form="short").json()["text"] == "Synthetic Criminal Code, s 718.1"
    assert fmt(client, section=law["gone"].id).json()["warnings"] == ["Repealed section"]
    body = fmt(client, section=law["r2004"].id).json()
    assert body["text"] == "Rules of Civil Procedure, RRO 1990, Reg 194, r 20.04"
    assert body["warnings"] == ["Unofficial text — check the official version"]


# ------------------------------------------------------------------ search


def search(client, code="C1", **params):
    resp = client.get(f"/api/proceedings/{code}/cite/search", params)
    assert resp.status_code == 200, resp.content
    return resp.json()["results"]


def test_search_cases_in_case_first_with_pinpoints_nested(client, law):
    rows = [r for r in search(client, q="synthetic test", kind="case")]
    a, o = law["bhasin"].id, law["other"].id
    assert [(r["authority_id"], r.get("pinpoint_id"), r["in_case"]) for r in rows] == [
        (a, None, True), (a, law["pin93"].id, True), (a, law["pin_page"].id, False),
        (o, None, False), (o, law["other_pin"].id, False),
    ]
    assert rows[0]["label"] == "Bhasin v Hrynew (synthetic test), 2099 SCC 71"
    assert rows[1]["label"] == "Bhasin v Hrynew (synthetic test) at para 93"
    assert rows[1]["preview"] == "Honest performance."
    assert all(r["kind"] == "case" for r in rows)
    # In C2 the other authority is noted, so it comes first; C1's use does not count there.
    rows = search(client, code="C2", q="synthetic test", kind="case")
    assert [(r["authority_id"], r["in_case"]) for r in rows if "pinpoint_id" not in r] == [(o, True), (a, False)]


def test_search_never_matches_another_proceedings_notes(client, law):
    assert search(client, code="C2", q="private note", kind="case")[0]["authority_id"] == law["other"].id
    assert search(client, code="C1", q="private note", kind="case") == []
    assert search(client, code="C1", q="C2 private", kind="legislation") == []


def test_search_legislation(client, law):
    rows = search(client, q="synthetic criminal", kind="legislation")
    assert rows[0] == {
        "kind": "legislation", "section_id": law["s7181"].id, "label": "Synthetic Criminal Code, s 718.1",
        "sublabel": "RSC 1985, c X-46", "preview": "A sentence must be proportionate to the gravity of the offence.",
        "in_case": True,
    }
    # an exact section by title and label
    rows = search(client, q="Synthetic Criminal Code s 718", kind="legislation")
    assert [(r["section_id"], r["in_case"]) for r in rows][:2] == [(law["s7181"].id, True), (law["s718"].id, False)]
    # full-text matches after this proceeding's own
    rows = search(client, q="proportionate gravity", kind="legislation")
    assert [r["section_id"] for r in rows] == [law["s7181"].id]
    rows = search(client, q="summary judgment", kind="legislation")
    assert [(r["section_id"], r["in_case"], r["label"]) for r in rows] == [
        (law["r2004"].id, False, "Rules of Civil Procedure, r 20.04")]
    assert all(r["kind"] == "legislation" for r in search(client, q="", kind="legislation"))
    both = search(client, q="", kind="all")
    assert {r["kind"] for r in both} == {"case", "legislation"}


# ------------------------------------------------------------------ table of authorities


def make_draft(user, content, code="C1", title="Citation test"):
    proceeding = Proceeding.objects.get(code=code)
    return draft_services.create_document(proceeding=proceeding, user=user, title=title, content=content,
                                          origin=WorkingDocument.Origin.BLANK)


def draft_text(law, code="C1"):
    a, p, s = law["bhasin"].id, law["pin93"].id, law["s7181"].id
    return (
        f"Good faith: [*Bhasin v Hrynew*, 2099 SCC 71 at para 93](/c/{code}/authorities?id={a}&pin={p}).\n\n"
        f"Again [*Bhasin* at 494](/c/{code}/authorities?id={a}&pin={law['pin_page'].id}) and "
        f"[*Aardvark*](/c/{code}/authorities?id={law['other'].id}).\n\n"
        f"Sentencing: [*Synthetic Criminal Code*, s 718.1](/c/{code}/legislation?section={s}), "
        f"[s 718](/c/{code}/legislation?section={law['s718'].id}), [r 20.04][r].\n\n"
        f"Broken: [gone](/c/{code}/authorities?id=999999), [wrong pin](/c/{code}/authorities?id={a}"
        f"&pin={law['other_pin'].id}), [other case](/c/C2/authorities?id={a}), "
        f"[CanLII](https://www.canlii.org/x).\n\n"
        f"[r]: /c/{code}/legislation?section={law['r2004'].id}\n"
    )


def toa(client, draft_id, code="C1"):
    resp = client.get(f"/api/proceedings/{code}/drafts/{draft_id}/authorities")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_table_of_authorities_markdown(client, user, law):
    doc = make_draft(user, draft_text(law))
    body = toa(client, doc.id)
    assert body["revision"] == 1
    assert [c["citation_text"] for c in body["cases"]] == [
        "Aardvark v Zebra (synthetic test), 2099 ONCA 1", "Bhasin v Hrynew (synthetic test), 2099 SCC 71"]
    bhasin = body["cases"][1]
    assert bhasin["pinpoints"] == ["para 93", "p 494"] and bhasin["cited_count"] == 2
    assert bhasin["citation_markdown"] == "*Bhasin v Hrynew (synthetic test)*, 2099 SCC 71"
    assert bhasin["url"] == f"/c/C1/authorities?id={law['bhasin'].id}"
    assert bhasin["warnings"] == ["Pinpoint not verified against the text"]
    assert body["cases"][0]["pinpoints"] == [] and body["cases"][0]["cited_count"] == 1
    assert [(l["citation_text"], l["sections"], l["cited_count"]) for l in body["legislation"]] == [
        ("Rules of Civil Procedure, RRO 1990, Reg 194", ["r 20.04"], 1),
        ("Synthetic Criminal Code, RSC 1985, c X-46", ["s 718", "s 718.1"], 2),
    ]
    assert body["legislation"][1]["warnings"] == ["Section text changed since it was pinned"]
    assert body["legislation"][1]["url"] == f"/c/C1/legislation?inst={law['code'].id}"
    a = law["bhasin"].id
    assert body["unresolved"] == [
        {"href": "/c/C1/authorities?id=999999", "text": "gone"},
        {"href": f"/c/C1/authorities?id={a}&pin={law['other_pin'].id}", "text": "wrong pin"},
        {"href": f"/c/C2/authorities?id={a}", "text": "other case"},
    ]


def test_table_is_scoped_to_the_proceeding(client, user, law):
    # A C1 draft cannot be read from C2; links to C1 in a C2 draft are unresolved, with nothing looked up.
    doc = make_draft(user, draft_text(law))
    assert client.get(f"/api/proceedings/C2/drafts/{doc.id}/authorities").status_code == 404
    doc2 = make_draft(user, draft_text(law), code="C2")
    body = toa(client, doc2.id, code="C2")
    # Only the link written for C2 resolves; every C1 link is unresolved, exactly as written.
    assert [(c["authority_id"], c["cited_count"], c["pinpoints"]) for c in body["cases"]] == [
        (law["bhasin"].id, 1, [])]
    assert body["legislation"] == []
    assert len(body["unresolved"]) == 8
    assert all(set(u) == {"href", "text"} and "/c/C1/" in u["href"] for u in body["unresolved"])
    # The same draft written for C2 resolves, and C1's changed-pin warning does not show there.
    doc3 = make_draft(user, draft_text(law, code="C2"), code="C2")
    body = toa(client, doc3.id, code="C2")
    assert [l["cited_count"] for l in body["legislation"]] == [1, 2]
    assert body["legislation"][1]["warnings"] == []


def _docx_with_links(pairs) -> bytes:
    d = docx.Document()
    for url, text in pairs:
        p = d.add_paragraph("See ")
        rid = p.part.relate_to(url, RT.HYPERLINK, is_external=True)
        h = OxmlElement("w:hyperlink")
        h.set(qn("r:id"), rid)
        r = OxmlElement("w:r")
        t = OxmlElement("w:t")
        t.text = text
        r.append(t)
        h.append(r)
        p._p.append(h)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_table_of_authorities_word(client, user, law):
    data = _docx_with_links([
        (f"/c/C1/authorities?id={law['bhasin'].id}&pin={law['pin93'].id}", "Bhasin at para 93"),
        (f"/c/C1/legislation?section={law['s7181'].id}", "s 718.1"),
        ("/c/C1/authorities?id=999999", "missing"),
    ])
    proceeding = Proceeding.objects.get(code="C1")
    doc = draft_services.create_document(
        proceeding=proceeding, user=user, title="Word citations", content="text", origin=WorkingDocument.Origin.BLANK,
        document_format=WorkingDocument.Format.DOCX, data=data,
    )
    body = toa(client, doc.id)
    assert [(c["authority_id"], c["pinpoints"]) for c in body["cases"]] == [(law["bhasin"].id, ["para 93"])]
    assert [l["sections"] for l in body["legislation"]] == [["s 718.1"]]
    assert body["unresolved"] == [{"href": "/c/C1/authorities?id=999999", "text": "missing"}]
    resp = client.post(f"/api/proceedings/C1/drafts/{doc.id}/authorities/insert", {}, format="json")
    assert resp.status_code == 400 and "Copy it instead" in resp.json()["detail"]


# ------------------------------------------------------------------ insert


def insert(client, draft_id, code="C1", **body):
    return client.post(f"/api/proceedings/{code}/drafts/{draft_id}/authorities/insert", body, format="json")


def test_insert_appends_then_replaces_and_does_not_count_itself(client, user, law):
    doc = make_draft(user, draft_text(law))
    resp = insert(client, doc.id, parent_revision=1)
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["head_revision"] == 2 and body["revision"]["number"] == 2
    content = WorkingDocument.objects.get(id=doc.id).head.text
    assert content.startswith(draft_text(law).rstrip("\n"))
    tail = content[len(draft_text(law).rstrip("\n")):]
    a, i = law["bhasin"].id, law["code"].id
    assert "## Table of authorities\n\n### Part I – Case law\n\n" in tail
    assert f"- [*Bhasin v Hrynew (synthetic test)*, 2099 SCC 71](/c/C1/authorities?id={a}&toa=1)" in tail
    assert "### Part II – Legislation" in tail
    assert f"- [*Synthetic Criminal Code*, RSC 1985, c X-46](/c/C1/legislation?inst={i}&toa=1), s 718, s 718.1" \
        in tail
    assert body["authorities"]["cases"][1]["cited_count"] == 2

    # The table's own links are not citations.
    after = toa(client, doc.id)
    assert [(c["authority_id"], c["cited_count"]) for c in after["cases"]] == \
        [(law["other"].id, 1), (a, 2)]
    assert len(after["unresolved"]) == 3

    # Inserting again replaces the earlier table (at its place) instead of adding a second one.
    resp = insert(client, doc.id, parent_revision=2, position="start")
    assert resp.status_code == 200, resp.content
    content2 = WorkingDocument.objects.get(id=doc.id).head.text
    assert content2.count("## Table of authorities") == 1
    assert content2 == content


def test_insert_at_start_with_heading_and_conflict(client, user, law):
    doc = make_draft(user, draft_text(law))
    resp = insert(client, doc.id, position="start", heading="Authorities cited", idempotency_key="toa-key-0001")
    assert resp.status_code == 200, resp.content
    head = WorkingDocument.objects.get(id=doc.id).head
    assert head.text.startswith("## Authorities cited\n\n### Part I – Case law")
    assert head.number == 2
    # Replaying the same key returns the same revision.
    resp = insert(client, doc.id, position="start", heading="Authorities cited", idempotency_key="toa-key-0001",
                  parent_revision=1)
    assert resp.status_code == 200 and resp.json()["replayed"] is True
    # A stale parent is kept as a branch and reported as a conflict.
    resp = insert(client, doc.id, parent_revision=1)
    assert resp.status_code == 409
    assert resp.json()["head_revision"] == 2
    assert WorkingDocument.objects.get(id=doc.id).head.number == 2


def test_insert_refuses_empty_and_other_proceeding(client, user, law):
    doc = make_draft(user, "No citations here.")
    resp = insert(client, doc.id)
    assert resp.status_code == 400
    assert insert(client, doc.id, code="C2").status_code == 404
    assert insert(client, doc.id, parent_revision=99).status_code == 404
    assert insert(client, doc.id, position="middle").status_code == 400
    assert WorkingDocument.objects.get(id=doc.id).head.number == 1
