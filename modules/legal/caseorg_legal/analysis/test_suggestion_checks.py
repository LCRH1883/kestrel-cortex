"""What might be wrong with a suggestion: the checks that read this case's records, the list and the address.

Made-up world X1/X2 of ``test_suggestions``. Evidence links use the made-up case of ``test_evidence_link_proposals``.
"""

import datetime

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import snippets as snippet_service
from caseorg_core.ai.services import suggestion_checks as core_checks
from caseorg_core.chronology.models import Event, EventLink
from caseorg_core.documents.models import UseGrant
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.arguments.test_evidence_link_proposals import linkage
from caseorg_legal.arguments.test_evidence_link_proposals import propose as propose_link
from caseorg_legal.arguments.tests import client, procs, source, user  # noqa: F401
from caseorg_legal.research.models import AuthorityProposal

from .models import FactualProposition, GraphSuggestion, SourceOriginGroup, SourceOriginMember
from .services import suggestion_checks
from .test_inbox_suggestions import _client, _url
from .test_suggestions import _event, _source, propose, relation, w  # noqa: F401  (w is a fixture)


def _proposal(w, kind, title="Made-up title", payload=None, **more):
    return Proposal.objects.create(proceeding=w["x1"], kind=kind, title=title, payload=payload or {},
                                   created_by=w["user"], **more)


def _asked(c, key, code="X1", status=200):
    resp = c.get(_url(code, f"/checks?key={key}"))
    assert resp.status_code == status, resp.content
    return resp.json()


def _codes(body):
    return [f["code"] for f in body["found"]]


def _text(body, code):
    one, = [f for f in body["found"] if f["code"] == code]
    return one["level"], f'{one["short"]} {one["text"]}'


def _analysis_event(w, day=None, precision="day", title="Crew left the site"):
    date = {"precision": precision, "date_start": day} if day else {"precision": "unknown"}
    s, _ = propose(w, {"kind": "event", "payload": {"description": title, "date": date},
                       "citations": [{"ref": f"anchor:{w['open'].id}", "role": "describes"}]})
    return s


def test_a_date_that_was_not_checked_is_not_called_nothing_to_point_out(w, monkeypatch):
    monkeypatch.setattr(core_checks, "OFF", frozenset({("date_not_in_words", "en")}))
    s = _analysis_event(w, "2024-03-09")
    body = _asked(_client(w), f"analysis:{s.local_id}")
    assert body["found"] == [] and body["skipped"].count("dates") == 1 and "dates" not in body["compared"]
    row, = _client(w).get(_url()).json()["results"]
    assert row["checks"] == {"warnings": 0, "notes": 0, "codes": [], "ran": False}


# ------------------------------------------------------------------ deadlines and events


def test_a_worked_out_deadline_says_how_it_was_counted(w):
    c = _client(w)
    p = _proposal(w, Proposal.Kind.DEADLINE, payload={"date": "2024-03-15", "worked_out": "14 days after 1 March 2024"})
    body = _asked(c, f"proposal:{p.pk}")
    assert _text(body, "date_worked_out") == (
        "warning", "Date was worked out. The document does not state this date. How it was counted: 14 days after 1 March 2024")
    assert "date_not_in_words" not in _codes(body)


def test_a_deadline_the_document_states_is_compared_with_its_words(w):
    c = _client(w)
    cited = [{"anchor_id": w["open"].id, "quote": "The meeting was on 1 March.", "quote_check": "matches"}]
    stated = _proposal(w, Proposal.Kind.DEADLINE, payload={"date": "2024-03-01", "worked_out": ""}, citations=cited)
    wrong = _proposal(w, Proposal.Kind.DEADLINE, payload={"date": "2024-04-19", "worked_out": ""}, citations=cited)
    assert _codes(_asked(c, f"proposal:{stated.pk}")) == ["date_no_year"]
    assert _codes(_asked(c, f"proposal:{wrong.pk}")) == ["date_not_in_words"]


def test_an_event_on_a_day_the_chronology_already_has(w):
    c = _client(w)
    s = _analysis_event(w, "2024-03-01")
    body = _asked(c, f"analysis:{s.local_id}")
    assert _text(body, "already_there") == (
        "warning", "Same day. The chronology already has an event on 1 March 2024: “Site meeting held”. "
                   "Check that this is not the same one.")
    assert "dates" in body["compared"]
    for day, precision in (("2024-03-09", "day"), ("2024-03-01", "month")):
        s = _analysis_event(w, day, precision, title=f"Other {day} {precision}")
        assert "already_there" not in _codes(_asked(c, f"analysis:{s.local_id}"))


def test_the_same_title_is_named_first_and_archived_or_other_cases_events_never(w):
    c = _client(w)
    _event(w["user"], "Crew left the site.", 1, w["x1"])
    s = _analysis_event(w, "2024-03-01", title="crew left the site.")
    assert "“Crew left the site”" in _text(_asked(c, f"analysis:{s.local_id}"), "already_there")[1]
    elsewhere = _analysis_event(w, "2024-03-02", title="Van arrived")  # "Other case event" is on 2 March in X2 only
    body = _asked(c, f"analysis:{elsewhere.local_id}")
    assert "already_there" not in _codes(body) and "Other case" not in str(body)
    Event.objects.filter(pk=w["e2"].pk).update(archived_at=datetime.datetime(2024, 5, 1, tzinfo=datetime.UTC))
    archived = _analysis_event(w, "2024-03-04", title="Gate shut")
    assert "already_there" not in _codes(_asked(c, f"analysis:{archived.local_id}"))


def test_an_event_without_a_day_says_so(w):
    assert "no_date" in _codes(_asked(_client(w), f"analysis:{_analysis_event(w).local_id}"))


@pytest.mark.parametrize(("stance", "words"), [
    ("denied", "denied"), ("hypothetical", "only possible"), ("alleged", "alleged"), ("reported", None)])
def test_a_fact_that_may_not_have_happened(w, stance, words):
    s = _analysis_event(w, "2024-03-09")
    s.payload["fact"] = {"kind": "reported_event", "stance": stance, "fields": {"action": [0, 11]}}
    s.save(update_fields=["payload"])
    body = _asked(_client(w), f"analysis:{s.local_id}")
    if words is None:
        assert "not_done" not in _codes(body)
    else:
        assert _text(body, "not_done") == (
            "warning", f"May not have happened. These words are read as {words}, not as something that happened.")


def test_arguments_and_case_law(w):
    c = _client(w)
    argument = _proposal(w, Proposal.Kind.ARGUMENT)
    assert "no_source" in _codes(_asked(c, f"proposal:{argument.pk}"))
    given = AuthorityProposal.objects.create(proceeding=w["x1"], citation="2020 SCC 1", name="Test v. Case",
                                             suggested_pinpoints=[{"start": "12", "end": "14"}])
    none = AuthorityProposal.objects.create(proceeding=w["x1"], citation="2020 SCC 2", name="Other v. Case")
    body = _asked(c, f"law:{given.pk}")
    assert _text(body, "pinpoints") == (
        "note", "Paragraph numbers not checked. AI gave these. Look them up in the decision.")
    assert body["compared"] == []
    assert _asked(c, f"law:{none.pk}") == {"key": f"law:{none.pk}", "found": [], "compared": [], "skipped": []}


# ------------------------------------------------------------------ evidence links


def _use(w_or_case, fact, anchor, acquisition, by):
    return EvidenceUse.objects.create(proceeding=w_or_case, proposition=fact, evidence_item=acquisition.evidence_item,
                                      acquisition=acquisition, anchor=anchor, direction="supports", author=by)


def test_the_only_source_and_no_direction(user, client, linkage):  # noqa: F811
    p = propose_link(user, linkage)
    body = _asked(client, f"proposal:{p.pk}", "C1")
    assert _text(body, "only_source") == ("note", "Only source. No other source is linked to this fact here.")
    assert _text(body, "no_direction")[1] == (
        "Not for or against yet. This would be linked as context only. If the words support or contradict the fact, "
        "choose that under Edit first.")
    assert "quote_unchecked" not in _codes(body)  # the app took these words from the file


def test_a_link_with_a_direction_has_no_direction_note(user, client, linkage):  # noqa: F811
    p = propose_link(user, linkage, role="supports")
    assert "no_direction" not in _codes(_asked(client, f"proposal:{p.pk}", "C1"))


def test_another_source_of_the_fact_and_its_original(user, client, linkage):  # noqa: F811
    case, fact, _, acquisition = linkage
    p = propose_link(user, linkage)
    item, other, anchor = _source(user, "EV-9096", [case])
    _use(case, fact, anchor, other, user)
    assert not {"only_source", "same_origin"} & set(_codes(_asked(client, f"proposal:{p.pk}", "C1")))
    group = SourceOriginGroup.objects.create(proceeding=case, local_id="OG1", review_status="reviewed", created_by=user)
    for member in (item, acquisition.evidence_item):
        SourceOriginMember.objects.create(group=group, evidence_item=member)
    body = _asked(client, f"proposal:{p.pk}", "C1")
    assert _text(body, "same_origin") == (
        "note", "Not a second source. This has the same original as EV-9096, already linked to this fact.")
    # Once the other source is hidden here it is not counted and not named.
    UseGrant.objects.filter(acquisition=other).update(status=UseGrant.Status.REVOKED)
    body = _asked(client, f"proposal:{p.pk}", "C1")
    assert "EV-9096" not in str(body) and "only_source" in _codes(body) and "same_origin" not in _codes(body)


# ------------------------------------------------------------------ the address and the list


def test_unknown_hidden_decided_and_other_cases_answer_404(w):
    c = _client(w)
    cited = _proposal(w, Proposal.Kind.TASK, citations=[{"anchor_id": w["open"].id}])
    passage, _ = snippet_service.propose_snippet(w["user"], w["x1"], anchor_ids=[w["open"].id], idempotency_key="k1",
                                                 run_id="r1")
    linked, _ = propose(w, relation(w))
    keys = [f"proposal:{cited.pk}", f"snippet:{passage.pk}", f"analysis:{linked.local_id}"]
    for key in keys:
        assert _asked(c, key)["key"] == key
        _asked(c, key, "X2", 404)
    decided = _proposal(w, Proposal.Kind.TASK, status=Proposal.Status.REJECTED)
    for key in (f"proposal:{decided.pk}", "proposal:999999", "proposal:x", "proposal:²", "law:9", "analysis:SG99",
                "other:1", "", "proposal"):
        _asked(c, key, status=404)
    assert c.get(_url("NOPE", "/checks?key=proposal:1")).status_code == 404
    UseGrant.objects.filter(acquisition__evidence_item=w["open_item"]).update(status=UseGrant.Status.REVOKED)
    for key in keys:
        assert "EV-OPEN" not in str(_asked(c, key, status=404))
    rows = c.get(_url()).json()["results"]
    assert rows and not any("checks" in r for r in rows)


def test_waiting_rows_carry_their_counts_and_decided_rows_none(w):
    task = _proposal(w, Proposal.Kind.TASK, title="Call the clerk")
    event = _analysis_event(w, "2024-03-01")
    _proposal(w, Proposal.Kind.TASK, title="Old", status=Proposal.Status.REJECTED)
    rows = {r["key"]: r for r in _client(w).get(_url(tail="?status=all")).json()["results"]}
    assert rows[f"proposal:{task.pk}"]["checks"] == {"warnings": 0, "notes": 1, "codes": ["no_source"], "ran": True}
    checks = rows[f"analysis:{event.local_id}"]["checks"]
    assert checks["codes"] == ["date_no_year", "already_there"]
    assert (checks["warnings"], checks["notes"]) == (2, 0)
    assert checks["first"] == {"short": "Year not in the words.",
                               "text": "The words give 1 March but no year. Check the year 2024."}
    assert [r for r in rows.values() if r["status"] != "suggested" and "checks" in r] == []


def _fill(w, n):
    for i in range(n):
        x1, by = w["x1"], w["user"]
        item, acq, anchor = _source(by, f"EV-{n}-{i}", [x1], quote=f"Meeting {i} on 5 May 2024.")
        cited = [{"anchor_id": anchor.pk, "label": item.label, "version": 1, "quote": anchor.quote,
                  "quote_check": "matches"}]
        _proposal(w, Proposal.Kind.CLAIM, citations=cited)
        _proposal(w, Proposal.Kind.DEADLINE, payload={"date": "2024-05-05", "worked_out": ""}, citations=cited)
        s, _ = propose(w, {"kind": "event", "payload": {
            "description": f"Meeting {n} {i}", "date": {"precision": "day", "date_start": "2024-05-05"}},
            "citations": [{"ref": f"anchor:{anchor.pk}", "role": "describes"}]})
        snippet_service.propose_snippet(by, x1, anchor_ids=[anchor.pk], idempotency_key=f"k{n}-{i}", run_id="r1")
        AuthorityProposal.objects.create(proceeding=x1, citation=f"2020 SCC {n}{i}", name="Test v. Case")


def test_the_checks_cost_the_same_for_one_row_or_a_hundred(w):
    from .inbox_suggestions import all_rows
    from .services import suggestion_checks

    def cost():
        rows, _ = all_rows(w["user"], w["x1"])
        with CaptureQueriesContext(connection) as seen:
            suggestion_checks.add_to(w["user"], w["x1"], rows)
        assert all("checks" in r for r in rows)
        return len(rows), len(seen)

    _fill(w, 1)
    few, one = cost()
    _fill(w, 20)
    many, hundred = cost()
    assert few == 5 and many == 105
    assert hundred == one


def test_the_link_checks_cost_the_same_for_one_fact_or_many(user, client, linkage):  # noqa: F811
    from .inbox_suggestions import all_rows
    from .services import suggestion_checks

    case = linkage[0]

    def cost():
        rows, _ = all_rows(user, case)
        with CaptureQueriesContext(connection) as seen:
            suggestion_checks.add_to(user, case, rows)
        assert all(r["checks"]["codes"] for r in rows)
        return len(seen)

    def add(n):
        fact = FactualProposition.objects.create(proceeding=case, local_id=f"P-{n}", text=f"Fact {n}.", created_by=user)
        propose_link(user, (case, fact, *linkage[2:]))
        _, acquisition, anchor = _source(user, f"EV-7{n:03}", [case])
        _use(case, fact, anchor, acquisition, user)

    add(0)
    one = cost()
    for n in range(1, 25):
        add(n)
    assert cost() == one


def test_the_sidebar_count_works_out_no_checks(w, monkeypatch):
    from .services import suggestion_checks

    _proposal(w, Proposal.Kind.TASK)
    monkeypatch.setattr(suggestion_checks, "for_rows", lambda *a: pytest.fail("not for a count"))
    assert _client(w).get(_url(tail="?count_only=1")).json() == {"suggested": 1}


def test_an_event_linked_to_two_cases_is_one_event(w):
    EventLink.objects.create(event=w["e1"], proceeding=w["x2"])
    s = _analysis_event(w, "2024-03-01")
    assert _codes(_asked(_client(w), f"analysis:{s.local_id}")).count("already_there") == 1
    assert GraphSuggestion.objects.count() == 1


def test_a_translation_whose_numbers_were_not_checked_is_not_called_nothing_to_point_out():
    assert suggestion_checks.summary(core_checks.Findings((), ("version",), ("numbers",)))["ran"] is False
    assert suggestion_checks.summary(core_checks.Findings((), ("numbers", "version")))["ran"] is True
