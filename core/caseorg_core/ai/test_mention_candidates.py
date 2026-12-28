"""Dictionary-only mention candidates (document intelligence M3 feasibility). Synthetic names and text only."""

import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

from caseorg_core.ai.services import mention_candidates as mc
from caseorg_core.ai.services.mention_candidates import NameTerm, name_index, scan
from caseorg_core.cases.name_forms import HANGUL

TERMS = [
    NameTerm(1, "Kim Seo-yeon"), NameTerm(1, "Ms Kim"), NameTerm(1, "김서연"), NameTerm(1, "서연씨"),
    NameTerm(2, "Kim Min-jun"), NameTerm(2, "Mr. Kim"), NameTerm(3, "박서연"), NameTerm(4, "Jo"),
]
TEXT = ("😀 Ms Kim emailed Kim Min-jun on 03/04/2025. 김서연이가 4 March 박서연에게 2025년 3월 4일 보냈다. "
        "Kimberly and KIM SEO-YEON met on 13/04/25 and 2025. 3. 4.; invoice due March 2025.")


def mentions(text=TEXT, index=None, kind=None):
    found = scan(text, name_index(TERMS) if index is None else index)
    assert found.engine == "dictionary-v1" and not found.refused
    return [m for m in found.mentions if kind in (None, m.kind)]


def test_every_offset_is_the_exact_source_wording():
    found = mentions()
    assert found and all(TEXT[m.start:m.end] == m.written for m in found)
    assert [m.start for m in found] == sorted(m.start for m in found)
    first = found[0]  # an emoji before it is one code point, not two UTF-16 units
    assert (first.written, first.start) == ("Kim", 5)


def test_people_sharing_a_surname_stay_distinct_and_undecided():
    names = {m.written: m.candidates for m in mentions(kind="name")}
    assert names["Kim"] == (1, 2)  # "Ms Kim" and "Mr. Kim" are both recorded as Kim: no one is chosen
    assert names["Kim Min-jun"] == (2,) and names["KIM SEO-YEON"] == (1,)
    assert "Kimberly" not in names and "Jo" not in names  # whole words only; too-short names are left out


def test_korean_names_with_particles_and_honorifics():
    names = [(m.written, m.candidates) for m in mentions(kind="name") if HANGUL.search(m.written)]
    assert names == [("김서연", (1,)), ("박서연", (3,))]  # 서연 (from 서연씨) is not found inside 박서연


def test_dictionary_matches_recorded_initials_and_order_without_inventing_aliases():
    index = name_index([NameTerm(1, "Robin Park"), NameTerm(1, "R. Park"), NameTerm(2, "김 민준")])
    text = "😀 Dr. R.   Park met 김  민준 선생님. Park Robin, Robin P., and 민준 김 came later."
    found = mentions(text, index=index, kind="name")
    assert [(m.written, m.term, m.candidates) for m in found] == [
        ("R.   Park", "r. park", (1,)), ("김  민준", "김 민준", (2,)),
    ]
    assert all(text[m.start:m.end] == m.written for m in found)


def test_rejected_alias_is_left_out_every_time():
    rejected = [(2, "Mr Kim")]
    for _ in range(2):  # a retry with the same recorded rejection gives the same result
        index = name_index(TERMS, rejected=rejected)
        names = {m.written: m.candidates for m in mentions(index=index, kind="name")}
        assert names["Kim"] == (1,) and names["Kim Min-jun"] == (2,)


def test_stored_rejections_are_used_as_given():
    terms = [NameTerm(1, "박서연선배님"), NameTerm(2, "박서연")]
    assert name_index(terms)["박서연선배"] == (1,)
    # Comparing the stored form again would take off 선배 and rule out 박서연 for person 1 instead.
    assert name_index(terms, rejected_terms=[(1, "박서연선배")]) == {"박서연": (2,)}
    assert name_index(terms, rejected_terms=[(1, "박서연")]) == name_index(terms)


def test_ambiguous_dates_keep_wording_and_every_reading():
    dates = {m.written: (m.readings, m.precision) for m in mentions(kind="date")}
    assert dates == {
        "03/04/2025": (("2025-03-04", "2025-04-03"), "day"),
        "4 March": (("--03-04",), "day without year"),
        "2025년 3월 4일": (("2025-03-04",), "day"),
        "13/04/25": (("1925-04-13", "2025-04-13"), "day"),
        "2025. 3. 4.": (("2025-03-04",), "day"),
        "March 2025": (("2025-03",), "month"),
    }
    assert [m.written for m in mentions("Due 4 March. Paid 4 Mar. 2025.", index={})] == ["4 March", "4 Mar. 2025"]
    ambiguous = {m.written for m in mentions(kind="date") if m.ambiguous}
    assert ambiguous == {"03/04/2025", "13/04/25"}


@pytest.mark.parametrize("text", [
    "you may 4 go", "version v1.2.30", "2025-02-30", "31/02/2025", "account 1203/04/2025/77", "4 march",
    "2023년 2월 29일", "2024/02/30", "0000-01-01", "December 0000", "31 April 2026",
    "INV-2025/04/17", "2024 - 06 / 19", "2025 / 04 / 17/77", "date 2025/04/17B", "2025\n/04/17",
])
def test_bounded_date_patterns_do_not_guess(text):
    assert mentions(text, index={}, kind="date") == []


def test_year_first_and_formal_dates_preserve_wording_and_offsets_in_both_languages():
    text = ("📄 접수일 2024 / 06 / 19. 물품 인도일을 2027/8/8로 정했습니다.\n"
            "Dated this 12th day of May, 2024. Signed 16-Apr-2025 and filed Apr-21-2025. Due 2026 - 08 - 31.")
    found = mc.find_dates(text)
    assert [(m.written, m.readings) for m in found] == [
        ("2024 / 06 / 19", ("2024-06-19",)), ("2027/8/8", ("2027-08-08",)),
        ("12th day of May, 2024", ("2024-05-12",)), ("16-Apr-2025", ("2025-04-16",)),
        ("Apr-21-2025", ("2025-04-21",)), ("2026 - 08 - 31", ("2026-08-31",)),
    ]
    assert all(m.written == text[m.start:m.end] for m in found)


def test_many_dates_in_one_log_keep_their_own_source_order():
    line = "received 4 March 2025, sent 2025/03/05, delivered 2025년 3월 6일\n"
    found = mc.find_dates(line * 1000)
    assert len(found) == 3000
    assert all(a.end <= b.start for a, b in zip(found, found[1:]))


def test_text_that_is_not_nfc_or_too_long_is_refused():
    index = name_index(TERMS)
    assert scan(unicodedata.normalize("NFD", "김서연이가"), index).refused == "not_nfc"
    assert scan("x" * (mc.MAX_TEXT + 1), index).refused == "too_long"


def test_matcher_has_no_django_or_network_imports():
    core = Path(mc.__file__).resolve().parents[3]
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import caseorg_core.ai.services.mention_candidates; "
            "bad = {'django', 'socket', 'urllib.request', 'http.client', 'spacy'} & set(sys.modules); "
            "sys.exit(sorted(bad) or 0)")
    result = subprocess.run([sys.executable, "-I", "-c", code, str(core)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.django_db
def test_approved_names_come_from_this_case_and_matching_writes_nothing():
    from caseorg_core.cases import case_people
    from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding, ProceedingParty

    here = Proceeding.objects.create(label="Synthetic matter", code="M3A", is_synthetic=True)
    other = Proceeding.objects.create(label="Other synthetic matter", code="M3B", is_synthetic=True)

    def person(name, proceeding):
        party = Party.objects.create(name=name, kind=Party.Kind.PERSON)
        ProceedingParty.objects.create(proceeding=proceeding, party=party, role=ProceedingParty.Role.WITNESS)
        return party

    seoyeon, minjun, stranger = person("Kim Seo-yeon", here), person("Kim Min-jun", here), person("Lee Ha-eun", other)
    PartyIdentifier.objects.create(party=seoyeon, kind="alias", value="Ms Kim")
    PartyIdentifier.objects.create(party=minjun, kind="alias", value="Mr Kim")
    PartyIdentifier.objects.create(party=minjun, kind="alias", value="MJ Kim", source="ai")  # unverified AI name
    PartyIdentifier.objects.create(party=minjun, kind="email", value="mj@example.test")

    terms = case_people.approved_name_terms(here)
    assert sorted(terms) == sorted([(seoyeon.id, "Kim Seo-yeon"), (seoyeon.id, "Ms Kim"),
                                    (minjun.id, "Kim Min-jun"), (minjun.id, "Mr Kim")])
    assert stranger.id not in {party_id for party_id, _ in terms}

    counts = [Party.objects.count(), PartyIdentifier.objects.count(), ProceedingParty.objects.count()]
    found = scan("Ms Kim told Lee Ha-eun about MJ Kim and Kim Min-jun.",
                 name_index(NameTerm(*t) for t in terms)).mentions
    assert [(m.written, m.candidates) for m in found] == [
        ("Kim", (seoyeon.id, minjun.id)), ("Kim", (seoyeon.id, minjun.id)), ("Kim Min-jun", (minjun.id,))]
    assert [Party.objects.count(), PartyIdentifier.objects.count(), ProceedingParty.objects.count()] == counts


def test_labelled_compact_dates_and_full_korean_words_keep_the_source_offsets():
    text = ("🗒 Reference 20240118. Sent (YYYYMMDD): 20240229. "
            "접수일자(연월일 8자리) 20251003. 일천구백구십구년 시월 십이일, 이천이십사년 유월 일일에 방문.")
    dates = mc.find_dates(text)
    assert [(text[d.start:d.end], d.readings) for d in dates] == [
        ("20240229", ("2024-02-29",)), ("20251003", ("2025-10-03",)),
        ("일천구백구십구년 시월 십이일", ("1999-10-12",)), ("이천이십사년 유월 일일", ("2024-06-01",)),
    ]
    assert all(d.written == text[d.start:d.end] for d in dates)


@pytest.mark.parametrize("text", [
    "order 20250101", "reference: 20250101-15", "dated (YYYYMMDD) 20230229",
    "일자(연월일 8자리) 20251003.34", "이천이십삼년 이월 이십구일", "이천이십이년 구월 삼십일일",
    "이천이십사년 일월 십오일간", "이천천이십사년 유월 칠일", "YYYYMMDD: 20240503X",
])
def test_no_compact_ids_bad_spelling_duration_or_impossible_ko_dates(text):
    assert mc.find_dates(text) == []


def test_adjacent_numeric_range_gives_two_independent_source_offsets():
    text = "📓 2026-02-03-2026-02-12 and 2026/04/04–2026/04/10."
    assert [d.written for d in mc.find_dates(text)] == ["2026-02-03", "2026-02-12", "2026/04/04", "2026/04/10"]
