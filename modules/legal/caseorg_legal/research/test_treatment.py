"""Treatment check: later cases citing an authority (A2AJ), the user's reviews, summaries and the AI tool.

No real network: sockets are refused and A2AJ is replaced by research.tests.FakeA2AJ.
"""

import json
import socket

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.ai.services.tools import dispatch_tool
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.authorities.models import Authority, AuthorityPinpoint

from . import a2aj, services, treatment
from .models import CitingCaseReview, ResearchRequestLog, ResearchSettings, TreatmentCheck
from .tests import FakeA2AJ, FakeResponse, NetworkBlocked


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise NetworkBlocked("A test tried to open a real network connection.")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    services.clear_coverage_cache()
    yield
    services.clear_coverage_cache()


class CitingA2AJ(FakeA2AJ):
    """/fetch answers with citations; `pages` is a list of citing lists, served by citations_offset."""

    def __init__(self, pages, *, total=None, truncated_last=False, cited=("2013 ONCA 494",)):
        super().__init__()
        self.pages = pages
        self.total = total if total is not None else sum(len(p) for p in pages)
        self.truncated_last = truncated_last
        self.cited = list(cited)

    def __call__(self, req, timeout=None):
        self.urls.append(req.full_url)
        q = self.query()
        assert q["include_citations"] == "true" and q["citations_limit"] == "1000" and q["end_char"] == "1"
        i = int(q["citations_offset"]) // 1000
        citing = self.pages[i] if i < len(self.pages) else []
        truncated = i < len(self.pages) - 1 or (i == len(self.pages) - 1 and self.truncated_last)
        body = {"results": [{
            "dataset": "ONSC", "citation_en": q["citation"], "name_en": "X v. Y",
            "cases_cited_en": self.cited, "cases_citing_en": citing, "cases_citing_en_total": self.total,
            "cases_citing_en_truncated": truncated, "cases_cited_en_total": len(self.cited),
            "citing_cases_count": self.total,
        }]}
        return FakeResponse(json.dumps(body).encode())


def _fake(monkeypatch, f):
    monkeypatch.setattr(a2aj, "_urlopen", f)
    return f


def _enable(ai=False):
    s = ResearchSettings.load()
    s.a2aj_enabled, s.ai_research_enabled = True, ai
    s.save()


def _authority(world, cite="2019 ONSC 1", **kw):
    return Authority.objects.create(style_of_cause="Smith v. Jones", neutral_citation=cite,
                                    created_by=world["user"], **kw)


def _url(a, tail=""):
    return f"/api/proceedings/C1/authorities/{a.id}/treatment{tail}"


# ------------------------------------------------------------------ check


def test_first_check_all_new_then_only_additions(world, monkeypatch):
    _enable()
    a = _authority(world)
    pin = AuthorityPinpoint.objects.create(authority=a, start="5", proposition="p", created_by=world["user"])
    f = _fake(monkeypatch, CitingA2AJ([["2019 ONSC 9", "2020 ONCA 5", "2020 BCSC 3"]]))
    resp = world["client"].post(_url(a, "-check"))
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert len(f.urls) == 1 and f.query(0)["citation"] == "2019 ONSC 1"
    assert body["new_count"] == 3 and body["citing_total"] == 3 and body["incomplete"] is False
    assert body["unreviewed_count"] == 3 and body["checked_by"] == "tester"
    assert all(r["is_new"] for r in body["citing"])
    # newest year first; A2AJ order kept within a year, newest (later) first
    assert [r["citation"] for r in body["citing"]] == ["2020 BCSC 3", "2020 ONCA 5", "2019 ONSC 9"]
    tc = TreatmentCheck.objects.get()
    assert tc.cited == ["2013 ONCA 494"] and tc.actor == "user" and tc.checked_by == world["user"]
    pin.refresh_from_db()
    assert pin.treatment_checked_on == timezone.localdate()
    log = ResearchRequestLog.objects.get()
    assert log.action == "fetch" and log.query == "2019 ONSC 1" and log.ok

    f.pages = [["2019 ONSC 9", "2020 ONCA 5", "2020 BCSC 3", "2021 ONSC 7"]]
    body = world["client"].post(_url(a, "-check")).json()
    assert body["new_count"] == 1
    assert {r["citation"]: r["is_new"] for r in body["citing"]} == {
        "2021 ONSC 7": True, "2020 BCSC 3": False, "2020 ONCA 5": False, "2019 ONSC 9": False}
    assert TreatmentCheck.objects.count() == 2
    assert TreatmentCheck.objects.order_by("-id").first().new_citations == ["2021 ONSC 7"]


def test_pagination_stops_at_three_pages_and_sets_incomplete(world, monkeypatch):
    _enable()
    a = _authority(world)
    pages = [[f"20{10 + p} ONSC {p * 1000 + i}" for i in range(1000)] for p in range(4)]
    f = _fake(monkeypatch, CitingA2AJ(pages, total=3500))
    body = world["client"].post(_url(a, "-check")).json()
    assert [f.query(i)["citations_offset"] for i in range(len(f.urls))] == ["0", "1000", "2000"]
    assert body["incomplete"] is True and body["citing_total"] == 3500
    assert len(TreatmentCheck.objects.get().citing) == 3000


def test_pagination_follows_truncation_only(world, monkeypatch):
    _enable()
    a = _authority(world)
    f = _fake(monkeypatch, CitingA2AJ([["2020 ONSC 1"] * 1 + [f"2020 ONSC {i}" for i in range(2, 1001)],
                                       ["2021 ONCA 1"]]))
    body = world["client"].post(_url(a, "-check")).json()
    assert len(f.urls) == 2 and body["incomplete"] is False and body["citing_total"] == 1001


def test_disabled_403_without_network(world, monkeypatch):
    a = _authority(world)
    f = _fake(monkeypatch, CitingA2AJ([["2020 ONCA 5"]]))
    resp = world["client"].post(_url(a, "-check"))
    assert resp.status_code == 403 and resp.json()["code"] == "research_disabled"
    assert f.urls == [] and TreatmentCheck.objects.count() == 0 and ResearchRequestLog.objects.count() == 0


def test_no_neutral_citation_400(world, monkeypatch):
    _enable()
    a = _authority(world, cite="")
    f = _fake(monkeypatch, CitingA2AJ([["2020 ONCA 5"]]))
    resp = world["client"].post(_url(a, "-check"))
    assert resp.status_code == 400 and "neutral citation" in resp.json()["detail"]
    assert f.urls == []


def test_unknown_to_a2aj_404(world, monkeypatch):
    _enable()
    a = _authority(world)
    f = _fake(monkeypatch, FakeA2AJ())
    f.routes["/fetch"] = {"results": []}
    resp = world["client"].post(_url(a, "-check"))
    assert resp.status_code == 404 and TreatmentCheck.objects.count() == 0


def test_get_treatment_before_any_check(world, monkeypatch):
    a = _authority(world)
    f = _fake(monkeypatch, CitingA2AJ([]))
    body = world["client"].get(_url(a)).json()
    assert body["checked_at"] is None and body["citing"] == [] and body["page"] == 1 and body["pages"] == 1
    assert body["counts_by_treatment"]["followed"] == 0 and f.urls == []


# ------------------------------------------------------------------ derived fields


def test_appeal_hint_and_derived_fields(world):
    a = _authority(world, cite="2019 ONSC 1")
    TreatmentCheck.objects.create(authority=a, citing=["2020 ONCA 5", "2020 BCSC 3", "2021 SCC 2", "2019 ONSC 9",
                                                       "2020 CHRT 4"], new_citations=[])
    rows = {r["citation"]: r for r in world["client"].get(_url(a)).json()["citing"]}
    onca = rows["2020 ONCA 5"]
    assert onca["higher_or_same_court_appeal_hint"] is True
    assert onca["court_code"] == "ONCA" and onca["court"] == "Court of Appeal for Ontario"
    assert onca["jurisdiction"] == "Ontario" and onca["year"] == 2020 and onca["is_new"] is False
    assert onca["canlii_url"] == "https://www.canlii.org/en/on/onca/doc/2020/2020onca5/2020onca5.html"
    assert onca["review"] is None
    assert rows["2020 BCSC 3"]["higher_or_same_court_appeal_hint"] is False
    assert rows["2019 ONSC 9"]["higher_or_same_court_appeal_hint"] is False
    assert rows["2021 SCC 2"]["higher_or_same_court_appeal_hint"] is False  # SCC from a trial court: no
    assert rows["2020 CHRT 4"]["canlii_url"] == "" and rows["2020 CHRT 4"]["court"] == "CHRT"
    assert rows["2020 CHRT 4"]["higher_or_same_court_appeal_hint"] is False

    assert treatment.appeal_hint("ONCA", "SCC") is True
    assert treatment.appeal_hint("FCA", "SCC") is True
    assert treatment.appeal_hint("FC", "FCA") is True
    assert treatment.appeal_hint("ONCJ", "ONSC") is True
    assert treatment.appeal_hint("ONSC", "ONSCDC") is False
    assert treatment.appeal_hint("ONCA", "BCCA") is False
    assert treatment.appeal_hint("SCC", "SCC") is False


def test_filters_and_pagination(world):
    a = _authority(world)
    citing = [f"{2010 + i % 10} ONSC {i}" for i in range(25)] + ["2022 ONCA 1", "2023 BCSC 2"]
    TreatmentCheck.objects.create(authority=a, citing=citing, new_citations=["2022 ONCA 1", "2023 BCSC 2"])
    CitingCaseReview.objects.create(authority=a, citation="2022 ONCA 1", treatment="followed")
    c = world["client"]
    body = c.get(_url(a) + "?page_size=10").json()
    assert body["pages"] == 3 and len(body["citing"]) == 10 and body["page"] == 1
    assert body["citing"][0]["citation"] == "2023 BCSC 2"
    years = [r["year"] for r in body["citing"]]
    assert years == sorted(years, reverse=True)
    assert len(c.get(_url(a) + "?page_size=10&page=3").json()["citing"]) == 7
    assert [r["citation"] for r in c.get(_url(a) + "?filter=new").json()["citing"]] == ["2023 BCSC 2",
                                                                                           "2022 ONCA 1"]
    assert [r["citation"] for r in c.get(_url(a) + "?filter=reviewed").json()["citing"]] == ["2022 ONCA 1"]
    assert len(c.get(_url(a) + "?filter=unreviewed&page_size=500").json()["citing"]) == 26
    assert [r["citation"] for r in c.get(_url(a) + "?filter=appeal_hint").json()["citing"]] == ["2022 ONCA 1"]
    assert [r["citation"] for r in c.get(_url(a) + "?court=onca,bcsc").json()["citing"]] == ["2023 BCSC 2",
                                                                                               "2022 ONCA 1"]
    rows = c.get(_url(a) + "?year_from=2019&court=ONSC").json()["citing"]
    assert {r["year"] for r in rows} == {2019} and len(rows) == 2
    body = c.get(_url(a)).json()
    assert body["new_count"] == 2 and body["unreviewed_count"] == 26 and body["appeal_hint_count"] == 1
    assert body["counts_by_treatment"]["followed"] == 1
    assert c.get(_url(a) + "?filter=bogus").status_code == 400
    assert c.get(_url(a) + "?page=0").status_code == 400
    assert c.get(_url(a) + "?page_size=501").status_code == 400


# ------------------------------------------------------------------ reviews


def test_review_upsert_and_delete(world):
    a = _authority(world)
    TreatmentCheck.objects.create(authority=a, citing=["2020 ONCA 5"], new_citations=["2020 ONCA 5"])
    c = world["client"]
    resp = c.put(_url(a, "/reviews"), {"citation": "2020 ONCA 5", "treatment": "followed", "note": "n1"},
                 format="json")
    assert resp.status_code == 200, resp.content
    row = resp.json()
    assert row["citation"] == "2020 ONCA 5" and row["is_new"] is True
    assert row["higher_or_same_court_appeal_hint"] is True
    assert row["review"]["treatment"] == "followed" and row["review"]["note"] == "n1"
    assert row["review"]["reviewed_by"] == "tester" and row["review"]["reviewed_at"]
    row = c.put(_url(a, "/reviews"), {"citation": "2020  ONCA 5", "treatment": "reversed_on_appeal"},
                format="json").json()
    assert row["review"]["treatment"] == "reversed_on_appeal" and row["review"]["note"] == ""
    assert CitingCaseReview.objects.count() == 1
    assert c.put(_url(a, "/reviews"), {"citation": "2020 ONCA 5", "treatment": "loved"},
                 format="json").status_code == 400
    assert c.put(_url(a, "/reviews"), {"treatment": "followed"}, format="json").status_code == 400
    # shared across proceedings
    assert c.get(f"/api/proceedings/C2/authorities/{a.id}/treatment").json()["citing"][0]["review"]["treatment"] \
        == "reversed_on_appeal"
    assert c.delete(_url(a, "/reviews") + "?citation=2020+ONCA+5").status_code == 204
    assert CitingCaseReview.objects.count() == 0
    assert c.delete(_url(a, "/reviews") + "?citation=2020+ONCA+5").status_code == 204
    assert c.delete(_url(a, "/reviews")).status_code == 400


# ------------------------------------------------------------------ authority summaries


def test_summary_counts_without_per_row_queries(world):
    c = world["client"]

    def list_queries():
        with CaptureQueriesContext(connection) as ctx:
            resp = c.get("/api/proceedings/C1/authorities")
        assert resp.status_code == 200
        return len(ctx.captured_queries), resp.json()

    a = _authority(world)
    TreatmentCheck.objects.create(authority=a, citing=["2020 ONCA 5", "2021 ONSC 2", "2022 ONSC 3"],
                                  new_citations=["2022 ONSC 3"])
    CitingCaseReview.objects.create(authority=a, citation="2020 ONCA 5", treatment="doubted")
    CitingCaseReview.objects.create(authority=a, citation="2021 ONSC 2", treatment="followed")
    n1, rows = list_queries()
    t = next(r for r in rows if r["id"] == a.id)["treatment"]
    assert t["checked_at"] and t["new_count"] == 1 and t["unreviewed_count"] == 1 and t["negative_count"] == 1
    others = [r["treatment"] for r in rows if r["id"] != a.id]
    assert all(o == {"checked_at": None, "new_count": 0, "unreviewed_count": 0, "negative_count": 0}
               for o in others)

    for i in range(5):
        b = _authority(world, cite=f"2018 ONSC {100 + i}")
        TreatmentCheck.objects.create(authority=b, citing=["2020 ONCA 5"], new_citations=["2020 ONCA 5"])
        CitingCaseReview.objects.create(authority=b, citation="2020 ONCA 5", treatment="overruled")
    n2, rows = list_queries()
    assert n2 == n1
    assert sum(r["treatment"]["negative_count"] for r in rows) == 6


def test_summary_in_detail(world):
    a = _authority(world)
    TreatmentCheck.objects.create(authority=a, citing=["2020 ONCA 5"], new_citations=["2020 ONCA 5"])
    body = world["client"].get(f"/api/proceedings/C1/authorities/{a.id}").json()
    assert body["treatment"]["new_count"] == 1 and body["treatment"]["unreviewed_count"] == 1


# ------------------------------------------------------------------ AI tool


def test_ai_get_treatment_offline(world, monkeypatch):
    f = _fake(monkeypatch, CitingA2AJ([["2099 SCC 1"]]))
    a = _authority(world)
    run = {"run_id": "r1", "provider_name": "p", "model_id": "m"}

    def call(args):
        return dispatch_tool("get_treatment", args, user=world["user"], proceeding=world["C1"], **run)

    out = call({"authority_id": a.id})
    assert out["checked_at"] is None and out["reviewed"] == [] and "No treatment check" in out["note"]
    TreatmentCheck.objects.create(authority=a, citing=["2020 ONCA 5", "2021 ONSC 2"], new_citations=[])
    CitingCaseReview.objects.create(authority=a, citation="2020 ONCA 5", treatment="reversed_on_appeal",
                                    note="SECRET strategy note")
    out = call({"authority_id": a.id})
    assert out["citing_total"] == 0 and out["incomplete"] is False
    assert out["unreviewed_count"] == 1 and out["appeal_hint_count"] == 1
    assert out["reviewed"] == [{"citation": "2020 ONCA 5", "year": 2020, "court": "Court of Appeal for Ontario",
                                "treatment": "reversed_on_appeal", "appeal_hint": True}]
    assert out["counts_by_treatment"]["reversed_on_appeal"] == 1
    assert "SECRET" not in json.dumps(out)
    assert call({"authority_id": 999999})["code"] == "not_found"
    assert call({"authority_id": "x"})["code"] == "bad_input"
    assert call({})["code"] == "bad_input"
    # offline even with research off; nothing sent or logged
    assert ResearchSettings.load().a2aj_enabled is False
    assert f.urls == [] and ResearchRequestLog.objects.count() == 0


def test_ai_actor_check_is_logged_as_ai(world, monkeypatch):
    _enable(ai=True)
    a = _authority(world)
    _fake(monkeypatch, CitingA2AJ([["2020 ONCA 5"]]))
    with a2aj.ai_actor(run_id="r1"):
        treatment.check(authority=a, user=world["user"])
    assert TreatmentCheck.objects.get().actor == "ai"
    assert ResearchRequestLog.objects.get().actor == "ai"
