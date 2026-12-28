"""The labelled evidence-search set, on the smallest case: right documents, and nothing from a hidden place."""

import sys
from pathlib import Path

import pytest
from django.db import connection

INTEGRATION = Path(__file__).resolve().parents[3] / "tests" / "integration"
if not INTEGRATION.is_dir():  # the app image alone does not hold the repository's tests folder
    pytest.skip("The repository's tests folder is not mounted", allow_module_level=True)
sys.path.insert(0, str(INTEGRATION))

import evidence_search_set as sets  # noqa: E402
import qualify_evidence_search as runner  # noqa: E402


@pytest.fixture
def corpus(db, django_user_model):
    corpus = runner.Corpus(django_user_model.objects.create_superuser(username="search_set"))
    corpus.add_set(sets.everything()[0])
    corpus.grow(100)
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE")  # the server does this by itself after an import; without it a query can take minutes
    return corpus


@pytest.mark.parametrize("lang", sets.LANGUAGES)
def test_the_set_is_large_enough_and_asks_nothing_twice(lang):
    documents, questions = sets.load(lang)
    assert len(questions) >= 80 and len({q.text for q in questions}) == len(questions)
    assert {q.category for q in questions} == set(sets.CATEGORIES)
    assert {d.place for d in documents} == set(sets.PLACES)


def test_scoring_counts_the_first_ten_documents_once():
    q = sets.Question("en", "words", "x", frozenset({"a", "b"}))
    [t] = sets.score([(q, ["a", "a", "z", *"cdefghi", "b"])]).values()
    assert (t.returned, t.right, t.recall, t.first) == (9 + 1, 2, 1.0, 1)
    [t] = sets.score([(q, [])]).values()
    assert (t.precision, t.recall, t.empty) == (None, 0.0, 1)
    assert [sets.percentile(list(range(1, 101)), share) for share in (0.5, 0.95)] == [50, 95]


def test_search_box_finds_the_answers_and_nothing_hidden(corpus):
    questions = [q for q in sets.everything()[1] if q.category != "misspelled"]  # needs an index the tests do not make
    rows = []
    for q in questions:
        for answer in runner.all_pages(corpus, q):
            assert runner.shown(answer, corpus.hidden) == set(), q.text
            assert answer["provider_errors"] == [] and answer["coverage"]["visible_versions"] == 100
        rows.append((q, [corpus.ids.get(r["label"], r["label"]) for r in runner.search_box(corpus, q.text)["results"]]))
    totals = sets.score(rows)
    for lang in sets.LANGUAGES:
        for kind in ("phrase", "words", "name", "date", "date-other", "number", "privileged"):
            assert totals[lang, kind].recall == 1.0, (lang, kind, totals[lang, kind].misses)
        assert totals[lang, "phrase"].precision == 1.0
        assert totals[lang, "none"].returned == 0


def test_search_for_an_outside_ai_service_never_gets_privileged_or_hidden_text(corpus):
    for q in sets.everything()[1]:
        if q.category in ("privileged", "none", "name"):
            hits = runner.hosted_ai(corpus, q.text)
            assert runner.shown(hits, corpus.hidden | corpus.withheld) == set(), q.text


def test_search_for_an_outside_ai_service_reads_quoted_phrases_as_words(corpus):
    asked = [q for q in sets.everything()[1] if q.category == "phrase"]
    totals = sets.score([(q, [corpus.ids.get(h["label"], h["label"]) for h in runner.hosted_ai(corpus, q.text)])
                         for q in asked])
    # The sentence broken across lines by a hyphen is the one it cannot join.
    assert totals["en", "phrase"].misses in ([], ['"stopped the same afternoon"']) and totals["ko", "phrase"].misses == []


def test_the_number_of_database_statements_does_not_grow_with_the_case(corpus):
    from django.test.utils import CaptureQueriesContext

    counts = []
    for size in (100, 300):
        corpus.grow(size)
        with CaptureQueriesContext(connection) as seen:
            assert runner.search_box(corpus, "roof")["total"] > 20
        counts.append(len(seen))
    assert counts[1] <= counts[0], counts
