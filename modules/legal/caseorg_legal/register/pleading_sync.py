"""Bringing pleadings recorded before the register into it."""

from __future__ import annotations

from django.db import transaction
from django.db.models import Exists, OuterRef

from caseorg_core.cases.models import ClaimParagraph, PleadingVersion, Proceeding

from .models import (
    DeletedPleading, DocumentFamily, DocumentFamilyVersion, DocumentType, ParagraphAnchor, ParagraphClaimLink,
    ProceduralEvent,
)
from .document_types import ensure_catalogue

PLEADING_DOC_TYPE_MAP: dict[str, str] = {
    PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM: "nocc",
    PleadingVersion.DocType.RESPONSE_TO_CIVIL_CLAIM: "response_civil_claim",
    PleadingVersion.DocType.COUNTERCLAIM: "counterclaim",
    PleadingVersion.DocType.RESPONSE_TO_COUNTERCLAIM: "response_counterclaim",
    PleadingVersion.DocType.REPLY: "reply_pleading",
    PleadingVersion.DocType.PETITION: "petition",
    PleadingVersion.DocType.RESPONSE_TO_PETITION: "response_petition",
}


@transaction.atomic
def sync_existing_pleadings(proceeding: Proceeding, actor) -> int:
    """Non-destructively mirror existing PleadingVersion chains into DocumentFamily / DocumentFamilyVersion.

    Preserves exact filed_on dates where recorded; marks undated items as
    date_kind=UNKNOWN and history_unknown=True without inventing court dates.
    """
    linked = DocumentFamilyVersion.objects.filter(family__proceeding=proceeding)
    pending = PleadingVersion.objects.filter(proceeding=proceeding).filter(
        ~Exists(linked.filter(pleading_version_id=OuterRef("pk"))),
        ~Exists(DeletedPleading.objects.filter(pleading_version_id=OuterRef("pk"))),
    )
    if not pending.exists():
        return 0

    # Register and timeline can open together. Recheck after locking so only one mirrors a chain.
    Proceeding.objects.select_for_update().only("pk").get(pk=proceeding.pk)
    pleadings = list(
        pending.select_related("author__party", "superseded_by")
        .prefetch_related("paragraphs")
        .order_by("id")
    )
    if not pleadings:
        return 0

    ensure_catalogue()
    created_count = 0
    by_id = {pv.id: pv for pv in pleadings}
    parents = {pv.supersedes_id for pv in pleadings if pv.supersedes_id} - by_id.keys()
    version_by_pv = {
        dfv.pleading_version_id: dfv
        for dfv in linked.filter(pleading_version_id__in=parents).select_related("family")
    }

    # Process parents before children
    ordered: list[PleadingVersion] = []
    visited: set[int] = set()

    def visit(pv: PleadingVersion):
        if pv.id in visited:
            return
        visited.add(pv.id)
        if pv.supersedes_id and pv.supersedes_id in by_id:
            visit(by_id[pv.supersedes_id])
        ordered.append(pv)

    for pv in pleadings:
        visit(pv)

    for pv in ordered:
        # A missing (including deliberately deleted) parent starts a new family at this version.
        parent_dfv = version_by_pv.get(pv.supersedes_id) if pv.supersedes_id else None
        if parent_dfv:
            family = parent_dfv.family
            next_num = (family.versions.order_by("-version_number").values_list("version_number", flat=True).first() or 0) + 1
        else:
            type_code = PLEADING_DOC_TYPE_MAP.get(pv.doc_type, "nocc")
            dt = DocumentType.objects.filter(code=type_code).first() or DocumentType.objects.get(code="other_unclassified")
            branch = DocumentFamily.Branch.MAIN
            if pv.doc_type in (PleadingVersion.DocType.COUNTERCLAIM, PleadingVersion.DocType.RESPONSE_TO_COUNTERCLAIM):
                branch = DocumentFamily.Branch.COUNTERCLAIM
            elif pv.doc_type in (PleadingVersion.DocType.PETITION, PleadingVersion.DocType.RESPONSE_TO_PETITION):
                branch = DocumentFamily.Branch.PETITION
            family = DocumentFamily.objects.create(
                proceeding=proceeding,
                doc_type=dt,
                home_class=dt.home_class,
                display_label=pv.title,
                official_title=pv.title,
                party=pv.author,
                branch=branch,
                pleading_version=pv,
                is_paper_only=True,
                created_by=actor,
            )
            next_num = 1
            created_count += 1

        is_curr = pv.is_current
        if is_curr and parent_dfv:
            family.versions.filter(is_current=True).update(
                is_current=False, status=DocumentFamilyVersion.Status.SUPERSEDED
            )
            family.display_label = pv.title
            family.save(update_fields=["display_label", "updated_at"])

        role = DocumentFamilyVersion.Role.AMENDED if parent_dfv else DocumentFamilyVersion.Role.PRIMARY_TEXT
        status = (
            DocumentFamilyVersion.Status.DRAFT
            if pv.status == PleadingVersion.Status.DRAFT
            else (DocumentFamilyVersion.Status.ACTIVE if is_curr else DocumentFamilyVersion.Status.SUPERSEDED)
        )
        dfv = DocumentFamilyVersion.objects.create(
            family=family,
            version_number=next_num,
            role=role,
            predecessor=parent_dfv,
            pleading_version=pv,
            meaningful_date=pv.filed_on,
            date_kind=DocumentFamilyVersion.DateKind.FILED if pv.filed_on else DocumentFamilyVersion.DateKind.UNKNOWN,
            status=status,
            is_current=is_curr,
            history_unknown=pv.filed_on is None,
            summary=pv.title,
            title=pv.title[:300],
            created_by=actor,
        )
        version_by_pv[pv.id] = dfv

        if pv.filed_on and pv.status == PleadingVersion.Status.FILED:
            ProceduralEvent.objects.create(
                proceeding=proceeding,
                family=family,
                family_version=dfv,
                event_kind=ProceduralEvent.Kind.FILED,
                actor=pv.author,
                actor_label=pv.author.party.display_name,
                event_date=pv.filed_on,
                certainty=ProceduralEvent.Certainty.CONFIRMED,
                title=f"Filed {pv.title}",
                recorded_by=actor,
            )

        # Mirror paragraphs and claim links so the pleading worksheet works immediately.
        para_map: dict[int, ParagraphAnchor] = {}
        for pp in pv.paragraphs.all():
            pa = ParagraphAnchor.objects.create(
                family_version=dfv,
                pleading_paragraph=pp,
                part=pp.part,
                label=pp.label,
                order=pp.order,
                text=pp.text,
                created_by=actor,
            )
            para_map[pp.id] = pa
        for cl in ClaimParagraph.objects.filter(paragraph_id__in=para_map.keys()).select_related("claim"):
            ParagraphClaimLink.objects.get_or_create(
                paragraph=para_map[cl.paragraph_id],
                claim=cl.claim,
                defaults={"role": ParagraphClaimLink.Role.MATERIAL_FACT, "created_by": actor},
            )

    return created_count
