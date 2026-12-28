"""Synthetic evidence selections for local fact extraction."""

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import grant, make_source
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.tests import user  # noqa: F401
from caseorg_core.review import policy
from caseorg_core.review.models import Restriction

from .services import fact_grounding as grounding, fact_sources
from .services.common import AnalysisError


def test_windows_are_code_points_in_the_pinned_block(user):
    proceeding = Proceeding.objects.get(code="C1")
    text = "😀" + "x" * 1850 + " Kim called."
    text += "y" * 400
    _, version, _ = make_source(user, proceeding, "EV-9401", [(text, "embedded"), ("other page", "embedded")])
    run = version.extraction_runs.get()
    block = run.blocks.get(page=1)
    first = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=block.pk)
    second = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=block.pk,
                                      start=first.next_start, expected_run_id=first.run_id)
    assert first.run_id == run.pk and first.window.text == text[:grounding.WINDOW_CHARS]
    assert second.window.text == text[grounding.WINDOW_STEP:] and second.next_start is None
    quote = "Kim called."
    start = second.window.text.index(quote)
    span = {"start": start, "end": start + len(quote), "text": quote}
    output = {"schema": grounding.SCHEMA, "claims": [
        {"kind": "reported_event", "stance": "reported", "evidence": span, "fields": {"action": span}},
    ]}
    claim, = fact_sources.validate_reply(user, proceeding, second, output)
    assert (claim.evidence.block_id, claim.evidence.start, claim.evidence.text) == (block.pk, text.index(quote), quote)

    block.text = text.replace("Kim called.", "Lee called.")
    block.save(update_fields=["text"])
    with pytest.raises(AnalysisError, match="reading changed"):
        fact_sources.validate_reply(user, proceeding, second, output)


def test_access_and_local_policy_are_checked_before_and_after_inference(user, settings):
    settings.REVIEW_POLICY_LOCAL_AI_PROTECTED = False
    proceeding = Proceeding.objects.get(code="C1")
    other = Proceeding.objects.get(code="C2")
    item, version, acquisition = make_source(user, proceeding, "EV-9401", [("synthetic passage", "embedded")])
    selection = {"version_id": version.pk, "block_id": version.extraction_runs.get().blocks.get().pk}
    source = fact_sources.read_window(user, proceeding, **selection)
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.read_window(user, other, **selection)
    grant(user, other, item, version.blob)
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.validate_reply(user, other, source, {})

    restriction = Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, created_by=user)
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.validate_reply(user, proceeding, source, {})
    restriction.delete()
    UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.read_window(user, proceeding, **selection)


def test_block_restrictions_and_replacement_readings_invalidate_saved_windows(user, monkeypatch):
    proceeding = Proceeding.objects.get(code="C1")
    pages = [("available passage", "embedded"), ("withheld passage", "embedded")]
    _, version, _ = make_source(user, proceeding, "EV-9401", pages)
    run = version.extraction_runs.get()
    first, second = run.blocks.all()
    source = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=first.pk)
    withheld = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=second.pk)

    def blocked(version_arg, run_arg, destination):
        assert (version_arg.pk, run_arg.pk, destination) == (version.pk, run.pk, policy.LOCAL_AI)
        return {second.pk}

    monkeypatch.setattr(policy, "blocked_blocks", blocked)
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.validate_reply(user, proceeding, withheld, {})

    make_source(user, proceeding, "EV-9401", pages)
    with pytest.raises(AnalysisError, match="reading changed"):
        fact_sources.validate_reply(user, proceeding, source, {})


def test_windows_cannot_read_other_versions_keyless_blocks_or_workbooks(user):
    proceeding = Proceeding.objects.get(code="C1")
    pages = [("synthetic passage", "embedded")]
    _, version, _ = make_source(user, proceeding, "EV-9401", pages)
    _, other, _ = make_source(user, proceeding, "EV-9402", pages)
    block = version.extraction_runs.get().blocks.get()
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.read_window(user, proceeding, version_id=other.pk, block_id=block.pk)

    block.page = None
    block.save(update_fields=["page"])
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=block.pk)

    version.kind = DocumentVersion.Kind.XLSX
    version.save(update_fields=["kind"])
    block.page = 1
    block.save(update_fields=["page"])
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=block.pk)


def test_ocr_paragraph_windows_preserve_citation_offsets_and_scope(user):
    case = Proceeding.objects.get(code="C1")
    intro = "📄 Notes\n\nIf approved,\n\nwe might leave."
    body = "We paid €70."
    text = intro + "\n\n" + body
    _, version, _ = make_source(user, case, "EV-9404", [(text, "ocr"), (text, "embedded")])
    scan, native = version.extraction_runs.get().blocks.order_by("page")
    first = fact_sources.read_window(user, case, version_id=version.pk, block_id=scan.pk)
    assert first.window.text == intro
    assert first.next_start == text.index(body)
    second = fact_sources.read_window(user, case, version_id=version.pk, block_id=scan.pk,
                                      start=first.next_start, expected_run_id=first.run_id)
    assert second.window.text == body and second.next_start is None
    span = {"text": body, "start": 0, "end": len(body)}
    claim, = fact_sources.validate_reply(user, case, second, {"schema": grounding.SCHEMA, "claims": [
        {"kind": "reported_event", "stance": "reported", "evidence": span, "fields": {"action": span}},
    ]})
    assert text[claim.evidence.start:claim.evidence.end] == body
    assert fact_sources.read_window(user, case, version_id=version.pk, block_id=native.pk).window.text == text


@pytest.mark.parametrize("heading", ["Budget overview", "장비 반납 내역"])
def test_ocr_heading_must_precede_a_complete_declaration(heading):
    gap = heading + "\n\n"
    assert fact_sources._paragraph_end(gap + "We paid €70.") == len(heading)
    assert fact_sources._paragraph_end(gap + "to be approved later.") is None
    for prefix in ("If approved", "Subject to approval", "Sam said", "승인이 나면", "미납인 경우"):
        assert fact_sources._paragraph_end(prefix + "\n\nWe paid €70.") is None
