"""Relative, procedural, ranged and qualified date wording in English and Korean."""

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .models import GraphSuggestion
from .services import timeline_dates, timeline_discovery as discovery
from .services import timeline_language
from .test_evidence_matching import receipt_case  # noqa: F401
from .test_chronology_shared import _discover_all


def test_relative_date_phrasing_en_and_ko_bounded_without_invented_precision():
    # Anchor: Tuesday 2026-04-14 (Mon–Sun week: 2026-04-13..2026-04-19)
    anchor = {"precision": "day", "date_start": "2026-04-14", "date_text": "2026-04-14"}

    # English: same day, N days earlier/before/later/after (N <= 14), >14 fails closed, previous/following week.
    assert timeline_language.relative_to_message("The same day the valve opened.", anchor)["date_start"] == "2026-04-14"
    assert timeline_language.relative_to_message("That same day the guard signed in.", anchor)["date_start"] == "2026-04-14"
    assert timeline_language.relative_to_message("The pump stopped 3 days earlier.", anchor)["date_start"] == "2026-04-11"
    assert timeline_language.relative_to_message("The seal failed 3 days before.", anchor)["date_start"] == "2026-04-11"
    assert timeline_language.relative_to_message("The parts arrived 3 days later.", anchor)["date_start"] == "2026-04-17"
    assert timeline_language.relative_to_message("The crew returned 3 days after.", anchor)["date_start"] == "2026-04-17"
    assert timeline_language.relative_to_message("The filter clogged 14 days earlier.", anchor)["date_start"] == "2026-03-31"
    over_bound = timeline_language.relative_to_message("The filter clogged 15 days earlier.", anchor)
    assert over_bound["precision"] == "unknown" and "date_start" not in over_bound

    prev_week = timeline_language.relative_to_message("The previous week the sensor alarmed.", anchor)
    assert prev_week["precision"] == "day"
    assert prev_week["date_start"] == "2026-04-06"
    assert prev_week["date_end"] == "2026-04-12"
    assert prev_week["range_meaning"] == "between"

    next_week = timeline_language.relative_to_message("The following week the auditor inspects.", anchor)
    assert next_week["precision"] == "day"
    assert next_week["date_start"] == "2026-04-20"
    assert next_week["date_end"] == "2026-04-26"
    assert next_week["range_meaning"] == "between"

    # Korean: 같은 날, 그날, N일 전/후/뒤, 이틀 전/후, 사흘 전/후, 지난주, 다음 주.
    assert timeline_language.relative_to_message("같은 날 계약서에 서명했다.", anchor)["date_start"] == "2026-04-14"
    assert timeline_language.relative_to_message("그날 오후에 점검을 마쳤다.", anchor)["date_start"] == "2026-04-14"
    assert timeline_language.relative_to_message("3일 전 통지서를 받았다.", anchor)["date_start"] == "2026-04-11"
    assert timeline_language.relative_to_message("3일 후 대금을 지급한다.", anchor)["date_start"] == "2026-04-17"
    assert timeline_language.relative_to_message("3일 뒤 수리를 마쳤다.", anchor)["date_start"] == "2026-04-17"
    assert timeline_language.relative_to_message("이틀 전에 누수가 시작됐다.", anchor)["date_start"] == "2026-04-12"
    assert timeline_language.relative_to_message("이틀 후 부품을 교체했다.", anchor)["date_start"] == "2026-04-16"
    assert timeline_language.relative_to_message("사흘 전 견적서를 보냈다.", anchor)["date_start"] == "2026-04-11"
    assert timeline_language.relative_to_message("사흘 후 회신을 받았다.", anchor)["date_start"] == "2026-04-17"

    ko_prev = timeline_language.relative_to_message("지난주에 배관을 점검했다.", anchor)
    assert ko_prev["date_start"] == "2026-04-06" and ko_prev["date_end"] == "2026-04-12"
    assert ko_prev["range_meaning"] == "between"

    ko_next = timeline_language.relative_to_message("다음 주에 감사가 예정되어 있다.", anchor)
    assert ko_next["date_start"] == "2026-04-20" and ko_next["date_end"] == "2026-04-26"
    assert ko_next["range_meaning"] == "between"

    # Preceding-day anaphoric forms (EN & KO).
    assert timeline_language.relative_to_preceding_day("That same day the meter reset.", "2026-04-10")["date_start"] == "2026-04-10"
    assert timeline_language.relative_to_preceding_day("이틀 후 수리가 완료되었다.", "2026-04-10")["date_start"] == "2026-04-12"
    assert timeline_language.relative_to_preceding_day("그날 점검을 완료했다.", "2026-04-10")["date_start"] == "2026-04-10"


def test_procedural_and_meeting_minutes_phrasing_en_and_ko(user, receipt_case):
    text = "\n\n".join([
        "# Procedural & Meeting Minutes",
        "Date: 2026-04-01",
        "Pronounced on 2026-04-04.",
        "Order entered on April 9, 2026.",
        "Resolved on 2026-03-12.",
        "Board meeting held on 15 May 2026.",
        "2026년 4월 9일 선고",
        "2026년 4월 19일 선고 예정",
    ])
    version = ingest(user, text.encode("utf-8"), "procedural-minutes.md")
    assert version.kind == DocumentVersion.Kind.MARKDOWN
    run = process(version)

    _discover_all(user, receipt_case, run)
    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]
    propositions = [p for p in proposals if p.kind == GraphSuggestion.Kind.PROPOSITION]

    event_pairs = [(e.payload["date"]["date_start"], e.payload["description"]) for e in events]
    assert len(events) == 5
    assert any(d == "2026-04-04" and "Pronounced" in desc for d, desc in event_pairs)
    assert any(d == "2026-04-09" and "Order entered" in desc for d, desc in event_pairs)
    assert any(d == "2026-03-12" and "Resolved" in desc for d, desc in event_pairs)
    assert any(d == "2026-05-15" and "Board meeting held" in desc for d, desc in event_pairs)
    assert any(d == "2026-04-09" and "선고" in desc for d, desc in event_pairs)

    # Bare "Date: 2026-04-01" must NOT create a bogus standalone event.
    assert not any(d == "2026-04-01" for d, _ in event_pairs)

    # Korean planned ruling ("선고 예정") must become PROPOSITION, never confirmed EVENT.
    assert len(propositions) == 1
    assert "2026년 4월 19일 선고 예정" in propositions[0].payload["text"]
    assert all(discovery.available(p, user) for p in proposals)


def test_korean_relative_dates_anchored_to_doc_date_header_end_to_end(user, receipt_case):
    text = "\n\n".join([
        "# 현장 점검 보고서",
        "작성일: 2026-04-14",
        "이틀 전에 누수가 시작됐다.",
        "그날 오후에 점검을 마쳤다.",
        "지난주에 배관을 점검했다.",
        "다음 주에 감사가 예정되어 있다.",
    ])
    version = ingest(user, text.encode("utf-8"), "ko-relative-report.md")
    run = process(version)

    _discover_all(user, receipt_case, run)
    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]
    propositions = [p for p in proposals if p.kind == GraphSuggestion.Kind.PROPOSITION]

    dates = {e.payload["date"]["date_start"]: e for e in events}
    assert "2026-04-12" in dates  # 이틀 전
    assert "2026-04-14" in dates  # 그날
    assert "2026-04-06" in dates and dates["2026-04-06"].payload["date"]["date_end"] == "2026-04-12"  # 지난주
    assert all(e.citations.count() == 2 for e in events)
    assert len(propositions) == 1  # 다음 주 예정 -> PROPOSITION
    assert "다음 주" in propositions[0].payload["text"]
    assert all(discovery.available(p, user) for p in proposals)


def test_year_first_wording_preserves_citations_and_both_range_endpoints():
    for written, tail, expected in [("2024 / 06 / 19", "", "2024-06-19"), ("2026 - 08 - 31", "", "2026-08-31"),
                                    ("2027/8/8", "로", "2027-08-08")]:
        text = f"접수일 {written}{tail} 정정."
        (start, end, value), = timeline_dates.dates_in(text)
        assert value == timeline_dates.written_date(written)
        assert value["date_start"] == expected and text[start:end] == written
    text = "보장 기간 2024 / 12 / 31 ~ 2025 / 1 / 2까지"
    (start, end, value), = timeline_dates.dates_in(text)
    assert (value["date_start"], value["date_end"]) == ("2024-12-31", "2025-01-02")
    assert text[start:end] == value["date_text"] == "2024 / 12 / 31 ~ 2025 / 1 / 2"
    assert timeline_dates.dates_in("2025 / 02 / 29 ~ 2025 / 03 / 01") == []


def test_additional_date_wording_slash_ordinal_qualifiers_periods_and_ranges():
    # Slash YMD + strict calendar validation.
    assert timeline_dates.written_date("2026/04/10") == {
        "precision": "day", "date_start": "2026-04-10", "date_text": "2026/04/10",
    }
    assert timeline_dates.written_date("2026/4/10")["date_start"] == "2026-04-10"
    assert timeline_dates.written_date("2026/02/30") is None

    # Ordinal & verbose English dates.
    for sample, expected in (
        ("April 10th, 2026", "2026-04-10"),
        ("10th April 2026", "2026-04-10"),
        ("the 10th of April, 2026", "2026-04-10"),
        ("the 1st day of May, 2026", "2026-05-01"),
        ("3rd March 2026", "2026-03-03"),
    ):
        found = timeline_dates.dates_in(f"Filed on {sample}.")
        assert len(found) == 1, sample
        assert found[0][2]["precision"] == "day"
        assert found[0][2]["date_start"] == expected
    assert timeline_dates.dates_in("Filed on February 30th, 2026.") == []

    # Multi-word English legal/formal qualifiers.
    def _qual(sentence: str) -> dict:
        found = timeline_dates.dates_in(sentence)
        assert len(found) == 1, sentence
        start, end, val = found[0]
        return timeline_dates.qualify(sentence, start, val, end)

    assert _qual("Delivered on or about April 10th, 2026.")["date_qualifier"] == "about"
    assert _qual("Occurred in or around 2026/04/10.")["date_qualifier"] == "about"
    assert _qual("Filed prior to April 10, 2026.")["date_qualifier"] == "before"
    assert _qual("Paid on or before 2026-04-10.")["date_qualifier"] == "before"
    assert _qual("Due no later than 2026/04/10.")["date_qualifier"] == "before"
    assert _qual("Due not later than 10th April 2026.")["date_qualifier"] == "before"
    assert _qual("Issued subsequent to April 10, 2026.")["date_qualifier"] == "after"
    assert _qual("Effective on or after 2026-04-10.")["date_qualifier"] == "after"
    as_of = _qual("Balance as of April 10, 2026.")
    assert "date_qualifier" not in as_of
    assert as_of["precision"] == "day" and as_of["date_start"] == "2026-04-10"
    assert as_of["date_text"] == "as of April 10, 2026"

    # Korean qualifier suffixes.
    for suffix, expected_q in (
        ("경에", "about"), ("무렵에", "about"), ("즈음", "about"), ("즈음에", "about"),
        ("전후", "about"), ("전후에", "about"), ("이전에", "before"), ("이후에", "after"),
    ):
        q = _qual(f"2026년 4월 10일{suffix} 통지서를 발송했다.")
        assert q["date_qualifier"] == expected_q, suffix

    for sentence in ("Delivered before late November 2021.", "2021년 11월 초 이후에 보냈다."):
        uncertain = _qual(sentence)
        assert uncertain["precision"] == "unknown" and "date_start" not in uncertain
        assert "2021" in uncertain["date_text"]
    assert _qual("Delivered before November 2021.")["date_qualifier"] == "before"

    # Keep approximate wording without inventing boundaries.
    for phrase in (
        "at the beginning of April 2026", "start of April 2026", "the middle of April 2026",
        "at the end of April 2026", "by the end of April 2026",
    ):
        periods = timeline_language.calendar_periods(f"Inspection completed {phrase}.")
        assert len(periods) == 1, phrase
        val = periods[0][2]
        assert val == {"precision": "month", "date_start": "2026-04-01", "date_text": phrase}

    for phrase in (
        "at the beginning of 2026",
        "start of 2026",
        "at the end of 2026",
        "by the end of 2026",
    ):
        periods = timeline_language.calendar_periods(f"Inspection completed {phrase}.")
        assert len(periods) == 1, phrase
        val = periods[0][2]
        assert val["precision"] == "year" and val["date_start"] == "2026-01-01" and "date_end" not in val

    # Shorthand same-month / same-year date ranges + strict validation.
    for sample in (
        "April 10–14, 2026",
        "April 10-14, 2026",
        "April 10 to 14, 2026",
        "10–14 April 2026",
        "2026.04.10 ~ 2026.04.14",
        "2026/04/10 - 2026/04/14",
        "2026년 4월 10일~14일",
    ):
        found = timeline_dates.dates_in(f"Hearing held {sample}.")
        assert len(found) == 1, sample
        val = found[0][2]
        assert val["precision"] == "day"
        assert (val["date_start"], val["date_end"], val["range_meaning"]) == ("2026-04-10", "2026-04-14", "lasted")

    # Reversed or invalid calendar ranges must fail closed (never produce a range).
    assert not any(v.get("date_end") for _, _, v in timeline_dates.dates_in("Hearing held April 14-10, 2026."))
    assert not any(v.get("date_end") for _, _, v in timeline_dates.dates_in("Hearing held February 28-30, 2026."))


def test_legal_qualifiers_promised_deadlines_and_shorthand_ranges_end_to_end(user, receipt_case):
    text = "\n\n".join([
        "# Formal Chronology Notice",
        "The contractor delivered the pump no later than April 10th, 2026.",
        "The supplier promised on 2026/04/05 to deliver spare seals no later than the 20th of April, 2026.",
        "The tenant committed to vacate by the end of April 2026.",
        "The arbitration hearing took place April 10–14, 2026.",
        "계약서는 2026년 4월 12일 전후에 교부되었다.",
    ])
    version = ingest(user, text.encode("utf-8"), "formal-wording.md")
    _discover_all(user, receipt_case, process(version))

    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]
    propositions = [p for p in proposals if p.kind == GraphSuggestion.Kind.PROPOSITION]

    # Non-promise "no later than" stays a qualified EVENT (not misclassified as a denial).
    delivered = next(e for e in events if "delivered the pump" in e.payload["description"])
    assert delivered.payload["date"]["date_start"] == "2026-04-10"
    assert delivered.payload["date"]["date_qualifier"] == "before"

    # Promise-making date (2026-04-05) and promised deadlines preserve deadline semantics (never misclassified as denials).
    assert propositions == []
    promised_ev = next(
        e for e in events if e.payload["description"].startswith("Source reports making a promise:")
    )
    assert promised_ev.payload["date"]["date_start"] == "2026-04-05"

    deadlines = [e for e in events if e.payload["description"].startswith("Source states a promised deadline:")]
    assert len(deadlines) == 2
    by_deadline_start = {e.payload["date"]["date_start"]: e for e in deadlines}
    assert by_deadline_start["2026-04-20"].payload["date"]["date_qualifier"] == "before"
    deadline = by_deadline_start["2026-04-01"].payload["date"]
    assert deadline["precision"] == "month" and deadline.get("date_end") is None
    assert "end of April 2026" in deadline["date_text"]

    # Shorthand range emits EVENT with date_start/date_end/lasted.
    hearing = next(e for e in events if "arbitration hearing" in e.payload["description"])
    assert hearing.payload["date"]["date_start"] == "2026-04-10"
    assert hearing.payload["date"]["date_end"] == "2026-04-14"
    assert hearing.payload["date"]["range_meaning"] == "lasted"

    # Korean suffix 전후에 emits about qualifier.
    ko_ev = next(e for e in events if "교부되었다" in e.payload["description"])
    assert ko_ev.payload["date"]["date_start"] == "2026-04-12"
    assert ko_ev.payload["date"]["date_qualifier"] == "about"
    assert all(discovery.available(p, user) for p in proposals)


def test_labelled_compact_and_spelled_calendar_days_cite_the_written_dates():
    text = "접수일(연월일 8자리) 20251003. 이천이십오년 시월 십이일에 인도했다. 참조번호 20251017."
    assert [(text[a:b], d["date_start"]) for a, b, d in timeline_dates.dates_in(text)] == [
        ("20251003", "2025-10-03"), ("이천이십오년 시월 십이일", "2025-10-12"),
    ]


def test_explicit_eight_digit_date_fields_and_offsets_are_shared_by_all_three_readers():
    from datetime import date

    from caseorg_core.ai.services import date_wording, mention_candidates

    from .services.timeline_dates import dates_in

    day = date(2024, 2, 29)
    for words in (
        "Loss_date=20240229 in YYYYMMDD format.",
        "Date paid 20240229 (YYYYMMDD). Ref 20240228.",
        "🧾 지급일(YYYYMMDD) 칸에 20240229를 입력했다.",
        "💼 접수일(연월일 8자리) 입력란에는 20240229가 적혀 있었다.",
        "일자 (YYYYMMDD):20240229부터",
        "Initial entry YYYYMMDD: 20240229 (YYYYMMDD).",
        "🏦 Deposit 20240229 (year, month, day).",
        "서명일은 20240229 (연, 월, 일).",
        "보험 가입일자 여덟 자리 숫자는 20240229이다.",
        "지급일 (8자리): 20240229입니다.",
        "날짜 (연월일 여덟 자리) 20240229를 확인했다.",
    ):
        mention, = mention_candidates.find_dates(words)
        assert mention.readings == ("2024-02-29",)
        start, end, result = dates_in(words)[0]
        assert result["date_start"] == day.isoformat() and len(dates_in(words)) == 1
        checked, = date_wording.read(date_wording.plain(words), day, True).days
        assert (start, end) == (mention.start, mention.end) == (checked.start, checked.end)
        assert words[start:end] == "20240229" and checked.readings == ((2024, 2, 29),)


def test_identifiers_and_invalid_compact_dates_are_not_interpreted_as_dates():
    from datetime import date

    from caseorg_core.ai.services import date_wording, mention_candidates

    from .services.timeline_dates import dates_in

    for words in (
        "제2022-03-04호", "계약 제 2022-03-04 호를 인용함.", "문서 제2022.3.4호",
        "제 2022/3/4 호", "Order 20240319", "ID AA20240319 (YYYYMMDD)", "Invoice #20240619 (YYYYMMDD)",
        "접수일(YYYYMMDD) 칸에 20230229를 입력했다.", "연월일 8자리 20250303원", "20250631 in YYYYMMDD",
        "YYYYMMDD 20240229-17", "YYYYMMDD: 20240229.50", "YYYYMMDD: 20240229호",
        "등록번호 여덟 자리 숫자는 20240229이다.", "계좌번호 8자리 20240229",
        "파일 8자리 20240229", "매일 8자리 20240229", "제출일자 8자리 20240229원",
        "등록일자 8자리 번호는 20240229", "영수증 20240229 (월, 일, 연)",
        "Report 20240229 (year, day, month)", "Ref-A20240229 (year, month, day)",
        "가입일자 8자리 숫자는 20230229이다.", "지급일자 8자리 20240229-31",
    ):
        assert not mention_candidates.find_dates(words), words
        assert not [v for _, _, v in dates_in(words) if v], words
        assert not date_wording.read(date_wording.plain(words), date(2026, 1, 1), True).days, words


def test_blank_padded_date_fields_stop_at_the_next_field():
    from caseorg_core.ai.services.calendar_forms import full_dates

    gap = " " * 8_000
    for label in ("YYYYMMDD", "가입일자", "접수일자 (8자리)"):
        words = f"{label}{gap}Account 20251231\nYYYYMMDD:{gap}20240308"
        assert list(full_dates(words)) == [(len(words) - 8, len(words), (2024, 3, 8), True)]


def test_checker_can_read_both_full_days_in_a_tight_named_month_range():
    from datetime import date

    from caseorg_core.ai.services import date_wording

    for dash in ("-", "–", "—"):
        text = f"Claim (30 Apr 2021{dash}2 May 2021) was filed."
        found = date_wording.read(date_wording.plain(text), date(2021, 5, 2), False)
        assert [d.readings for d in found.days] == [((2021, 4, 30),), ((2021, 5, 2),)]
        assert [text[d.start:d.end] for d in found.days] == ["30 Apr 2021", "2 May 2021"]


def test_checker_distinguishes_a_dash_framed_day_from_a_code():
    from datetime import date

    from caseorg_core.ai.services import date_wording

    for dash in ("–", "—"):
        text = f"Record{dash}14-NOV-2024{dash}The nurse signed."
        found = date_wording.read(date_wording.plain(text), date(2024, 11, 14), False)
        day, = found.days
        assert day.readings == ((2024, 11, 14),) and text[day.start:day.end] == "14-NOV-2024"
    for code in ("ID-14-NOV-2024-31", "ID—14-NOV-2024—31", "ID—14-NOV-2024-31"):
        assert not date_wording.read(date_wording.plain(code), date(2024, 11, 14), False).days


def test_korean_month_or_year_parts_cannot_be_the_first_syllable_of_an_unrelated_word():
    from .services.timeline_relative import wordings

    for word in ("초안", "초과", "초기화", "말소", "말했다", "전반적인", "후반전"):
        for prefix in ("2024년 3월 ", "2024년 "):
            assert not timeline_language.calendar_periods(prefix + word), word
        relative = wordings("작년 3월 " + word, "2025-06-17")
        assert relative[0][2]["precision"] == "month" and "date_end" not in relative[0][2], word
    for part in ("초부터", "초순에는", "초반에", "중순경", "중반까지", "하순부터", "말에", "말경까지",
                 "중순이었다", "상순에", "중순이다", "말경이었다", "초였습니다"):
        text = "2024년 3월 " + part
        (start, end, period), = timeline_language.calendar_periods(text)
        assert period == {"precision": "month", "date_start": "2024-03-01", "date_text": text[start:end]}
        assert end > text.index(part)
        other = wordings("작년 3월 " + part, "2025-06-17")[0][2]
        assert other["precision"] == "month" and other["date_start"] == period["date_start"]
        assert "date_end" not in other and part[0] in other["date_text"]


def test_late_november_is_not_an_explicit_day_range():
    text = "예산은 2021년 11월 말에 모두 소진됐다."
    (start, end, value), = timeline_dates.dates_in(text)
    assert text[start:end] == "2021년 11월 말"
    assert value == {"precision": "month", "date_start": "2021-11-01", "date_text": text[start:end]}
    (_, _, written), = timeline_dates.dates_in("예산은 2021년 11월 21일부터 30일까지 사용됐다.")
    assert written["precision"] == "day"
    assert (written["date_start"], written["date_end"]) == ("2021-11-21", "2021-11-30")
