"""Inbox → AI suggestions: several accepted at once, each by its own service and rules. Synthetic world X1/X2."""

import pytest

from caseorg_core.ai.models import Proposal, Snippet
from caseorg_core.ai.services import proposals as ai_proposals
from caseorg_core.ai.services import snippets as snippet_service
from caseorg_core.audit.models import AuditEvent
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.tasks.models import Task

from .test_inbox_suggestions import _client, _url
from .test_suggestions import w  # noqa: F401  (w is a fixture)


def _task(w, title, case="x1", **more):
    return Proposal.objects.create(proceeding=w[case], kind=Proposal.Kind.TASK, title=title, payload={}, created_by=w["user"], **more)


def _event_proposal(w, day="2024-03-01", title="Crew met on site"):
    return ai_proposals.create_proposal(
        w["user"], w["x1"], kind=Proposal.Kind.EVENT, title=title,
        payload={"anchor_id": w["open"].pk, "description": title, "date_start": day})


def _accept(w, *keys, code="X1"):
    items = [k if isinstance(k, dict) else {"key": k} for k in keys]
    return _client(w).post(_url(code, "/accept"), {"items": items}, format="json")


def test_ticked_suggestions_are_accepted_and_each_is_recorded(w):
    one, two, left = _task(w, "Call the clerk"), _task(w, "Order the transcript"), _task(w, "Not ticked")
    passage, _ = snippet_service.propose_snippet(
        w["user"], w["x1"], anchor_ids=[w["open"].id], explanation="", idempotency_key="k1", run_id="r1")
    rows = {r["key"]: r for r in _client(w).get(_url()).json()["results"]}
    keys = [f"proposal:{one.pk}", f"proposal:{two.pk}", f"snippet:{passage.pk}"]
    assert all(rows[k]["can_tick"] for k in keys)
    body = _accept(w, *keys, keys[0]).json()
    assert body == {"accepted": keys, "refused": []}
    assert set(Task.objects.filter(proceeding=w["x1"]).values_list("title", flat=True)) == {"Call the clerk", "Order the transcript"}
    passage.refresh_from_db()
    left.refresh_from_db()
    assert passage.status == Snippet.Status.APPROVED and passage.reviewed_by == w["user"]
    assert left.status == Proposal.Status.PENDING
    assert AuditEvent.objects.filter(action="ai.proposal_accepted").count() == 2


def test_one_that_cannot_be_accepted_says_why_and_does_not_hold_up_the_rest(w):
    anchor = w["open"]
    cited = _task(w, "From a passage", citations=[{"anchor_id": anchor.pk}])
    fine, decided = _task(w, "Fine"), _task(w, "Decided", status=Proposal.Status.REJECTED)
    UseGrant.objects.filter(proceeding=w["x1"], acquisition__evidence_item=anchor.version.evidence_item).update(status="revoked")
    body = _accept(w, f"proposal:{cited.pk}", f"proposal:{decided.pk}", "proposal:999999", f"proposal:{fine.pk}").json()
    assert body["accepted"] == [f"proposal:{fine.pk}"]
    assert [r["key"] for r in body["refused"]] == [f"proposal:{cited.pk}", f"proposal:{decided.pk}", "proposal:999999"]
    assert all(r["reason"] for r in body["refused"])
    cited.refresh_from_db()
    assert cited.status == Proposal.Status.PENDING
    assert list(Task.objects.filter(proceeding=w["x1"]).values_list("title", flat=True)) == ["Fine"]


def test_kinds_that_must_be_read_have_no_box_and_are_refused(w):
    several = {Proposal.Kind.TASK, Proposal.Kind.EVENT, Proposal.Kind.TAG, Proposal.Kind.COMMENT, Proposal.Kind.EVIDENCE_USE}
    for kind in set(Proposal.Kind.values) - several:
        p = Proposal.objects.create(proceeding=w["x1"], kind=kind, title="Read me", payload={}, created_by=w["user"])
        body = _accept(w, f"proposal:{p.pk}").json()
        assert not body["accepted"] and "by itself" in body["refused"][0]["reason"], kind
        p.refresh_from_db()
        assert p.status == Proposal.Status.PENDING
        p.delete()
    Proposal.objects.create(proceeding=w["x1"], kind=Proposal.Kind.CLAIM, title="Allegation", created_by=w["user"])
    _task(w, "Bad quote", citations=[{"label": "EV-OPEN", "quote_check": "not_found"}])
    assert [r["can_tick"] for r in _client(w).get(_url()).json()["results"]] == [False, False]


def test_a_passage_changed_since_it_was_shown_is_not_accepted(w):
    passage, _ = snippet_service.propose_snippet(
        w["user"], w["x1"], anchor_ids=[w["open"].id], explanation="", idempotency_key="k1", run_id="r1")
    shown = passage.revision
    snippet_service.review_snippet(w["user"], w["x1"], passage.pk, explanation="Changed")
    body = _accept(w, {"key": f"snippet:{passage.pk}", "revision": shown}).json()
    assert not body["accepted"] and len(body["refused"]) == 1
    passage.refresh_from_db()
    assert passage.status == Snippet.Status.CANDIDATE


def test_other_cases_and_bad_requests_change_nothing(w):
    other = _task(w, "In X2", case="x2")
    body = _accept(w, f"proposal:{other.pk}").json()
    assert not body["accepted"] and body["refused"][0]["key"] == f"proposal:{other.pk}"
    other.refresh_from_db()
    assert other.status == Proposal.Status.PENDING
    assert _accept(w, f"proposal:{other.pk}", code="NOPE").status_code == 404
    assert _accept(w).status_code == 400
    assert _accept(w, "law:1").status_code == 400
    assert _accept(w, *[f"proposal:{n}" for n in range(1, 102)]).status_code == 400


def test_an_unexpected_failure_keeps_what_was_accepted_before_it(w, monkeypatch):
    one, two = _task(w, "First"), _task(w, "Second")
    real = ai_proposals.accept_proposal

    def broken(proposal, user, **more):
        if proposal.pk == two.pk:
            raise RuntimeError("broken")
        return real(proposal, user, **more)

    monkeypatch.setattr(ai_proposals, "accept_proposal", broken)
    with pytest.raises(RuntimeError):
        _accept(w, f"proposal:{one.pk}", f"proposal:{two.pk}")
    assert list(Task.objects.filter(proceeding=w["x1"]).values_list("title", flat=True)) == ["First"]


def test_a_warning_that_was_not_shown_leaves_the_row_waiting(w):
    # Dated 1 March 2024: the words give no year, and the chronology already has an event that day.
    event = _event_proposal(w)
    key = f"proposal:{event.pk}"
    checks = {r["key"]: r for r in _client(w).get(_url()).json()["results"]}[key]["checks"]
    assert checks["codes"] == ["date_no_year", "already_there"]
    body = _accept(w, {"key": key, "seen": ["date_no_year"]}).json()
    assert body == {"accepted": [], "refused": [
        {"key": key, "reason": "Something to check came up since you looked: Same day."}]}
    event.refresh_from_db()
    assert event.status == Proposal.Status.PENDING
    assert _accept(w, {"key": key, "seen": checks["codes"]}).json()["accepted"] == [key]
    record = AuditEvent.objects.get(action="ai.proposal_accepted")
    assert record.detail["checks"] == ["date_no_year", "already_there"]
    assert "Site meeting" not in str(record.detail)


def test_a_request_from_an_older_screen_works_as_before(w):
    key = f"proposal:{_event_proposal(w).pk}"
    assert _accept(w, key).json() == {"accepted": [key], "refused": []}
    assert "checks" not in AuditEvent.objects.get(action="ai.proposal_accepted").detail


def test_a_new_note_does_not_stop_it_and_unknown_codes_are_not_kept(w):
    key = f"proposal:{_task(w, 'Call the clerk').pk}"  # its note: no source named
    assert _accept(w, {"key": key, "seen": ["made_up"]}).json()["accepted"] == [key]
    assert "checks" not in AuditEvent.objects.get(action="ai.proposal_accepted").detail
    assert _accept(w, {"key": key, "seen": ["Not a code!"]}).status_code == 400


def test_two_events_on_one_day_do_not_hold_up_each_other(w):
    one, two = _event_proposal(w, "2024-03-09"), _event_proposal(w, "2024-03-09", title="Second")
    keys = [f"proposal:{one.pk}", f"proposal:{two.pk}"]
    body = _accept(w, *({"key": k, "seen": ["date_not_in_words"]} for k in keys)).json()
    assert body == {"accepted": keys, "refused": []}


def test_a_passage_keeps_the_codes_in_its_review(w):
    passage, _ = snippet_service.propose_snippet(
        w["user"], w["x1"], anchor_ids=[w["open"].id], explanation="", idempotency_key="k1", run_id="r1")
    DocumentVersion.objects.create(
        evidence_item=w["open_item"], number=2, blob=w["open"].version.blob, original_name="EV-OPEN.pdf", kind="pdf",
        created_by=w["user"])
    key = f"snippet:{passage.pk}"
    refused, = _accept(w, {"key": key, "seen": []}).json()["refused"]
    assert refused["reason"] == "Something to check came up since you looked: Newer version."
    assert _accept(w, {"key": key, "seen": ["newer_version"]}).json()["accepted"] == [key]
    assert [r.note for r in passage.reviews.all()] == ["Checks shown: newer_version"]
