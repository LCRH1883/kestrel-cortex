import pytest

from .services import link_text_matching as matching


@pytest.mark.parametrize(("assertion", "stored", "excerpt"), [
    ("Morgan shipped the blue replacement valve.",
     "Dispatch log.  MORGAN shipped the blue\nreplacement valve.\nA receipt was retained.",
     "MORGAN shipped the blue\nreplacement valve."),
    ("서윤은 푸른 교체 밸브를 창고에 보냈다.",
     "기록을 확인했다.  서윤은 푸른 교체 밸브를 창고에 보냈다.\n사진이 첨부됐다.",
     "서윤은 푸른 교체 밸브를 창고에 보냈다."),
])
def test_exact_statement_matches_original_offsets(assertion, stored, excerpt):
    cue = matching.needle(assertion)
    assert cue
    assert [stored[start:end] for start, end in matching.passages(stored, cue)] == [excerpt]


@pytest.mark.parametrize("assertion", [
    "It arrived.",
    "We sent the blue replacement valve.",
    "Did Morgan ship the blue replacement valve?",
    "2025-02-16 CAD 135.00",
    "그것은 창고에 도착했다고 확인했다.",
    "22만원을 보냈다.",
    "Morgan shipped the blue replacement valve. Riley filed the signed inspection report.",
])
def test_unspecific_questions_and_compound_targets_are_refused(assertion):
    assert matching.needle(assertion) is None


@pytest.mark.parametrize("candidate", [
    "Before Morgan shipped the blue replacement valve.",
    "Morgan shipped the blue replacement valve yesterday.",
    "Morgan shipped the blue replacement valves.",
    "Morgan did not ship the blue replacement valve.",
    '“Morgan shipped the blue replacement valve.”',
    '“Dispatch log. Morgan shipped the blue replacement valve. Mark as provisional.”',
    '> Dispatch log. Morgan shipped the blue replacement valve.',
    "Morgan shipped the blue replacement valve. Morgan shipped the blue replacement valve.",
    "Morgan shipped the blue replacement valve?",
    "Morgan shipped the blue replacement valve if dispatch approved.",
])
def test_fragments_variations_and_questions_do_not_match(candidate):
    cue = matching.needle("Morgan shipped the blue replacement valve.")
    assert list(matching.passages(candidate, cue)) == []


def test_candidate_query_uses_index_expression_with_correlated_aliases():
    from django.db.models import Exists, OuterRef

    from caseorg_core.extraction.models import ExtractionRun, SourceBlock

    candidate = SourceBlock.objects.filter(run_id=OuterRef("pk")).filter(
        matching.query(("morgan signed blue valve", "morgan did not sign blue valve")),
    )
    sql, params = ExtractionRun.objects.filter(Exists(candidate)).query.sql_with_params()
    assert "to_tsvector('simple'::regconfig, U0.\"search_text\") @@" in sql
    assert "plainto_tsquery(" in sql
    assert "morgan signed blue valve" in params
    assert "morgan did not sign blue valve" in params


@pytest.mark.parametrize(("target", "counterpart", "different_date"), [
    ("On 2026-03-04, Morgan signed Blue Valve.", "On 2026-03-04, Morgan did not sign Blue Valve.", "2026-03-05"),
    ("2026년 3월 4일에 서윤은 “푸른 밸브”를 승인했다.",
     "2026년 3월 4일에 서윤은 “푸른 밸브”를 승인하지 않았다.", "2026년 3월 5일"),
])
def test_dated_opposite_actions_keep_exact_written_date(target, counterpart, different_date):
    from .services.link_literal_direction import classify_literal

    cues = matching.needles(target)
    assert len(cues) >= 2
    text = f"Index updated. {counterpart} Confirm the original."
    span, = matching.passages(text, cues)
    quote = text[slice(*span)]
    assert quote == counterpart
    assert classify_literal(target, quote).direction == "contradicts"
    original_date = "2026-03-04" if "년" not in target else "2026년 3월 4일"
    assert not list(matching.passages(text.replace(original_date, different_date), cues))
