"""Provincial laws through the API: catalogue, import, refresh, upload, fallbacks, filters, AI tools, logging.

All HTTP is faked (`provinces` fixture); real sockets are blocked by conftest.
"""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError

from caseorg_core.ai.services.tools import TOOL_DEFINITIONS, dispatch_tool
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_core.cases.models import ClaimIssue
from caseorg_legal.research.models import ResearchRequestLog, ResearchSettings

from . import provincial
from .conftest import fixture_bytes, http_error
from .models import Instrument, ProvincialCatalogueEntry, Section

ON_DOC = provincial.ONTARIO_DOC_URL.format(folder="statute", ref="02l24")
BC_DOC = provincial.BCLAWS_DOC_URL.format(ref="12013_01")


def _enable_a2aj(on: bool = True) -> None:
    s = ResearchSettings.load()
    s.a2aj_enabled = on
    s.save()


def _import(client, **body):
    return client.post("/api/legislation/provinces/import", body, format="json")


def _assert_all_logged(fake) -> None:
    """Every outbound request the fakes saw has a ResearchRequestLog row."""
    rows = list(ResearchRequestLog.objects.exclude(params__has_key="refused"))
    assert len(rows) == len(fake.urls), (len(rows), fake.urls)
    by_provider = {"ontario": 0, "bclaws": 0, "a2aj": 0}
    for r in rows:
        by_provider[r.provider] += 1
    assert by_provider["ontario"] == fake.count("ontario.ca")
    assert by_provider["bclaws"] == fake.count("bclaws.gov.bc.ca")
    assert by_provider["a2aj"] == fake.count("api.a2aj.ca")
    assert all(r.actor == "user" for r in rows)


# ------------------------------------------------------------------ model


def test_same_code_in_two_jurisdictions(db):
    Instrument.objects.create(jurisdiction="ca", kind="act", code="L-12")
    Instrument.objects.create(jurisdiction="ab", kind="act", code="L-12")
    with pytest.raises(IntegrityError):
        Instrument.objects.create(jurisdiction="ab", kind="act", code="L-12")


# ------------------------------------------------------------------ Ontario


def test_ontario_import_409_and_refresh_in_place(world, provinces):  # noqa: F811
    client = world["client"]
    resp = _import(client, jurisdiction="on", ref="02l24")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    for key in ("id", "jurisdiction", "kind", "code", "short_title", "citation", "section_count", "source",
                "structured", "currency_date"):
        assert key in body
    assert body["jurisdiction"] == "on" and body["kind"] == "act" and body["code"] == "02l24"
    assert body["source"] == "ontario_api" and body["structured"] is True and body["currency_date"] == "2024-12-04"
    inst = Instrument.objects.get(id=body["id"])
    assert inst.official_url == "https://www.ontario.ca/laws/statute/02l24"
    assert inst.licence_note.startswith("© King's Printer for Ontario, 2024.")
    assert "not an official version" in inst.licence_note
    assert Section.objects.filter(instrument=inst, search__isnull=True).count() == 0

    detail = client.get(f"/api/legislation/instruments/{inst.id}").json()
    assert detail["licence_note"] == inst.licence_note and detail["unofficial_notice"] == "Not an official version."
    assert detail["jurisdiction"] == "on" and detail["source_ref"] == "02l24"
    s5 = Section.objects.get(instrument=inst, label="5")
    sec = client.get(f"/api/legislation/sections/{s5.id}").json()
    assert sec["instrument"]["jurisdiction"] == "on" and sec["heading"] == "Discovery"

    again = _import(client, jurisdiction="on", ref="02l24")
    assert again.status_code == 409 and again.json()["imported_instrument_id"] == inst.id
    assert provinces.count("doc-search") == 1  # the 409 is decided before any request

    claim = ClaimIssue.objects.filter(proceeding=world["C1"]).first()
    s1 = Section.objects.get(instrument=inst, label="1")
    for s in (s5, s1):
        r = client.post(f"/api/proceedings/C1/legislation/sections/{s.id}/uses",
                        {"claim": claim.local_id, "proposition": "Discoverability."}, format="json")
        assert r.status_code == 201, r.content
    changed = fixture_bytes("on_statute_02l24.json").replace(b"A claim is <span>discovered</span>",
                                                              b"A claim is <span>found</span>")
    assert changed != fixture_bytes("on_statute_02l24.json")
    provinces.routes[ON_DOC] = changed
    resp = client.post(f"/api/legislation/instruments/{inst.id}/refresh")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["id"] == inst.id and body["changed_pinned"] == 1 and "changed since pinned" in body["message"]
    assert body["stats"]["updated"] == 1 and body["stats"]["created"] == 0
    s5.refresh_from_db()
    assert "A claim is found" in s5.text
    ctx = client.get(f"/api/proceedings/C1/legislation/sections/{s5.id}/context").json()
    assert [u["changed_since_pinned"] for u in ctx["uses"]] == [True]
    ctx = client.get(f"/api/proceedings/C1/legislation/sections/{s1.id}/context").json()
    assert [u["changed_since_pinned"] for u in ctx["uses"]] == [False]
    # Ontario requests are spaced at least a second apart.
    assert provinces.sleeps and all(0 < x <= provincial.ONTARIO_SPACING_S for x in provinces.sleeps)
    _assert_all_logged(provinces)


def test_ontario_regulation_kind_from_id_and_errors(world, provinces):  # noqa: F811
    client = world["client"]
    resp = _import(client, jurisdiction="on", ref="900194")
    assert resp.status_code == 201, resp.content
    assert resp.json()["kind"] == "regulation" and resp.json()["citation"] == "R.R.O. 1990, Reg. 194"
    assert _import(client, jurisdiction="on", ref="../etc").status_code == 400
    missing = _import(client, jurisdiction="on", ref="99z99")
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
    provinces.routes[provincial.ONTARIO_DOC_URL.format(folder="statute", ref="03x01")] = b'{"title": "x"}'
    bad = _import(client, jurisdiction="on", ref="03x01")
    assert bad.status_code == 502 and "missing 'content'" in bad.json()["detail"]
    assert _import(client, jurisdiction="qc", ref="x").status_code == 400
    _assert_all_logged(provinces)


def test_ontario_catalogue_refresh_then_offline(world, provinces, monkeypatch):  # noqa: F811
    client = world["client"]
    empty = client.get("/api/legislation/provinces/catalogue?jurisdiction=on").json()
    assert empty["results"] == [] and empty["refreshed_at"] is None and empty["online"] is False

    resp = client.post("/api/legislation/provinces/catalogue/refresh", {"jurisdiction": "on"}, format="json")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["count"] == 6 and body["refreshed_at"]
    assert ProvincialCatalogueEntry.objects.filter(jurisdiction="on").count() == 6
    assert provinces.count("sitemap") == 2
    assert client.post("/api/legislation/provinces/catalogue/refresh", {"jurisdiction": "bc"},
                       format="json").status_code == 400

    # Offline from here: browsing the stored catalogue needs no network.
    monkeypatch.setattr(provincial, "_urlopen", lambda *a, **k: pytest.fail("network used"))
    page = client.get("/api/legislation/provinces/catalogue?jurisdiction=on&q=limitations&kind=act").json()
    assert page["source"] == "ontario_sitemap" and page["online"] is False and page["refreshed_at"]
    assert [r["ref"] for r in page["results"]] == ["02l24"]
    row = page["results"][0]
    assert row == {"jurisdiction": "on", "kind": "act", "title": "Limitations Act, 2002",
                   "citation": "S.O. 2002, c. 24, Sched. B", "ref": "02l24",
                   "official_url": "https://www.ontario.ca/laws/statute/02l24", "currency_date": "2024-12-04",
                   "imported_instrument_id": None}
    regs = client.get("/api/legislation/provinces/catalogue?jurisdiction=on&kind=regulation").json()
    assert [r["ref"] for r in regs["results"]] == ["900194"]

    monkeypatch.setattr(provincial, "_urlopen", provinces)
    inst_id = _import(client, jurisdiction="on", ref="02l24").json()["id"]
    page = client.get("/api/legislation/provinces/catalogue?jurisdiction=on&q=02l24").json()
    assert page["results"][0]["imported_instrument_id"] == inst_id
    _assert_all_logged(provinces)


# ------------------------------------------------------------------ British Columbia


def test_bc_import_from_bclaws(world, provinces):  # noqa: F811
    resp = _import(world["client"], jurisdiction="bc", ref="12013_01", citation="SBC 2012, c 13")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["source"] == "bclaws_xml" and body["structured"] is True and body["code"] == "12013_01"
    assert "message" not in body
    inst = Instrument.objects.get(id=body["id"])
    assert inst.licence_note.startswith(provincial.BC_LICENCE)
    assert inst.official_url == "https://www.bclaws.gov.bc.ca/civix/document/id/complete/statreg/12013_01"
    assert provinces.count("api.a2aj.ca") == 0
    _assert_all_logged(provinces)


def test_bc_down_falls_back_to_a2aj_only_when_enabled(world, provinces):  # noqa: F811
    client = world["client"]
    provinces.routes[BC_DOC] = http_error(BC_DOC, 502)
    resp = _import(client, jurisdiction="bc", ref="12013_01", citation="SBC 2012, c 13")
    assert resp.status_code == 502
    detail = resp.json()["detail"]
    assert "BC Laws is not answering right now (502)" in detail and "turn on A2AJ research in Settings" in detail
    assert provinces.count("api.a2aj.ca") == 0 and not Instrument.objects.filter(jurisdiction="bc").exists()

    _enable_a2aj()
    resp = _import(client, jurisdiction="bc", ref="12013_01", citation="SBC 2012, c 13")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["source"] == "a2aj" and body["structured"] is False and body["code"] == "12013_01"
    assert "A2AJ's unofficial text was imported instead" in body["message"]
    inst = Instrument.objects.get(id=body["id"])
    assert inst.source_ref == "SBC 2012, c 13" and inst.citation == "SBC 2012, c 13"
    assert "Text obtained from A2AJ" in inst.licence_note and inst.licence_note.startswith(provincial.BC_LICENCE)
    assert Section.objects.get(instrument=inst, label="6").heading == "Basic limitation period"
    assert _import(client, jurisdiction="bc", ref="12013_01").status_code == 409

    # Refresh uses the same source (A2AJ), in place.
    before = set(Section.objects.filter(instrument=inst).values_list("id", flat=True))
    resp = client.post(f"/api/legislation/instruments/{inst.id}/refresh")
    assert resp.status_code == 200, resp.content
    assert resp.json()["stats"] == {"created": 0, "updated": 0, "deleted": 0, "kept": 0}
    assert set(Section.objects.filter(instrument=inst).values_list("id", flat=True)) == before
    _assert_all_logged(provinces)


def test_bc_timeout_without_citation_says_what_to_do(world, provinces):  # noqa: F811
    _enable_a2aj()
    provinces.routes[BC_DOC] = TimeoutError("slow")
    resp = _import(world["client"], jurisdiction="bc", ref="12013_01")
    assert resp.status_code == 502 and "import the law by its citation" in resp.json()["detail"]


# ------------------------------------------------------------------ Alberta


def test_alberta_needs_a2aj(world, provinces):  # noqa: F811
    client = world["client"]
    resp = _import(client, jurisdiction="ab", citation="RSA 2000, c L-12")
    assert resp.status_code == 403 and resp.json()["code"] == "research_disabled"
    assert provinces.urls == []
    cat = client.get("/api/legislation/provinces/catalogue?jurisdiction=ab&q=limitations")
    assert cat.status_code == 403 and cat.json()["code"] == "research_disabled"

    _enable_a2aj()
    cat = client.get("/api/legislation/provinces/catalogue?jurisdiction=ab&q=limitations").json()
    assert cat["online"] is True and cat["source"] == "a2aj" and cat["refreshed_at"] is None
    assert cat["results"][0]["citation"] == "RSA 2000, c L-12" and cat["results"][0]["ref"] == "RSA 2000, c L-12"
    assert cat["results"][0]["official_url"].startswith("https://kings-printer.alberta.ca/")
    resp = _import(client, jurisdiction="ab", ref=cat["results"][0]["ref"])
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["jurisdiction"] == "ab" and body["source"] == "a2aj" and body["structured"] is False
    inst = Instrument.objects.get(id=body["id"])
    assert inst.licence_note.startswith("© Alberta King's Printer") and "kings-printer.alberta.ca" in inst.official_url
    labels = list(Section.objects.filter(instrument=inst).values_list("label", flat=True))
    assert labels == ["1", "3"]
    assert Section.objects.get(instrument=inst, label="3").text.startswith("(1) Subject to section 11")
    cat = client.get("/api/legislation/provinces/catalogue?jurisdiction=ab&q=limitations").json()
    assert cat["results"][0]["imported_instrument_id"] == inst.id
    bc = client.get("/api/legislation/provinces/catalogue?jurisdiction=bc&q=limitation").json()
    assert bc["results"][0]["ref"] == "12013_01" and bc["results"][0]["citation"] == "SBC 2012, c 13"
    assert not any("kings-printer" in u for u in provinces.urls)  # never fetched from Alberta's site
    _assert_all_logged(provinces)


# ------------------------------------------------------------------ upload


def test_upload_saved_page(world, provinces):  # noqa: F811
    client = world["client"]
    page = (b"<html><body><h1>Limitations Act</h1><h4>Definitions</h4><p>1 In this Act,</p>"
            b"<h4>Limitation periods</h4><p>3(1) Subject to section 11, a claimant ...</p></body></html>")
    form = {"jurisdiction": "ab", "kind": "act", "title": "Limitations Act", "citation": "RSA 2000, c L-12",
            "official_url": "https://kings-printer.alberta.ca/documents/Acts/L12.pdf",
            "file": SimpleUploadedFile("limitations.html", page, content_type="text/html")}
    resp = client.post("/api/legislation/provinces/upload", form, format="multipart")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["source"] == "user_file" and body["structured"] is False and "message" in body
    assert body["section_count"] == 2
    inst = Instrument.objects.get(id=body["id"])
    assert "uploaded by the user" in inst.licence_note
    assert client.post(f"/api/legislation/instruments/{inst.id}/refresh").status_code == 400

    form["file"] = SimpleUploadedFile("limitations.html", page.replace(b"a claimant", b"the claimant"))
    again = client.post("/api/legislation/provinces/upload", form, format="multipart")
    assert again.status_code == 200 and again.json()["id"] == inst.id  # a new upload replaces it in place

    form["file"] = SimpleUploadedFile("law.exe", b"MZ\x00\x00")
    bad = client.post("/api/legislation/provinces/upload", form, format="multipart")
    assert bad.status_code == 400 and bad.json()["code"] == "bad_file"
    form["file"] = SimpleUploadedFile("big.html", b"<p>x</p>" * (provincial.MAX_UPLOAD_BYTES // 8 + 1))
    assert client.post("/api/legislation/provinces/upload", form, format="multipart").status_code == 400
    form["file"] = SimpleUploadedFile("law.html", page)
    form["official_url"] = "javascript:alert(1)"
    assert client.post("/api/legislation/provinces/upload", form, format="multipart").status_code == 400
    assert provinces.urls == []  # uploads never use the network


# ------------------------------------------------------------------ filters, AI tools, federal refresh


def test_jurisdiction_filters_search_and_ai_tools(world, provinces):  # noqa: F811
    client = world["client"]
    assert _import(client, jurisdiction="on", ref="02l24").status_code == 201
    assert _import(client, jurisdiction="bc", ref="12013_01").status_code == 201
    fed = Instrument.objects.create(jurisdiction="ca", kind="act", code="L-1", short_title="Federal Limits")
    Section.objects.create(instrument=fed, label="1", text="A limitation period for federal claims.")
    from .importer import search_vector

    Section.objects.filter(instrument=fed).update(search=search_vector())

    rows = client.get("/api/legislation/instruments?jurisdiction=on").json()["results"]
    assert [r["code"] for r in rows] == ["02l24"] and rows[0]["jurisdiction"] == "on"
    assert len(client.get("/api/legislation/instruments").json()["results"]) == 3
    assert len(client.get("/api/legislation/instruments?jurisdiction=zz").json()["results"]) == 3

    hits = client.get("/api/proceedings/C1/legislation/search?q=limitation&jurisdiction=bc").json()["results"]
    assert hits and {h["jurisdiction"] for h in hits} == {"bc"}
    hits = client.get("/api/proceedings/C1/legislation/search?q=limitation").json()["results"]
    assert {h["jurisdiction"] for h in hits} == {"ca", "on", "bc"}

    names = {t["name"]: t for t in TOOL_DEFINITIONS}
    for name in ("search_legislation", "read_legislation_section"):
        assert names[name]["inputSchema"]["properties"]["jurisdiction"]["enum"] == ["ca", "on", "bc", "ab"]
    urls_before = len(provinces.urls)
    out = dispatch_tool("search_legislation", {"query": "limitation", "jurisdiction": "on"}, user=world["user"],
                        proceeding=world["C1"])
    assert out["results"] and {r["jurisdiction"] for r in out["results"]} == {"on"}
    out = dispatch_tool("search_legislation", {"query": "limitation", "jurisdiction": "qc"}, user=world["user"],
                        proceeding=world["C1"])
    assert out.get("code") == "bad_input" or out.get("error")
    out = dispatch_tool("read_legislation_section", {"instrument_code": "02l24", "label": "4", "jurisdiction": "on"},
                        user=world["user"], proceeding=world["C1"])
    assert out.get("code") == "not_found" or out.get("error")  # 4 is not in the trimmed fixture
    out = dispatch_tool("read_legislation_section", {"instrument_code": "SBC 2012, c. 13", "label": "6"},
                        user=world["user"], proceeding=world["C1"])
    assert out["jurisdiction"] == "bc" and out["heading"] == "Basic limitation period"
    assert out["licence_note"].startswith(provincial.BC_LICENCE)
    out = dispatch_tool("read_legislation_section", {"instrument_code": "02l24", "label": "5"},
                        user=world["user"], proceeding=world["C1"])
    assert out["jurisdiction"] == "on" and out["consolidated_to"] == "2024-12-04"
    assert len(provinces.urls) == urls_before  # AI tools stay offline

    assert client.post(f"/api/legislation/instruments/{fed.id}/refresh").status_code == 400


def test_federal_import_leaves_provincial_laws_alone(world, provinces, github):  # noqa: F811
    from . import importer

    _import(world["client"], jurisdiction="on", ref="02l24")
    row = importer.queue_import(user=None, include_regulations=False)
    importer.run_import(row.id)
    row.refresh_from_db()
    assert row.status == "ready", row.message
    assert Instrument.objects.filter(jurisdiction="on", code="02l24").exists()
    assert row.counts["acts"] == 3  # federal only
    fed = Instrument.objects.get(jurisdiction="ca", code="C-46")
    assert fed.source == "justice_xml" and fed.licence_note.startswith("Contains information licensed")


def test_upload_size_cap_constant_matches_contract():
    assert provincial.MAX_UPLOAD_BYTES == 20 * 1024 * 1024
    assert "© King's Printer for Ontario, 2026." in json.dumps(provincial.licence_note("on", year=2026),
                                                                ensure_ascii=False)
