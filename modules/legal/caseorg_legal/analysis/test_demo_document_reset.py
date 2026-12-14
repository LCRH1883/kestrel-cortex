"""Resetting demo document reviews must not remove real case records or evidence."""

import io

import pytest
from django.core.management import call_command
from django.db.models import ProtectedError

from caseorg_core.cases.management.commands.seed_demo import remove_synthetic_data
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import Segment, create_text_anchor
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.extraction.tests import ingest, process, user  # noqa: F401

from .document_models import TransactionDecision
from .mention_models import MentionDecision


def _anchor(user, version, text):
    run = process(version)
    block = run.blocks.order_by("order").first()
    start = block.text.index(text)
    return create_text_anchor(version=version, run=run, user=user,
                              segments=[Segment(block=block.block_key, start=start, end=start + len(text))])


def _decisions(proceeding, anchor, user, prefix):
    mention = MentionDecision.objects.create(
        proceeding=proceeding, anchor=anchor, actor=user, fingerprint=f"{prefix}-mention",
        locator="key:fixture", kind="name", outcome="not_person",
    )
    transaction = TransactionDecision.objects.create(
        proceeding=proceeding, anchor=anchor, actor=user, fingerprint=f"{prefix}-transaction",
        locator="key:fixture", accepted=False,
    )
    return mention, transaction


@pytest.mark.parametrize("method", ["reset", "remove"])
def test_reset_removes_demo_reviews_and_preserves_real_records(user, method):
    demo = Proceeding.objects.get(code="C1")
    synthetic = ingest(user, b"Alex Kim mentioned.\n", "demo-review.md")
    synthetic_anchor = _anchor(user, synthetic, "Alex Kim")
    demo_decisions = _decisions(demo, synthetic_anchor, user, "demo")
    open_date = MentionDecision.objects.create(
        proceeding=demo, anchor=synthetic_anchor, actor=user, fingerprint="demo-date",
        locator="key:fixture", kind="date", outcome="keep_readings",
    )

    real = Proceeding.objects.create(code="REAL-TEST", title="Independent matter", is_synthetic=False)
    real_version = import_file(user=user, stream=io.BytesIO(b"Robin Park noted.\n"), filename="real-source.md",
                               proceeding=real, request_id="real-source-reset-test", synthetic=False).version
    real_anchor = _anchor(user, real_version, "Robin Park")
    real_decisions = _decisions(real, real_anchor, user, "real")
    # A demo review of real evidence also goes away, but the evidence and its anchor remain.
    mixed_decisions = _decisions(demo, real_anchor, user, "mixed")
    original = real_version.blob.path.read_bytes()

    if method == "reset":
        call_command("seed_demo", "--reset", "--no-files")
    else:
        remove_synthetic_data()

    assert not MentionDecision.objects.filter(pk=open_date.pk).exists()
    for model, decision in zip((MentionDecision, TransactionDecision), demo_decisions):
        assert not model.objects.filter(pk=decision.pk).exists()
    for model, decision in zip((MentionDecision, TransactionDecision), mixed_decisions):
        assert not model.objects.filter(pk=decision.pk).exists()
    for model, decision in zip((MentionDecision, TransactionDecision), real_decisions):
        assert model.objects.filter(pk=decision.pk, proceeding=real, anchor=real_anchor).exists()
    assert not Anchor.objects.filter(pk=synthetic_anchor.pk).exists()
    assert not EvidenceItem.objects.filter(pk=synthetic.evidence_item_id).exists()
    assert Anchor.objects.filter(pk=real_anchor.pk).exists()
    assert EvidenceItem.objects.filter(pk=real_version.evidence_item_id, is_synthetic=False).exists()
    assert real_version.blob.path.read_bytes() == original


@pytest.mark.parametrize("protected_model", [MentionDecision, TransactionDecision])
def test_real_review_of_synthetic_evidence_blocks_reset_atomically(user, protected_model):
    synthetic = ingest(user, b"Alex Kim mentioned.\n", "shared-demo.md")
    anchor = _anchor(user, synthetic, "Alex Kim")
    real = Proceeding.objects.create(code="REAL-TEST", title="Independent matter", is_synthetic=False)
    decisions = _decisions(real, anchor, user, "real")
    original_demo = Proceeding.objects.get(code="C1")
    demo_decisions = _decisions(original_demo, anchor, user, "demo")
    for model, decision in zip((MentionDecision, TransactionDecision), decisions):
        if model is not protected_model:
            model.objects.filter(pk=decision.pk).delete()

    with pytest.raises(ProtectedError):
        call_command("seed_demo", "--reset", "--no-files")

    assert Proceeding.objects.filter(pk=original_demo.pk).exists()
    assert EvidenceItem.objects.filter(pk=synthetic.evidence_item_id).exists()
    assert Anchor.objects.filter(pk=anchor.pk).exists()
    assert protected_model.objects.filter(proceeding=real, anchor=anchor).exists()
    for model, decision in zip((MentionDecision, TransactionDecision), demo_decisions):
        assert model.objects.filter(pk=decision.pk, proceeding=original_demo, anchor=anchor).exists()
