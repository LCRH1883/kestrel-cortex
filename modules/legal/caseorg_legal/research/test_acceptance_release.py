"""Acceptance tests for the legal-research release: the user journeys end to end, through the API.

Each test walks one journey the way the screens do (Django test client, the seeded C1/C2/C3 world), and checks
proceeding isolation along the way. No real network: sockets are refused, and A2AJ, GitHub, Ontario e-Laws and
BC Laws are replaced by in-memory fakes. Every request a fake sees must have a ResearchRequestLog row.

Journeys:
1. Paste a CanLII link → save → case note (offline; CanLII is never contacted).
2. A2AJ off → 403; on → search → read → save with an imported copy → pinpoint anchored to that copy.
3. The browser button (capture): preview → save onto the saved decision → pinned to an argument.
4. AI case-law tools: refused by the guard or the switches; allowed → logged as AI, untrusted.
5. An AI proposal accepted by the user.
6. Treatment check, then the user's review of a citing case.
7. Federal legislation from a fixture tarball → search → pin → re-import with changed text → changed since pinned.
8. Provincial-only install (Ontario from a fixture), told apart from "no federal import yet".
9. A draft citing a case and a section → table of authorities → inserted.
"""

from __future__ import annotations

import json
import socket
from urllib.parse import urlsplit

import pytest

from caseorg_core.ai.services.tools import dispatch_tool
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import Argument
from caseorg_legal.authorities.models import Authority, AuthorityNote, AuthorityPinpoint, PinpointUse
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.citations.services import current_run
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun
from caseorg_legal.legislation import fetch, importer, provincial
from caseorg_legal.legislation.conftest import SHA2, FakeGitHub, FakeProvinces, fixture_bytes
from caseorg_legal.legislation.models import Instrument, Section, SectionNote, SectionUse

from . import a2aj, services
from .models import AuthorityProposal, CitingCaseReview, ResearchRequestLog, ResearchSettings, TreatmentCheck
from .tests import FakeA2AJ, NetworkBlocked

BHASIN_URL = "https://www.canlii.org/en/ca/scc/doc/2014/2014scc71/2014scc71.html"
RUN = {"run_id": "acc-run-1", "provider_name": "Claude (hosted)", "model_id": "claude-opus-5-5"}


# ------------------------------------------------------------------ fakes and fixtures


class ReleaseA2AJ(FakeA2AJ):
    """research.tests.FakeA2AJ, plus the treatment check's citations view of /fetch."""

    citing = ["2016 ONCA 1", "2020 SCC 45", "2021 BCCA 7"]

    def __call__(self, req, timeout=None):
        query = dict(p.split("=", 1) for p in urlsplit(req.full_url).query.split("&") if "=" in p)
        if query.get("include_citations") == "true":
            self.urls.append(req.full_url)
            self.requests.append(req)
            from .tests import FakeResponse

            citation = self.query()["citation"]
            body = {"results": [{
                "dataset": "SCC", "citation_en": citation, "name_en": "Bhasin v. Hrynew",
                "cases_cited_en": [], "cases_citing_en": list(self.citing),
                "cases_citing_en_total": len(self.citing), "cases_citing_en_truncated": False,
                "cases_cited_en_total": 0, "citing_cases_count": len(self.citing),
            }]}
            return FakeResponse(json.dumps(body).encode())
        return super().__call__(req, timeout)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Real sockets fail loudly; every opener starts as one that refuses."""

    def refuse(*args, **kwargs):
        raise NetworkBlocked("A test tried to open a real network connection.")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(a2aj, "_urlopen", lambda *a, **k: refuse())
    monkeypatch.setattr(fetch, "_urlopen", lambda *a, **k: refuse())
    monkeypatch.setattr(provincial, "_urlopen", lambda *a, **k: refuse())
    monkeypatch.setattr(provincial, "_sleep", lambda s: None)
    services.clear_coverage_cache()
    yield
    services.clear_coverage_cache()


@pytest.fixture
def a2aj_fake(monkeypatch):
    f = ReleaseA2AJ()
    monkeypatch.setattr(a2aj, "_urlopen", f)
    return f


@pytest.fixture
def github(monkeypatch):
    f = FakeGitHub()
    monkeypatch.setattr(fetch, "_urlopen", f)
    return f


@pytest.fixture
def provinces(monkeypatch):
    f = FakeProvinces()
    monkeypatch.setattr(provincial, "_urlopen", f)
    return f


@pytest.fixture
def run_imports_inline(monkeypatch):
    """The background worker, run in-process: queue → job, right after commit."""
    monkeypatch.setattr(importer, "_enqueue", importer.run_import)


def _switches(*, a2aj_on: bool, ai_on: bool = False) -> None:
    s = ResearchSettings.load()
    s.a2aj_enabled, s.ai_research_enabled = a2aj_on, ai_on
    s.save()


def _assert_every_request_logged(*fakes) -> None:
    """Each URL a fake answered (or refused) has exactly one ResearchRequestLog row of its provider."""
    rows = list(ResearchRequestLog.objects.exclude(params__has_key="refused"))
    seen = {"a2aj": 0, "github": 0, "ontario": 0, "bclaws": 0}
    for url in (u for f in fakes for u in f.urls):
        host = urlsplit(url).netloc
        key = {"api.a2aj.ca": "a2aj", "api.github.com": "github", "codeload.github.com": "github",
               "www.ontario.ca": "ontario", "www.bclaws.gov.bc.ca": "bclaws"}[host]
        seen[key] += 1
    logged = {k: sum(1 for r in rows if r.provider == k) for k in seen}
    assert logged == seen, (logged, seen)


def _no_case_detail_sent(world, *fakes) -> None:
    """Nothing identifying the case (code, party names, user) appears in any outbound URL."""
    from .guard import party_names_for

    names = [n for code in ("C1", "C2", "C3") for n in party_names_for(world[code])]
    for url in (u for f in fakes for u in f.urls):
        assert "tester" not in url
        for code in ("C1", "C2", "C3"):
            assert f"={code}&" not in url and not url.endswith(f"={code}")
        for name in names:
            assert name.replace(" ", "+") not in url and name.replace(" ", "%20") not in url, (name, url)


# ------------------------------------------------------------------ 1. CanLII link (offline)


def test_paste_canlii_link_save_and_case_note(world, a2aj_fake):
    client = world["client"]
    parsed = client.post("/api/proceedings/C1/authorities/parse-reference",
                         {"text": f"Bhasin v. Hrynew {BHASIN_URL}"}, format="json")
    assert parsed.status_code == 200, parsed.content
    p = parsed.json()
    assert p["kind"] == "canlii_url" and p["existing"] is None
    f = p["fields"]
    assert (f["canlii_db"], f["canlii_case_id"], f["neutral_citation"]) == ("scc", "2014scc71", "2014 SCC 71")

    resp = client.post("/api/proceedings/C1/authorities", {
        "style_of_cause": "Bhasin v. Hrynew", "neutral_citation": f["neutral_citation"], "court": f["court"],
        "year": f["year"], "jurisdiction": f["jurisdiction"], "url": BHASIN_URL, "source": "canlii",
        "canlii_db": f["canlii_db"], "canlii_case_id": f["canlii_case_id"],
    }, format="json")
    assert resp.status_code == 201, resp.content
    aid = resp.json()["id"]
    assert resp.json()["canlii_url"] == BHASIN_URL

    resp = client.post(f"/api/proceedings/C1/authorities/{aid}/case-notes",
                       {"body": "Use for the honest-performance point."}, format="json")
    assert resp.status_code == 201
    assert [n["body"] for n in resp.json()["case_notes"]] == ["Use for the honest-performance point."]

    # Pasting the same link again finds the saved decision; a duplicate save is refused.
    again = client.post("/api/proceedings/C2/authorities/parse-reference", {"text": BHASIN_URL}, format="json").json()
    assert again["existing"]["id"] == aid
    dup = client.post("/api/proceedings/C1/authorities",
                      {"style_of_cause": "Bhasin", "neutral_citation": "2014 SCC 71"}, format="json")
    assert dup.status_code == 409 and dup.json()["existing_id"] == aid

    # Isolation: C2 sees the shared decision but not C1's case note.
    c2 = client.get(f"/api/proceedings/C2/authorities/{aid}").json()
    assert c2["case_notes"] == [] and "honest-performance point" not in json.dumps(c2)

    # Nothing left the app: no A2AJ call, no request log rows.
    assert a2aj_fake.urls == [] and not ResearchRequestLog.objects.exists()


# ------------------------------------------------------------------ 2. A2AJ search → read → save → anchored pinpoint


def _extract_copy(label: str):
    """Run the queued extraction of an imported copy, as the worker would; returns (version, run)."""
    from caseorg_core.documents.models import EvidenceItem

    version = EvidenceItem.objects.get(label=label).versions.get()
    for run in ExtractionRun.objects.filter(version=version, status=ExtractionRun.Status.PENDING):
        jobs.run_extraction(run.id)
    run = current_run(version)
    assert run is not None, "the imported copy has no extracted text"
    return version, run


def test_a2aj_off_then_search_read_save_and_anchor_pinpoint(world, a2aj_fake):
    client = world["client"]
    for resp in (client.get("/api/proceedings/C1/research/search?q=duty+of+honest+performance"),
                 client.get("/api/proceedings/C1/research/document?citation=2014+SCC+71"),
                 client.post("/api/proceedings/C1/research/save", {"citation": "2014 SCC 71"}, format="json")):
        assert resp.status_code == 403 and resp.json()["code"] == "research_disabled"
    assert a2aj_fake.urls == [] and not ResearchRequestLog.objects.exists()

    assert client.patch("/api/research/settings", {"a2aj_enabled": True}, format="json").json()["a2aj_enabled"]

    found = client.get("/api/proceedings/C1/research/search?q=duty+of+honest+performance")
    assert found.status_code == 200, found.content
    assert found.json()["results"][0]["citation"] == "2020 SCC 45"

    doc = client.get("/api/proceedings/C1/research/document?citation=2014+SCC+71&length=60").json()
    assert doc["citation"] == "2014 SCC 71" and doc["unofficial"] is True and doc["has_more"] is True

    saved = client.post("/api/proceedings/C1/research/save",
                        {"citation": "2014 SCC 71", "case_note": "Leading case for C1."}, format="json")
    assert saved.status_code == 201, saved.content
    body = saved.json()
    label = body["imported_label"]
    aid = body["authority"]["id"]
    assert label and body["authority"]["copy"]["label"] == label

    # The copy is extracted like any imported document; select paragraph [2] in it.
    version, run = _extract_copy(label)
    block = next(b for b in run.blocks.order_by("order") if "Honesty is required." in b.text)
    start = block.text.index("Honesty is required.")
    where = {"block": block.block_key} if block.block_key else {"page": block.page}
    anchor = client.post("/api/proceedings/C1/anchors", {
        "label": label, "version": version.number, **where, "start": start, "end": start + len("Honesty is required."),
    }, format="json")
    assert anchor.status_code == 201, anchor.content
    pin = client.post(f"/api/proceedings/C1/authorities/{aid}/pinpoints", {
        "start": "2", "proposition": "Honesty in performance is required.", "anchor_id": anchor.json()["id"],
    }, format="json")
    assert pin.status_code == 201, pin.content
    pinned = pin.json()["pinpoints"][0]
    assert pinned["source"]["label"] == label and pinned["source"]["quote"] == "Honesty is required."

    # Isolation: the copy and the anchored quote are C1's; C2 sees neither, nor C1's note.
    c2 = client.get(f"/api/proceedings/C2/authorities/{aid}").json()
    assert c2["copy"] is None and c2["copy_hidden"] is True and c2["case_notes"] == []
    assert c2["pinpoints"][0]["source"] is None and c2["pinpoints"][0]["source_hidden"] is True
    assert label not in json.dumps(c2) and "Leading case for C1." not in json.dumps(c2)
    # An anchor in C1's copy cannot be used from C2.
    assert client.post(f"/api/proceedings/C2/authorities/{aid}/pinpoints", {
        "start": "2", "proposition": "x", "anchor_id": anchor.json()["id"]}, format="json").status_code == 404

    # Turning A2AJ off again: saved work stays readable, nothing goes out.
    client.patch("/api/research/settings", {"a2aj_enabled": False}, format="json")
    calls = len(a2aj_fake.urls)
    assert client.get(f"/api/proceedings/C1/authorities/{aid}").status_code == 200
    assert client.get("/api/proceedings/C1/research/search?q=x").status_code == 403
    assert len(a2aj_fake.urls) == calls

    _assert_every_request_logged(a2aj_fake)
    _no_case_detail_sent(world, a2aj_fake)
    assert set(ResearchRequestLog.objects.values_list("actor", flat=True)) == {"user"}


# ------------------------------------------------------------------ 3. browser button (capture)


def test_capture_onto_saved_decision_and_pin_to_argument(world, a2aj_fake):
    client = world["client"]
    arg = Argument.objects.filter(proceeding=world["C1"]).first()
    assert arg is not None
    bhasin = Authority.objects.create(style_of_cause="Bhasin v. Hrynew", neutral_citation="2014 SCC 71",
                                      canlii_db="scc", canlii_case_id="2014scc71", created_by=world["user"])
    preview = client.post("/api/proceedings/C1/authorities/capture-preview", {
        "url": BHASIN_URL, "title": "Bhasin v. Hrynew, 2014 SCC 71 (CanLII), [2014] 3 SCR 494 | CanLII",
        "selection": "[93] A new common law duty of honest performance applies to all contracts.",
    }, format="json")
    assert preview.status_code == 200, preview.content
    pv = preview.json()
    assert pv["existing"]["id"] == bhasin.id and pv["paragraph"] == {"start": "93", "end": ""}
    assert pv["style_of_cause"] == "Bhasin v. Hrynew"

    saved = client.post("/api/proceedings/C1/authorities/capture", {
        "authority_id": bhasin.id,
        "pinpoint": {"start": "93", "proposition": "Parties must not lie about performance.", "quote": pv["quote"]},
        "case_note": "Captured from CanLII.", "attach": {"argument_id": arg.id, "role": "supporting"},
    }, format="json")
    assert saved.status_code == 201, saved.content
    out = saved.json()
    use = PinpointUse.objects.get(id=out["use_id"])
    assert use.argument == arg and use.proceeding == world["C1"] and use.pinpoint_id == out["pinpoint_id"]
    assert AuthorityNote.objects.get(authority=bhasin).proceeding == world["C1"]

    # A C1 argument cannot be targeted through C2, and nothing partial is left behind.
    before = AuthorityPinpoint.objects.count()
    resp = client.post("/api/proceedings/C2/authorities/capture", {
        "authority_id": bhasin.id, "pinpoint": {"start": "94", "proposition": "p"},
        "attach": {"argument_id": arg.id}}, format="json")
    assert resp.status_code == 404 and AuthorityPinpoint.objects.count() == before
    c2 = client.get(f"/api/proceedings/C2/authorities/{bhasin.id}").json()
    assert c2["case_notes"] == [] and all(p["uses"] == [] for p in c2["pinpoints"])

    # The capture never contacted any site.
    assert a2aj_fake.urls == [] and not ResearchRequestLog.objects.exists()


# ------------------------------------------------------------------ 4–5. AI tools, guard, proposal accept


def _ai(world, name, args, code="C1"):
    return dispatch_tool(name, args, user=world["user"], proceeding=world[code], destination="hosted_ai", **RUN)


def test_ai_tools_guard_switches_and_proposal_accept(world, a2aj_fake):
    client = world["client"]
    # Both switches off, then A2AJ only: AI outbound tools are refused before anything is sent.
    assert _ai(world, "search_case_law", {"query": "duty of honest performance"})["code"] == "research_disabled"
    _switches(a2aj_on=True)
    assert _ai(world, "search_case_law", {"query": "duty of honest performance"})["code"] == "research_disabled"
    assert a2aj_fake.urls == []
    # lookup_citation is offline and works regardless.
    assert _ai(world, "lookup_citation", {"text": "2014 SCC 71"}).get("code") is None

    _switches(a2aj_on=True, ai_on=True)
    # The guard: party names, the proceeding code, evidence labels and long numbers never leave.
    for query in ("Jordan Lee wrongful dismissal", "C1 limitation period", "what EV-0001 shows", "file 12345678"):
        out = _ai(world, "search_case_law", {"query": query})
        assert out["code"] == "query_refused", (query, out)
    assert a2aj_fake.urls == []
    refused = ResearchRequestLog.objects.filter(params__has_key="refused")
    assert refused.count() == 4 and all(r.actor == "ai" and not r.ok for r in refused)

    # A legal concept passes; the result is marked untrusted and logged as the AI's run.
    out = _ai(world, "search_case_law", {"query": "duty of honest performance"})
    assert out["untrusted"] is True and out["results"]
    log = ResearchRequestLog.objects.filter(action="search", ok=True).get()
    assert (log.actor, log.run_id, log.provider_name, log.model_id) == (
        "ai", RUN["run_id"], RUN["provider_name"], RUN["model_id"])

    # Proposal: pending in C1 only; nothing saved until the user accepts.
    claim = ClaimIssue.objects.get(proceeding=world["C1"], local_id="A12")
    prop = _ai(world, "propose_authority", {
        "citation": "2014 SCC 71", "why": "Sets the duty of honest performance.", "claim_local_id": "A12",
        "suggested_pinpoints": [{"start": "93", "proposition": "Parties must not lie about performance."}],
    })
    assert prop["status"] == "pending"
    assert not Authority.objects.filter(neutral_citation="2014 SCC 71").exists()
    assert client.get("/api/proceedings/C1/research/proposals/count").json() == {"pending": 1}
    assert client.get("/api/proceedings/C2/research/proposals").json()["results"] == []
    assert client.post(f"/api/proceedings/C2/research/proposals/{prop['proposal_id']}/accept", {},
                       format="json").status_code == 404

    resp = client.post(f"/api/proceedings/C1/research/proposals/{prop['proposal_id']}/accept",
                       {"pinpoints": [0], "case_note": "Accepted from the AI."}, format="json")
    assert resp.status_code == 200, resp.content
    a = Authority.objects.get(neutral_citation="2014 SCC 71")
    # The default imports a copy, as evidence in C1 only.
    assert a.evidence_item is not None and resp.json()["authority"]["copy"]["label"] == a.evidence_item.label
    c2 = client.get(f"/api/proceedings/C2/authorities/{a.id}").json()
    assert c2["copy"] is None and c2["copy_hidden"] is True and c2["case_notes"] == []
    use = PinpointUse.objects.get(pinpoint__authority=a)
    assert use.claim == claim and use.proceeding == world["C1"] and use.pinpoint.start == "93"
    assert AuthorityProposal.objects.get().status == "accepted"
    # The save was the user's request, not the AI's.
    assert ResearchRequestLog.objects.filter(action="fetch").order_by("-id")[0].actor == "user"

    # AI reads never return notes the user wrote.
    pins = _ai(world, "list_authority_pinpoints", {"query": "Bhasin"})
    assert "Accepted from the AI." not in json.dumps(pins)
    read = _ai(world, "read_case_law", {"citation": "2014 SCC 71"})
    assert read["untrusted"] is True and read["saved_authority_id"] == a.id
    assert "Accepted from the AI." not in json.dumps(read)

    _assert_every_request_logged(a2aj_fake)
    _no_case_detail_sent(world, a2aj_fake)


# ------------------------------------------------------------------ 6. treatment check and review


def test_treatment_check_and_review(world, a2aj_fake):
    client = world["client"]
    a = Authority.objects.create(style_of_cause="Bhasin v. Hrynew", neutral_citation="2014 SCC 71",
                                 created_by=world["user"])
    pin = AuthorityPinpoint.objects.create(authority=a, start="93", proposition="Honesty.", created_by=world["user"])
    url = f"/api/proceedings/C1/authorities/{a.id}"
    assert client.post(f"{url}/treatment-check").status_code == 403
    assert a2aj_fake.urls == []

    _switches(a2aj_on=True)
    resp = client.post(f"{url}/treatment-check")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["new_count"] == 3 and body["unreviewed_count"] == 3 and body["incomplete"] is False
    assert {r["citation"] for r in body["citing"]} == set(ReleaseA2AJ.citing)
    pin.refresh_from_db()
    assert pin.treatment_checked_on is not None

    resp = client.put(f"{url}/treatment/reviews", {"citation": "2020 SCC 45", "treatment": "followed",
                                                   "note": "Callow applies Bhasin."}, format="json")
    assert resp.status_code == 200, resp.content
    view = client.get(f"{url}/treatment").json()
    assert view["unreviewed_count"] == 2
    row = next(r for r in view["citing"] if r["citation"] == "2020 SCC 45")
    assert row["review"]["treatment"] == "followed"

    # Treatment is about the law: shared with C2 (reviews too), and the AI sees it without the note.
    assert client.get(f"/api/proceedings/C2/authorities/{a.id}/treatment").json()["unreviewed_count"] == 2
    ai = _ai(world, "get_treatment", {"authority_id": a.id})
    assert "Callow applies Bhasin." not in json.dumps(ai)

    # A second check marks only additions as new.
    ReleaseA2AJ.citing = ReleaseA2AJ.citing + ["2024 ONCA 99"]
    try:
        body = client.post(f"{url}/treatment-check").json()
    finally:
        ReleaseA2AJ.citing = ReleaseA2AJ.citing[:-1]
    assert body["new_count"] == 1 and TreatmentCheck.objects.count() == 2
    assert CitingCaseReview.objects.count() == 1

    _assert_every_request_logged(a2aj_fake)


# ------------------------------------------------------------------ 7. federal legislation


def test_federal_import_search_pin_reimport_changed(world, github, run_imports_inline,
                                                    django_capture_on_commit_callbacks):
    client = world["client"]
    st = client.get("/api/legislation/status").json()
    assert st["status"] == "empty" and st["counts"]["federal_acts"] == 0 and st["counts"]["provincial_instruments"] == 0

    with django_capture_on_commit_callbacks(execute=True):
        resp = client.post("/api/legislation/import", {"include_regulations": False}, format="json")
    assert resp.status_code == 202, resp.content
    st = client.get("/api/legislation/status").json()
    assert st["status"] == "ready" and st["commit_sha"] == "1" * 40
    assert st["counts"]["acts"] == st["counts"]["federal_acts"] == 3

    hits = client.get("/api/proceedings/C1/legislation/search", {"q": "set apart reserve"}).json()["results"]
    s4 = next(h for h in hits if h["instrument_code"] == "A-1.3" and h["label"] == "4")
    claim = ClaimIssue.objects.filter(proceeding=world["C1"]).first()
    used = client.post(f"/api/proceedings/C1/legislation/sections/{s4['section_id']}/uses",
                       {"claim": claim.local_id, "proposition": "The Minister's power to set lands apart."},
                       format="json")
    assert used.status_code == 201, used.content
    assert used.json()["changed_since_pinned"] is False
    note = client.post(f"/api/proceedings/C1/legislation/sections/{s4['section_id']}/notes",
                       {"body": "C1 only: read with s 5."}, format="json")
    assert note.status_code == 201

    fmt = client.get("/api/proceedings/C1/cite/format", {"section": s4["section_id"]}).json()
    assert fmt["kind"] == "legislation" and fmt["warnings"] == []

    # Update available, then re-import with changed text.
    assert client.post("/api/legislation/check-update").json()["update_available"] is False
    github.members["eng/acts/A-1.3.xml"] = fixture_bytes("A-1.3.xml").replace(
        b"The Minister may, by order", b"The Minister shall, by order")
    github.sha = SHA2
    assert client.post("/api/legislation/check-update").json()["update_available"] is True
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post("/api/legislation/import", {}, format="json").status_code == 202
    assert client.get("/api/legislation/status").json()["commit_sha"] == SHA2

    ctx = client.get(f"/api/proceedings/C1/legislation/sections/{s4['section_id']}/context").json()
    assert [u["changed_since_pinned"] for u in ctx["uses"]] == [True]
    assert [n["body"] for n in ctx["notes"]] == ["C1 only: read with s 5."]
    assert "The Minister shall" in Section.objects.get(id=s4["section_id"]).text
    fmt = client.get("/api/proceedings/C1/cite/format", {"section": s4["section_id"]}).json()
    assert fmt["warnings"] == ["Section text changed since it was pinned"]

    # Isolation: C2 sees the same public text but none of C1's notes, pins or warnings.
    c2 = client.get(f"/api/proceedings/C2/legislation/sections/{s4['section_id']}/context").json()
    assert c2["uses"] == [] and c2["notes"] == []
    assert client.get("/api/proceedings/C2/cite/format", {"section": s4["section_id"]}).json()["warnings"] == []
    ai = dispatch_tool("read_legislation_section", {"section_id": s4["section_id"]}, user=world["user"],
                       proceeding=world["C1"], destination="hosted_ai", **RUN)
    assert "C1 only: read with s 5." not in json.dumps(ai)

    # Every GitHub request (2 imports × commit + tarball, 2 checks) is in the request log.
    assert len(github.urls) == 6
    _assert_every_request_logged(github)
    assert all(r.user == world["user"] for r in ResearchRequestLog.objects.filter(provider="github"))


# ------------------------------------------------------------------ 8. provincial only


def test_provincial_only_install_and_ontario_import(world, provinces, github, run_imports_inline,
                                                    django_capture_on_commit_callbacks):
    client = world["client"]
    resp = client.post("/api/legislation/provinces/import", {"jurisdiction": "on", "ref": "02l24"}, format="json")
    assert resp.status_code == 201, resp.content
    inst = Instrument.objects.get(id=resp.json()["id"])
    assert inst.jurisdiction == "on" and inst.source == "ontario_api"

    st = client.get("/api/legislation/status").json()
    # No federal import yet, but provincial laws are there: the UI can tell the two apart.
    assert st["status"] == "empty"
    assert st["counts"]["acts"] == 0 and st["counts"]["federal_acts"] == 0
    assert st["counts"]["provincial_instruments"] == 1 and st["counts"]["by_jurisdiction"]["on"] == 1

    hits = client.get("/api/proceedings/C1/legislation/search", {"q": "discovery", "jurisdiction": "on"}).json()
    assert hits["results"] and all(h["jurisdiction"] == "on" for h in hits["results"])
    sid = hits["results"][0]["section_id"]
    claim = ClaimIssue.objects.filter(proceeding=world["C1"]).first()
    assert client.post(f"/api/proceedings/C1/legislation/sections/{sid}/uses",
                       {"claim": claim.local_id, "proposition": "Discoverability."}, format="json").status_code == 201
    assert client.get(f"/api/proceedings/C2/legislation/sections/{sid}/context").json()["uses"] == []
    fmt = client.get("/api/proceedings/C1/cite/format", {"section": sid}).json()
    assert fmt["kind"] == "legislation" and "Limitations Act, 2002" in fmt["text"]
    assert not ResearchRequestLog.objects.filter(provider="github").exists()

    # Refreshing the Ontario law with changed text flags C1's pin, as the federal re-import does.
    s5 = Section.objects.get(instrument=inst, label="5")
    # Pinned twice in C1 (two more claims): still one changed section.
    for other in ClaimIssue.objects.filter(proceeding=world["C1"]).exclude(id=claim.id)[:2]:
        assert client.post(f"/api/proceedings/C1/legislation/sections/{s5.id}/uses",
                           {"claim": other.local_id, "proposition": "Discovery."}, format="json").status_code == 201
    provinces.routes[provincial.ONTARIO_DOC_URL.format(folder="statute", ref="02l24")] = fixture_bytes(
        "on_statute_02l24.json").replace(b"A claim is <span>discovered</span>", b"A claim is <span>found</span>")
    resp = client.post(f"/api/legislation/instruments/{inst.id}/refresh")
    assert resp.status_code == 200, resp.content
    assert resp.json()["changed_pinned"] == 1 and resp.json()["message"] == "1 pinned section changed since pinned."
    fmt = client.get("/api/proceedings/C1/cite/format", {"section": s5.id}).json()
    assert "Section text changed since it was pinned" in fmt["warnings"]
    assert client.get("/api/proceedings/C2/cite/format", {"section": s5.id}).json()["warnings"] == [
        w for w in fmt["warnings"] if w != "Section text changed since it was pinned"]

    # Then the federal download: both kinds are counted, and the provincial law is untouched by it.
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post("/api/legislation/import", {}, format="json").status_code == 202
    st = client.get("/api/legislation/status").json()
    assert st["status"] == "ready" and st["counts"]["federal_acts"] == 3
    assert st["counts"]["provincial_instruments"] == 1 and st["counts"]["by_jurisdiction"] == {
        "ca": 3, "on": 1, "bc": 0, "ab": 0}
    assert Instrument.objects.filter(id=inst.id, jurisdiction="on").exists()
    assert SectionUse.objects.filter(section__instrument=inst, proceeding=world["C1"]).count() == 3

    _assert_every_request_logged(provinces, github)


# ------------------------------------------------------------------ 9. draft citations → table of authorities


def test_draft_citations_table_of_authorities_and_insert(world):
    client = world["client"]
    user = world["user"]
    a = Authority.objects.create(style_of_cause="Bhasin v. Hrynew", neutral_citation="2014 SCC 71",
                                 reporter_citation="[2014] 3 SCR 494", court="Supreme Court of Canada",
                                 year=2014, created_by=user)
    pin = AuthorityPinpoint.objects.create(authority=a, start="93", proposition="Honesty.", verified_on="2026-12-01",
                                           created_by=user)
    act = Instrument.objects.create(kind="act", code="Z-99", short_title="Acceptance Test Act",
                                    citation="S.C. 2099, c. 99")
    sec = Section.objects.create(instrument=act, label="5", order=1, text="A test section.", text_sha="t")
    Section.objects.update(search=importer.search_vector())

    # The picker finds both; the formatter gives the text and the link to put in the draft.
    picked = client.get("/api/proceedings/C1/cite/search", {"q": "Bhasin", "kind": "all"}).json()
    assert any(r.get("authority_id") == a.id for r in (picked.get("results", picked)))
    case = client.get("/api/proceedings/C1/cite/format", {"authority": a.id, "pinpoint": pin.id}).json()
    law = client.get("/api/proceedings/C1/cite/format", {"section": sec.id}).json()
    assert case["text"] == "Bhasin v Hrynew, 2014 SCC 71 at para 93" and case["warnings"] == []
    content = (f"Good faith: [{case['markdown']}]({case['url']}).\n\n"
               f"Statute: [{law['markdown']}]({law['url']}).\n\n"
               f"Another case's link: [x](/c/C2/authorities?id={a.id}).\n")
    created = client.post("/api/proceedings/C1/drafts", {"title": "Acceptance draft", "content": content},
                          format="json")
    assert created.status_code == 201, created.content
    draft_id = created.json()["id"]

    toa = client.get(f"/api/proceedings/C1/drafts/{draft_id}/authorities").json()
    assert [(c["authority_id"], c["pinpoints"], c["cited_count"]) for c in toa["cases"]] == [(a.id, ["para 93"], 1)]
    assert [(entry["sections"], entry["cited_count"]) for entry in toa["legislation"]] == [(["s 5"], 1)]
    assert toa["unresolved"] == [{"href": f"/c/C2/authorities?id={a.id}", "text": "x"}]
    # Isolation: the C1 draft is not reachable through C2.
    assert client.get(f"/api/proceedings/C2/drafts/{draft_id}/authorities").status_code == 404
    assert client.post(f"/api/proceedings/C2/drafts/{draft_id}/authorities/insert", {},
                       format="json").status_code == 404

    resp = client.post(f"/api/proceedings/C1/drafts/{draft_id}/authorities/insert",
                       {"parent_revision": toa["revision"]}, format="json")
    assert resp.status_code == 200, resp.content
    text = WorkingDocument.objects.get(id=draft_id).head.text
    assert text.startswith(content.rstrip("\n")) and "## Table of authorities" in text
    assert "*Bhasin v Hrynew*, 2014 SCC 71" in text and "*Acceptance Test Act*" in text
    # The table's own links are not counted as citations.
    after = client.get(f"/api/proceedings/C1/drafts/{draft_id}/authorities").json()
    assert [c["cited_count"] for c in after["cases"]] == [1] and after["revision"] == toa["revision"] + 1

    # Nothing here touched the network.
    assert not ResearchRequestLog.objects.exists()


# ------------------------------------------------------------------ cross-journey isolation


def test_notes_and_uses_never_leak_between_proceedings(world):
    """A quick sweep: per-case rows created in C1 are invisible through every C2 read used above."""
    client = world["client"]
    user = world["user"]
    a = Authority.objects.create(style_of_cause="Isolation v. Check", neutral_citation="2099 ONCA 5",
                                 created_by=user)
    AuthorityNote.objects.create(proceeding=world["C1"], authority=a, body="SECRET-C1-NOTE", created_by=user)
    inst = Instrument.objects.create(kind="act", code="Q-1", short_title="Isolation Act")
    sec = Section.objects.create(instrument=inst, label="1", order=1, text="Text.", text_sha="q")
    SectionNote.objects.create(proceeding=world["C1"], section=sec, body="SECRET-C1-SECTION", created_by=user)
    claim = ClaimIssue.objects.filter(proceeding=world["C1"]).first()
    SectionUse.objects.create(proceeding=world["C1"], section=sec, claim=claim, proposition="SECRET-C1-USE",
                              text_snapshot="Text.", snapshot_sha="q", created_by=user)
    reads = [
        client.get(f"/api/proceedings/C2/authorities/{a.id}"),
        client.get("/api/proceedings/C2/authorities?q=isolation"),
        client.get(f"/api/proceedings/C2/legislation/sections/{sec.id}/context"),
        client.get("/api/proceedings/C2/cite/search", {"q": "isolation", "kind": "all"}),
        client.get("/api/proceedings/C2/search", {"q": "SECRET"}),
    ]
    for resp in reads:
        assert resp.status_code == 200, resp.content
        assert "SECRET-C1" not in resp.content.decode()
