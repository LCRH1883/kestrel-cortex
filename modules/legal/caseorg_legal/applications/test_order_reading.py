"""Reading an order's text: paragraphs, dates copied and never counted, and who must act. No database. All made up."""

import pytest

from caseorg_core.ai.services.mention_candidates import NameTerm, name_index

from . import order_reading as reading, term_asking
from .order_reading import Due, Person

NAMES = name_index([NameTerm(1, "Jordan Lee"), NameTerm(1, "Lee"), NameTerm(2, "Northgate Builders Ltd."),
                    NameTerm(2, "Northgate"), NameTerm(3, "Kim Lee")])
PEOPLE = [Person(11, 1, "plaintiff"), Person(12, 2, "defendant")]


def found(*pages):
    return [(u.paragraph, u.page, u.words) for u in reading.units(list(enumerate(pages, 1)))]


def test_each_thing_an_order_says_has_its_words_paragraph_and_page():
    assert found(
        "THIS COURT ORDERS that:\n1. The plaintiff shall file a list\nof documents by May 1, 2027.\n2. The motion is dismissed.\n",
        "3. Northgate shall:\n(a) keep the logs; and\n(b) allow an inspection.\n"
        "4. The plaintiff shall pay. The defendant shall answer.\nBY THE COURT\nThe registrar must sign here",
    ) == [
        ("1", 1, "The plaintiff shall file a list of documents by May 1, 2027."),
        ("2", 1, "The motion is dismissed."),  # AI says that this one requires nothing
        ("3(a)", 2, "Northgate shall: … keep the logs; and"),
        ("3(b)", 2, "Northgate shall: … allow an inspection."),
        ("4", 2, "The plaintiff shall pay."),
        ("4", 2, "The defendant shall answer."),
    ]


def test_a_list_of_what_to_give_stays_one_thing_and_a_page_break_keeps_both_parts():
    pages = ["1. The plaintiff shall give particulars of: (a) the price; and (b) the date.\n2. Northgate shall deliver the logs\n",
             "- 2 -\nof May 2025.\n"]
    [one, two] = reading.units(list(enumerate(pages, 1)))
    assert one.paragraph == "1" and one.words.endswith("(b) the date.")
    assert two.words == "Northgate shall deliver the logs … of May 2025." and two.page == 1
    assert reading.in_order(two.words, 1, list(enumerate(pages, 1)))
    assert not reading.in_order(two.words, 3, list(enumerate(pages, 1)))
    assert not reading.in_order("Northgate shall deliver the books", 1, list(enumerate(pages, 1)))


def test_two_numbered_paragraphs_on_one_line_as_a_scan_gives_them():
    assert found("1. The plaintiff shall pay. 2. Northgate shall answer Rule 3. It is long. 3. The plaintiff shall reply.\n") == [
        ("1", 1, "The plaintiff shall pay."), ("2", 1, "Northgate shall answer Rule 3. It is long."),
        ("3", 1, "The plaintiff shall reply.")]
    # A number inside a sentence is not a paragraph when a later line starts with that number.
    assert found("1. Northgate shall comply with Order No. 2. It is attached.\n2. Northgate shall go.\n") == [
        ("1", 1, "Northgate shall comply with Order No. 2. It is attached."), ("2", 1, "Northgate shall go.")]


def test_what_somebody_else_said_or_an_order_without_numbers():
    assert found('1. The letter says: "The plaintiff must pay $5."\n2. The plaintiff shall reply.') == [
        ("2", 1, "The plaintiff shall reply.")]
    assert [p for p, _, _ in found("THIS COURT ORDERS that Lee shall pay.\nTHIS COURT FURTHER ORDERS that Northgate shall repay.")] == ["", ""]
    assert [p for p, _, _ in found("[1] A claim was made.\n[2] Northgate shall produce the file.")] == ["2"]


@pytest.mark.parametrize("text", [
    "THIS COURT ORDERS that the boat be sold.", "THIS COURT DOTH ORDER that Lee return the keys.",
    "AND IT IS ORDERED that the Plaintiff do pay $50.", "THE COURT FURTHER ORDERS that Lee be restrained from calling.",
    "ORDER\n1. Defendant to send the list.", "ORDER MADE AFTER HEARING\n1. Costs of $50 be paid by Lee.",
    "[1] I direct Lee to return the keys.", "1. The time for Lee to reply be enlarged by 20 days.",
])
def test_an_order_written_without_shall_or_must_is_still_asked_about(text):
    assert len(found(text)) == 1


def test_a_law_or_an_argument_in_reasons_is_not_asked_about():
    assert found("[1] The Act provides that an owner must keep a log.\n[2] Lee argued that Northgate must pay.\n"
                 "[3] The court must be satisfied.\n[4] The boat was sold.") == []


def test_a_general_rule_in_reasons_and_leave_in_an_order_are_not_asked_about():
    assert found("[1] Under the lease, a tenant must give notice.\n[2] A party must keep its records.\n[3] Lee must pay.") == [
        ("3", 1, "Lee must pay.")]
    assert [p for p, _, _ in found("THIS COURT ORDERS that:\n1. Lee have leave to file a reply.\n2. Leave is granted to Lee to amend.\n"
                                   "3. Lee be at liberty to apply.\n4. Lee have leave to reply and Northgate pay $50.\n"
                                   "5. A bailiff must be present.")] == ["4", "5"]


def test_two_people_with_a_date_each_in_one_sentence_are_two_things():
    text = "1. Lee must reply by May 1, 2027 and Northgate must answer by June 1, 2027."
    assert [w for _, _, w in found(text)] == ["Lee must reply by May 1, 2027", "and Northgate must answer by June 1, 2027."]
    # A condition belongs to both, so the sentence stays whole.
    assert len(found(text.replace("Lee must", "If the sale fails, Lee must"))) == 1


def test_paragraphs_with_letters_round_brackets_or_a_misread_first_number():
    assert [p for p, _, _ in found("ORDER\nA. Lee is to pay.\nB. Lee is not to call.")] == ["A", "B"]
    assert [p for p, _, _ in found("ORDER\n(1) Lee is to pay.\n(2) Lee is not to call.")] == ["1", "2"]
    assert [p for p, _, _ in found("ORDER\n4, Lee shall pay.\n2. Lee shall go.\n3. Lee shall reply.")] == ["1", "2", "3"]


def test_a_list_after_not_or_after_a_date_is_one_thing_each():
    assert [p for p, _, _ in found("1. Lee must not:\n(a) call; or\n(b) write.")] == ["1(a)", "1(b)"]
    assert [p for p, _, _ in found("1. Lee must, by May 1, 2027:\n(a) pay; and\n(b) reply.")] == ["1(a)", "1(b)"]


def test_a_quotation_over_two_numbered_lines_is_not_the_order_and_comes_back_as_printed():
    assert found('1. The old order said "1. Lee must pay.\n2. Lee must go."\n2. Lee shall reply.') == [("2", 1, "Lee shall reply.")]
    [unit] = reading.units([(1, '1. Lee shall remove the words "must pay" from the sign.')])
    assert unit.words == 'Lee shall remove the words "must pay" from the sign.'


def test_a_line_that_starts_with_dated_does_not_cut_the_words():
    [unit] = reading.units([(1, "1. Lee shall return the lease\ndated the 3rd day of May 2025 to Northgate.")])
    assert unit.words.endswith("to Northgate.")


@pytest.mark.parametrize(("words", "due"), [
    ("shall file it by November 20, 2026.", Due("2026-11-20")),
    ("shall file it no later than Friday, 20 November 2026", Due("2026-11-20")),
    ("time to file is extended to November 20, 2026", Due("2026-11-20")),
    ("shall attend on November 20, 2026 at 10:00 a.m.", Due("2026-11-20")),
    ("shall follow the order made November 20, 2026", Due()),
    ("the motion is to be heard on November 20, 2026", Due()),
    ("the decision is to be made on November 20, 2026", Due()),
    ("shall pay $500 per month, starting November 20, 2026", Due("2026-11-20")),
    ("shall pay the fees for a hearing starting November 20, 2026", Due(ask=True)),
    ("shall by 4.30pm on November 20, 2026 send the list", Due("2026-11-20")),
    ("shall keep the logs", Due()),
    ("do pay on or before the 20th day of November 2026", Due("2026-11-20")),
    ("shall pay $50 a week, the first payment to be made on November 20, 2026", Due("2026-11-20")),
    ("shall serve the particulars demanded on May 1, 2026 by November 20, 2026", Due("2026-11-20")),
    # Never worked out: the words themselves say what starts the time.
    ("shall pay within 14 days of service of this order.", Due(starts="within 14 days of service of this order")),
    ("shall pay within 14 days of November 20, 2026", Due(starts="within 14 days of November 20, 2026")),
    ("shall reply 7 days after the affidavit arrives", Due(starts="7 days after the affidavit arrives")),
    # A person must say which day, or which year.
    ("shall file it by November 20", Due(ask=True)),
    ("shall file it by 03/04/2027", Due(ask=True)),
    ("shall pay half by May 1, 2027 and half by June 1, 2027", Due(ask=True)),
    ("shall file it before November 20, 2026", Due(ask=True)),
])
def test_a_date_is_copied_and_never_counted(words, due):
    assert reading.due(words) == due


@pytest.mark.parametrize("instruction", [
    "shall respond no later than‘ November 20,2026",
    "shall respond on or before the 20th day of ‘November 2026",
    "shall pay weekly, the first payment to be. made on 20 November 2026",
    "shall file by 16:30 on Friday, 20 November 2026",
    "shall reply by 4.30 p. m., Friday, the 20th day of November 2026",
    "must exchange lists on 20 November 2026",
    "must bring the records to the examination on November 20, 2026",
    "must surrender the keys on November 20, 2026",
    "must pay $20 per week beginning November 20, 2026",
    "is granted time to file, extended to and including November 20, 2026",
])
def test_day_matches_the_unedited_order(instruction):
    text = f"Lee {instruction}."
    [unit] = reading.units([(1, "ORDER\n1. " + text)])
    assert unit.words == text
    assert reading.due(unit.words) == Due("2026-11-20")
    assert reading.written("2026-11-20", text)
    assert not reading.written("2026-11-21", text)


@pytest.mark.parametrize("words", [
    "Lee shall file by 20 November 2026 or 23 November 2026.",
    "Lee shall attend on 20 November 2026 and 23 November 2026.",
    "Lee must pay by 16:00 on 03/04/2027.",
    "Lee shall produce the logs by 5 p. m. on November 20.",
])
def test_clock_or_date_list_does_not_resolve_an_uncertain_day(words):
    assert reading.due(words) == Due(ask=True)


@pytest.mark.parametrize("quote", [
    '"Pay by 21 November 2026."',
    "“File on or before November 21, 2026.”",
    "'Return on 21 November 2026.'",
    "‘Pay within 3 days of receipt.’",
])
def test_quoted_directions_cannot_supply_a_deadline(quote):
    words = f"Lee shall remove the instruction {quote}"
    assert reading.due(words) == Due()
    assert reading.due(words + " by 20 November 2026.") == Due("2026-11-20")
    assert reading.due(words + " within 10 days of service.") == Due(starts="within 10 days of service")


def test_counted_period_keeps_original_wording():
    words = "Lee shall file within 14 days of the 20th day of November 2026."
    assert reading.due(words) == Due(starts="within 14 days of the 20th day of November 2026")


@pytest.mark.parametrize("lead", ["The list is due on", "The submissions are due by"])
def test_explicit_due_date_and_separate_relative_deadline_stay_with_their_own_sentences(lead):
    first = f"{lead} November 20, 2026."
    second = "The reply must be filed within 10 days of service."
    units = reading.units([(1, f"ORDER\n1. {first} {second}")])
    assert [(unit.words, reading.due(unit.words)) for unit in units] == [
        (first, Due("2026-11-20")), (second, Due(starts="within 10 days of service")),
    ]


@pytest.mark.parametrize("description", [
    "the message log for the hours between 2:00 p.m. and 5:00 p.m.",
    "the telephone records covering the period from 08:00 to 12:30",
    "the footage recorded between 14:00 and 15:00",
    "the images captured at 10:12 a.m.",
    "the files downloaded",
    "the emails about the meeting",
    "the log of calls",
    "the report signed by Jordan Lee",
    "the files received from the applicant",
    "the documents the claimant produced by mistake",
    "the emails sent",
    "the messages exchanged",
    "the recordings of the collision",
])
def test_date_of_requested_material_is_not_a_deadline(description):
    words = f"The respondent must produce {description} on November 20, 2026"
    assert reading.due(words) == Due()
    assert reading.due(words + " by 4.30pm on 1 December 2026.") == Due("2026-12-01")
    assert reading.due(words + " within 7 days of service.") == Due(starts="within 7 days of service")


@pytest.mark.parametrize("words", [
    "The respondent must produce the log on 1 December 2026.",
    "The respondent must produce the log by 4.00 p.m. on 1 December 2026.",
    "The respondent must attend between 2:00 p.m. and 5:00 p.m. on 1 December 2026.",
    "The respondent must sit for her deposition on 1 December 2026.",
    "The respondent must submit to an examination under oath on 1 December 2026.",
    "The register shall be produced on 1 December 2026.",
    "The lists must be exchanged at 16:30 on 1 December 2026.",
    "The letter shall be delivered to the applicant on 1 December 2026.",
    "EXTENDS to 1 December 2026 the time for the respondent to file an answer.",
])
def test_direct_time_for_compliance(words):
    assert reading.due(words) == Due("2026-12-01")


@pytest.mark.parametrize(("words", "who"), [
    ("The plaintiff shall pay", 11), ("Northgate shall pay", 12), ("THIS COURT ORDERS that Jordan Lee shall pay", 11),
    ("If it is late, the defendant Northgate must pay", 12), ("The time for the defendant to file is extended to May 1, 2027", 12),
    ("Harbour Glass Ltd. shall pay", None), ("The defendant Harbour Glass Ltd. shall pay", None),
    ("The plaintiff and the defendant shall pay", None), ("The papers held by the defendant shall be returned", None),
    ("Lee shall pay", None),  # two people have that name
    ("The petitioner shall pay", None), ("Counsel for the plaintiff shall call", None), ("The plaintiffs shall pay", None),
    ("The plaintiff Northgate shall pay", None),
])
def test_who_is_named_only_when_the_words_say_one_party(words, who):
    assert reading.who(words, NAMES, PEOPLE) == who


@pytest.mark.parametrize(("words", "who"), [
    ("THIS COURT ORDERS that Jordan Lee return the keys", 11), ("that the Plaintiff do pay $50", 11),
    ("Defendant to send the list", 12), ("and Northgate must answer", 12), ("that Northgate be restrained from calling", 12),
    ("that the plaintiff counsel deliver the file", None), ("that the boat of Northgate be sold", None),
    ("that the keys be given to Jordan Lee", None), ("that Lee return the keys", None), ("If Northgate pay late", None),
])
def test_who_in_an_order_written_without_shall(words, who):
    assert reading.who(words, NAMES, PEOPLE, ordered=True) == who


def test_the_short_sentence_may_not_say_more_than_the_words():
    words = "Northgate shall not sell more than 5 boats before May 1, 2027."
    good = "Northgate must not sell more than 5 boats."
    assert reading.short(good, words, NAMES) == good
    for bad in ("", "Northgate must sell 5 boats.", "Northgate must not sell more than 50 boats.",
                "Jordan Lee must not sell more than 5 boats.", "Northgate must not sell boats before June 2, 2028."):
        assert reading.short(bad, words, NAMES) == words
    assert reading.short("Northgate must file a list by May 1, 2027.", "Northgate shall file a list by May 1, 2027.", NAMES
                         ) == "Northgate must file a list."
    assert reading.short("Northgate must file a list by a specific date.", "Northgate shall file a list by May 1, 2027.", NAMES
                         ) == "Northgate must file a list."
    assert len(reading.short("", "word " * 100, NAMES)) <= reading.MAX_SHORT + 1


def test_the_short_sentence_does_not_guess_a_pronoun():
    words = "The plaintiff shall deliver a list of documents."
    assert reading.short("The plaintiff must deliver his list.", words, NAMES) == words
    assert reading.short("The plaintiff must deliver his list.", words.replace(" a list", " his list"), NAMES) == "The plaintiff must deliver his list."


def test_an_answer_about_a_paragraph_nobody_asked_about_is_refused():
    units = reading.units([(1, "1. Lee shall pay.\n2. Lee shall reply.\n3. Lee shall wait.")])
    rows = [{"n": 1, "requires": True, "short": "Lee must pay."}, {"n": 1, "requires": True}, {"n": 9, "requires": True},
            {"n": "2", "requires": True}, {"n": 3, "requires": False, "short": ""}]
    answer = term_asking.ask(units, lambda *_: "", lambda _: rows)
    assert (answer.chosen, answer.refused, answer.unanswered) == ({0: "Lee must pay."}, 3, 1)
