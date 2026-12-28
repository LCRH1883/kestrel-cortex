"""Synthetic, adapter-independent M4 source grounding checks."""

from copy import deepcopy

import pytest

from .services import fact_grounding as grounding

TEXT = "😀 On 14 March I promised to pay by 30 April."


def span(text, quote):
    start = text.index(quote)
    return {"start": start, "end": start + len(quote), "text": quote}


def output(*claims):
    return {"schema": grounding.SCHEMA, "claims": list(claims)}


def promise(text=TEXT):
    return {
        "kind": "promise", "stance": "reported",
        "evidence": span(text, "On 14 March I promised to pay by 30 April."),
        "fields": {"actor": span(text, "I"), "action": span(text, "promised to pay"), "date": span(text, "14 March")},
    }


def test_windows_are_bounded_and_pin_original_offsets_without_joining_excluded_text():
    source = "x" * 1999 + "😀" + "y" * 600
    first, second = grounding.windows_for(4, source, block_start=8)
    assert len(first.text) == grounding.WINDOW_CHARS
    assert first.text[-grounding.OVERLAP_CHARS:] == second.text[:grounding.OVERLAP_CHARS]
    assert (first.start, second.start) == (8, 1808)
    assert first.text + second.text[grounding.OVERLAP_CHARS:] == source

    left, = grounding.windows_for(5, "permitted before")
    right, = grounding.windows_for(5, "permitted after", block_start=100)
    assert (left.text, right.text, right.start) == ("permitted before", "permitted after", 100)
    assert not list(grounding.windows_for(5, ""))


def test_promise_and_deadline_preserve_separate_wording_and_original_offsets():
    window, = grounding.windows_for(4, TEXT, block_start=100)
    deadline = {
        "kind": "deadline", "stance": "reported", "evidence": span(TEXT, "promised to pay by 30 April"),
        "fields": {"action": span(TEXT, "to pay"), "deadline": span(TEXT, "30 April")},
    }
    claims = grounding.validate_output(window, output(promise(), deadline))
    assert [c.kind for c in claims] == [grounding.Kind.PROMISE, grounding.Kind.DEADLINE]
    date = claims[0].fields["date"]
    assert (date.block_id, date.start, date.end, date.text) == (4, 105, 113, "14 March")
    assert claims[1].fields["deadline"].text == "30 April"


def test_overlapping_windows_resolve_the_same_occurrence_to_the_same_source_span():
    prefix = "x" * 1850 + "\n"
    first, second = grounding.windows_for(5, prefix + TEXT + "\n" + "y" * 300)
    a, = grounding.validate_output(first, output(promise(first.text)))
    b, = grounding.validate_output(second, output(promise(second.text)))
    assert a == b


def test_quoted_allegation_keeps_its_attribution_and_needs_separate_assertion_spans():
    text = "Kim said Lee did not receive the parcel."
    window, = grounding.windows_for(7, text)
    claim = {"kind": "reported_event", "stance": "alleged", "evidence": span(text, text),
             "fields": {"action": span(text, "did not receive"), "attribution": span(text, "Kim said")}}
    found, = grounding.validate_output(window, output(claim))
    assert found.stance == grounding.Stance.ALLEGED and found.fields["action"].text == "did not receive"
    del claim["fields"]["attribution"]
    with pytest.raises(grounding.GroundingError, match="assertion fields"):
        grounding.validate_output(window, output(claim))


@pytest.mark.parametrize(("operation", "error"), [
    (lambda c: c["evidence"].pop("start"), "needs start"),
    (lambda c: c["evidence"].update(start=True), "offsets"),
    (lambda c: c["evidence"].update(end=len(TEXT) + 1), "offsets"),
    (lambda c: c["fields"]["date"].update(text="14 May"), "does not match"),
    (lambda c: c.update(kind="payment"), "kind or stance"),
    (lambda c: c.update(stance=[]), "kind or stance"),
    (lambda c: c["fields"].update(confidence=1.0), "assertion fields"),
    (lambda c: c["fields"].update(deadline=span(TEXT, "30 April")), "separate claim"),
    (lambda c: c.update(evidence=span(TEXT, "promised to pay")), "inside its supporting passage"),
])
def test_invalid_assertion_rejects_the_whole_payload(operation, error):
    window, = grounding.windows_for(4, TEXT)
    valid = promise()
    bad = deepcopy(valid)
    operation(bad)
    with pytest.raises(grounding.GroundingError, match=error):
        grounding.validate_output(window, output(valid, bad))


def test_refuses_repeated_evidence_examples_wrong_revision_and_excess_claims():
    window, = grounding.windows_for(4, TEXT + " " + TEXT)
    candidate = promise()
    with pytest.raises(grounding.GroundingError, match="repeated wording"):
        grounding.validate_output(window, output(candidate))
    window, = grounding.windows_for(4, TEXT)
    with pytest.raises(grounding.GroundingError, match="supplied example"):
        grounding.validate_output(window, output(candidate), example_passages=["I promised to pay by 30 April."])
    with pytest.raises(grounding.GroundingError, match="versioned"):
        grounding.validate_output(window, {**output(candidate), "schema": "unknown"})
    with pytest.raises(grounding.GroundingError, match="Too many claims"):
        grounding.validate_output(window, output(*([candidate] * (grounding.MAX_CLAIMS + 1))))


LONG = "On 14 March the tenant promised to pay the rent by 30 April."


def test_one_word_difference_in_the_evidence_is_corrected_to_the_source_wording():
    """CF7: a near match inside the window replaces the extractor's wording; both are kept."""
    window, = grounding.windows_for(4, LONG, block_start=10)
    wrong = LONG.replace("the rent", "the deposit")
    claim = {"kind": "promise", "stance": "reported",
             "evidence": {"start": 0, "end": len(LONG), "text": wrong},
             "fields": {"action": span(LONG, "promised to pay")}}
    found, = grounding.validate_output(window, output(claim))
    assert found.quote_check == "corrected" and found.ai_quote == wrong
    assert found.evidence.text == LONG and (found.evidence.start, found.evidence.end) == (10, 10 + len(LONG))


def test_offsets_off_but_wording_exact_still_matches_at_the_source_offsets():
    window, = grounding.windows_for(4, LONG)
    claim = {"kind": "promise", "stance": "reported",
             "evidence": {"start": 1, "end": len(LONG), "text": LONG},
             "fields": {"action": span(LONG, "promised to pay")}}
    found, = grounding.validate_output(window, output(claim))
    assert found.quote_check == "matches" and found.ai_quote == ""
    assert (found.evidence.start, found.evidence.end) == (0, len(LONG))


def test_absent_evidence_still_rejects_the_window():
    window, = grounding.windows_for(4, LONG)
    claim = {"kind": "promise", "stance": "reported",
             "evidence": {"start": 0, "end": len(LONG), "text": "The landlord refused every single repair request."},
             "fields": {"action": span(LONG, "promised to pay")}}
    with pytest.raises(grounding.GroundingError, match="does not match"):
        grounding.validate_output(window, output(claim))
