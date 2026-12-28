"""Import (idempotent, re-import in place), search, per-proceeding notes/uses, AI tools. No real network."""

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from caseorg_core.ai.services.tools import TOOL_DEFINITIONS, dispatch_tool
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import Argument
from caseorg_core.cases.models import ClaimIssue

from . import fetch, importer, services
from .conftest import SHA2, fixture_bytes
from .models import Instrument, LegislationSource, Section, SectionNote, SectionUse


def _import(user=None, include_regulations=False) -> LegislationSource:
    row = importer.queue_import(user=user, include_regulations=include_regulations)
    importer.run_import(row.id)
    row.refresh_from_db()
    return row


def _section(code: str, label: str) -> Section:
    return Section.objects.get(instrument__code=code, label=label)


@pytest.fixture
def loaded(world, github):  # noqa: F811
    row = _import(world["user"])
    assert row.status == "ready", row.message
    return {**world, "github": github, "source": row}


# ------------------------------------------------------------------ import


def test_import_reads_acts_only_and_is_idempotent(db, github):
    row = _import()
    assert row.status == "ready" and row.progress == 100 and row.commit_sha == "1" * 40
    assert row.counts["acts"] == 3 and row.counts["regulations"] == 0
    assert row.counts["rejected_members"] == [] and row.counts["parse_failures"] == []
    assert set(Instrument.objects.values_list("code", flat=True)) == {"A-1.3", "C-46", "F-12"}
    cc = Instrument.objects.get(code="C-46")
    assert cc.official_url == "https://laws-lois.justice.gc.ca/eng/acts/C-46/"
    assert cc.citation == "R.S.C. 1985, c. C-46" and str(cc.in_force_start) == "2026-07-22"
    assert Instrument.objects.get(code="F-12").repealed
    ids = dict(Section.objects.values_list("id", "text_sha"))
    assert Section.objects.filter(search__isnull=True).count() == 0

    again = _import()
    assert again.status == "ready"
    assert again.counts["sections_created"] == 0 and again.counts["sections_updated"] == 0
    assert dict(Section.objects.values_list("id", "text_sha")) == ids


def test_import_with_regulations(db, github):
    row = _import(include_regulations=True)
    assert row.counts["regulations"] == 1
    reg = Instrument.objects.get(kind="regulation")
    assert reg.code == "C.R.C.,_c._1015"
    assert reg.official_url == "https://laws-lois.justice.gc.ca/eng/regulations/C.R.C.,_c._1015/"


def test_reimport_updates_in_place_and_flags_changed_uses(loaded):
    client = loaded["client"]
    s4, s423 = _section("A-1.3", "4"), _section("C-46", "423.3")
    claim = ClaimIssue.objects.filter(proceeding=loaded["C1"]).first()
    for s in (s4, s423):
        resp = client.post(f"/api/proceedings/C1/legislation/sections/{s.id}/uses",
                           {"claim": claim.local_id, "proposition": "Applies here."}, format="json")
        assert resp.status_code == 201, resp.content
        assert resp.json()["changed_since_pinned"] is False
    gone_pinned = _section("A-1.3", "2")
    SectionUse.objects.create(proceeding=loaded["C1"], section=gone_pinned, claim=claim, proposition="Defs",
                              text_snapshot=gone_pinned.text, snapshot_sha=gone_pinned.text_sha,
                              created_by=loaded["user"], role="supporting")
    gone_free = _section("A-1.3", "1")

    xml = fixture_bytes("A-1.3.xml")
    xml = xml.replace(b"The Minister may, by order", b"The Minister shall, by order")
    xml = xml.replace(b"<Label>1</Label>", b"<Label>1A</Label>").replace(b"<Label>2</Label>", b"<Label>2A</Label>")
    loaded["github"].members["eng/acts/A-1.3.xml"] = xml
    loaded["github"].sha = SHA2
    row = _import()
    assert row.status == "ready" and row.commit_sha == SHA2

    s4.refresh_from_db()
    assert "The Minister shall, by order" in s4.text and s4.instrument.source_sha == SHA2
    assert Section.objects.filter(search__isnull=True).count() == 0
    ctx = client.get(f"/api/proceedings/C1/legislation/sections/{s4.id}/context").json()
    assert [u["changed_since_pinned"] for u in ctx["uses"]] == [True]
    ctx = client.get(f"/api/proceedings/C1/legislation/sections/{s423.id}/context").json()
    assert [u["changed_since_pinned"] for u in ctx["uses"]] == [False]
    use = SectionUse.objects.get(section=s4)
    assert "The Minister may, by order" in use.text_snapshot
    # A pinned section that disappeared is kept (and marked repealed); an unpinned one is removed.
    gone_pinned.refresh_from_db()
    assert gone_pinned.repealed
    assert not Section.objects.filter(id=gone_free.id).exists()
    assert _section("A-1.3", "1A") and row.counts["sections_kept_pinned"] == 1


def test_missing_instrument_removed_unless_noted(loaded):
    note_on = _section("F-12", "1") if Section.objects.filter(instrument__code="F-12").exists() else None
    assert note_on is None  # F-12 has no sections; note a C-46 section instead
    SectionNote.objects.create(proceeding=loaded["C1"], section=_section("C-46", "1"), body="keep",
                               created_by=loaded["user"])
    for name in ("eng/acts/F-12.xml", "eng/acts/C-46.xml"):
        del loaded["github"].members[name]
    row = _import()
    assert row.counts["instruments_removed"] == 1
    assert set(Instrument.objects.values_list("code", flat=True)) == {"A-1.3", "C-46"}
    saved = _section("C-46", "1")
    assert saved.missing_from_source and not saved.explicitly_repealed
    loaded["github"].members["eng/acts/C-46.xml"] = fixture_bytes("C-46.xml")
    _import()
    saved.refresh_from_db()
    assert not saved.missing_from_source and saved.case_notes.count() == 1


def test_failed_download_and_redelivered_job(db, github):
    github.error = OSError("offline")
    row = _import()
    assert row.status == "failed" and "Could not reach GitHub" in row.message
    github.error = None
    row = _import()
    assert row.status == "ready"
    importer.run_import(row.id)  # a redelivered task does nothing
    row.refresh_from_db()
    assert row.status == "ready"


def test_bad_xml_is_counted_not_fatal(db, github):
    github.members["eng/acts/X-1.xml"] = b"<Statute><broken></Statute>"
    row = _import()
    assert row.status == "ready" and row.counts["parse_failures"] == ["X-1"]


# ------------------------------------------------------------------ endpoints


def test_status_import_409_and_stale(world, github, django_capture_on_commit_callbacks, monkeypatch):  # noqa: F811
    client = world["client"]
    queued = []
    monkeypatch.setattr(importer, "_enqueue", queued.append)
    st = client.get("/api/legislation/status").json()
    assert st["status"] == "empty" and st["counts"] == {
        "acts": 0, "regulations": 0, "sections": 0, "federal_acts": 0, "federal_regulations": 0,
        "provincial_instruments": 0, "by_jurisdiction": {"ca": 0, "on": 0, "bc": 0, "ab": 0}}
    assert "Open Government Licence – Canada" in st["licence_note"]
    with django_capture_on_commit_callbacks(execute=True):
        resp = client.post("/api/legislation/import", {"include_regulations": False}, format="json")
    assert resp.status_code == 202 and resp.json()["status"] == "queued"
    assert len(queued) == 1
    resp = client.post("/api/legislation/import", {"include_regulations": True}, format="json")
    assert resp.status_code == 409 and resp.json()["status"] == "queued"
    # An import that stopped updating long ago no longer blocks a new one.
    LegislationSource.objects.update(updated_at=timezone.now() - timedelta(hours=2))
    resp = client.post("/api/legislation/import", {}, format="json")
    assert resp.status_code == 202
    assert LegislationSource.objects.filter(status="failed").count() == 1
    importer.run_import(LegislationSource.objects.order_by("-id").first().id)
    st = client.get("/api/legislation/status").json()
    assert st["status"] == "ready" and st["counts"]["acts"] == 3 and st["commit_sha"] == "1" * 40
    assert st["imported_at"] and st["include_regulations"] is False


def test_check_update(loaded):
    client = loaded["client"]
    assert client.post("/api/legislation/check-update").json() == {
        "latest_sha": "1" * 40, "current_sha": "1" * 40, "update_available": False}
    loaded["github"].sha = SHA2
    assert client.post("/api/legislation/check-update").json()["update_available"] is True
    loaded["github"].error = OSError("down")
    assert client.post("/api/legislation/check-update").status_code == 502
    # The import (commit + tarball) and the three checks are each in the request log, with the user.
    from caseorg_legal.research.models import ResearchRequestLog

    rows = list(ResearchRequestLog.objects.filter(provider="github").order_by("id"))
    assert [(r.params["step"], r.ok) for r in rows] == [
        ("latest_commit", True), ("tarball", True), ("latest_commit", True), ("latest_commit", True),
        ("latest_commit", False)]
    assert all(r.user == loaded["user"] for r in rows)


def test_instruments_sections_and_navigation(loaded):
    client = loaded["client"]
    body = client.get("/api/legislation/instruments", {"q": "criminal"}).json()
    assert [r["code"] for r in body["results"]] == ["C-46"] and body["pages"] == 1
    assert body["results"][0]["section_count"] == 4 and body["results"][0]["citation"] == "R.S.C. 1985, c. C-46"
    assert client.get("/api/legislation/instruments", {"kind": "regulation"}).json()["results"] == []
    cc = Instrument.objects.get(code="C-46")
    detail = client.get(f"/api/legislation/instruments/{cc.id}").json()
    assert [t["label"] for t in detail["toc"]] == ["1", "423.2", "423.3", "Form 28.1"]
    assert detail["toc"][3]["repealed"] is True
    s = _section("C-46", "423.2")
    sec = client.get(f"/api/legislation/sections/{s.id}").json()
    assert sec["instrument"]["official_url"] == "https://laws-lois.justice.gc.ca/eng/acts/C-46/"
    assert sec["prev_id"] == _section("C-46", "1").id and sec["next_id"] == _section("C-46", "423.3").id
    assert sec["text"].startswith("(1) Every person commits an offence")
    first = client.get(f"/api/legislation/sections/{_section('C-46', '1').id}").json()
    assert first["prev_id"] is None
    assert client.get("/api/legislation/sections/999999").status_code == 404


def test_search_ranking_and_plain_snippets(loaded):
    client = loaded["client"]
    body = client.get("/api/proceedings/C1/legislation/search", {"q": "religious worship"}).json()
    assert body["results"][0]["instrument_code"] == "C-46" and body["results"][0]["label"] == "423.3"
    snip = body["results"][0]["snippet"]
    assert any(seg["hit"] and seg["text"].lower().startswith("religious") for seg in snip)
    assert all("<" not in seg["text"] and "\x02" not in seg["text"] for seg in snip)
    # Heading (marginal note) matches rank above body-only matches.
    body = client.get("/api/proceedings/C1/legislation/search", {"q": "definitions"}).json()
    assert body["results"][0]["label"] == "2"
    assert client.get("/api/proceedings/C1/legislation/search",
                      {"q": "minister", "kind": "regulation"}).json()["total"] == 0
    only = client.get("/api/proceedings/C1/legislation/search", {"q": "offence", "instrument": "A-1.3"}).json()
    assert only["total"] == 0
    assert client.get("/api/proceedings/C1/legislation/search", {"q": ""}).json()["results"] == []
    assert client.get("/api/proceedings/NOPE/legislation/search", {"q": "x"}).status_code == 404


def test_notes_and_uses_stay_in_their_proceeding(loaded):
    client = loaded["client"]
    s = _section("C-46", "423.3")
    base1 = f"/api/proceedings/C1/legislation/sections/{s.id}"
    base2 = f"/api/proceedings/C2/legislation/sections/{s.id}"
    resp = client.post(f"{base1}/notes", {"body": "Secret strategy for C1"}, format="json")
    assert resp.status_code == 201 and [n["body"] for n in resp.json()["notes"]] == ["Secret strategy for C1"]
    note_id = resp.json()["notes"][0]["id"]
    arg = Argument.objects.filter(proceeding=loaded["C1"]).first()
    resp = client.post(f"{base1}/uses", {"argument_id": arg.id, "role": "limiting",
                                         "proposition": "Narrows the offence."}, format="json")
    assert resp.status_code == 201
    use = resp.json()
    assert use["argument"]["id"] == arg.id and use["role"] == "limiting" and use["claim"] == arg.claim.local_id
    assert client.post(f"{base1}/uses", {"argument_id": arg.id, "proposition": "again"},
                       format="json").status_code == 409
    assert client.post(f"{base1}/uses", {"argument_id": arg.id}, format="json").status_code == 400
    assert client.post(f"{base1}/uses", {"proposition": "no target"}, format="json").status_code == 400

    assert client.get(f"{base2}/context").json() == {"section_id": s.id, "notes": [], "uses": []}
    assert client.patch(f"/api/proceedings/C2/legislation/notes/{note_id}", {"body": "x"},
                        format="json").status_code == 404
    assert client.delete(f"/api/proceedings/C2/legislation/notes/{note_id}").status_code == 404
    assert client.delete(f"/api/proceedings/C2/legislation/uses/{use['id']}").status_code == 404
    # Targets from another proceeding are not found here (claim ids are looked up in this proceeding).
    assert client.post(f"{base1}/uses", {"claim": "ZZ999", "proposition": "x"}, format="json").status_code == 404
    other_arg = Argument.objects.filter(proceeding=loaded["C2"]).first()
    if other_arg is not None:
        assert client.post(f"{base1}/uses", {"argument_id": other_arg.id, "proposition": "x"},
                           format="json").status_code == 404

    resp = client.patch(f"/api/proceedings/C1/legislation/notes/{note_id}", {"body": "Edited"}, format="json")
    assert resp.status_code == 200 and resp.json()["notes"][0]["body"] == "Edited"
    assert client.delete(f"/api/proceedings/C1/legislation/uses/{use['id']}").status_code == 204
    resp = client.delete(f"/api/proceedings/C1/legislation/notes/{note_id}")
    assert resp.status_code == 200 and resp.json()["notes"] == [] and resp.json()["uses"] == []


def test_search_provider_only_finds_this_proceedings_sections(loaded):
    s = _section("C-46", "423.3")
    SectionNote.objects.create(proceeding=loaded["C1"], section=s, body="cemetery protest", created_by=loaded["user"])
    hits = services.search_provider(user=loaded["user"], proceeding=loaded["C1"], query="cemetery",
                                    normalized="cemetery", limit=10)
    assert [h["id"] for h in hits] == [s.id] and hits[0]["url"] == f"/c/C1/legislation?section={s.id}"
    assert hits[0]["title"] == "Criminal Code, s. 423.3"
    assert services.search_provider(user=loaded["user"], proceeding=loaded["C2"], query="cemetery",
                                    normalized="cemetery", limit=10) == []


# ------------------------------------------------------------------ AI tools


def test_ai_tools_offline_and_notes_hidden(loaded):
    names = {t["name"] for t in TOOL_DEFINITIONS}
    assert {"search_legislation", "read_legislation_section"} <= names
    s = _section("C-46", "423.3")
    SectionNote.objects.create(proceeding=loaded["C1"], section=s, body="PRIVATE-NOTE-XYZ", created_by=loaded["user"])
    loaded["github"].error = AssertionError("AI tools must not use the network")
    urls_before = list(loaded["github"].urls)

    out = dispatch_tool("search_legislation", {"query": "religious worship", "size": 50},
                        user=loaded["user"], proceeding=loaded["C1"])
    assert out["results"][0]["instrument_code"] == "C-46" and out["results"][0]["label"] == "423.3"
    assert "religious" in out["results"][0]["snippet"].lower() and len(out["results"]) <= 10
    assert dispatch_tool("search_legislation", {"query": ""}, user=loaded["user"],
                         proceeding=loaded["C1"])["code"] == "bad_input"
    assert dispatch_tool("search_legislation", {"query": "x", "kind": "bylaw"}, user=loaded["user"],
                         proceeding=loaded["C1"])["code"] == "bad_input"

    read = dispatch_tool("read_legislation_section", {"instrument_code": "c-46", "label": "423.3"},
                         user=loaded["user"], proceeding=loaded["C1"])
    assert read["text"].startswith("(1) Every person commits an offence") and read["truncated"] is False
    assert read["citation"] == "R.S.C. 1985, c. C-46"
    Section.objects.filter(id=s.id).update(text="y" * 7000)
    read = dispatch_tool("read_legislation_section", {"instrument_code": "C-46", "label": "423.3"},
                         user=loaded["user"], proceeding=loaded["C1"])
    assert len(read["text"]) == 6000 and read["truncated"] is True
    missing = dispatch_tool("read_legislation_section", {"instrument_code": "C-46", "label": "9999"},
                            user=loaded["user"], proceeding=loaded["C1"])
    assert missing["code"] == "not_found"
    assert "PRIVATE-NOTE-XYZ" not in json.dumps([out, read])
    assert loaded["github"].urls == urls_before


def test_ai_search_before_any_import(db, world):  # noqa: F811
    out = dispatch_tool("search_legislation", {"query": "anything"}, user=world["user"], proceeding=world["C1"])
    assert out["results"] == [] and "downloaded" in out["message"]


def test_fetch_is_only_called_by_import_and_check(loaded):
    before = len(loaded["github"].urls)
    client = loaded["client"]
    s = _section("C-46", "1")
    client.get("/api/legislation/status")
    client.get("/api/legislation/instruments")
    client.get(f"/api/legislation/sections/{s.id}")
    client.get("/api/proceedings/C1/legislation/search", {"q": "code"})
    assert len(loaded["github"].urls) == before
    assert fetch.COMMIT_URL in loaded["github"].urls


@pytest.mark.parametrize("bad", [b"<Statute><broken/>", b"<Statute><Identification/><Body/></Statute>"])
def test_incomplete_reimport_preserves_previous_copy_and_skips_removals(loaded, bad):
    old = _section("C-46", "1")
    source = loaded["github"]
    source.members["eng/acts/C-46.xml"] = bad
    source.sha = SHA2
    del source.members["eng/acts/F-12.xml"]
    row = _import()
    assert row.counts["parse_failures"] == ["C-46"]
    assert row.counts["instruments_removed"] == 0 and "incomplete" in row.message.lower()
    assert _section("C-46", "1").id == old.id and Instrument.objects.filter(code="F-12").exists()
    assert services.status_payload()["incomplete"]
    assert services.check_update(user=loaded["user"])["incomplete"]
    assert services.section_detail(_section("C-46", "1"))["instrument"]["source_sha"] == "1" * 40
    assert services.section_detail(_section("A-1.3", "4"))["instrument"]["source_sha"] == SHA2
    source.members["eng/acts/C-46.xml"] = fixture_bytes("C-46.xml")
    assert _import().counts["instruments_removed"] == 1
    assert not services.status_payload()["incomplete"]


def test_empty_regulations_folder_does_not_remove_previously_read_regulations(db, github):
    assert _import(include_regulations=True).status == "ready"
    regs = set(Instrument.objects.filter(kind="regulation").values_list("id", flat=True))
    assert regs
    for name in list(github.members):
        if name.startswith("eng/") and not name.startswith("eng/acts/"):
            del github.members[name]
    row = _import(include_regulations=True)
    assert row.counts["instruments_removed"] == 0 and "incomplete" in row.message.lower()
    assert set(Instrument.objects.filter(kind="regulation").values_list("id", flat=True)) == regs
