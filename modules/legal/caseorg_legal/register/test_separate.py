"""Court documents are not evidence: a court document always uses a court file (CD-). Evidence chosen for one stays
evidence, and the court document gets its own copy."""

import pytest

from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import CaseEvidence, EvidenceItem, LabelAlias

from .models import DocumentFamilyVersion
from .separate import separate_court_files
from .tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401 - fixtures


def _register(api_client, p1, pp_a, label):  # noqa: F811
    res = api_client.post(f"/api/proceedings/{p1.code}/documents", {
        "doc_type_code": "response_civil_claim", "display_label": "Response", "party_id": pp_a.id,
        "evidence_label": label,
    }, format="json")
    assert res.status_code == 201, res.content
    return res.json()


@pytest.mark.django_db
def test_evidence_chosen_for_a_court_document_stays_evidence_and_the_court_document_gets_a_copy(
    api_client, api_user, two_proceedings  # noqa: F811
):
    from caseorg_core.extraction.models import ExtractionRun, SourceBlock

    p1, _p2, pp_a, _b, _c = two_proceedings
    item, version = _make_evidence(api_user, p1, "EV-0901", "Response")
    run = ExtractionRun.objects.create(version=version, generation=1, profile="pdf-v1",
                                       status=ExtractionRun.Status.READY, page_count=1)
    SourceBlock.objects.create(run=run, order=1, page=1, origin="embedded", text="1. Synthetic response.",
                               search_text="1. synthetic response.")
    fam = _register(api_client, p1, pp_a, item.label)
    item.refresh_from_db()
    assert item.label == "EV-0901" and item.area == ""  # nothing is renumbered
    assert not LabelAlias.objects.filter(label="EV-0901").exists()
    dfv = DocumentFamilyVersion.objects.get(family_id=fam["id"])
    copy = dfv.document_version.evidence_item
    assert copy.label.startswith("CD-") and copy.area == "court_documents" and copy.copied_from == item
    assert CaseEvidence.objects.get(evidence_item=copy, proceeding=p1).placed_in == "court_documents"
    # The copy reuses the text already read from the same file, so it can be split into paragraphs straight away.
    (copied,) = dfv.document_version.extraction_runs.all()
    assert copied.status == "ready" and [b.text for b in copied.blocks.all()] == ["1. Synthetic response."]
    # The evidence list shows the evidence, not the court document.
    labels = [r["label"] for r in api_client.get(f"/api/proceedings/{p1.code}/evidence").json()]
    assert "EV-0901" in labels and copy.label not in labels


@pytest.mark.django_db
def test_a_file_already_used_as_evidence_stays_evidence_and_the_court_document_gets_a_copy(
    api_client, api_user, two_proceedings  # noqa: F811
):
    p1, _p2, pp_a, _b, _c = two_proceedings
    item, version = _make_evidence(api_user, p1, "EV-0902", "Letter used as evidence")
    Anchor.objects.create(version=version, kind=Anchor.Kind.PAGES, page_start=1, page_end=1, quote="x",
                          created_by=api_user)
    fam = _register(api_client, p1, pp_a, item.label)
    item.refresh_from_db()
    assert item.label == "EV-0902" and item.area == ""
    dfv = DocumentFamilyVersion.objects.get(family_id=fam["id"])
    copy = dfv.document_version.evidence_item
    assert copy.label.startswith("CD-") and copy.copied_from == item
    assert dfv.document_version.blob_id == version.blob_id
    assert scope.item_or_404(p1, copy.label) == copy


@pytest.mark.django_db
def test_upgrade_converts_court_files_saved_as_evidence(api_user, two_proceedings):  # noqa: F811
    from .models import DocumentFamily, DocumentType
    from .services import ensure_catalogue

    ensure_catalogue()

    p1, _p2, pp_a, _b, _c = two_proceedings
    item, version = _make_evidence(api_user, p1, "EV-0903", "Old notice")
    dt = DocumentType.objects.get(code="response_civil_claim")
    fam = DocumentFamily.objects.create(proceeding=p1, doc_type=dt, home_class=dt.home_class,
                                        display_label="Old notice", party=pp_a, created_by=api_user)
    DocumentFamilyVersion.objects.create(family=fam, version_number=1, document_version=version, is_current=True,
                                         created_by=api_user)
    done = separate_court_files()
    item.refresh_from_db()
    assert item.label.startswith("CD-")
    assert done == [f"EV-0903 → {item.label}"]
    assert separate_court_files() == []  # nothing left to do
    assert EvidenceItem.objects.filter(label="EV-0903").count() == 0
