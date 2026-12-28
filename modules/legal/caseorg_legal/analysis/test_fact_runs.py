"""The local model boundary feeding a human-reviewed, source-backed fact queue."""

import datetime as dt

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event, EventAccount, EventLink
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .models import FactualProposition, GraphSuggestion, SuggestionRun
from .services import fact_chronology, fact_grounding, fact_model, fact_runs, suggestion_runs, suggestions
from .services.common import AnalysisError

URL = "/api/proceedings/C1/intelligence/facts"
TEXT = "On 14 March I promised to pay by 30 April."
KOREAN_TEXT = "민지는 3월 14일에 4월 30일까지 돈을 갚겠다고 약속했다."


def promise_response(text):
    return fact_model._groundable(text, {"extractions": [
        {"promise": text, "promise_attributes": {"stance": "reported", "action": "promised to pay", "date": "14 March"}},
        {"deadline": text, "deadline_attributes": {"stance": "reported", "action": "pay", "deadline": "30 April"}},
    ]})


@pytest.mark.parametrize(("text", "date"), [
    (TEXT, "14 March"),
    ("On 14 March I reported that I promised to pay by 30 April.", None),
])
def test_only_an_explicit_leading_promise_date_is_recovered(text, date):
    result = fact_model._groundable(text, {"extractions": [{
        "promise": text, "promise_attributes": {"stance": "reported", "action": "promised to pay"},
    }]})
    claim, = fact_grounding.validate_output(fact_grounding.SourceWindow(1, 0, text), result)
    assert (claim.fields["date"].text if "date" in claim.fields else None) == date


def test_korean_date_spacing_resolves_to_original_code_points():
    quoted = "민지는 2025 년 3 월 14 일에 4 월 30 일까지 돈을 갚겠다고 약속했다."
    source = "😀 민지는 2025년 3월 14일에 4월30일까지 돈을 갚겠다고 약속했다."
    output = fact_model._groundable(source, {"extractions": [{
        "promise": quoted,
        "promise_attributes": {"stance": "reported", "action": "갚겠다고 약속했다", "date": "2025 년 3 월 14 일"},
    }, {
        "deadline": quoted,
        "deadline_attributes": {"stance": "reported", "action": "갚겠다고", "deadline": "4 월 30 일"},
    }]})
    promise, deadline = fact_grounding.validate_output(fact_grounding.SourceWindow(1, 42, source), output)
    assert promise.evidence.text == deadline.evidence.text == source[2:]
    assert (promise.evidence.start, promise.evidence.end) == (44, 42 + len(source))
    for field, expected in ((promise.fields["date"], "2025년 3월 14일"), (deadline.fields["deadline"], "4월30일")):
        assert source[field.start - 42:field.end - 42] == field.text == expected


@pytest.mark.parametrize(("text", "quote", "date", "action"), [
    # A formatting-equivalent occurrence is ambiguous even if another is an exact match.
    (KOREAN_TEXT + "\n" + KOREAN_TEXT.replace("3월 ", "3 월 "), KOREAN_TEXT, "3월 14일", "갚겠다고"),
    (KOREAN_TEXT, KOREAN_TEXT.replace("14일", "15 일"), "3 월 15 일", "갚겠다고"),
    (KOREAN_TEXT, KOREAN_TEXT, "3 월 14 일", "갚겠다 고"),
    (KOREAN_TEXT, KOREAN_TEXT.replace("갚겠다고", "갚겠다 고"), "3 월 14 일", "갚겠다고"),
    (KOREAN_TEXT.replace("3월 14일", "3월\n14일"), KOREAN_TEXT, "3월 14일", "갚겠다고"),
    (KOREAN_TEXT.replace("14일", "32일"), KOREAN_TEXT.replace("14일", "32 일"), "3 월 32 일", "갚겠다고"),
    (KOREAN_TEXT.replace("3월", "2025년 3월"), KOREAN_TEXT.replace("3월", "3 월"), "3 월 14 일", "갚겠다고"),
    ("3월 14일과 3 월 14 일 중 언제 갚겠다고 약속했나?", "3월 14일과 3 월 14 일 중 언제 갚겠다고 약속했나?",
     "3월 14일", "갚겠다고"),
])
def test_korean_spacing_never_guesses_a_date_or_relaxes_other_text(text, quote, date, action):
    with pytest.raises(fact_grounding.GroundingError, match="uniquely"):
        fact_model._groundable(text, {"extractions": [{
            "promise": quote,
            "promise_attributes": {"stance": "reported", "action": action, "date": date},
        }]})


def test_spacing_repair_does_not_accept_copied_examples():
    example = fact_model.EXAMPLE_PASSAGES[-1]
    source = example.replace("2월 3일", "2월3일")
    with pytest.raises(fact_grounding.GroundingError, match="supplied example"):
        fact_model._groundable(source, {"extractions": [{
            "promise": example,
            "promise_attributes": {"stance": "reported", "action": "보내겠다고 약속했다", "date": "2월 3일"},
        }]})


@pytest.fixture
def model(settings, monkeypatch):
    settings.CASEORG_FACT_OLLAMA_PORT = "11439"
    monkeypatch.setattr(fact_model.LocalFactModel, "check_model", lambda self: None)
    monkeypatch.setattr(fact_model.LocalFactModel, "extract", lambda self, text: promise_response(text))


def test_scan_preserves_promise_and_deadline_and_requires_review(client, user, model):
    proceeding = Proceeding.objects.get(code="C1")
    _, version, acquisition = make_source(user, proceeding, "EV-9401", [(TEXT, "embedded")])
    response = client.post(URL, {"label": "EV-9401", "version": version.number}, format="json")
    assert response.status_code == 202, response.data
    run_id = response.data["run_id"]
    assert not GraphSuggestion.objects.filter(run_id=run_id).exists()
    before = Event.objects.count(), FactualProposition.objects.count()
    suggestion_runs.execute(run_id)
    run = SuggestionRun.objects.get(run_id=run_id)
    assert (run.status, run.created_count) == ("done", 2), run.error
    assert (Event.objects.count(), FactualProposition.objects.count()) == before
    pending = client.get(URL + "/chronology").data["results"]
    assert {(row["kind"], row["date"]["written"], row["date"]["sort"]) for row in pending} == {
        ("promise", "14 March", None), ("deadline", "30 April", None),
    }
    rows = GraphSuggestion.objects.filter(run_id=run_id)
    promise = rows.get(payload__fact__kind="promise")
    detail = suggestions.detail(proceeding, user, promise.local_id)
    assert detail["fact"]["fields"] == {"action": "promised to pay", "date": "14 March"}
    citation, = detail["citations"]
    assert citation["quote"] == TEXT and f"anchor={citation['anchor_id']}" in citation["reader_href"]
    forbidden = client.post(f"{URL}/{promise.local_id}/chronology", {
        "revision": promise.revision, "description": "Payment was made.",
    }, format="json")
    assert forbidden.status_code == 400
    duplicate = fact_runs.start(proceeding, user, label="EV-9401", version=version.number)
    suggestion_runs.execute(duplicate.run_id)
    duplicate.refresh_from_db()
    assert (duplicate.status, duplicate.created_count) == ("done", 0)

    accepted = suggestions.review(proceeding, user, promise.local_id, {
        "action": "accept", "revision": promise.revision, "edits": {"text": "The source reports a promise, not payment."},
    })
    assert accepted.accepted_kind == "proposition"
    from caseorg_legal.arguments.models import EvidenceUse
    assert not EvidenceUse.objects.filter(proposition_id=accepted.accepted_id).exists()
    assert Event.objects.count() == before[0]

    UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
    deadline = rows.get(payload__fact__kind="deadline")
    hidden = suggestions.detail(proceeding, user, deadline.local_id)
    assert hidden["fact"] is None and hidden["citations"][0]["quote"] == ""
    assert client.get(URL + "/chronology").data["results"] == []
    with pytest.raises(AnalysisError, match="no longer available"):
        suggestions.review(proceeding, user, deadline.local_id, {"action": "accept", "revision": deadline.revision})


def test_invalid_output_or_revoked_access_rolls_back_batch(user, model, monkeypatch):
    proceeding = Proceeding.objects.get(code="C1")
    _, version, acquisition = make_source(user, proceeding, "EV-9401", [(TEXT, "embedded"), (TEXT, "embedded")])
    n = 0

    def invalid_second(self, text):
        nonlocal n
        n += 1
        if n == 2:
            return {"schema": fact_grounding.SCHEMA, "claims": [{"kind": "invented"}]}
        return promise_response(text)

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", invalid_second)
    run = fact_runs.start(proceeding, user, label="EV-9401", version=version.number)
    before = Anchor.objects.count()
    suggestion_runs.execute(run.run_id)
    run.refresh_from_db()
    assert (run.status, run.created_count) == ("failed", 0)
    assert "ungrounded" in run.error and Anchor.objects.count() == before

    def revoke(self, text):
        UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
        return promise_response(text)

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", revoke)
    next_run = fact_runs.start(proceeding, user, label="EV-9401", version=version.number)
    suggestion_runs.execute(next_run.run_id)
    next_run.refresh_from_db()
    assert (next_run.status, next_run.created_count) == ("failed", 0)
    assert "not permitted" in next_run.error and Anchor.objects.count() == before


def test_scans_continue_at_exact_next_block_and_compare_scoped_dates(client, user, model, monkeypatch):
    proceeding = Proceeding.objects.get(code="C1")
    other = Proceeding.objects.get(code="C2")
    text = "Jo says parcel PX-193 arrived on 12 June 2025."
    _, version, _ = make_source(user, proceeding, "EV-9401", [(text, "embedded"), (TEXT, "embedded")])
    monkeypatch.setattr(fact_runs, "MAX_WINDOWS", 1)
    received = []

    def respond(self, passage):
        received.append(passage)
        if passage == TEXT:
            return promise_response(passage)
        return fact_model._groundable(passage, {"extractions": [
            {"reported_event": passage, "reported_event_attributes": {
                "stance": "alleged", "action": "arrived", "attribution": "Jo says", "date": "12 June 2025",
            }},
        ]})

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", respond)
    run = fact_runs.start(proceeding, user, label="EV-9401", version=version.number)
    suggestion_runs.execute(run.run_id)
    foreign = client.post(URL.replace("/C1/", "/C2/"), {"continue_run": run.run_id}, format="json")
    assert foreign.status_code == 404
    second = client.post(URL, {"continue_run": run.run_id}, format="json")
    assert second.status_code == 202, second.data
    suggestion_runs.execute(second.data["run_id"])
    assert received == [text, TEXT]

    for case, description in ((proceeding, "Parcel PX-193 arrived"), (other, "Foreign parcel PX-193 arrived")):
        event = Event.objects.create(description=description, date_start=dt.date(2025, 6, 12), precision="day",
                                     created_by=user, is_synthetic=True)
        EventLink.objects.create(event=event, proceeding=case)
    dated, *undated = client.get(URL + "/chronology").data["results"]
    assert dated["date"]["sort"] == "2025-06-12" and dated["attribution"] == "Jo says"
    assert [e["label"] for e in dated["possible_duplicates"]] == ["Parcel PX-193 arrived"]
    assert len(undated) == 2



def test_duplicate_candidates_use_overlapping_dates_and_only_permitted_exact_references(client, user, model, monkeypatch):
    case = Proceeding.objects.get(code="C1")
    other = Proceeding.objects.get(code="C2")
    month = "June 2025"
    claim = f"Parcel PX-193 arrived in {month}."
    _, version, claim_copy = make_source(user, case, "EV-9401", [(claim, "embedded")])

    def respond(self, text):
        return fact_model._groundable(text, {"extractions": [{
            "reported_event": text,
            "reported_event_attributes": {"stance": "reported", "action": "arrived", "date": month},
        }]})

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", respond)
    run = fact_runs.start(case, user, label="EV-9401", version=version.number)
    suggestion_runs.execute(run.run_id)

    def event(description, start, *, proceeding=case, **fields):
        row = Event.objects.create(description=description, date_start=start, created_by=user, **fields)
        EventLink.objects.create(event=row, proceeding=proceeding)
        return row

    day = dt.date(2025, 6, 1)
    for index in range(5):
        event(f"Parcel PX-{194 + index} arrived", day)
    event("Parcel PX-1930 arrived", day)
    event("Parcel PX-193 and PX-194 arrived", day)
    event("Parcel PX-193 arrived", day, proceeding=other)
    event("Parcel PX-193 arrived outside June", dt.date(2025, 7, 1))
    event("Unrelated parcel arrived", day)
    overlapping = event("Parcel PX-193 arrived around month-end", dt.date(2025, 5, 28),
                        date_end=dt.date(2025, 6, 3), range_meaning="between")
    candidate = event("Parcel PX-193 arrived mid-June", dt.date(2025, 6, 12))
    _, source, candidate_copy = make_source(user, case, "EV-9402", [("Parcel PX-193 arrived.", "embedded")])
    anchor = Anchor.objects.create(
        version=source, kind=Anchor.Kind.PAGES, page_start=1, page_end=1,
        quote="Parcel PX-193 arrived.", created_by=user,
    )
    EventAccount.objects.create(
        event=candidate, proceeding=case, anchor=anchor, date_start=dt.date(2025, 6, 12), created_by=user,
    )
    second = event("Parcel PX-193 arrival log", day, precision="month")
    reserve = event("Parcel PX-193 delivery note", dt.date(2025, 6, 30))

    def duplicates():
        row, = client.get(URL + "/chronology").data["results"]
        assert row["date"]["precision"] == "month"
        return [entry["id"] for entry in row["possible_duplicates"]]

    assert duplicates() == [overlapping.pk, second.pk, candidate.pk]
    UseGrant.objects.filter(acquisition=candidate_copy).update(status=UseGrant.Status.REVOKED)
    assert duplicates() == [overlapping.pk, second.pk, reserve.pk]
    UseGrant.objects.filter(acquisition=claim_copy).update(status=UseGrant.Status.REVOKED)
    assert client.get(URL + "/chronology").data["results"] == []


def test_pending_limit_counts_only_visible_facts(client, user, model, monkeypatch):
    case = Proceeding.objects.get(code="C1")
    monkeypatch.setattr(fact_chronology, "LIMIT", 1)
    def respond(self, text):
        return fact_model._groundable(text, {"extractions": [{
            "promise": text,
            "promise_attributes": {"stance": "reported", "action": "promised to pay",
                                   "date": "14 March" if "14 March" in text else "15 March"},
        }]})

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", respond)
    visible = "On 14 March I promised to pay."
    hidden = "On 15 March I promised to pay."
    _, source, revoked_copy = make_source(user, case, "EV-9401", [(hidden, "embedded")])
    _, kept, _ = make_source(user, case, "EV-9402", [(visible, "embedded")])
    for version in (source, kept):
        run = fact_runs.start(case, user, label=version.evidence_item.label, version=version.number)
        suggestion_runs.execute(run.run_id)
    UseGrant.objects.filter(acquisition=revoked_copy).update(status=UseGrant.Status.REVOKED)
    result = client.get(URL + "/chronology").data
    assert len(result["results"]) == 1 and result["limited"] is False
    assert result["results"][0]["date"]["written"] == "14 March"

def test_no_worker_is_queued_when_local_facts_are_disabled(client, settings):
    settings.CASEORG_FACT_OLLAMA_PORT = ""
    assert client.get(URL).data["enabled"] is False
    response = client.post(URL, {"label": "EV-9401", "version": 1}, format="json")
    assert response.status_code == 503 and not SuggestionRun.objects.filter(scope__kind=fact_runs.SCOPE).exists()


def test_fact_switch_blocks_configured_model_and_retains_source_backed_review(client, user, model, settings, monkeypatch):
    proceeding = Proceeding.objects.get(code="C1")
    _, version, _ = make_source(user, proceeding, "EV-9401", [(TEXT, "embedded")])
    selection = {"label": "EV-9401", "version": version.number}
    complete = fact_runs.start(proceeding, user, **selection)
    suggestion_runs.execute(complete.run_id)
    queued = fact_runs.start(proceeding, user, **selection)

    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"fact-extraction"}
    monkeypatch.setattr(fact_model.LocalFactModel, "check_model", lambda self: pytest.fail("disabled fact model called"))
    assert client.get(URL).data["enabled"] is False
    assert client.post(URL, selection, format="json").status_code == 503
    suggestion_runs.execute(queued.run_id)
    queued.refresh_from_db()
    assert queued.status == "failed" and "not enabled" in queued.error
    assert not GraphSuggestion.objects.filter(run_id=queued.run_id).exists()
    promise = GraphSuggestion.objects.get(run_id=complete.run_id, payload__fact__kind="promise")
    assert suggestions.detail(proceeding, user, promise.local_id)["citations"][0]["quote"] == TEXT


def test_reported_fact_date_and_event_stay_separate_until_accepted(client, user, model, monkeypatch):
    proceeding = Proceeding.objects.get(code="C1")
    date = "12 June 2025"
    text = f"The parcel was delivered on {date}."
    _, version, acquisition = make_source(user, proceeding, "EV-9401", [(text, "embedded")])
    monkeypatch.setattr(fact_model.LocalFactModel, "extract", lambda self, passage: fact_model._groundable(passage, {
        "extractions": [{"reported_event": text, "reported_event_attributes": {
            "stance": "reported", "action": "was delivered", "date": date,
        }}],
    }))
    run = fact_runs.start(proceeding, user, label="EV-9401", version=version.number)
    suggestion_runs.execute(run.run_id)
    original = GraphSuggestion.objects.get(run_id=run.run_id)
    event = Event.objects.create(description="Existing delivery entry", precision="unknown",
                                 created_by=user, is_synthetic=True)
    EventLink.objects.create(event=event, proceeding=proceeding)
    endpoint = f"{URL}/{original.local_id}/chronology"
    before = (EventAccount.objects.count(), Event.objects.count())
    attached = client.post(endpoint, {"revision": original.revision, "event": event.pk}, format="json")
    created = client.post(endpoint, {"revision": original.revision, "description": "Delivery reported"}, format="json")
    assert attached.status_code == 201, attached.data
    assert created.status_code == 201, created.data
    assert (EventAccount.objects.count(), Event.objects.count()) == before
    assertion = GraphSuggestion.objects.get(local_id=attached.data["local_id"], proceeding=proceeding)
    reviewed = suggestions.review(proceeding, user, assertion.local_id, {
        "action": "accept", "revision": assertion.revision,
    })
    account = EventAccount.objects.get(pk=reviewed.accepted_id)
    assert account.event_id == event.pk and account.date_start == dt.date(2025, 6, 12)
    assert account.anchor.quote == text and Event.objects.count() == before[1]

    UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
    detail = suggestions.detail(proceeding, user, created.data["local_id"])
    assert detail["fact"] is None and detail["payload"] == {} and date not in str(detail)


@pytest.mark.parametrize(("text", "promise_date", "deadline"), [
    (TEXT, "14 March", "30 April"),
    (KOREAN_TEXT, "3월 14일", "4월 30일"),
])
def test_pinned_model_sends_a_real_promise_to_the_review_queue(client, user, text, promise_date, deadline):
    if fact_model.port() is None:
        pytest.skip("Opt-in real Ollama integration requires the local fact port.")
    proceeding = Proceeding.objects.get(code="C1")
    _, version, _ = make_source(user, proceeding, "EV-9401", [(text, "embedded")])
    started = client.post(URL, {"label": "EV-9401", "version": version.number}, format="json")
    assert started.status_code == 202, started.data
    before = Event.objects.count()
    suggestion_runs.execute(started.data["run_id"])
    run = SuggestionRun.objects.get(run_id=started.data["run_id"])
    assert (run.status, run.created_count) == ("done", 2), run.error
    projected = client.get(URL + "/chronology").data["results"]
    assert {(row["kind"], row["date"]["written"], row["date"]["sort"]) for row in projected} == {
        ("promise", promise_date, None), ("deadline", deadline, None),
    }
    for proposal in GraphSuggestion.objects.filter(run_id=run.run_id):
        detail = suggestions.detail(proceeding, user, proposal.local_id)
        assert detail["citations"][0]["quote"] == text
    assert Event.objects.count() == before


def test_word_rendering_is_not_a_second_source_for_facts_or_meaning_search(user):
    from caseorg_core.documents.models import DocumentVersion
    from caseorg_core.search import semantic
    from .services import fact_sources

    proceeding = Proceeding.objects.get(code="C1")
    _, version, _ = make_source(user, proceeding, "EV-9427", [(TEXT, "embedded")])
    version.kind = DocumentVersion.Kind.DOCX
    version.save(update_fields=["kind"])
    run = version.extraction_runs.get()
    section = run.blocks.create(order=2, block_type="paragraph", block_key="p1",
                                text=TEXT, search_text=TEXT.lower(), origin="embedded")
    annotations = [
        run.blocks.create(order=order, block_type=kind, block_key=f"{kind}:1.p1",
                          text=TEXT, search_text=TEXT.lower(), origin="embedded")
        for order, kind in enumerate(("footnote", "endnote", "comment"), 3)
    ]
    assert list(fact_sources.source_blocks(version, run, proceeding)) == [section]
    windows = [w for page in semantic._pages(user, proceeding) for w in page.windows.values()]
    assert [w.block_id for w in windows] == [section.pk, *(note.pk for note in annotations)]


@pytest.mark.parametrize("kind", ["html", "markdown"])
def test_quoted_web_sections_do_not_feed_fact_extraction(user, kind):
    from .services import fact_sources

    proceeding = Proceeding.objects.get(code="C1")
    _, version, _ = make_source(user, proceeding, "EV-9428", [])
    version.kind = kind
    version.save(update_fields=["kind"])
    run = version.extraction_runs.get()
    body = run.blocks.create(order=1, block_type="paragraph", block_key="body",
                             text=TEXT, search_text=TEXT.lower(), origin="embedded")
    run.blocks.create(order=2, block_type="quote", block_key="quote",
                      text=TEXT, search_text=TEXT.lower(), origin="embedded")
    if kind == "html":
        run.blocks.create(order=3, block_type="paragraph", block_key="/html/body/blockquote[2]/p",
                          text=TEXT, search_text=TEXT.lower(), origin="embedded")
    assert list(fact_sources.source_blocks(version, run, proceeding)) == [body]
