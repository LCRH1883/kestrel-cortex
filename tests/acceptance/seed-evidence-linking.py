"""Run only via manage.py shell in an isolated, synthetic demo with no prior A1709."""
import os

from django.db import connection, transaction
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import ClaimIssue, PleadingParagraph, PleadingVersion, Proceeding
from caseorg_legal.analysis.models import ElementProposition, FactualProposition
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, DocumentType, ParagraphAnchor, ParagraphClaimLink
from caseorg_legal.register.services import ensure_catalogue
from caseorg_legal.analysis.test_evidence_matching import FIXTURES, create_receipt_case, ingest, process

if not connection.settings_dict["NAME"].startswith("test_") or Proceeding.objects.filter(is_synthetic=False).exists():
    raise RuntimeError("An isolated synthetic test database is required.")
with transaction.atomic():
    actor = get_user_model().objects.get(username=os.environ["DEMO_USERNAME"])
    demo = Proceeding.objects.get(code="C1", is_synthetic=True)
    if ClaimIssue.objects.filter(proceeding=demo, local_id="A1709").exists():
        raise RuntimeError("This walkthrough requires a fresh synthetic demo.")
    case = create_receipt_case(actor)
    claim = ClaimIssue.objects.get(proceeding=case, local_id="A1709")
    original = FactualProposition.objects.get(proceeding=case, local_id="P1709").paragraph
    ensure_catalogue()
    doc_type = DocumentType.objects.get(code="nocc")
    family = DocumentFamily.objects.create(
        proceeding=case, doc_type=doc_type, home_class=doc_type.home_class,
        display_label="Orchard receipt pleading", is_paper_only=True, created_by=actor,
    )
    first = DocumentFamilyVersion.objects.create(
        family=family, version_number=1, pleading_version=original.version, created_by=actor,
    )
    amendment = PleadingVersion.objects.create(
        proceeding=case, author=original.version.author, doc_type=original.version.doc_type,
        title="Amended notice of civil claim",
    )
    second = DocumentFamilyVersion.objects.create(
        family=family, version_number=2, pleading_version=amendment, predecessor=first,
        role=DocumentFamilyVersion.Role.AMENDED, status=DocumentFamilyVersion.Status.PROPOSED,
        is_current=False, created_by=actor,
    )
    revised = PleadingParagraph.objects.create(
        version=amendment, part=original.part, label="8(b)", order=1,
        text="The supplier received R-1709 by 10:00 on 8 May 2026.",
    )
    for version, paragraph in ((first, original), (second, revised)):
        registered = ParagraphAnchor.objects.create(
            family_version=version, pleading_paragraph=paragraph, part=paragraph.part, label=paragraph.label,
            text=paragraph.text, order=paragraph.order, created_by=actor,
        )
        ParagraphClaimLink.objects.create(paragraph=registered, claim=claim, created_by=actor)
    replacement = FactualProposition.objects.create(
        proceeding=case, local_id="P1710", text=revised.text, original_text=revised.text,
        paragraph=revised, created_by=actor,
    )
    ElementProposition.objects.create(claim=claim, proposition=replacement, created_by=actor)
    ledger = ingest(actor, (FIXTURES / "ledger.csv").read_bytes(), "ledger.csv")
    ledger.evidence_item.acquisitions.update(received_on="2026-05-09", origin_proceeding=case)
    assert process(ledger).status == "ready"
