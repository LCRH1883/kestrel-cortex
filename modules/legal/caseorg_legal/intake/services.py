"""Path A: draft our Notice of Civil Claim from the case, rebuild it, and record the filing."""

from __future__ import annotations

import uuid
from datetime import date

from django.db import transaction

from caseorg_core.cases import parties as party_services
from caseorg_core.cases.api import FILE_NUMBER_TAKEN, _file_number_taken
from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts import wordfile
from caseorg_core.drafts.models import WorkingDocument
from caseorg_legal.register import services as register_services
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, DocumentType

from . import form1, form2
from .content import gather
from .models import PleadingDraft, PleadingDraftParty
from .response import responding_parties

TITLE = "Notice of Civil Claim"
DRAFT_STATUSES = (DocumentFamilyVersion.Status.DRAFT, DocumentFamilyVersion.Status.PROPOSED)


class IntakeError(ValueError):
    """A step the rules refuse; the message is shown to the user."""


def open_draft(proceeding: Proceeding) -> PleadingDraft | None:
    """The case's Notice of Civil Claim draft that hasn't been filed yet, if any."""
    return PleadingDraft.objects.filter(
        proceeding=proceeding, form=PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM, filed_version__isnull=True
    ).first()


def _lead_plaintiff(proceeding: Proceeding) -> ProceedingParty | None:
    return (
        ProceedingParty.objects.filter(proceeding=proceeding, role=ProceedingParty.Role.PLAINTIFF, side=ProceedingParty.Side.OURS)
        .exclude(status=ProceedingParty.Status.REMOVED)
        .order_by("order", "id")
        .first()
    )


def _title(form: str, doc_type_code: str) -> str:
    if form == PleadingDraft.Form.RESPONSE:
        dt = DocumentType.objects.filter(code=doc_type_code).first()
        return dt.name if dt else "Response"
    return TITLE


def draft_title(draft: PleadingDraft) -> str:
    return _title(draft.form, draft.family.doc_type.code)


def _build(proceeding: Proceeding, form: str, title: str, answers=None, parties=None) -> wordfile.DocxBuilt:
    if form == PleadingDraft.Form.RESPONSE:
        return form2.build(title, form2.gather_response(proceeding, answers, parties))
    return form1.build(title, gather(proceeding))


def build_for(draft: PleadingDraft) -> wordfile.DocxBuilt:
    return _build(draft.proceeding, draft.form, draft_title(draft), draft.answers, responding_parties(draft))


@transaction.atomic
def start_draft(
    proceeding: Proceeding,
    user,
    *,
    form: str = PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM,
    doc_type_code: str = "nocc",
    lead: ProceedingParty | None = None,
    answers: DocumentFamily | None = None,
    parties: list[ProceedingParty] | None = None,
) -> PleadingDraft:
    """A register entry (Proposed, Draft) and its Word working document, built from the case."""
    title = _title(form, doc_type_code)
    built = _build(proceeding, form, title, answers, parties or [])
    family = register_services.create_family(
        proceeding,
        user,
        {
            "doc_type_code": doc_type_code,
            "display_label": title,
            "party_id": lead.id if lead else None,
            "filed_by": DocumentFamily.FiledBy.US,
            "related_family_id": answers.id if answers else None,
            "role": DocumentFamilyVersion.Role.PROPOSED,
            "status": DocumentFamilyVersion.Status.DRAFT,
            "is_paper_only": False,
            "summary": "Draft built from the case",
        },
    )
    document = draft_services.create_document(
        proceeding=proceeding,
        user=user,
        title=f"{title} (draft)",
        content=built.text,
        origin=WorkingDocument.Origin.BUILT,
        document_format=WorkingDocument.Format.DOCX,
        data=built.data,
        kind=WorkingDocument.Kind.DRAFT,
    )
    draft = PleadingDraft.objects.create(
        proceeding=proceeding, form=form, family=family, document=document, answers=answers, created_by=user
    )
    PleadingDraftParty.objects.bulk_create([PleadingDraftParty(draft=draft, party=p) for p in parties or []])
    return draft


def create_draft(proceeding: Proceeding, user) -> PleadingDraft:
    if open_draft(proceeding) is not None:
        raise IntakeError("This case already has a Notice of Civil Claim draft. Rebuild it from the case instead.")
    return start_draft(proceeding, user, lead=_lead_plaintiff(proceeding))


def rebuild(draft: PleadingDraft, user) -> None:
    """A new revision of the Word draft from the case as it is now. Earlier revisions are kept."""
    if draft.filed_version_id:
        raise IntakeError("This pleading has been filed; the draft is kept as it was.")
    built = build_for(draft)
    wordfile.validate(built.data)
    head = draft.document.head
    draft_services.save_docx(
        document_id=draft.document_id,
        user=user,
        data=built.data,
        parent_number=head.number if head else 0,
        idempotency_key=f"rebuild-{uuid.uuid4().hex}",
    )


def proposed_parties(proceeding: Proceeding):
    return ProceedingParty.objects.filter(
        proceeding=proceeding,
        status=ProceedingParty.Status.PROPOSED,
        role__in=[ProceedingParty.Role.PLAINTIFF, ProceedingParty.Role.DEFENDANT],
    ).select_related("party")


@transaction.atomic
def record_filing(
    draft: PleadingDraft,
    user,
    *,
    file_number: str,
    filed_on: date,
    registry: str = "",
    evidence_label: str = "",
    evidence_version: int | None = None,
    named_party_ids: list[int] | None = None,
) -> DocumentFamilyVersion:
    """Record the registry-stamped copy: fill the case's file number, supersede the draft, name the parties."""
    proceeding = Proceeding.objects.select_for_update().get(pk=draft.proceeding_id)
    draft = PleadingDraft.objects.select_for_update().get(pk=draft.pk)
    if draft.filed_version_id:
        raise IntakeError("This pleading's filing is already recorded.")
    if filed_on > date.today():
        raise IntakeError("The filed date can't be in the future.")
    file_number = file_number.strip()
    if not file_number:
        raise IntakeError("Enter the court file number from the stamped copy.")
    if proceeding.court_file_number and proceeding.court_file_number != file_number:
        raise IntakeError(
            f"This case already has court file number {proceeding.court_file_number}. Check the stamped copy."
        )

    # Only our own claim names its proposed parties; a response leaves them as they are.
    names_parties = draft.form == PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM
    proposed = {pp.id: pp for pp in proposed_parties(proceeding)} if names_parties else {}
    chosen = [] if not names_parties else (list(proposed) if named_party_ids is None else named_party_ids)
    if any(pid not in proposed for pid in chosen):
        raise IntakeError("Only parties still marked Proposed can be named by the filing.")

    changed = []
    if not proceeding.court:
        proceeding.court = "Supreme Court of British Columbia"
        changed.append("court")
    if not proceeding.court_file_number:
        if _file_number_taken(proceeding.court, file_number, exclude_pk=proceeding.pk):
            raise IntakeError(FILE_NUMBER_TAKEN)
        proceeding.court_file_number = file_number
        changed.append("court_file_number")
    if registry.strip() and not proceeding.registry:
        proceeding.registry = registry.strip()
        changed.append("registry")
    if changed:
        proceeding.save(update_fields=changed)

    family: DocumentFamily = draft.family
    try:
        version = register_services.add_family_version(
            proceeding,
            family.id,
            user,
            {
                "role": DocumentFamilyVersion.Role.STAMPED_COPY,
                "evidence_label": evidence_label,
                "evidence_version": evidence_version,
                "meaningful_date": filed_on.isoformat(),
                "date_kind": DocumentFamilyVersion.DateKind.FILED,
                "make_current": True,
                "summary": "Registry-stamped copy",
            },
        )
    except ValueError as exc:
        raise IntakeError(str(exc)) from None
    family.versions.exclude(pk=version.pk).filter(status__in=DRAFT_STATUSES + (DocumentFamilyVersion.Status.HISTORICAL,)).update(
        status=DocumentFamilyVersion.Status.SUPERSEDED, is_current=False
    )

    for pid in chosen:
        pp = proposed[pid]
        pp.status = ProceedingParty.Status.NAMED
        pp.save(update_fields=["status"])
    party_services.refresh_title(proceeding)

    draft.filed_version = version
    draft.save(update_fields=["filed_version"])
    return version


def _gaps(draft: PleadingDraft) -> list[str]:
    if draft.form == PleadingDraft.Form.RESPONSE:
        return form2.gather_response(draft.proceeding, draft.answers, responding_parties(draft)).gaps
    return gather(draft.proceeding).gaps


def draft_payload(draft: PleadingDraft) -> dict:
    head = draft.document.head
    filed = draft.filed_version
    gaps = [] if filed else _gaps(draft)
    current = draft.family.versions.filter(is_current=True).first()
    return {
        "id": draft.id,
        "form": draft.form,
        "form_label": draft.get_form_display(),
        "title": draft_title(draft),
        "family_id": draft.family_id,
        "family_label": draft.family.display_label,
        "register_status": current.get_status_display() if current else "",
        "document_id": draft.document_id,
        "revision": head.number if head else None,
        "updated_at": draft.document.updated_at,
        "filed": None
        if filed is None
        else {
            "version_id": filed.id,
            "filed_on": filed.meaningful_date,
            "file_number": draft.proceeding.court_file_number,
            "has_copy": filed.document_version_id is not None,
        },
        "answers": {"family_id": draft.answers_id, "label": draft.answers.display_label} if draft.answers_id else None,
        "parties": [{"id": l.party_id, "name": l.party.party.name} for l in draft.party_links.select_related("party__party")],
        "gaps": [] if filed else gaps,
        # The same lines with where in the case to fix each (see content.Gap).
        "missing": [{"text": str(g), "to": getattr(g, "to", "")} for g in gaps],
        "proposed_parties": [
            {"id": pp.id, "name": pp.party.name, "role_label": pp.get_role_display()}
            for pp in proposed_parties(draft.proceeding)
        ]
        if filed is None and draft.form == PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM
        else [],
    }
