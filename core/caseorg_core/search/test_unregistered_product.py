"""Core reads with no product registered: empty results, never errors, and nothing shown that was hidden before."""

from types import SimpleNamespace

import pytest

from caseorg_core.ai.services import tools
from caseorg_core.cases import extensions
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty, Party
from caseorg_core.chronology.models import Event, EventAccount, EventLink
from caseorg_core.chronology.services import View

from . import record_filters, service

LOCAL_TOOLS = {"search_case", "get_claim_brief", "list_evidence_uses", "propose_claim"}
PRODUCT_TOOLS = {"search_case_law", "search_legislation", "get_issue_matrix"}


@pytest.fixture
def bare(monkeypatch):
    for point in vars(extensions).values():
        if isinstance(point, extensions.ExtensionPoint):
            monkeypatch.setattr(point, "_fn", None)
    monkeypatch.setattr(record_filters, "_source", record_filters._NONE)


@pytest.fixture
def case(db, django_user_model):
    user = django_user_model.objects.create_user("bare", password="x", is_staff=True, is_superuser=True)
    p = Proceeding.objects.create(code="N1", label="Neutral")
    party = ProceedingParty.objects.create(proceeding=p, party=Party.objects.create(name="Ada Example"), role="plaintiff")
    claim = ClaimIssue.objects.create(proceeding=p, local_id="A1", title="Late delivery", advanced_by=party, order=1)
    event = Event.objects.create(description="Late delivery noticed", precision="unknown", created_by=user)
    EventLink.objects.create(event=event, proceeding=p)
    return SimpleNamespace(user=user, p=p, claim=claim, event=event)


def test_claim_screens(bare, case, client):
    client.force_login(case.user)
    rows = client.get("/api/proceedings/N1/claims")
    assert rows.status_code == 200 and rows.json()[0]["evidence"] == {"supports": 0, "contradicts": 0, "context": 0}
    brief = client.get("/api/proceedings/N1/claims/A1/brief")
    assert brief.status_code == 200
    body = brief.json()
    assert body["evidence_uses"] == body["arguments"] == body["authorities"] == body["register_pleaded"] == []


@pytest.mark.parametrize("q,found", [
    ("late", {"claim"}), ("EV-0001", set()), ("claim:A1", {"claim"}), ("incident:INC-1", set()),
    ("has:gap", set()), ("review:proposed", set()), ("has:shared-source", set()), ("person:ada", {"claim"}),
    ("element:x", set()), ("element:x has:gap", set()), ("pattern:PAT-1", set()), ("relation:supports", set()),
    ("binder:x page:1", set()), ("date:occurrence", set()),
])
def test_search(bare, case, q, found):
    res = service.search(case.user, case.p, q, limit=20)
    assert found <= {r["kind"] for r in res["results"]}
    assert found or not res["results"]


def test_a_cited_source_stays_hidden(bare, case):
    view = View(case.p)
    plain = EventAccount(event=case.event)
    assert view.account_visible(plain)
    assert not extensions.source_scope(case.p).sources_visible(anchor=object())
    assert not extensions.source_scope(case.p).sources_visible(use=object())


def test_ai_tools(bare, case):
    run = {"user": case.user, "proceeding": case.p}
    assert tools.dispatch_tool("list_evidence_uses", {}, **run) == {"uses": [], "count": 0}
    assert tools.dispatch_tool("get_claim_brief", {"claim_local_id": "A1"}, **run)["evidence_uses"] == []
    assert tools.dispatch_tool("list_authority_pinpoints", {}, **run) == {"authorities": [], "count": 0}
    assert tools.dispatch_tool("resolve_binder_location", {"query": "B1"}, **run) == {"kind": "none", "candidates": []}


def test_tools_without_a_handler_are_not_offered(monkeypatch):
    names = [t["name"] for t in tools.TOOL_DEFINITIONS]
    assert LOCAL_TOOLS | PRODUCT_TOOLS <= set(names) and set(names) == set(tools._DISPATCHERS)
    before = list(tools.TOOL_DEFINITIONS)
    try:
        monkeypatch.delitem(tools._DISPATCHERS, "search_case_law")
        tools.register_tools({})
        assert "search_case_law" not in {t["name"] for t in tools.TOOL_DEFINITIONS}
    finally:
        monkeypatch.undo()
        tools.register_tools({})
    assert tools.TOOL_DEFINITIONS == before
