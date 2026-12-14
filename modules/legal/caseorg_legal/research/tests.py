import io
import json
import socket
import urllib.error
import urllib.request
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.utils import timezone

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.authorities.models import Authority, AuthorityNote
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem

from . import a2aj, services
from .models import ResearchRequestLog, ResearchSettings

SEARCH = {"results": [
    {"citing_cases_count": 100, "citation2_en": "[2020] 3 SCR 908", "name_fr": "C.M. Callow Inc. c. Zollinger",
     "upstream_license": "Licence text (SCC).", "citation_fr": "2020 CSC 45", "citation_en": "2020 SCC 45",
     "url_en": "https://decisions.scc-csc.ca/scc-csc/scc-csc/en/item/18613/index.do",
     "document_date_en": "2020-12-18T00:00:00+00:00", "dataset": "SCC", "name_en": "C.M. Callow Inc. v. Zollinger",
     "score": 34.5, "snippet": "Ambit of the <em>Duty of Honest Performance</em>\nA. <b>x</b> &amp; y"},
    {"citing_cases_count": 10, "citation_en": "2025 BCCA 57",
     "url_en": "https://www.bccourts.ca/jdb-txt/ca/25/00/2025BCCA0057cor1.htm", "upstream_license": "BC licence",
     "document_date_en": "2025-02-28T00:00:00+00:00", "dataset": "BCCA", "name_en": "Ocean Pacific Hotels Ltd. v. Lee",
     "snippet": "The <em>duty of honest performance</em> in contractual negotiations\n[56] In Larizza v."},
    {"citation_en": "2021 CHRT 3", "dataset": "CHRT", "name_en": "Tribunal case", "snippet": "plain",
     "url_en": "javascript:alert(1)"},
]}
COVERAGE = {"results": [
    {"dataset": "BCCA", "description_en": "British Columbia Court of Appeal",
     "description_fr": "Cour d'appel de la Colombie-Britannique", "earliest_document_date": "1999-01-04",
     "latest_document_date": "2026-12-04", "number_of_documents": 14818},
    {"dataset": "SCC", "description_en": "Supreme Court of Canada", "description_fr": "Cour suprême du Canada",
     "earliest_document_date": "1877-01-15", "latest_document_date": "2026-11-28", "number_of_documents": 10000},
]}
FULL_TEXT = "Bhasin v. Hrynew\n# Not a heading\n[1] Good faith matters.\n\n[2] Honesty is required.\n" + "x" * 200


def fetch_payload(text: str = FULL_TEXT, citation: str = "2014 SCC 71"):
    return {"results": [{
        "dataset": "SCC", "citation_en": citation, "citation2_en": "[2014] 3 SCR 494", "name_en": "Bhasin v. Hrynew",
        "document_date_en": "2014-11-13T00:00:00",
        "url_en": "https://decisions.scc-csc.ca/scc-csc/scc-csc/en/item/14438/index.do",
        "unofficial_text_en": text, "citing_cases_count": 326, "upstream_license": "SCC terms; unofficial.",
    }]}


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200):
        super().__init__(body)
        self.status = status

    def getcode(self):
        return self.status


class FakeA2AJ:
    """Stands in for urllib's opener. Routes by path; records every URL asked for."""

    def __init__(self):
        self.urls: list[str] = []
        self.requests: list[urllib.request.Request] = []
        self.routes = {"/search": SEARCH, "/coverage": COVERAGE, "/fetch": None}
        self.error = None

    def __call__(self, req, timeout=None):
        assert timeout == a2aj.TIMEOUT_S
        url = req.full_url
        self.urls.append(url)
        self.requests.append(req)
        if self.error is not None:
            raise self.error
        parts = urlsplit(url)
        assert parts.scheme == "https" and parts.netloc == "api.a2aj.ca"
        body = self.routes[parts.path]
        if parts.path == "/fetch" and body is None:
            q = parse_qs(parts.query)
            text = FULL_TEXT
            start = int(q.get("start_char", ["0"])[0])
            end = int(q.get("end_char", ["-1"])[0])
            text = text[start:] if end == -1 else text[start:end]
            body = fetch_payload(text, citation=q["citation"][0])
        if isinstance(body, bytes):
            return FakeResponse(body)
        return FakeResponse(json.dumps(body).encode())

    def query(self, i=-1) -> dict:
        return {k: v[0] for k, v in parse_qs(urlsplit(self.urls[i]).query).items()}

    def paths(self) -> list[str]:
        return [urlsplit(u).path for u in self.urls]


class NetworkBlocked(AssertionError):
    pass


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Any real socket use in these tests fails loudly (the DB driver is C code and unaffected)."""
    def refuse(*args, **kwargs):
        raise NetworkBlocked("A test tried to open a real network connection.")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    services.clear_coverage_cache()
    yield
    services.clear_coverage_cache()


@pytest.fixture
def fake(monkeypatch):
    f = FakeA2AJ()
    monkeypatch.setattr(a2aj, "_urlopen", f)
    return f


@pytest.fixture
def enabled(world):
    s = ResearchSettings.load()
    s.a2aj_enabled = True
    s.save()
    return world


def test_network_guard_blocks_real_requests(db):
    with pytest.raises((NetworkBlocked, urllib.error.URLError)) as info:
        urllib.request.urlopen("https://api.a2aj.ca/coverage", timeout=1)
    if isinstance(info.value, urllib.error.URLError):
        assert isinstance(info.value.reason, NetworkBlocked)


# ------------------------------------------------------------------ settings and disabled


def test_settings_default_off_and_patch(world):
    client = world["client"]
    body = client.get("/api/research/settings").json()
    assert body["a2aj_enabled"] is False
    assert body["provider"]["api"] == "https://api.a2aj.ca" and body["provider"]["privacy_note"]
    body = client.patch("/api/research/settings", {"a2aj_enabled": True}, format="json").json()
    assert body["a2aj_enabled"] is True
    assert ResearchSettings.load().updated_by == world["user"]
    assert client.patch("/api/research/settings", {"a2aj_enabled": "maybe"}, format="json").status_code == 400


def test_disabled_refuses_without_network(world, fake):
    client = world["client"]
    for resp in (
        client.get("/api/research/coverage"),
        client.get("/api/proceedings/C1/research/search?q=honest+performance"),
        client.get("/api/proceedings/C1/research/document?citation=2014+SCC+71"),
        client.post("/api/proceedings/C1/research/save", {"citation": "2014 SCC 71"}, format="json"),
    ):
        assert resp.status_code == 403, resp.content
        assert resp.json()["code"] == "research_disabled"
    assert fake.urls == []
    assert ResearchRequestLog.objects.count() == 0


def test_unauthenticated_refused(db, fake):
    from rest_framework.test import APIClient

    assert APIClient().get("/api/research/settings").status_code in (401, 403)
    assert fake.urls == []


# ------------------------------------------------------------------ search


def test_search_maps_results(enabled, fake):
    Authority.objects.create(style_of_cause="C.M. Callow Inc. v. Zollinger", neutral_citation="2020 SCC 45",
                             created_by=enabled["user"])
    resp = enabled["client"].get("/api/proceedings/C1/research/search?q=duty+of+honest+performance&size=3")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["query"] == "duty of honest performance"
    scc, bcca, chrt = body["results"]
    assert scc["citation"] == "2020 SCC 45" and scc["citation2"] == "[2020] 3 SCR 908"
    assert scc["name"] == "C.M. Callow Inc. v. Zollinger" and scc["date"] == "2020-12-18"
    assert scc["dataset"] == "SCC" and scc["court"] == "Supreme Court of Canada"
    assert scc["url"].startswith("https://decisions.scc-csc.ca/")
    assert scc["canlii_url"] == "https://www.canlii.org/en/ca/scc/doc/2020/2020scc45/2020scc45.html"
    assert scc["citing_cases_count"] == 100
    assert scc["snippet"] == [
        {"text": "Ambit of the ", "hit": False},
        {"text": "Duty of Honest Performance", "hit": True},
        {"text": "\nA. x & y", "hit": False},
    ]
    assert scc["existing"]["citation"] == "C.M. Callow Inc. v. Zollinger, 2020 SCC 45"
    assert bcca["court"] == "British Columbia Court of Appeal" and bcca["existing"] is None
    assert bcca["canlii_url"].endswith("/bc/bcca/doc/2025/2025bcca57/2025bcca57.html")
    assert bcca["citing_cases_count"] == 10 and bcca["citation2"] == ""
    # A court outside the offline table: no CanLII link; unsafe URL dropped; no date.
    assert chrt["canlii_url"] == "" and chrt["url"] == "" and chrt["date"] is None and chrt["court"] == "CHRT"
    assert chrt["citing_cases_count"] is None
    assert "_canlii" not in scc
    # One search and one (lazy, cached) coverage call.
    assert fake.paths() == ["/search", "/coverage"]
    enabled["client"].get("/api/proceedings/C1/research/search?q=again")
    assert fake.paths() == ["/search", "/coverage", "/search"]
    logs = list(ResearchRequestLog.objects.order_by("id"))
    assert [(log.action, log.ok, log.status_code) for log in logs] == [
        ("search", True, 200), ("coverage", True, 200), ("search", True, 200)]
    assert logs[0].query == "duty of honest performance" and logs[0].result_count == 3
    assert logs[0].proceeding.code == "C1" and logs[0].user == enabled["user"]
    assert "query" not in logs[0].params and logs[0].params["size"] == 3


def test_search_sends_only_query_and_filters(enabled, fake):
    resp = enabled["client"].get(
        "/api/proceedings/C1/research/search?q=good+faith&search_type=name&dataset=scc,onca"
        "&start_date=2010-01-01&end_date=2020-12-31&sort=newest_first&lang=en&size=5"
    )
    assert resp.status_code == 200, resp.content
    assert fake.query(0) == {
        "query": "good faith", "search_type": "name", "doc_type": "cases", "size": "5", "search_language": "en",
        "sort_results": "newest_first", "dataset": "SCC,ONCA", "start_date": "2010-01-01", "end_date": "2020-12-31",
    }
    req = fake.requests[0]
    assert req.get_header("User-agent") == "CaseOrganizer/1.0"
    assert not req.has_header("Cookie") and not req.has_header("Authorization")
    # No proceeding name, code or user detail leaks into any request.
    for url in fake.urls:
        assert "C1" not in url and "tester" not in url
        assert enabled["C1"].title.split()[0] not in url


def test_search_coverage_failure_falls_back(enabled, fake):
    fake.routes["/coverage"] = b"not json"
    body = enabled["client"].get("/api/proceedings/C1/research/search?q=x").json()
    assert body["results"][0]["court"] == "Supreme Court of Canada"  # offline table
    assert body["results"][2]["court"] == "CHRT"  # dataset code
    # The failed coverage call isn't retried on the next search.
    enabled["client"].get("/api/proceedings/C1/research/search?q=y")
    assert fake.paths() == ["/search", "/coverage", "/search"]


@pytest.mark.parametrize("qs", [
    "q=", "q=" + "a" * 501, "q=x&size=0", "q=x&size=51", "q=x&dataset=SCC;DROP", "q=x&start_date=2020-13-01",
    "q=x&doc_type=blogs", "q=x&lang=de", "q=x&sort=random", "q=x&start_date=2021-01-01&end_date=2020-01-01",
])
def test_search_bad_input(enabled, fake, qs):
    resp = enabled["client"].get(f"/api/proceedings/C1/research/search?{qs}")
    assert resp.status_code == 400 and resp.json()["detail"]
    assert fake.urls == []


def test_laws_dataset_with_hyphen_allowed(enabled, fake):
    resp = enabled["client"].get("/api/proceedings/C1/research/search?q=x&doc_type=laws&dataset=LEGISLATION-FED")
    assert resp.status_code == 200
    assert fake.query(0)["dataset"] == "LEGISLATION-FED" and fake.query(0)["doc_type"] == "laws"
    assert resp.json()["results"][0]["existing"] is None


# ------------------------------------------------------------------ errors


def test_timeout_and_bad_json_are_502(enabled, fake):
    fake.error = urllib.error.URLError(TimeoutError("timed out"))
    resp = enabled["client"].get("/api/proceedings/C1/research/search?q=x")
    assert resp.status_code == 502 and resp.json()["code"] == "upstream_error"
    fake.error = TimeoutError("timed out")
    assert enabled["client"].get("/api/proceedings/C1/research/search?q=x").status_code == 502
    fake.error = None
    fake.routes["/search"] = b"<html>oops</html>"
    resp = enabled["client"].get("/api/proceedings/C1/research/search?q=x")
    assert resp.status_code == 502 and resp.json()["code"] == "upstream_error"
    fake.error = urllib.error.HTTPError("https://api.a2aj.ca/search", 500, "err", {}, None)
    assert enabled["client"].get("/api/proceedings/C1/research/search?q=x").status_code == 502
    logs = list(ResearchRequestLog.objects.order_by("id"))
    assert len(logs) == 4 and not any(log.ok for log in logs)
    assert logs[-1].status_code == 500


def test_oversized_reply_is_502(enabled, fake, monkeypatch):
    monkeypatch.setattr(a2aj, "MAX_BYTES", 100)
    resp = enabled["client"].get("/api/proceedings/C1/research/search?q=x")
    assert resp.status_code == 502


def test_upstream_429_maps_to_rate_limited(enabled, fake):
    fake.error = urllib.error.HTTPError("https://api.a2aj.ca/search", 429, "slow down", {}, None)
    resp = enabled["client"].get("/api/proceedings/C1/research/search?q=x")
    assert resp.status_code == 429 and resp.json()["code"] == "rate_limited"


def test_rate_guard_from_log(enabled, fake):
    user = enabled["user"]
    ResearchRequestLog.objects.bulk_create(
        [ResearchRequestLog(user=user, action="search", ok=True) for _ in range(a2aj.HOURLY_BUDGET)])
    resp = enabled["client"].get("/api/proceedings/C1/research/search?q=x")
    assert resp.status_code == 429 and resp.json()["code"] == "rate_limited"
    assert fake.urls == []
    # Older than an hour, but still today: the daily budget applies.
    ResearchRequestLog.objects.update(at=timezone.now() - timedelta(hours=2))
    if timezone.localtime(timezone.now() - timedelta(hours=2)).date() == timezone.localdate():
        assert enabled["client"].get("/api/proceedings/C1/research/search?q=x").status_code == 200
        ResearchRequestLog.objects.bulk_create(
            [ResearchRequestLog(user=user, action="search", ok=True) for _ in range(a2aj.DAILY_BUDGET)])
        ResearchRequestLog.objects.update(at=timezone.now() - timedelta(hours=2))
        if timezone.localtime(timezone.now() - timedelta(hours=2)).date() == timezone.localdate():
            assert enabled["client"].get("/api/proceedings/C1/research/search?q=x").status_code == 429


# ------------------------------------------------------------------ document


def test_document_chunks(enabled, fake):
    client = enabled["client"]
    resp = client.get("/api/proceedings/C1/research/document?citation=2014+SCC+71&length=50")
    assert resp.status_code == 200, resp.content
    doc = resp.json()
    assert doc["citation"] == "2014 SCC 71" and doc["name"] == "Bhasin v. Hrynew" and doc["date"] == "2014-11-13"
    assert doc["unofficial"] is True and doc["upstream_license"] == "SCC terms; unofficial."
    assert doc["text"] == FULL_TEXT[:50] and doc["start"] == 0 and doc["end"] == 50 and doc["has_more"] is True
    assert doc["canlii_url"].endswith("/2014scc71/2014scc71.html") and doc["existing"] is None
    assert fake.query(0) == {"citation": "2014 SCC 71", "doc_type": "cases", "output_language": "en",
                             "start_char": "0", "end_char": "51"}
    doc = client.get(f"/api/proceedings/C1/research/document?citation=2014+SCC+71&start=50&length={len(FULL_TEXT)}"
                     ).json()
    assert doc["text"] == FULL_TEXT[50:] and doc["end"] == len(FULL_TEXT) and doc["has_more"] is False


def test_document_not_found(enabled, fake):
    fake.routes["/fetch"] = {}
    resp = enabled["client"].get("/api/proceedings/C1/research/document?citation=2099+SCC+9999")
    assert resp.status_code == 404 and resp.json()["detail"]
    fake.routes["/fetch"] = None
    fake.error = urllib.error.HTTPError("https://api.a2aj.ca/fetch", 404, "nf", {}, None)
    assert enabled["client"].get("/api/proceedings/C1/research/document?citation=2099+SCC+1").status_code == 404


def test_document_bad_input(enabled, fake):
    for qs in ("citation=", "citation=x&length=0", "citation=x&length=50001", "citation=x&start=-1"):
        assert enabled["client"].get(f"/api/proceedings/C1/research/document?{qs}").status_code == 400
    assert fake.urls == []


# ------------------------------------------------------------------ save


def test_save_creates_authority_note_and_copy(enabled, fake):
    client = enabled["client"]
    resp = client.post("/api/proceedings/C1/research/save", {
        "citation": "2014 SCC 71", "case_note": "Use for the good-faith point.", "general_notes": "Leading case.",
    }, format="json")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["already_saved"] is False and body["imported_label"]
    a = Authority.objects.get(neutral_citation="2014 SCC 71")
    assert a.style_of_cause == "Bhasin v. Hrynew" and a.reporter_citation == "[2014] 3 SCR 494"
    assert a.source == "a2aj" and a.court == "Supreme Court of Canada" and a.year == 2014
    assert str(a.decision_date) == "2014-11-13" and a.jurisdiction == "Canada" and a.language == "en"
    assert a.canlii_db == "scc" and a.canlii_case_id == "2014scc71"
    assert a.url.startswith("https://decisions.scc-csc.ca/") and a.notes == "Leading case."
    assert [n.body for n in AuthorityNote.objects.filter(authority=a)] == ["Use for the good-faith point."]
    assert AuthorityNote.objects.get(authority=a).proceeding == enabled["C1"]
    detail = body["authority"]
    assert detail["id"] == a.id and detail["copy"]["label"] == body["imported_label"]
    assert [n["body"] for n in detail["case_notes"]] == ["Use for the good-faith point."]
    # The copy is evidence in C1 only.
    item = EvidenceItem.objects.get(label=body["imported_label"])
    assert a.evidence_item == item
    assert scope.visible_items(enabled["C1"]).filter(pk=item.pk).exists()
    assert not scope.visible_items(enabled["C2"]).filter(pk=item.pk).exists()
    version = item.versions.get()
    assert version.kind == "markdown" and version.original_name == "2014 SCC 71 - Bhasin v. Hrynew.md"
    md = version.blob.path.read_text()
    assert "Unofficial copy via A2AJ" in md and "Upstream licence: SCC terms; unofficial." in md
    assert "Official source: https://decisions.scc-csc.ca/" in md and "Retrieved: " in md
    assert "[1] Good faith matters.\n\n[2] Honesty is required." in md
    assert "\\# Not a heading" in md
    # Full text fetched once, without a slice; plus one coverage call.
    assert sorted(fake.paths()) == ["/coverage", "/fetch"]
    fetch_q = fake.query(fake.paths().index("/fetch"))
    assert fetch_q == {"citation": "2014 SCC 71", "doc_type": "cases", "output_language": "en"}
    # C2 doesn't see C1's case note.
    other = client.get(f"/api/proceedings/C2/authorities/{a.id}").json()
    assert other["case_notes"] == [] and other["copy"] is None

    # Saving again: no duplicate, no network, note added, 200.
    calls = len(fake.urls)
    resp = client.post("/api/proceedings/C1/research/save",
                       {"citation": "2014 SCC 71", "case_note": "Second note."}, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["already_saved"] is True and resp.json()["imported_label"] is None
    assert Authority.objects.filter(neutral_citation="2014 SCC 71").count() == 1
    assert [n["body"] for n in resp.json()["authority"]["case_notes"]] == ["Use for the good-faith point.",
                                                                           "Second note."]
    assert len(fake.urls) == calls
    assert EvidenceItem.objects.filter(title__startswith="2014 SCC 71").count() == 1


def test_save_without_copy_fetches_details_only(enabled, fake):
    resp = enabled["client"].post("/api/proceedings/C1/research/save",
                                  {"citation": "2014 SCC 71", "import_copy": False}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.json()["imported_label"] is None
    assert Authority.objects.get(neutral_citation="2014 SCC 71").evidence_item is None
    fetch_q = fake.query(fake.paths().index("/fetch"))
    assert fetch_q["start_char"] == "0" and fetch_q["end_char"] == "1"
    assert not AuthorityNote.objects.exists()


def test_save_finds_existing_by_canlii_ids(enabled, fake):
    a = Authority.objects.create(style_of_cause="Bhasin", canlii_db="scc", canlii_case_id="2014scc71",
                                 created_by=enabled["user"])
    resp = enabled["client"].post("/api/proceedings/C1/research/save", {"citation": "2014 SCC 71"}, format="json")
    assert resp.status_code == 200 and resp.json()["authority"]["id"] == a.id
    assert fake.urls == []


def test_save_import_failure_leaves_nothing(enabled, fake, monkeypatch):
    from caseorg_core.documents import intake

    def broken(**kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(intake, "import_file", broken)
    resp = enabled["client"].post("/api/proceedings/C1/research/save",
                                  {"citation": "2014 SCC 71", "case_note": "n"}, format="json")
    assert resp.status_code == 500 and resp.json()["code"] == "import_failed"
    assert not Authority.objects.filter(neutral_citation="2014 SCC 71").exists()
    assert not AuthorityNote.objects.filter(body="n").exists()


def test_save_laws_refused(enabled, fake):
    resp = enabled["client"].post("/api/proceedings/C1/research/save",
                                  {"citation": "RSC 1985, c C-46", "doc_type": "laws"}, format="json")
    assert resp.status_code == 400 and "legislation" in resp.json()["detail"]
    assert fake.urls == []


def test_save_not_found(enabled, fake):
    fake.routes["/fetch"] = {}
    resp = enabled["client"].post("/api/proceedings/C1/research/save", {"citation": "2099 SCC 9999"}, format="json")
    assert resp.status_code == 404
    assert not Authority.objects.filter(neutral_citation="2099 SCC 9999").exists()


# ------------------------------------------------------------------ helpers


def test_snippet_segments_strip_markup():
    assert services.snippet_segments('<script>alert(1)</script><em>a &lt;b&gt;</em> c<br>d') == [
        {"text": "alert(1)", "hit": False}, {"text": "a <b>", "hit": True}, {"text": " c\nd", "hit": False}]
    assert services.snippet_segments(None) == []
