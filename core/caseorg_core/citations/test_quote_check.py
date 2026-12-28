"""CF7: the near-match quote check (pure, no database)."""

from caseorg_core.citations.quote_check import CORRECTED, MATCHES, NOT_FOUND, check_quote, normalise

WINDOW = ("On 3 March the landlord wrote: \u201cThe tenant paid the rent on 3 March, late again.\u201d "
          "Nothing else was said about the deposit.")


def test_exact_quote_matches_with_offsets():
    r = check_quote("The tenant paid the rent on 3 March", WINDOW)
    assert r.status == MATCHES and r.ok
    assert WINDOW[r.start:r.end] == r.quote == "The tenant paid the rent on 3 March"


def test_whitespace_quote_marks_and_case_still_match_and_use_source_wording():
    r = check_quote('"the tenant  paid the RENT on 3 march, late again."', WINDOW)
    assert r.status == MATCHES
    assert r.quote == "\u201cThe tenant paid the rent on 3 March, late again.\u201d"
    assert WINDOW[r.start:r.end] == r.quote


def test_one_word_difference_is_corrected_to_the_source_wording():
    r = check_quote("The tenant paid the deposit on 3 March", WINDOW)
    assert r.status == CORRECTED and r.ok
    assert r.quote == "The tenant paid the rent on 3 March"
    assert r.ai_quote == "The tenant paid the deposit on 3 March"
    assert WINDOW[r.start:r.end] == r.quote


def test_a_correction_never_adds_or_drops_a_negation():
    window = "Access was suspended on 1 May. Nothing else changed."
    assert check_quote("Access was never suspended", window).status == NOT_FOUND
    assert check_quote("Access was not suspended on 1 May", window).status == NOT_FOUND
    assert check_quote("Access was halted on 1 May", window).status == CORRECTED


def test_more_than_a_word_or_two_different_is_not_found():
    assert check_quote("The tenant paid the deposit in early April", WINDOW).status == NOT_FOUND


def test_absent_quote_is_not_found():
    r = check_quote("The tenant never paid anything at all this year", WINDOW)
    assert r.status == NOT_FOUND and not r.ok
    assert r.quote == "" and r.start == -1


def test_short_quotes_are_never_fuzzy_matched():
    assert check_quote("paid the deposit", WINDOW).status == NOT_FOUND


def test_empty_quote_or_window_is_not_found():
    assert check_quote("", WINDOW).status == NOT_FOUND
    assert check_quote("The tenant paid the rent", "").status == NOT_FOUND


def test_hint_chooses_the_nearest_of_repeated_wording():
    window = "He said yes. Later, much later, he said yes."
    r = check_quote("he said YES", window, hint=30)
    assert r.status == MATCHES and r.start == window.rfind("he said yes")


def test_normalise_folds_dashes_and_curly_quotes():
    assert normalise("It\u2019s  late \u2014 \u201cvery\u201d") == "it's late - \"very\""
