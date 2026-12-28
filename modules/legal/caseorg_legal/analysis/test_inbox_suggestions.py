"""Inbox → AI suggestions: four sources in one list with one set of words, read through each source's own scope.

Synthetic world from test_suggestions (X1, X2, EV-OPEN permitted in X1, EV-OTHER permitted in X2 only).
"""

from rest_framework.test import APIClient

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import snippets as snippet_service
from caseorg_core.citations.models import Anchor
from caseorg_legal.research.models import AuthorityProposal

from .models import GraphSuggestion
from .test_suggestions import PASSWORD, propose, relation, w  # noqa: F401  (w is a fixture)


def _client(w):
    c = APIClient()
    assert c.login(username=w["user"].username, password=PASSWORD)
    return c


def _url(code="X1", tail=""):
    return f"/api/proceedings/{code}/inbox/suggestions{tail}"


def _world(w):
    x1 = w["x1"]
    Proposal.objects.create(proceeding=x1, kind=Proposal.Kind.CLAIM, title="Breach of the supply contract",
                            rationale="The emails show late deliveries.", provider_name="Local", model_id="m1",
                            created_by=w["user"])
    Proposal.objects.create(proceeding=x1, kind=Proposal.Kind.CLAIM, title="Old idea",
                            status=Proposal.Status.EXPIRED, created_by=w["user"])
    snippet_service.propose_snippet(w["user"], x1, anchor_ids=[w["open"].id], explanation="When the meeting was",
                                    idempotency_key="k1", run_id="r1")
    s, _ = propose(w, relation(w))
    AuthorityProposal.objects.create(proceeding=x1, citation="2020 SCC 1", name="Test v. Case",
                                     why="Same kind of late delivery.")
    AuthorityProposal.objects.create(proceeding=x1, citation="2019 SCC 2", name="Other v. Case", why="No.",
                                     status=AuthorityProposal.Status.REJECTED)
    return s


def test_one_list_in_one_set_of_words(w):
    s = _world(w)
    body = _client(w).get(_url()).json()
    by_source = {}
    for r in body["results"]:
        by_source.setdefault(r["source"], []).append(r)
    assert set(by_source) == {"proposal", "snippet", "analysis", "law"}
    assert all(r["status"] == "suggested" for r in body["results"])
    assert body["counts"] == {"suggested": 4, "accepted": 0, "rejected": 1, "out_of_date": 1}
    assert by_source["proposal"][0]["title"] == "Breach of the supply contract"
    assert by_source["proposal"][0]["by"] == "Local · m1"
    assert by_source["snippet"][0]["summary"] == "The meeting was on 1 March."
    assert by_source["snippet"][0]["from"] == "EV-OPEN"
    assert by_source["analysis"][0]["ref"] == s.local_id
    assert by_source["analysis"][0]["open"].endswith(f"sel={s.local_id}")
    assert by_source["law"][0]["title"] == "Test v. Case · 2020 SCC 1"

    assert _client(w).get(_url(tail="?count_only=1")).json() == {"suggested": 4}
    done = _client(w).get(_url(tail="?status=out_of_date")).json()["results"]
    assert [r["title"] for r in done] == ["Old idea"]
    assert len(_client(w).get(_url(tail="?status=all")).json()["results"]) == 6


def test_analysis_left_unresolved_still_waits_with_its_reason(w):
    s = _world(w)
    GraphSuggestion.objects.filter(id=s.id).update(status=GraphSuggestion.Status.UNRESOLVED)
    row = next(r for r in _client(w).get(_url()).json()["results"] if r["source"] == "analysis")
    assert row["status"] == "suggested" and row["status_note"] == "Left unresolved"


def test_passages_outside_the_case_never_appear(w):
    _world(w)
    other = Anchor.objects.get(version__evidence_item__label="EV-OTHER")
    snippet_service.propose_snippet(w["user"], w["x2"], anchor_ids=[other.id], idempotency_key="k2", run_id="r2")
    rows = _client(w).get(_url()).json()["results"]
    assert [r["from"] for r in rows if r["source"] == "snippet"] == ["EV-OPEN"]
    x2 = _client(w).get(_url("X2")).json()["results"]
    assert [r["from"] for r in x2 if r["source"] == "snippet"] == ["EV-OTHER"]


def test_bad_status_and_unknown_case(w):
    c = _client(w)
    assert c.get(_url(tail="?status=maybe")).status_code == 400
    assert c.get(_url("NOPE")).status_code == 404


def test_proposal_and_passage_rows_say_which_agent_run_made_them(w):
    from caseorg_core.ai.models import AgentRun

    _world(w)
    run = AgentRun.objects.create(run_id="run_inbox_01", proceeding=w["x1"], user=w["user"], agent_id="claude",
                                  prompt="Find claims")
    Proposal.objects.create(proceeding=w["x1"], kind=Proposal.Kind.CLAIM, title="From the run", run=run,
                            created_by=w["user"])
    rows = _client(w).get(_url(tail="?status=all")).json()["results"]
    runs = {r["title"]: r.get("run") for r in rows if r["source"] == "proposal"}
    assert runs == {"From the run": "run_inbox_01", "Breach of the supply contract": "", "Old idea": ""}
    assert [r["run"] for r in rows if r["source"] == "snippet"] == ["r1"]
    assert all("run" not in r for r in rows if r["source"] in ("analysis", "law"))


def test_run_narrows_the_rows_and_the_counts(w):
    _world(w)
    c = _client(w)
    body = c.get(_url(tail="?status=all&run=r1")).json()
    assert [(r["source"], r["run"]) for r in body["results"]] == [("snippet", "r1")]
    assert sum(body["counts"].values()) == 1
    assert c.get(_url(tail="?status=all&run=nothing")).json()["counts"] == {
        "suggested": 0, "accepted": 0, "rejected": 0, "out_of_date": 0}


def test_a_waiting_proposal_stays_listed_however_many_were_decided_after_it(w, monkeypatch):
    from . import inbox_suggestions

    monkeypatch.setattr(inbox_suggestions, "DECIDED_LIMIT", 3)
    x1 = w["x1"]
    Proposal.objects.create(proceeding=x1, kind=Proposal.Kind.CLAIM, title="Oldest, still waiting", created_by=w["user"])
    for n in range(5):
        Proposal.objects.create(proceeding=x1, kind=Proposal.Kind.CLAIM, title=f"Decided {n}",
                                status=Proposal.Status.REJECTED, created_by=w["user"])
    body = _client(w).get(_url()).json()
    assert [r["title"] for r in body["results"] if r["source"] == "proposal"] == ["Oldest, still waiting"]
    assert body["counts"]["suggested"] == 1 and body["counts"]["rejected"] == 3
    assert body["truncated"] is True, "more decided proposals than listed"


def test_citation_review_cost_is_bounded_and_revocation_hides_details(w, django_assert_max_num_queries):
    from caseorg_core.ai.services import proposals
    from caseorg_core.documents.models import UseGrant

    case, user, anchor = w["x1"], w["user"], w["open"]
    Proposal.objects.bulk_create([
        Proposal(proceeding=case, kind=Proposal.Kind.CLAIM, title=f"Synthetic {n}", created_by=user,
                 citations=[{"anchor_id": anchor.pk}, {"label": anchor.version.evidence_item.label,
                                                      "version": anchor.version.number}])
        for n in range(25)
    ])
    with django_assert_max_num_queries(7):  # the same for one proposal or many
        rows = proposals.list_proposals(user, case)
    assert len(rows) == 25 and all(len(row["citations"]) == 2 for row in rows)
    UseGrant.objects.filter(proceeding=case, acquisition__evidence_item=anchor.version.evidence_item).update(status="revoked")
    assert all(not row["citations"] and "Synthetic" not in row["title"] for row in proposals.list_proposals(user, case))


def test_waiting_items_and_run_counts_survive_history_limits(w, monkeypatch):
    from . import inbox_suggestions
    from .services import suggestions

    _world(w)
    monkeypatch.setattr(inbox_suggestions, "LIMIT", 1)
    monkeypatch.setattr(suggestions, "LIST_LIMIT", 0)
    client = _client(w)
    assert len(client.get(_url()).json()["results"]) == 4
    assert client.get(_url(tail="?run=r1&count_only=1")).json() == {"suggested": 1}


def test_activity_keeps_older_unfinished_suggestion_runs(w, monkeypatch):
    from .models import SuggestionRun
    from .services import suggestion_runs

    monkeypatch.setattr(suggestion_runs, "LIST_LIMIT", 1)
    for run_id, status in [("busy", "running"), ("old", "done"), ("new", "done")]:
        SuggestionRun.objects.create(proceeding=w["x1"], run_id=run_id, status=status, created_by=w["user"])
    assert [row["run_id"] for row in suggestion_runs.list_runs(w["x1"])] == ["new", "busy"]
