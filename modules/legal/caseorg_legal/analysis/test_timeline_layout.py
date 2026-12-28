"""Dates that stand in the layout of a document: diary headings, list lines, tables, labelled fields and wrapped PDF lines."""

import io
from types import SimpleNamespace

import pytest

from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .models import GraphSuggestion
from .services import timeline_discovery as discovery
from .services import timeline_layout, timeline_layout_tables
from .services.timeline_layout_dates import Settings, clock, leading, settle, whole
from .services.timeline_layout_source import unwrapped
from .services.timeline_layout_words import day_label, happened
from .test_evidence_matching import receipt_case  # noqa: F401

TODAY = "2026-12-24"


def blocks(*parts):
    """Word blocks: a string is a paragraph, a list of rows is a table with "" for an empty cell."""
    out, tables = [], 0
    for part in parts:
        if isinstance(part, str):
            out.append((len(out) + 1, None, f"p{len(out) + 1}", "paragraph", part))
            continue
        tables += 1
        for r, row in enumerate(part, 1):
            for c, cell in enumerate(row, 1):
                if cell:
                    out.append((len(out) + 1, None, f"t{tables}.r{r}.c{c}", "table_cell", cell))
    return out


def read(*parts):
    """[(day, wording)] of everything offered."""
    found = timeline_layout.read(blocks(*parts), limit=TODAY)
    offers = [offer for offers in found.offers.values() for offer in offers]
    return [(value.get("date_start"), label.removeprefix("Source mentions a date: ")) for _, _, value, label in offers]


def test_a_visit_log_gives_each_row_its_day_and_leaves_out_plans_and_empty_rows():
    assert read("Harbour Lane Care, visit log", [
        ["Date", "Worker", "Notes"],
        ["3 March 2025", "R. Cole", "Checked the boiler."],
        ["", "T. Imrie", "Brought the post in."],
        ["10 March 2025", "R. Cole", ""],
        ["17 March 2025", "R. Cole", "cancelled"],
        ["24 March 2025", "R. Cole", "No answer at the door."],
    ], "Next visit: 31 March 2025") == [
        ("2025-03-03", "Checked the boiler. (Worker: R. Cole)"),
        ("2025-03-03", "Brought the post in. (Worker: T. Imrie)"),
        ("2025-03-24", "No answer at the door. (Worker: R. Cole)"),
    ]


def test_two_date_columns_are_two_events_and_a_due_date_column_is_none():
    assert read([["Item", "Ordered", "Delivered", "Pay by"], ["Oak door", "6 May 2025", "29 May 2025", "30 June 2025"],
                 ["Hinges", "7 May 2025", "awaited", ""]]) == [
        ("2025-05-06", "Oak door: ordered"), ("2025-05-29", "Oak door: delivered"), ("2025-05-07", "Hinges: ordered")]


def test_the_title_gives_the_year_and_a_footer_does_not():
    rows = [["시기", "내용"], ["5월 7일", "지붕 방수공사 시행"], ["11월 23일", "준공식 예정"]]
    assert read("2024년 마을회관 보수 경과", rows, "하자보수 기간은 2026년 7월까지임.") == [("2024-05-07", "지붕 방수공사 시행")]
    assert read("마을회관 보수 경과", rows) == []


def test_a_rota_gives_nothing():
    assert read("Volunteer rota, June 2025", [["Date", "Driver", "Route"], ["2 June 2025", "P. Vane", "North"], ["3 June 2025", "L. Orr", "South"]]) == []


def test_a_diary_gives_each_paragraph_the_day_of_its_heading():
    found = timeline_layout.read(blocks(
        "Monday 3 March 2025", "The landlord came without notice.", "Buy tape", "Tuesday 4 March 2025", "He changed the lock."), limit=TODAY)
    (start, end, value, label), = found.offers[2]
    assert (start, end, label) == (0, 33, "Source mentions a date: The landlord came without notice.")
    assert value["date_start"] == "2025-03-03" and value["_context"] == (None, "p1", 0, 19)
    assert 3 not in found.offers and found.offers[5][0][2]["date_start"] == "2025-03-04"


def test_a_log_with_one_day_takes_the_time_from_each_line():
    found = timeline_layout.read(blocks("2025년 7월 8일 (화)", "06:00 전 근무자와 교대", "14시 10분 접촉사고 발생", "23:00 순찰 예정"), limit=TODAY)
    assert [offers[0][2]["time"] for offers in found.offers.values()] == ["06:00", "14:10"]


def test_headings_that_need_the_title_or_each_other():
    assert read("Deck log, July 2025", "Friday 11th", "0615 Slipped mooring", "1320 Shroud parted", "Saturday 12th", "1030 Rigger came aboard") == [
        ("2025-07-11", "Slipped mooring"), ("2025-07-11", "Shroud parted"), ("2025-07-12", "Rigger came aboard")]
    assert read("Occurrence book", "Entries for 11 October 2025", "Serial 201 - 21:15 - Barrier hit by a van", "Entries for 12 October 2025",
                "Serial 202 - 01:25 - Alarm rang in unit 8") == [("2025-10-11", "Barrier hit by a van"), ("2025-10-12", "Alarm rang in unit 8")]
    assert read("회사 연혁", "2016", "04 문을 엶", "2022", "01 법인으로 바꿈") == [("2016-04-01", "문을 엶"), ("2022-01-01", "법인으로 바꿈")]


def test_another_day_ends_the_day_above_it():
    assert read("일기 2025년 1월", "2025년 1월 16일", "무릎이 까졌다.", "2025년 1월 18일부터 이틀은 쉬는 날", "책장을 팔았다.") == [("2025-01-16", "무릎이 까졌다.")]


def test_a_table_under_a_day_takes_that_day():
    rows = [["시각", "한 일"], ["09:00", "상판 대패질"], ["17:00", "작업 중단"]]
    assert read("작업일보", "2025. 3. 18.(화)", rows, "내일 할 일: 배송 예약") == [("2025-03-18", "상판 대패질"), ("2025-03-18", "작업 중단")]
    assert read("Price list", "3 March 2025", [["Item", "Price"], ["Bread", "2.10"], ["Milk", "1.20"]]) == []


def test_dates_at_the_end_of_list_lines():
    assert read("Allotment news", "Skip hired and filled twice (18 May 2024)", "Fence blown down (2 September 2024)",
                "Hedge to be cut by the council (January 2025)") == [("2024-05-18", "Skip hired and filled twice"), ("2024-09-02", "Fence blown down")]
    assert read("주말농장 (2025년)", "감자 심음 3.29", "지주대 세움 6.14") == [("2025-03-29", "감자 심음"), ("2025-06-14", "지주대 세움")]


def test_a_form_with_repeated_parts():
    assert read("Session 1", "Held: 7 May 2025", "Points covered: Went through tool safety", "Session 2", "Held: 4 June 2025", "Points covered: Looked at late starts",
                "Session 3", "Held: mentor ill", "Session 4", "Booked: 9 July 2025") == [
        ("2025-05-07", "Went through tool safety (Held)"), ("2025-06-04", "Looked at late starts (Held)")]


@pytest.mark.parametrize("parts", [
    ("3 March 2025", "Dear Ms Orr", "The roof leaked again.", "Yours sincerely"),
    ("3 March 2025", "I am the tenant of flat 4.", "The landlord changed the lock.", "The police came.", "5 March 2025", "Jane Example"),
])
def test_the_date_of_a_letter_or_a_statement_is_not_the_day_of_what_it_tells(parts):
    assert read(*parts) == []


def test_list_lines_that_start_with_their_date():
    assert read("- 3 March 2025 – Boiler failed", "- 4/3/2025: engineer came", "- 25/3/2025: new part fitted", "- 1 May 2030: review") == [
        ("2025-03-03", "Boiler failed"), ("2025-03-04", "engineer came"), ("2025-03-25", "new part fitted")]


def test_a_sentence_reader_that_knows_it_did_not_happen_keeps_the_line():
    found = timeline_layout.read(blocks("3 March 2025: rent arrived", "4 March 2025: he did not attend"), limit=TODAY)
    missed = (0, 31, {"precision": "day", "date_start": "2025-03-04"}, "Did not happen: attendance. “4 March 2025: he did not attend”")
    assert found.merge(2, [missed]) == [missed]
    plain = (0, 31, {"precision": "day", "date_start": "2025-03-04"}, "Source mentions a date: 4 March 2025: he did not attend")
    assert [offer[0] for offer in found.merge(2, [plain])] == [14]


def test_a_form_joins_the_day_and_what_happened():
    assert read("Incident report", "Date of birth: 1 June 1979", "Date of incident: 5 May 2025", "Time: 2.40 pm", "What happened: Slipped on the wet stairs",
                "Review by: 5 August 2025") == [("2025-05-05", "Slipped on the wet stairs")]
    assert read("발생일: 2025년 8월 19일", "생년월일: 1979년 6월 12일", "발생 경위: 프레스 청소 중 손가락이 끼임") == [
        ("2025-08-19", "프레스 청소 중 손가락이 끼임")]
    assert read("Invoice date: 6 October 2025", "Due date: 20 October 2025", "Paid on: 9 October 2025") == [
        ("2025-10-09", "Paid on: 9 October 2025")]


def test_a_date_with_two_readings_stays_open_unless_the_document_settles_it():
    rows = [["Date", "Note"], ["03/04/2025", "Parcel handed to tenant"]]
    assert read(rows) == [(None, "Parcel handed to tenant")]
    assert read([*rows, ["25/04/2025", "Left in the cupboard"]])[0][0] == "2025-04-03"
    assert settle(["4/25/2025", "25/4/2025"], ()).order is None


@pytest.mark.parametrize(("text", "day"), [
    ("Mon 3 Mar 2025", "2025-03-03"), ("2025. 3. 3.(월)", "2025-03-03"), ("25.3.3", "2025-03-03"), ("3/14/2025 9:05 am", "2025-03-14"),
    ("4 March", "2025-03-04"), ("31 February 2025", None), ("May be late", None), ("7/8 flat", None), ("3 March 2025 rent", None),
])
def test_whole_dates(text, day):
    found = whole(text, Settings(order="mdy", year=2025, korean="." in text))
    assert (found and found[2]["date_start"]) == day


def test_periods_and_clocks():
    start, end, value = leading("8 to 12 April 2024 path relaid", Settings())
    assert (value["date_start"], value["date_end"], end) == ("2024-04-08", "2024-04-12", 18)
    assert clock("8.45 Rex barked") == (4, "08:45") and clock("오후 2시 5분 도착") == (8, "14:05")
    assert clock("2.50 kg of nails") is None and clock("0630 cast off", ship=True) == (4, "06:30")


@pytest.mark.parametrize(("label", "kind"), [
    ("Date of incident", "event"), ("발생일", "event"), ("Paid on", "done"), ("Payment due", "not"), ("다음 예약일", "not"), ("생년월일", "not"),
    ("Warranty ends", "not"), ("Remarks", None), ("넘긴 날", "done"), ("돌아올 날", "not"), ("Handed in on", "done"),
])
def test_what_a_label_says_about_its_date(label, kind):
    assert day_label(label) == kind


@pytest.mark.parametrize(("text", "said"), [
    ("Voicemail full", True), ("to be confirmed", False), ("Will call back Monday", False), ("Said he would call back", True), ("없음", False),
    ("수리 예정", False), ("간병인이 그만둠", True), ("Has the part come?", False), ("n/a", False),
])
def test_what_an_entry_says(text, said):
    assert happened(text) is said


def _page(*lines, width=100):
    """A page of a PDF with one word box per word, each letter 1/width of the page wide."""
    words, at, text = [], 0, "\n".join(lines)
    for n, line in enumerate(lines):
        for word in line.split():
            start = text.index(word, at)
            left = (start - text.rfind("\n", 0, start) - 1) / width
            words.append([start, start + len(word), left, .1 + n * .02, left + len(word) / width, .115 + n * .02])
            at = start + len(word)
    return SimpleNamespace(text=text, page=1, words=words, geometry={})


def test_wrapped_pdf_lines_are_joined_and_short_lines_are_not():
    long = "On 3 March 2025 the landlord came to the flat and changed the lock on the front door while I was at"
    page = _page(long, "work.", "Rent book", "April paid")
    joined = unwrapped(page)
    assert len(joined) == len(page.text) and joined.splitlines() == [f"{long} work.", "Rent book", "April paid"]


def test_only_a_page_with_wide_gaps_between_words_is_opened_for_its_table():
    prose = _page("Dear Ms Orr", "I write about the date of the hearing.", "It was on 3 March 2025.")
    assert not timeline_layout_tables.looks_tabular(prose)
    for word in prose.words:
        word[2], word[4] = word[2] * 2, word[2] * 2 + .01
    assert timeline_layout_tables.looks_tabular(prose)


def test_a_word_log_becomes_suggestions_that_cite_the_entry_and_its_date(user, receipt_case):  # noqa: F811
    import docx

    file, out = docx.Document(), io.BytesIO()
    file.add_paragraph("Repair log, flat 4")
    table = file.add_table(rows=0, cols=2)
    for row in (("Date", "Fault"), ("3 March 2025", "Boiler failed"), ("4 March 2025", "Engineer fitted a new pump"), ("9 March 2025", "to be arranged")):
        for cell, text in zip(table.add_row().cells, row, strict=True):
            cell.text = text
    file.save(out)
    run = process(ingest(user, out.getvalue(), "log.docx"))
    assert discovery.discover(user, receipt_case, run) is None
    found = GraphSuggestion.objects.filter(proceeding=receipt_case, citations__anchor__version=run.version).distinct().order_by("pk")
    assert [(s.kind, s.payload["date"]["date_start"], s.payload["description"]) for s in found] == [
        ("event", "2025-03-03", "Source mentions a date: Boiler failed"),
        ("event", "2025-03-04", "Source mentions a date: Engineer fitted a new pump")]
    assert [c.anchor.quote for c in found[0].citations.order_by("order")] == ["Boiler failed", "3 March 2025"]
    assert all(discovery.available(s, user) for s in found)
    discovery.discover(user, receipt_case, run)
    assert found.count() == 2


@pytest.mark.parametrize(("name", "source"), [
    ("log.md", "# Call log\n\n| Date | Note |\n| --- | --- |\n| 3 March 2025 | Left a message |\n| 4 March 2025 | |\n| 5 March 2025 | Agreed to repair the gate |\n"),
    ("log.html", "<html><body><h1>Call log</h1><table><thead><tr><th>Date</th><th>Note</th></tr></thead><tbody>"
                 "<tr><th>3 March 2025</th><td>Left a message</td></tr><tr><th>4 March 2025</th><td></td></tr>"
                 "<tr><td>5 March 2025</td><td>Agreed to repair the gate</td></tr></tbody></table></body></html>"),
])
def test_tables_in_text_files_and_web_pages(user, receipt_case, name, source):  # noqa: F811
    run = process(ingest(user, source.encode(), name))
    assert discovery.discover(user, receipt_case, run) is None
    found = GraphSuggestion.objects.filter(proceeding=receipt_case, citations__anchor__version=run.version).distinct().order_by("pk")
    assert [(s.payload["date"]["date_start"], s.payload["description"]) for s in found] == [
        ("2025-03-03", "Source mentions a date: Left a message"), ("2025-03-05", "Source mentions a date: Agreed to repair the gate")]


def test_prose_is_left_to_the_sentence_readers():
    found = timeline_layout.read(blocks(
        "Minutes", "Order entered on 15 May 2026.", "The landlord was never paid on 3 May 2026.", "Access remained restricted until 2026-06-01.",
        "Ref: certificate of 3 April 2024.", "Site visit: 6 May 2026. Weather dry."), limit=TODAY)
    assert not found.offers and not found.claimed


def test_a_day_heading_may_name_a_place_or_a_shift_when_timed_lines_follow():
    assert read("GATE LOG", "Tuesday 4 March 2025 - Pier Yard", "01:10 Gate found open.", "02:30 Police called.") == [
        ("2025-03-04", "Gate found open."), ("2025-03-04", "Police called.")]
    assert read("야간 인수인계", "날짜: 2025. 3. 4.(화) 야간조 / 근무자 마도하", "21:10 302호 저녁약 거부", "22:40 복도 전등 고장, 손전등 드림") == [
        ("2025-03-04", "302호 저녁약 거부"), ("2025-03-04", "복도 전등 고장, 손전등 드림")]


def test_a_month_alone_gives_its_days_the_month():
    assert read("임금 체불 경위", "□ 2025년 3월", "4일 사장님께 전화, 다음 주에 준다고 함", "28일 50만원만 입금됨", "□ 2025년 4월", "7일에 진정서 접수함", "9일 조사 받으러 가야 함") == [
        ("2025-03-04", "사장님께 전화, 다음 주에 준다고 함"), ("2025-03-28", "50만원만 입금됨"), ("2025-04-07", "진정서 접수함")]


def test_numbered_points_of_minutes_take_the_day_of_the_meeting():
    assert read("Elm Court residents", "Committee meeting", "Date: 4 March 2025", "Present: R. Cole, T. Imrie", "Chair: R. Cole",
                "1. Secretary reported the gate broken.", "2. Members voted to replace it.", "3. Repairs to be done in May.") == [
        ("2025-03-04", "Secretary reported the gate broken."), ("2025-03-04", "Members voted to replace it.")]


def test_a_fault_belongs_to_the_day_it_was_reported_and_the_work_to_the_day_of_the_visit():
    assert read("Job sheet", "Customer: R. Cole", "Call received: 3 March 2025", "Fault: No heating upstairs", "Attended: 5 March 2025",
                "Work done: Replaced the valve") == [
        ("2025-03-03", "No heating upstairs (Call received)"), ("2025-03-05", "Replaced the valve (Attended)")]


def test_a_programme_of_dates_and_the_name_under_a_letter_are_no_events():
    assert read("Volunteer dates for your diary, spring 2025", "4 March 2025 – First aid course", "11 March 2025 – Talk on fire safety") == []
    assert read("임대료 조정 요청서", "저는 1층에서 꽃집을 운영합니다.", "2025. 3. 4. 마도하 드림") == []


def test_a_planned_line_of_a_list_is_still_suggested_as_planned(user, receipt_case):  # noqa: F811
    text = "# Rulings\n\n2025년 3월 4일 선고\n\n2025년 3월 14일 선고 예정"
    run = process(ingest(user, text.encode(), "rulings.md"))
    discovery.discover(user, receipt_case, run)
    kinds = {one.kind: one.payload for one in GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE)}
    assert kinds[GraphSuggestion.Kind.EVENT]["date"]["date_start"] == "2025-03-04"
    assert "3월 14일 선고 예정" in kinds[GraphSuggestion.Kind.PROPOSITION]["text"]


@pytest.mark.parametrize("heading, first, second, stop", [
    ("Meeting held on 3 February 2026", "The committee rejected the plan.", "The secretary resigned.", "Agenda"),
    ("회의 일자: 2026년 2월 3일", "위원회가 수정안을 부결했다.", "총무가 사임했다.", "다음 안건"),
])
def test_unenumerated_meeting_decisions_stop_at_section_break(heading, first, second, stop):
    assert read(heading, first, second, stop, first) == [("2026-02-03", first), ("2026-02-03", second)]


def test_intake_and_closure_do_not_date_the_work():
    assert read([["Received", "Action taken", "Closed"],
                 ["8 July 2026", "We replaced the pane.", "10 July 2026"]]) == []


def test_payment_amount_uses_payment_day_not_print_day():
    assert read("Printed: 29 May 2026", "Payment date: 16 April 2026", "Amount paid: $170.50") == [
        ("2026-04-16", "Amount paid: $170.50")]
    assert read("결제일: 2026년 4월 16일", "결제 금액: 17500원") == [("2026-04-16", "결제 금액: 17500원")]


def test_short_pdf_break_between_verb_and_object_keeps_offsets():
    for first, second in [
        ("On 8 January 2026 I returned", "the access card to reception."),
        ("2026년 1월 8일에 제가 출입증을", "안내 데스크에 반납했습니다."),
    ]:
        page = _page(first, second, "Summary")
        for word in page.words:
            line = round((word[3] - .1) / .02)
            word[3] += .018 * line
            word[5] += .018 * line
        assert unwrapped(page) == first + " " + second + "\nSummary"
    assert unwrapped(_page("2026년 1월 8일에 제가 출입증을", "2026년 1월 9일에 반납했습니다.")).count("\n") == 1


@pytest.mark.parametrize("bad", ["2026-06-00", "2026년 6월 0일", "0 June 2026", "00/05/2026", "2026-00-10"])
def test_invalid_day_or_month_cannot_inherit_a_title_date(bad):
    assert whole(bad, Settings(year=2026, month=6)) is None


@pytest.mark.parametrize("heading, conflicting", [
    ("Date (DD/MM/YYYY)", "06/13/2026"), ("일자 (MM/DD/YYYY)", "13/06/2026"),
])
def test_printed_date_order_conflict_requires_review(heading, conflicting):
    rows = [[heading, "Action"], ["04/05/2026", "Replaced the motor."], [conflicting, "Cleaned the fan."]]
    assert read(rows) == [(None, "Replaced the motor.")]
    assert read([*rows, ["2026-06-14", "Replaced the filter."]])[-1] == ("2026-06-14", "Replaced the filter.")


def test_nested_word_table_and_a_merged_header_keep_calendar_positions(tmp_path):
    from docx import Document

    from caseorg_core.extraction.docx import sections_of

    file = Document()
    nested = file.add_table(rows=1, cols=1).cell(0, 0).add_table(rows=3, cols=3)
    nested.cell(0, 0).merge(nested.cell(0, 1)).text = "Notes"
    nested.cell(0, 2).text = "Date"
    for row, note, day in [(1, "Boiler checked.", "3 March 2025"), (2, "Engineer returned.", "4 March 2025")]:
        nested.cell(row, 0).text = note
        nested.cell(row, 2).text = day
    path = tmp_path / "nested.docx"
    file.save(path)
    sections, _ = sections_of(path)
    source = [(i, None, s.key, s.type, s.text) for i, s in enumerate(sections, 1)]
    found = timeline_layout.read(source, limit=TODAY)
    assert [(value.get("date_start"), label) for offers in found.offers.values() for _, _, value, label in offers] == [
        ("2025-03-03", "Source mentions a date: Boiler checked."),
        ("2025-03-04", "Source mentions a date: Engineer returned."),
    ]


def test_sparse_columns_do_not_shift_a_value_into_a_different_heading():
    from caseorg_core.documents.workbooks import MAX_COLUMNS

    from .services.timeline_layout_parts import items

    text = [(1, None, "t1.r1.c1", "table_cell", "Date"),
            (2, None, f"t1.r2.c{MAX_COLUMNS + 1}", "table_cell", "3 March 2025"),
            (3, None, "p1", "paragraph", "Unrelated paragraph")]
    assert [line.text for line in items(text, {})] == ["Unrelated paragraph"]


def test_html_date_spanning_two_entries_keeps_both_quotes_and_stops_at_the_end(user, receipt_case):  # noqa: F811
    raw = (
        '<html><body><h1>Call log</h1><table><thead><tr><th colspan="2">Note</th><th>Date</th></tr></thead>'
        '<tbody><tr><td><p>Checked the boiler.</p></td><td></td><th rowspan="2">3 March 2025</th></tr>'
        '<tr><td>Replaced the motor.</td><td></td></tr>'
        '<tr><td>Checked the windows.</td><td></td><td></td></tr>'
        '<tr><td>Called about repair.</td><td></td><td>4 March 2025</td></tr>'
        '</tbody></table></body></html>'
    ).encode()
    run = process(ingest(user, raw, "repairs.html"))
    discovery.discover(user, receipt_case, run)
    found = GraphSuggestion.objects.filter(proceeding=receipt_case, citations__anchor__version=run.version).distinct().order_by("pk")
    assert [(s.payload["date"]["date_start"], [c.anchor.quote for c in s.citations.order_by("order")])
            for s in found] == [
        ("2025-03-03", ["Checked the boiler.", "3 March 2025"]),
        ("2025-03-03", ["Replaced the motor.", "3 March 2025"]),
        ("2025-03-04", ["Called about repair.", "4 March 2025"]),
    ]
    assert all(discovery.available(s, user) for s in found)
    assert run.version.blob.path.read_bytes() == raw
