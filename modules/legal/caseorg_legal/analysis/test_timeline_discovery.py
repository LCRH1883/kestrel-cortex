from caseorg_core.chronology.models import Event
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .models import GraphSuggestion
from .services import timeline_discovery as discovery
from .test_evidence_matching import receipt_case  # noqa: F401


def test_explicit_dates_preserve_written_time_and_avoid_ambiguous_dates():
    first = "The pump stopped at 2026-05-08T23:50:00-07:00."
    second = "Technicians delivered the replacement on 9 May 2026."
    text = "\n".join([
        first,
        "Signed 05/06/2026 by both customer representatives.",
        "The work ran from 2026-05-08 to 2026-05-09.",
        "Delivery was due before 11 May 2026.",
        "The order shipped on 30 February 2026.",
        second,
    ])
    rows = list(discovery._passages(text))
    assert [row[2]["precision"] for row in rows] == ["day", "unknown", "day", "day", "day"]
    a, ambiguous, interval, boundary, b = rows
    assert text[a[0]:a[1]] == first
    assert a[2] == {
        "precision": "day", "date_start": "2026-05-08",
        "date_text": "2026-05-08T23:50:00-07:00", "time": "23:50",
    }
    assert ambiguous[2]["date_text"] == "05/06/2026" and "date_start" not in ambiguous[2]
    assert interval[2]["date_end"] == "2026-05-09" and interval[2]["range_meaning"] == "lasted"
    assert boundary[2]["date_qualifier"] == "before"
    assert text[b[0]:b[1]] == second
    assert b[2]["date_start"] == "2026-05-09"


def test_document_date_is_cited_reviewable_and_idempotent(user, receipt_case):
    passage = "The synthetic pump stopped on 9 May 2026."
    version = ingest(user, passage.encode(), "pump-log.md")
    run = process(version)

    assert discovery.discover(user, receipt_case, run) is None
    assert discovery.discover(user, receipt_case, run) is None
    proposal = GraphSuggestion.objects.get(proceeding=receipt_case, rule=discovery.RULE)
    assert proposal.status == GraphSuggestion.Status.PROPOSED
    assert proposal.citations.get().anchor.quote == passage
    assert proposal.payload["date"]["date_start"] == "2026-05-09"
    assert not Event.objects.filter(description__contains="synthetic pump").exists()
    assert discovery.available(proposal, user)

    UseGrant.objects.filter(proceeding=receipt_case, acquisition__blob=version.blob).update(status="revoked")
    assert not discovery.available(proposal, user)


def test_chat_metadata_uses_the_reported_device_day_and_skips_an_ambiguous_clock():
    from types import SimpleNamespace

    message = SimpleNamespace(tz_status="ok", sent_local="2026-05-08T23:50:00", sent_raw="5/8/26, 11:50 PM")
    block = SimpleNamespace(text=" Pump stopped. ", block_type="chat_message", page=None, chat_message=message)
    start, end, dates, _ = discovery._metadata(block, None)
    assert block.text[start:end] == "Pump stopped."
    assert dates == {
        "precision": "day", "date_start": "2026-05-08", "time": "23:50", "date_text": "5/8/26, 11:50 PM",
    }
    message.tz_status = "ambiguous"
    assert discovery._metadata(block, None) is None


def test_email_metadata_keeps_sender_offset_without_using_receipt_time():
    from types import SimpleNamespace

    written = "Fri, 8 May 2026 23:50:00 -0700"
    mail = SimpleNamespace(sent_at_raw=written, sent_at_reported="2026-05-08T23:50:00-07:00", tz_offset_minutes=-420)
    block = SimpleNamespace(text=f"Date: {written}", block_type="page", page=1)
    start, end, dates, _ = discovery._metadata(block, mail)
    assert block.text[start:end] == written
    assert dates == {"precision": "day", "date_start": "2026-05-08", "time": "23:50", "date_text": written}


def test_worker_finishes_dated_passages_and_review_rechecks_the_cited_grant(
    user, client, receipt_case, monkeypatch,
):
    from caseorg_core.citations.testing import make_source

    from .link_models import LinkWorkItem
    from .services import link_jobs, suggestions
    from .test_link_jobs import _finish_work

    monkeypatch.setattr(discovery, "BLOCK_LIMIT", 1)
    first = "The synthetic compressor stopped on 9 May 2026."
    second = "The synthetic compressor restarted on 10 May 2026."
    link_jobs.set_enabled(receipt_case, user, True)
    _, version, copy = make_source(user, receipt_case, "EV-1772", [(first, "embedded"), (second, "embedded")])
    work = LinkWorkItem.objects.get(reading=version.extraction_runs.get())

    assert _finish_work(work) == LinkWorkItem.State.COMPLETE
    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    assert [s.citations.get().anchor.quote for s in proposals] == [first, second]
    assert not Event.objects.filter(description__contains="synthetic compressor").exists()

    a, b = proposals
    base = "/api/proceedings/C1/analysis/suggestions"
    url = f"{base}/{a.local_id}"
    assert client.get(url).status_code == 200
    accepted = client.post(f"{url}/review", {"revision": a.revision, "action": "accept"}, format="json")
    assert accepted.status_code == 200, accepted.content
    event = Event.objects.get(description__contains=first)
    assert event.accounts.get().anchor_id == a.citations.get().anchor_id

    UseGrant.objects.filter(acquisition=copy, proceeding=receipt_case, purpose=UseGrant.Purpose.LITIGATION).update(
        status=UseGrant.Status.REVOKED,
    )
    assert not suggestions.visible_queue(receipt_case, user).filter(pk=b.pk).exists()
    assert client.get(f"{base}/{b.local_id}").status_code == 404
    denied = client.post(f"{base}/{b.local_id}/review", {"revision": b.revision, "action": "accept"}, format="json")
    assert denied.status_code == 404
    assert not Event.objects.filter(description__contains=second).exists()


def test_promise_and_deadline_keep_distinct_dates_and_non_occurrences_remain_statements():
    quote = "I promised on 14 March to pay by 30 April."
    promise, due = list(discovery._passages(quote))
    assert promise[2] == {"precision": "unknown", "date_text": "14 March"}
    assert "making a promise" in promise[3]
    assert due[2] == {"precision": "unknown", "date_text": "by 30 April"}
    assert "promised deadline" in due[3]
    for text in ("I never paid on 9 May 2026.", "If it had cleared on 9 May 2026, we might have shipped."):
        row, = list(discovery._passages(text))
        assert row[3].startswith("Source records a denial or condition:")


def test_existing_event_receives_distinct_account_dates_only_after_review(client, user, receipt_case):
    from datetime import date

    from caseorg_core.chronology.models import EventLink
    from caseorg_core.citations.testing import make_source

    from .services.fact_chronology import pending

    event = Event.objects.create(
        description="The compressor stopped", precision="month", date_start=date(2026, 5, 1), created_by=user,
    )
    EventLink.objects.create(event=event, proceeding=receipt_case)
    wordings = ("The compressor stopped in May 2026.", "The compressor stopped on May 6, 2026.",
                "The compressor stopped after May 8, 2026.")
    _, version, _ = make_source(user, receipt_case, "EV-1782", [(line, "embedded") for line in wordings])
    discovery.discover(user, receipt_case, version.extraction_runs.get())
    proposals = list(GraphSuggestion.objects.filter(rule=discovery.RULE, proceeding=receipt_case).order_by("pk"))
    assert [p.kind for p in proposals] == [GraphSuggestion.Kind.DATE_ASSERTION] * 3
    assert [p.citations.get().anchor.quote for p in proposals] == list(wordings)
    assert not event.accounts.exists()
    found = {row["id"]: row for row in pending(receipt_case, user)["results"]}
    assert found[proposals[-1].local_id]["date"]["sort"] is None
    for proposal in proposals:
        path = f"/api/proceedings/C1/analysis/suggestions/{proposal.local_id}/review"
        response = client.post(path, {"revision": proposal.revision, "action": "accept"}, format="json")
        assert response.status_code == 200, response.content
    assert list(event.accounts.order_by("pk").values_list("precision", "date_qualifier", "date_text")) == [
        ("month", "on", "May 2026"), ("day", "on", "May 6, 2026"), ("day", "after", "after May 8, 2026"),
    ]
    event.refresh_from_db()
    assert event.precision == "month" and event.date_start == date(2026, 5, 1)
    response = client.get("/api/proceedings/C1/analysis/timeline?dimension=reported")
    assert response.status_code == 200, response.content
    timeline = response.json()
    later = event.accounts.order_by("pk").last()
    uncertain = next(row for row in timeline["context"]["undated"] if row["account_id"] == later.pk)
    assert uncertain["uncertain"] and uncertain["start"] is None and uncertain["date_conflict"]


def test_new_reading_replaces_pending_review_but_preserves_accepted_source(client, user, receipt_case):
    from caseorg_core.citations.services import verify_anchor
    from caseorg_core.citations.testing import make_source
    from caseorg_core.extraction.models import ExtractionRun, SourceBlock

    first = "The valve closed on May 6, 2026."
    second = "The pump stopped on May 7, 2026."
    _, version, _ = make_source(user, receipt_case, "EV-1783", [(first, "embedded"), (second, "embedded")])
    from caseorg_legal.binders import services as binders
    from caseorg_legal.binders.models import Binder

    run = version.extraction_runs.get()
    edition = binders.new_edition(Binder.objects.create(proceeding=receipt_case, title="Synthetic reading history"))
    binders.add_leaves(edition, volume=1, tab="1", leaf_start=1, version=version, page_start=1)
    frozen = binders.freeze(edition, user)
    provenance = frozen.manifest_sha256
    discovery.discover(user, receipt_case, run)
    accepted, stale = GraphSuggestion.objects.filter(rule=discovery.RULE, proceeding=receipt_case).order_by("pk")
    path = f"/api/proceedings/C1/analysis/suggestions/{accepted.local_id}/review"
    response = client.post(path, {"revision": accepted.revision, "action": "accept"}, format="json")
    assert response.status_code == 200, response.content
    accepted.refresh_from_db()
    newer = ExtractionRun.objects.create(
        version=version, generation=2, profile="test", status=ExtractionRun.Status.READY, page_count=2,
    )
    for order, text in enumerate((first, second.replace("May 7", "May 8")), 1):
        SourceBlock.objects.create(run=newer, order=order, page=order, origin="embedded", text=text, search_text=text)
    discovery.discover(user, receipt_case, newer)
    assert discovery.available(accepted, user)
    assert not discovery.available(stale, user)
    pinned = accepted.citations.get().anchor
    assert pinned.run_id == run.pk and pinned.quote == first and verify_anchor(pinned)["status"] == "resolved"
    refreshed = GraphSuggestion.objects.get(citations__anchor__run=newer, rule=discovery.RULE)
    assert discovery.available(refreshed, user) and refreshed.payload["date"]["date_start"] == "2026-05-08"
    frozen.refresh_from_db()
    assert frozen.manifest_sha256 == provenance
    resolved = binders.resolve(receipt_case, "edition 1 vol 1 tab 1 leaf 1")["candidates"][0]
    assert resolved["source_page"] == pinned.page_start == 1
    assert frozen.leaves.get().version_id == pinned.version_id == version.pk


def test_literal_relative_dates_resolve_only_with_an_explicit_day():
    from .services.timeline_language import relative_to_message

    statement = "The technician arrived two days after May 8, 2026."
    row, = list(discovery._passages(statement))
    assert row[2] == {
        "precision": "day", "date_start": "2026-05-10", "date_text": "two days after May 8, 2026",
    }
    assert list(discovery._passages("The technician arrived yesterday.")) == []
    assert relative_to_message("The technician arrived yesterday.", {"date_start": "2026-01-01"}) == {
        "precision": "day", "date_start": "2025-12-31", "date_text": "yesterday (message dated 2026-01-01)",
    }


def test_reported_order_is_cited_reviewed_and_only_then_used_for_inference(client, user, receipt_case):
    from caseorg_core.chronology.models import EventLink, EventRelation
    from caseorg_core.citations.testing import make_source

    events = []
    for description in ("The pump stopped", "The valve opened", "The tank emptied"):
        event = Event.objects.create(description=description, precision="unknown", created_by=user)
        EventLink.objects.create(event=event, proceeding=receipt_case)
        events.append(event)
    lines = ("The pump stopped before the valve opened.", "The tank emptied after the valve opened.",
             "If the tank emptied before the pump stopped.")
    _, version, _ = make_source(user, receipt_case, "EV-1784", [(line, "embedded") for line in lines])
    discovery.discover(user, receipt_case, version.extraction_runs.get())
    proposals = list(GraphSuggestion.objects.filter(rule=discovery.RULE, kind="event_relation").order_by("pk"))
    assert [p.citations.get().anchor.quote for p in proposals] == list(lines[:2])
    assert not EventRelation.objects.filter(proceeding=receipt_case).exists()
    url = "/api/proceedings/C1/analysis/suggestions"
    path = f"{url}/{proposals[0].local_id}/review"
    denied = client.post(path, {"revision": proposals[0].revision, "action": "accept",
                                "edits": {"relation_type": "causes"}}, format="json")
    assert denied.status_code == 400
    for proposal in proposals:
        response = client.post(f"{url}/{proposal.local_id}/review",
                               {"revision": proposal.revision, "action": "accept"}, format="json")
        assert response.status_code == 200, response.content
    reviewed = list(EventRelation.objects.filter(proceeding=receipt_case).order_by("pk"))
    assert [(r.from_event_id, r.to_event_id, r.review_status) for r in reviewed] == [
        (events[0].pk, events[1].pk, "reviewed"), (events[1].pk, events[2].pk, "reviewed"),
    ]
    graph_url = "/api/proceedings/C1/analysis/timeline"
    response = client.get(graph_url)
    assert response.status_code == 200, response.content
    assert response.json()["order"]["inferred"] == [{
        "from": f"event:{events[0].pk}", "to": f"event:{events[2].pk}", "relations": [r.pk for r in reviewed],
    }]
    _, reverse, _ = make_source(user, receipt_case, "EV-1786", [("The tank emptied before the pump stopped.", "embedded")])
    discovery.discover(user, receipt_case, reverse.extraction_runs.get())
    reverse_proposal = GraphSuggestion.objects.get(rule=discovery.RULE, citations__anchor__version=reverse)
    response = client.post(f"{url}/{reverse_proposal.local_id}/review",
                           {"revision": reverse_proposal.revision, "action": "accept"}, format="json")
    assert response.status_code == 200, response.content
    contradiction = EventRelation.objects.get(from_event=events[2], to_event=events[0], proceeding=receipt_case)
    result = client.get(graph_url).json()["order"]
    assert result["inferred"] == []
    assert set(result["conflicts"]) == {contradiction.pk, *(r.pk for r in reviewed)}


def test_relative_day_proposal_pins_both_passages_without_creating_an_extra_account(client, user, receipt_case):
    from caseorg_core.citations.testing import make_source

    basis = "The mechanic arrived on May 8, 2026."
    relative = "The next day the pump restarted."
    _, version, _ = make_source(user, receipt_case, "EV-1785", [(f"{basis} {relative}", "embedded")])
    discovery.discover(user, receipt_case, version.extraction_runs.get())
    proposal = GraphSuggestion.objects.get(rule=discovery.RULE, payload__description=f"Source reports a relative date: {relative}")
    assert list(proposal.citations.order_by("order").values_list("role", "anchor__quote")) == [
        ("describes", relative), ("context", basis),
    ]
    assert proposal.payload["date"]["date_start"] == "2026-05-09"
    url = f"/api/proceedings/C1/analysis/suggestions/{proposal.local_id}"
    preview = {entry["label"]: entry["value"] for entry in client.get(url).json()["preview"]}
    assert "one account" in preview["Creates"] and "date" in preview["Creates"]
    assert preview["Description"] == relative
    response = client.post(f"/api/proceedings/C1/analysis/suggestions/{proposal.local_id}/review",
                           {"revision": proposal.revision, "action": "accept"}, format="json")
    assert response.status_code == 200, response.content
    event = Event.objects.get(description__contains=relative)
    assert event.accounts.get().anchor.quote == relative
    assert event.description == preview["Description"]
    accepted = client.get(url).json()
    assert [c["quote"] for c in accepted["citations"]] == [relative, basis]
    assert all(c["reader_href"] for c in accepted["citations"])


def test_order_projection_excludes_unreviewed_disputed_and_non_order_edges():
    from .services.timeline_language import projected_order

    def edge(at, to, pk, status="reviewed", kind="precedes", dispute="unknown"):
        return {
            "from": at, "to": to, "relation_id": pk, "relation_kind": kind,
            "review_status": status, "dispute_state": dispute,
        }

    one = edge("a", "b", 1)
    for ignored in (edge("b", "c", 2, status="proposed"), edge("b", "c", 2, dispute="disputed"),
                    edge("b", "c", 2, kind="causes")):
        assert projected_order([one, ignored]) == {"inferred": [], "conflicts": [], "limited": False}


def test_annotation_dates_are_not_automatically_reported_as_events(user, receipt_case):
    version = ingest(user, b"The pump stopped on 9 May 2026.", "annotation.md")
    run = process(version)
    for kind in ("footnote", "endnote", "comment"):
        run.blocks.update(block_type=kind)
        assert discovery.discover(user, receipt_case, run) is None
        assert not GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).exists()


def test_broader_relative_phrases_keep_explicit_reference_and_weekday_ambiguity():
    from .services.timeline_language import relative_to_message, relative_to_preceding_day

    reported = {"date_start": "2026-05-08"}
    assert relative_to_message("The pump stopped two weeks ago.", reported)["date_start"] == "2026-04-24"
    assert relative_to_message("The pump stopped the day before yesterday.", reported)["date_start"] == "2026-05-06"
    assert relative_to_message("The engineer arrived last Friday.", reported)["date_start"] == "2026-05-01"
    assert relative_to_message("The engineer arrives next Monday.", reported)["precision"] == "unknown"
    assert relative_to_preceding_day("The machine stopped the following Monday.", "2026-05-08")["date_start"] == "2026-05-11"
    row, = discovery._passages("The machine stopped two weeks after May 8, 2026.")
    assert row[2]["date_start"] == "2026-05-22"


def test_exclusive_bounds_and_denied_future_statements_stay_distinct():
    row, = discovery._passages("The machine stopped after May 3, 2026 and before May 7, 2026.")
    assert row[2] == {"precision": "day", "date_start": "2026-05-04", "date_end": "2026-05-06",
                      "range_meaning": "between", "date_text": "after May 3, 2026 and before May 7, 2026"}
    for quote in ("The operator denied stopping the pump on May 6, 2026.",
                  "The shipment is scheduled for May 6, 2026.",
                  "The duty officer expected the pump to stop on May 6, 2026."):
        row, = discovery._passages(quote)
        assert row[3].startswith("Source records a denial or condition:")


def test_reference_association_is_a_review_lead_only():
    from types import SimpleNamespace

    match = SimpleNamespace(pk=1, description="The service team replaced pump R-1709.")
    other = SimpleNamespace(pk=2, description="The service team replaced pump R-1710.")
    unrelated = SimpleNamespace(pk=3, description="The supplier disputed payment for R-1709.")
    source = "The service team replaced the damaged pump R-1709 on May 8, 2026."
    assert discovery.event_candidates([match, other, unrelated], source) == []
    assert discovery.possible_event_candidates([match, other, unrelated], source) == [match]


def test_calendar_periods_month_year_offsets_and_month_end_safety():
    from .services.timeline_language import relative_to_preceding_day

    q2, = discovery._passages("The contractor completed roof repairs in Q2 2026.")
    assert q2[2] == {
        "precision": "month", "date_start": "2026-04-01", "date_end": "2026-06-01",
        "range_meaning": "between", "date_text": "Q2 2026",
    }
    ko_q3, = discovery._passages("시공사가 2026년 3분기에 옥상 보수를 완료했다.")
    assert ko_q3[2]["date_start"] == "2026-07-01" and ko_q3[2]["date_end"] == "2026-09-01"
    early_may, = discovery._passages("The invoice arrived in early May 2026.")
    assert early_may[2] == {
        "precision": "month", "date_start": "2026-05-01", "date_text": "early May 2026",
    }
    late_feb, = discovery._passages("Inspection occurred in late February 2026.")
    assert late_feb[2] == {"precision": "month", "date_start": "2026-02-01", "date_text": "late February 2026"}
    season, = discovery._passages("Water intrusion began in summer 2026.")
    assert season[2] == {"precision": "unknown", "date_text": "summer 2026"}

    one_month, = discovery._passages("The follow-up inspection happened one month after May 8, 2026.")
    assert one_month[2]["precision"] == "day" and one_month[2]["date_start"] == "2026-06-08"
    # Fail closed instead of guessing Feb 28 for "one month after January 31".
    jan31, = discovery._passages("The follow-up inspection happened one month after January 31, 2026.")
    assert jan31[2]["precision"] == "unknown" and "date_start" not in jan31[2]
    month_offset, = discovery._passages("Payment cleared two months after May 2026.")
    assert month_offset[2]["precision"] == "month" and month_offset[2]["date_start"] == "2026-07-01"
    assert relative_to_preceding_day("The following month the leak worsened.", "2026-05-08") == {
        "precision": "month", "date_start": "2026-06-01", "date_text": "The following month (relative to 2026-05-08)",
    }
    assert relative_to_preceding_day("The previous year the roof was patched.", "2026-05-08")["date_start"] == "2025-01-01"


def test_korean_relative_offsets_qualifiers_ranges_and_sentence_splitting():
    from .services.timeline_language import relative_to_message, relative_to_preceding_day

    reported = {"date_start": "2026-05-08"}
    assert relative_to_message("어제 점검을 완료했다.", reported)["date_start"] == "2026-05-07"
    assert relative_to_message("지난 금요일에 계약서에 서명했다.", reported)["date_start"] == "2026-05-01"
    assert relative_to_message("다음 월요일에 방문한다.", reported)["precision"] == "unknown"
    assert relative_to_preceding_day("이튿날 수리가 시작되었다.", "2026-05-08")["date_start"] == "2026-05-09"
    ko_offset, = discovery._passages("2026년 5월 8일 3일 후 송금이 확인되었다.")
    assert ko_offset[2]["precision"] == "day" and ko_offset[2]["date_start"] == "2026-05-11"
    ko_before, = discovery._passages("임대인은 2026년 5월 8일 이전에 통지서를 보냈다.")
    assert ko_before[2]["date_qualifier"] == "before" and ko_before[2]["date_start"] == "2026-05-08"
    ko_range, = discovery._passages("공사는 2026년 5월 1일부터 2026년 5월 8일까지 진행되었다.")
    assert ko_range[2]["range_meaning"] == "lasted"
    assert ko_range[2]["date_start"] == "2026-05-01" and ko_range[2]["date_end"] == "2026-05-08"

    two_sentences = list(discovery._passages(
        "Dr. Kim arrived on May 8, 2026. Alex signed the receipt on May 9, 2026."
    ))
    assert [row[2]["date_start"] for row in two_sentences] == ["2026-05-08", "2026-05-09"]
    assert "Dr. Kim" in two_sentences[0][3]


def test_fact_chronology_source_date_supports_periods_years_and_qualifiers():
    from .services.fact_chronology import source_date

    assert source_date("2026-05-08T14:30:00Z")["sort"] == "2026-05-08"
    assert source_date("2026")["precision"] == "year" and source_date("2026")["sort"] == "2026-01-01"
    assert source_date("2026년")["sort"] == "2026-01-01"
    q2 = source_date("Q2 2026")
    assert q2["precision"] == "month" and q2["sort"] == "2026-04-01" and q2["date_end"] == "2026-06-01"
    qualified = source_date("after May 8, 2026")
    assert qualified["sort"] is None and qualified["date_qualifier"] == "after"
    ko_qualified = source_date("2026년 5월 8일 이전")
    assert ko_qualified["sort"] is None and ko_qualified["date_qualifier"] == "before"


def test_complete_declaration_date_in_words_keeps_the_spelled_citation():
    from .services.timeline_dates import dates_in

    wording = "twenty-third day of November, two thousand and twenty-four"
    text = "The inspector visited the property on the " + wording + "."
    (a, b, when), = dates_in(text)
    assert text[a:b] == when["date_text"] == wording
    assert when["date_start"] == "2024-11-23" and when["precision"] == "day"
