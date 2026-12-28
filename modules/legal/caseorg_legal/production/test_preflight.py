"""Preflight: each blocker and warning on its own, one plain sentence each (synthetic data)."""

import pytest
from django.utils import timezone

from caseorg_core.documents.models import DocumentVersion, FamilyLink, UseGrant
from caseorg_core.extraction.models import ExtractionRun, Rendition
from caseorg_core.review.models import ItemTag, PrivilegeAssessment, Restriction, Tag

from . import preflight, services
from .models import Format, ProductionEntry

pytestmark = pytest.mark.django_db


def _edition(world, *versions, fmt=Format.PDF):
    production = services.create_production(world.case, title="First production", user=world.user)
    edition = production.editions.get()
    for v in versions:
        ProductionEntry.objects.create(edition=edition, order=edition.entries.count() + 1, item=v.evidence_item,
                                       version=v, format=fmt)
    return edition


def _codes(problems, label=None):
    return [p["code"] for p in problems if label is None or p["label"] == label]


def _assess(world, item, state, version=None):
    PrivilegeAssessment.objects.create(item=item, version=version, proceeding=world.case, state=state,
                                       grounds=["solicitor_client"], reviewer=world.user, reviewed_at=timezone.now())


def test_a_clean_item_passes_with_nothing_to_say(world):
    _, v = world.item()
    result = preflight.run(_edition(world, v))
    assert result["blockers"] == [] and result["warnings"] == [] and result["can_freeze"]


def test_an_empty_edition_cannot_be_frozen(world):
    result = preflight.run(_edition(world))
    assert _codes(result["blockers"]) == ["empty"] and not result["can_freeze"]


@pytest.mark.parametrize("state,code,words", [
    (PrivilegeAssessment.State.ASSERTED, "privilege_asserted", "is marked privileged"),
    (PrivilegeAssessment.State.POTENTIAL, "privilege_potential", "possibly privileged"),
    (PrivilegeAssessment.State.DISPUTED, "privilege_disputed", "disputed privilege"),
])
def test_privilege_blocks(world, state, code, words):
    item, v = world.item()
    _assess(world, item, state)
    (problem,) = preflight.run(_edition(world, v))["blockers"]
    assert problem["code"] == code and words in problem["message"] and problem["message"].startswith(item.label)


def test_privilege_on_the_chosen_version_only_blocks_that_version(world):
    item, v1 = world.item()
    v2 = world.version(item, "second copy")
    _assess(world, item, PrivilegeAssessment.State.ASSERTED, version=v2)
    assert preflight.run(_edition(world, v1))["blockers"] == []
    assert _codes(preflight.run(_edition(world, v2))["blockers"]) == ["privilege_asserted"]


@pytest.mark.parametrize("audience", [Restriction.Audience.ALL, Restriction.Audience.SHARED])
def test_an_active_restriction_blocks(world, audience):
    item, v = world.item()
    r = Restriction.objects.create(item=item, category=Restriction.Category.DISCOVERY_USE, audience=audience,
                                   created_by=world.user)
    r.proceedings.add(world.case)
    (problem,) = preflight.run(_edition(world, v))["blockers"]
    assert problem["code"] == "restricted"
    assert "use restriction (discovery-use restricted)" in problem["message"]


def test_a_restriction_for_another_case_or_lifted_does_not_block(world):
    item, v = world.item()
    r = Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, created_by=world.user)
    r.proceedings.add(world.other)
    Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, created_by=world.user, active=False)
    assert preflight.run(_edition(world, v))["blockers"] == []


def test_no_approved_shareable_use_blocks(world):
    _, v = world.item(audience=UseGrant.Audience.PRIVATE)
    (problem,) = preflight.run(_edition(world, v))["blockers"]
    assert problem["code"] == "not_shareable" and "not cleared for sharing" in problem["message"]


def _email_with_attachment(world):
    email, email_v = world.item(title="Synthetic email", kind=DocumentVersion.Kind.EMAIL)
    att, att_v = world.item(title="Synthetic attachment")
    FamilyLink.objects.create(parent_version=email_v, child_item=att, child_version=att_v,
                              child_acquisition=att.acquisitions.get(), role=FamilyLink.Role.ATTACHMENT, locator="1.2")
    return email, email_v, att, att_v


def test_a_privileged_attachment_does_not_hold_its_email(world):
    email, email_v, att, att_v = _email_with_attachment(world)
    _assess(world, att, PrivilegeAssessment.State.ASSERTED)
    result = preflight.run(_edition(world, email_v, att_v, fmt=Format.NATIVE))
    assert _codes(result["blockers"], email.label) == []
    assert _codes(result["blockers"], att.label) == ["privilege_asserted"]


def test_a_privileged_email_does_not_hold_its_attachment(world):
    email, email_v, att, att_v = _email_with_attachment(world)
    _assess(world, email, PrivilegeAssessment.State.ASSERTED)
    result = preflight.run(_edition(world, email_v, att_v, fmt=Format.NATIVE))
    assert _codes(result["blockers"], email.label) == ["privilege_asserted"]
    assert _codes(result["blockers"], att.label) == []


def test_an_item_in_the_trash_blocks(world):
    item, v = world.item()
    item.trashed_at = timezone.now()
    item.save(update_fields=["trashed_at"])
    (problem,) = preflight.run(_edition(world, v))["blockers"]
    assert problem["code"] == "trashed" and "in the Trash" in problem["message"]


@pytest.mark.parametrize("area,label,words", [
    ("court_documents", "CD-0901", "court documents, not evidence"),
    ("correspondence", "COR-0901", "correspondence, not evidence"),
])
def test_court_documents_and_correspondence_must_be_marked_as_evidence_first(world, area, label, words):
    _, v = world.item(label, area=area)
    (problem,) = preflight.run(_edition(world, v))["blockers"]
    assert problem["code"] == "not_evidence"
    assert words in problem["message"] and "Mark as evidence first" in problem["message"]


def test_a_version_this_case_may_not_use_blocks(world):
    item, _ = world.item()
    hidden = world.version(item, "copy from elsewhere", grant=False)
    (problem,) = preflight.run(_edition(world, hidden))["blockers"]
    assert problem["code"] == "not_available" and "not available in this case" in problem["message"]


def test_another_cases_item_is_not_available(world):
    _, v = world.item(case=world.other)
    assert _codes(preflight.run(_edition(world, v))["blockers"]) == ["not_available"]


def test_a_missing_file_blocks(world):
    _, v = world.item()
    v.blob.path.unlink()
    (problem,) = preflight.run(_edition(world, v))["blockers"]
    assert problem["code"] == "file_damaged" and "missing or damaged" in problem["message"]


def test_a_file_whose_bytes_changed_blocks(world):
    _, v = world.item()
    path = v.blob.path
    path.chmod(0o644)
    path.write_bytes(b"tampered synthetic bytes")
    assert _codes(preflight.run(_edition(world, v))["blockers"]) == ["file_damaged"]


def _tag_needs_redaction(world, item, name="needs REDACTION", proceeding=None):
    tag, _ = Tag.objects.get_or_create(name=name)
    ItemTag.objects.create(item=item, tag=tag, proceeding=proceeding, added_by=world.user)


def test_needs_redaction_blocks_until_the_pinned_version_is_a_confirmed_redaction(world):
    item, v1 = world.item()
    _tag_needs_redaction(world, item, proceeding=world.case)
    (problem,) = preflight.run(_edition(world, v1))["blockers"]
    assert problem["code"] == "needs_redaction" and "Needs redaction" in problem["message"]
    redacted = world.version(item, "redacted copy")
    services.confirm_redaction(redacted, world.user, "Checked every page")
    assert preflight.run(_edition(world, redacted))["blockers"] == []
    # The original is still blocked, and so is a later version without its own confirmation.
    assert _codes(preflight.run(_edition(world, v1))["blockers"]) == ["needs_redaction"]
    later = world.version(item, "later copy")
    assert _codes(preflight.run(_edition(world, later))["blockers"]) == ["needs_redaction"]


def test_a_redaction_tag_in_another_case_does_not_block_here(world):
    item, v = world.item()
    _tag_needs_redaction(world, item, proceeding=world.other)
    assert preflight.run(_edition(world, v))["blockers"] == []


@pytest.mark.parametrize("status,code", [
    (None, "text_not_read"),
    (ExtractionRun.Status.PENDING, "text_pending"),
    (ExtractionRun.Status.FAILED, "text_failed"),
    (ExtractionRun.Status.NEEDS_REVIEW, "text_needs_review"),
    (ExtractionRun.Status.UNSUPPORTED, "text_unsupported"),
])
def test_text_not_ready_is_a_warning_only(world, status, code):
    _, v = world.item(run=status)
    result = preflight.run(_edition(world, v))
    assert result["blockers"] == [] and _codes(result["warnings"]) == [code] and result["can_freeze"]


def test_ocr_pages_are_a_warning(world):
    _, v = world.item(ocr_pages=[3, 1])
    (warning,) = preflight.run(_edition(world, v))["warnings"]
    assert warning["code"] == "ocr_pages" and "Pages 1, 3 of" in warning["message"]


def test_pdf_chosen_without_a_pdf_copy_blocks_the_freeze_and_offers_to_make_it(world):
    _, v = world.item(kind=DocumentVersion.Kind.DOCX)
    result = preflight.run(_edition(world, v))
    (problem,) = result["blockers"]
    assert problem["code"] == "pdf_missing" and problem["actions"] == ["make_pdf", "use_original"]
    assert "Make the PDF copy" in problem["message"] and not result["can_freeze"]
    assert preflight.run(_edition(world, v, fmt=Format.NATIVE))["blockers"] == []
    Rendition.objects.create(source_version=v, blob=world.blob("fixed copy"), kind=Rendition.Kind.FIXED_PDF,
                             pipeline_version="synthetic")
    assert preflight.run(_edition(world, v))["blockers"] == []


def test_pdf_being_made_and_kinds_without_a_pdf_copy_say_so(world):
    _, pending = world.item(kind=DocumentVersion.Kind.DOCX, run=ExtractionRun.Status.PENDING)
    (problem,) = preflight.run(_edition(world, pending))["blockers"]
    assert problem["code"] == "pdf_pending" and problem["actions"] == ["use_original"]
    _, sheet = world.item(kind=DocumentVersion.Kind.XLSX)
    (problem,) = preflight.run(_edition(world, sheet))["blockers"]
    assert problem["code"] == "pdf_missing" and problem["actions"] == ["use_original"]
    assert "can't make a PDF copy of this kind of file" in problem["message"]


def test_every_problem_is_one_sentence_with_a_label(world):
    item, v = world.item(audience=UseGrant.Audience.PRIVATE, run=ExtractionRun.Status.FAILED)
    result = preflight.run(_edition(world, v))
    for p in result["blockers"] + result["warnings"]:
        assert p["label"] == item.label and p["entry_id"] and p["message"].endswith(".")
