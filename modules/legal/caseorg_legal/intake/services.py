"""Build, revise and record the filing of a pleading from the case."""

from __future__ import annotations

import uuid
from datetime import date

from django.db import transaction

from caseorg_core.cases import parties as party_services
from caseorg_core.cases.api import FILE_NUMBER_TAKEN, _file_number_taken
from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.cases.roles import counted, kept_roles, standing
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts import wordfile
from caseorg_core.drafts.models import WorkingDocument
from caseorg_legal.register import services as register_services
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, DocumentType

from . import additional_claims, form1, form2
from .content import gather
from .models import PleadingDraft, PleadingDraftParty
from .response import responding_parties

TITLE = "Notice of Civil Claim"
DRAFT_STATUSES = (DocumentFamilyVersion.Status.DRAFT, DocumentFamilyVersion.Status.PROPOSED)


class IntakeError(ValueError):
    """A step the rules refuse; the message is shown to the user."""


class IntakeConflict(IntakeError):
    def __init__(self, draft: PleadingDraft):
        super().__init__(f"This pleading already has an open {draft_title(draft).lower()} draft.")
        self.draft_id = draft.id


def open_draft(proceeding: Proceeding) -> PleadingDraft | None:
    """The case's Notice of Civil Claim draft that hasn't been filed yet, if any."""
    return PleadingDraft.objects.filter(
        proceeding=proceeding, form=PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM, filed_version__isnull=True
    ).first()


def _lead_plaintiff(proceeding: Proceeding) -> ProceedingParty | None:
    return (
        counted(ProceedingParty.objects.filter(
            proceeding=proceeding, role=ProceedingParty.Role.PLAINTIFF, side=ProceedingParty.Side.OURS))
        .exclude(status=ProceedingParty.Status.REMOVED)
        .order_by("order", "id")
        .first()
    )


def _title(form: str, doc_type_code: str) -> str:
    if form == PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM:
        return TITLE
    return DocumentType.objects.get(code=doc_type_code).name


def draft_title(draft: PleadingDraft) -> str:
    return TITLE if draft.form == PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM else draft.family.doc_type.name


def _build(proceeding: Proceeding, form: str, title: str, answers, parties, recipients) -> wordfile.DocxBuilt:
    if form == PleadingDraft.Form.RESPONSE:
        return form2.build(title, form2.gather_response(proceeding, answers, parties))
    if form in additional_claims.FORMS:
        return additional_claims.build(title, proceeding, form, parties, recipients)
    return form1.build(title, gather(proceeding))


def build_for(draft: PleadingDraft) -> wordfile.DocxBuilt:
    return _build(draft.proceeding, draft.form, draft_title(draft), draft.answers, responding_parties(draft), _recipients(draft))


def _recipients(draft: PleadingDraft) -> list[ProceedingParty]:
    return [link.party for link in draft.party_links.filter(recipient=True).select_related("party__party")]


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
    recipients: list[ProceedingParty] | None = None,
    related_family: DocumentFamily | None = None,
    branch: str = DocumentFamily.Branch.MAIN,
) -> PleadingDraft:
    """A register entry (Proposed, Draft) and its Word working document, built from the case."""
    title = _title(form, doc_type_code)
    built = _build(proceeding, form, title, answers, parties or [], recipients or [])
    related = answers or related_family
    family = register_services.create_family(
        proceeding,
        user,
        {
            "doc_type_code": doc_type_code,
            "display_label": title,
            "party_id": lead.id if lead else None,
            **({"party_ids": [party.id for party in parties]} if parties and form in additional_claims.FORMS else {}),
            "filed_by": DocumentFamily.FiledBy.US,
            "branch": branch,
            "related_family_id": related.id if related else None,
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
    PleadingDraftParty.objects.bulk_create(
        [PleadingDraftParty(draft=draft, party=p) for p in parties or []]
        + [PleadingDraftParty(draft=draft, party=p, recipient=True) for p in recipients or []]
    )
    return draft


def create_draft(proceeding: Proceeding, user) -> PleadingDraft:
    if open_draft(proceeding) is not None:
        raise IntakeError("This case already has a Notice of Civil Claim draft. Rebuild it from the case instead.")
    return start_draft(proceeding, user, lead=_lead_plaintiff(proceeding))


@transaction.atomic
def create_additional_claim(proceeding, user, *, form, filer_ids, recipient_ids, related_family=None):
    proceeding = Proceeding.objects.select_for_update().get(pk=proceeding.pk)
    filers, recipients = additional_claims.select_parties(proceeding, form, filer_ids, recipient_ids)
    if form == PleadingDraft.Form.COUNTERCLAIM:
        filers = additional_claims.counterclaim_filing_roles(proceeding, filers)
    filer_keys = {party.party_id for party in filers}
    recipient_keys = {party.party_id for party in recipients}
    existing = PleadingDraft.objects.filter(proceeding=proceeding, form=form, filed_version__isnull=True)
    for draft in existing.prefetch_related("party_links__party"):
        links = list(draft.party_links.all())
        if (
            {link.party.party_id for link in links if not link.recipient} == filer_keys
            and {link.party.party_id for link in links if link.recipient} == recipient_keys
        ):
            raise IntakeConflict(draft)
    doc_type, branch = additional_claims.FORMS[form]
    return start_draft(
        proceeding,
        user,
        form=form,
        doc_type_code=doc_type,
        parties=filers,
        recipients=recipients,
        related_family=related_family,
        branch=branch,
    )


@transaction.atomic
def rebuild(draft: PleadingDraft, user) -> None:
    """A new revision of the Word draft from the case as it is now. Earlier revisions are kept."""
    draft = PleadingDraft.objects.select_for_update().get(pk=draft.pk)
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
    return counted(ProceedingParty.objects.filter(
        proceeding=proceeding,
        status=ProceedingParty.Status.PROPOSED,
        role__in=[ProceedingParty.Role.PLAINTIFF, ProceedingParty.Role.DEFENDANT],
    )).select_related("party")


def _draft_proposed_parties(draft: PleadingDraft):
    if draft.form == PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM:
        return proposed_parties(draft.proceeding)
    if draft.form in additional_claims.FORMS:
        ids = draft.party_links.values("party_id")
        return draft.proceeding.parties.filter(pk__in=ids, status=ProceedingParty.Status.PROPOSED).select_related("party")
    return []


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

    proposed = {pp.id: pp for pp in _draft_proposed_parties(draft)}
    chosen = [] if draft.form == PleadingDraft.Form.RESPONSE else list(proposed if named_party_ids is None else named_party_ids)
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
    if draft.form in additional_claims.FORMS:
        return additional_claims.gather(draft.proceeding, draft.form, responding_parties(draft), _recipients(draft)).gaps
    return gather(draft.proceeding).gaps


def draft_payload(draft: PleadingDraft) -> dict:
    head = draft.document.head
    filed = draft.filed_version
    gaps = [] if filed else _gaps(draft)
    current = draft.family.versions.filter(is_current=True).first()
    links = list(draft.party_links.select_related("party__party"))
    kept = kept_roles(l.party for l in links)
    parties, recipients = (standing((l.party for l in links if l.recipient == to), kept) for to in (False, True))
    related = draft.family.related_family if draft.form in additional_claims.FORMS else None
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
        "parties": [{"id": pp.id, "name": pp.party.name} for pp in parties],
        "recipients": [{"id": pp.id, "name": pp.party.name} for pp in recipients],
        "related_family": {"id": related.id, "label": related.display_label} if related else None,
        "gaps": [] if filed else gaps,
        # The same lines with where in the case to fix each (see content.Gap).
        "missing": [{"text": str(g), "to": getattr(g, "to", "")} for g in gaps],
        "proposed_parties": [
            {"id": pp.id, "name": pp.party.name, "role_label": pp.get_role_display()}
            for pp in _draft_proposed_parties(draft)
        ]
        if filed is None
        else [],
    }
