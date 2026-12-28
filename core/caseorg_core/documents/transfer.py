"""Send (copy or move) evidence from one case into another case's isolated vault.

Evidence items and blobs are strictly per-case: sending an item to another case copies its verified
bytes into the target case's vault (``cases/<target.storage_key>/blobs/...``), creates an independent
``EvidenceItem`` numbered in the target case's series, reuses extracted text & reading copies, carries
privilege and active restrictions so protected material never loses its safeguards, and records a
non-blocking provenance snapshot on the copy so erasing the source case is never blocked.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.models import ExtractionRun, Rendition
from caseorg_core.extraction.reuse import copy_text

from . import numbering, scope, shared_items, vault
from .models import (
    Acquisition,
    CaseEvidence,
    DocumentVersion,
    EvidenceItem,
    FamilyLink,
    UseGrant,
    UseGrantChange,
)
from .safeguards import carry_safeguards


class TransferError(ValueError):
    pass


@dataclass
class CopiedItem:
    source: EvidenceItem
    target: EvidenceItem
    versions: list[tuple[DocumentVersion, DocumentVersion]]
    acquisitions: list[tuple[Acquisition, Acquisition]]
    warnings: list[str]


def _warnings_for(
    source_proceeding: Proceeding,
    target_proceeding: Proceeding,
    item: EvidenceItem,
    acquisitions: list[Acquisition],
) -> list[str]:
    from caseorg_core.review import services

    notes: list[str] = []
    for acq in acquisitions:
        for w in services.assign_warnings(acq, target_proceeding):
            if w not in notes:
                notes.append(w)
        if acq.origin_proceeding_id is None and source_proceeding.pk != target_proceeding.pk:
            # No external origin recorded — check conditions only (already in assign_warnings).
            pass
    return notes


def _already_there(source_proceeding: Proceeding, item: EvidenceItem, target_proceeding: Proceeding) -> str | None:
    """The label of ``item`` in the target case when that case already sees its newest file, as the same kind of item."""
    for match in shared_items.in_case(source_proceeding, item, target_proceeding):
        if match.has_newest and match.item.area == item.area:
            return match.item.label
    return None


@transaction.atomic
def copy_item_to_case(
    *,
    source_proceeding: Proceeding | None,
    target_proceeding: Proceeding,
    item: EvidenceItem,
    user,
    basis: str = "",
    purpose: str | None = None,
    audience: str | None = None,
    source_acquisitions: list[Acquisition] | None = None,
    record_audit: bool = True,
    seen_in: Proceeding | None = None,
    label: str | None = None,
) -> CopiedItem:
    """Create an independent copy of ``item`` inside ``target_proceeding`` with its own vault blobs.

    Only what ``seen_in`` (default: the source case) is permitted to see is copied, with that case's permissions.
    ``label`` keeps a given label instead of taking the target case's next number; the caller checks it is free.
    """
    from caseorg_core.extraction.jobs import queue_extraction
    from caseorg_core.review.models import InboxEntry

    if target_proceeding.trashed_at is not None:
        raise TransferError("Cannot send evidence to a trashed case.")
    if source_proceeding is not None and source_proceeding.pk == target_proceeding.pk:
        raise TransferError(f"{item.label} is already in {target_proceeding.code}.")

    if seen_in is None:
        seen_in = source_proceeding

    if source_acquisitions is not None:
        acqs = list(source_acquisitions)
    elif source_proceeding is not None:
        acqs = list(
            scope.visible_acquisitions(seen_in)
            .filter(evidence_item=item)
            .select_related("blob", "origin_proceeding")
            .order_by("created_at", "pk")
        )
    else:
        acqs = list(item.acquisitions.select_related("blob", "origin_proceeding").order_by("created_at", "pk"))

    if source_proceeding is not None:
        versions = list(
            scope.visible_versions(seen_in, item)
            .select_related("blob")
            .order_by("number")
        )
    else:
        versions = list(item.versions.select_related("blob").order_by("number"))

    if not acqs and not versions:
        raise TransferError(f"{item.label} has no visible copy to send.")

    area = item.area if numbering.is_numbered(item.area) else ""
    latest_v = versions[-1] if versions else None
    new_item = EvidenceItem.objects.create(
        proceeding=target_proceeding,
        label=label or numbering.next_label(area, proceeding=target_proceeding),
        title=item.title[:300],
        is_synthetic=item.is_synthetic,
        area=area,
        document_date=item.document_date,
        created_by=user,
        origin_proceeding=source_proceeding if source_proceeding is not None else item.origin_proceeding,
        origin_case_code=source_proceeding.code if source_proceeding is not None else item.origin_case_code,
        origin_case_label=(
            source_proceeding.display_label[:200] if source_proceeding is not None else item.origin_case_label
        ),
        origin_item_label=item.label if source_proceeding is not None else item.origin_item_label,
        origin_version=latest_v.number if latest_v is not None else None,
        origin_sha256=latest_v.blob.sha256 if latest_v is not None else "",
    )

    now = timezone.now()
    blob_map: dict[int, object] = {}
    for v in versions:
        if v.blob_id not in blob_map:
            dst_blob, _ = vault.copy_blob_to_case(v.blob, target_proceeding)
            blob_map[v.blob_id] = dst_blob
    for acq in acqs:
        if acq.blob_id and acq.blob_id not in blob_map:
            dst_blob, _ = vault.copy_blob_to_case(acq.blob, target_proceeding)
            blob_map[acq.blob_id] = dst_blob

    parent = None
    version_pairs: list[tuple[DocumentVersion, DocumentVersion]] = []
    for idx, src_v in enumerate(versions, start=1):
        parent = DocumentVersion.objects.create(
            evidence_item=new_item,
            number=idx,
            blob=blob_map[src_v.blob_id],
            parent=parent,
            original_name=src_v.original_name,
            kind=src_v.kind,
            created_by=user,
        )
        version_pairs.append((src_v, parent))

    default_basis = basis or (
        f"Copy sent from {source_proceeding.display_label} ({item.label})"
        if source_proceeding is not None
        else "Assigned from the Evidence Inbox"
    )
    acq_pairs: list[tuple[Acquisition, Acquisition]] = []
    for src_acq in acqs:
        dst_acq = Acquisition.objects.create(
            evidence_item=new_item,
            blob=blob_map[src_acq.blob_id] if src_acq.blob_id else None,
            original_filename=src_acq.original_filename,
            method=src_acq.method,
            received_from=src_acq.received_from,
            received_on=src_acq.received_on,
            origin_proceeding=src_acq.origin_proceeding or source_proceeding,
            conditions=src_acq.conditions,
            request_id=f"xfer-{uuid.uuid4().hex}",
            created_by=user,
        )
        acq_pairs.append((src_acq, dst_acq))

        src_grants = (
            list(
                scope.approved_grants(seen_in)
                .filter(acquisition=src_acq)
                .order_by("id")
            )
            if source_proceeding is not None
            else []
        )
        grant_specs = (
            [(g.purpose, g.audience) for g in src_grants]
            if src_grants
            else [(purpose or UseGrant.Purpose.LITIGATION, audience or UseGrant.Audience.PRIVATE)]
        )
        for g_purpose, g_audience in dict.fromkeys(grant_specs):
            grant = UseGrant.objects.create(
                acquisition=dst_acq,
                proceeding=target_proceeding,
                status=UseGrant.Status.APPROVED,
                purpose=g_purpose,
                audience=g_audience,
                basis=default_basis,
                reviewed_at=now,
                reviewed_by=user,
            )
            UseGrantChange.objects.create(
                grant=grant,
                from_status="",
                to_status=UseGrant.Status.APPROVED,
                reason=default_basis,
                changed_by=user,
                changed_at=now,
            )
        InboxEntry.objects.create(
            acquisition=dst_acq,
            intake_status=InboxEntry.Status.CLASSIFIED,
            updated_by=user,
        )

    placed_in = area
    if source_proceeding is not None:
        src_ce = CaseEvidence.objects.filter(proceeding=seen_in, evidence_item=item).first()
        if src_ce is not None:
            placed_in = src_ce.placed_in
    CaseEvidence.objects.update_or_create(
        proceeding=target_proceeding,
        evidence_item=new_item,
        defaults={"placed_in": placed_in},
    )

    # Clone Correspondence / EmailMessage / participants / MIME tree if present.
    has_corr = _copy_correspondence(item, new_item, version_pairs)

    # Carry extracted text + reading copy rendition; otherwise clone ChatSource (if chat) & queue fresh extraction.
    from caseorg_core.chats.models import ChatSource

    for src_v, dst_v in version_pairs:
        src_chat = ChatSource.objects.filter(version=src_v).first()
        if src_chat is not None:
            ChatSource.objects.create(
                version=dst_v,
                platform=src_chat.platform,
                title=src_chat.title,
                profile_key=src_chat.profile_key,
                timezone=src_chat.timezone,
                timezone_confirmed=src_chat.timezone_confirmed,
                date_order=src_chat.date_order,
                self_name=src_chat.self_name,
                member_name=src_chat.member_name,
                status=ChatSource.Status.PENDING,
                created_by=user,
            )
        if not copy_text(src_v, dst_v, allow_mail=has_corr):
            queue_extraction(dst_v)

    # Carry privilege holds and active restrictions so copied evidence never loses safeguards.
    if source_proceeding is not None:
        carry_safeguards(
            item,
            new_item,
            source_proceeding=source_proceeding,
            target_proceeding=target_proceeding,
            user=user,
            also=seen_in if seen_in.pk != source_proceeding.pk else None,
        )

    warnings = (
        _warnings_for(source_proceeding, target_proceeding, item, acqs)
        if source_proceeding is not None
        else []
    )

    if record_audit and source_proceeding is not None:
        audit.record(
            user,
            actions.EVIDENCE_SENT_TO_CASE,
            target=item,
            proceeding=source_proceeding,
            detail={
                "to_case": target_proceeding.code,
                "to_label": new_item.label,
                "sha256": new_item.origin_sha256,
            },
        )
        audit.record(
            user,
            actions.EVIDENCE_RECEIVED_FROM_CASE,
            target=new_item,
            proceeding=target_proceeding,
            detail={
                "from_case": source_proceeding.code,
                "from_label": item.label,
                "sha256": new_item.origin_sha256,
            },
        )

    return CopiedItem(
        source=item,
        target=new_item,
        versions=version_pairs,
        acquisitions=acq_pairs,
        warnings=warnings,
    )


def _copy_correspondence(
    src_item: EvidenceItem,
    dst_item: EvidenceItem,
    version_pairs: list[tuple[DocumentVersion, DocumentVersion]],
) -> bool:
    """Clone Correspondence, EmailMessage, participants, and MIME tree onto ``dst_item``."""
    from caseorg_core.correspondence.models import (
        Correspondence,
        CorrespondenceParticipant,
        EmailMessage,
        MimePart,
    )
    from caseorg_core.correspondence.services import threading as mail_threading

    src_corr = Correspondence.objects.filter(evidence_item=src_item).first()
    if src_corr is None:
        return False
    dst_corr = Correspondence.objects.create(
        evidence_item=dst_item,
        type=src_corr.type,
        subject=src_corr.subject,
        sent_at=src_corr.sent_at,
        sent_at_reported=src_corr.sent_at_reported,
        sent_at_raw=src_corr.sent_at_raw,
        date_precision=src_corr.date_precision,
        tz_offset_minutes=src_corr.tz_offset_minutes,
        received_at=src_corr.received_at,
        direction=src_corr.direction,
        custodian=src_corr.custodian,
        in_evidence=src_corr.in_evidence,
    )
    CorrespondenceParticipant.objects.bulk_create([
        CorrespondenceParticipant(
            correspondence=dst_corr,
            role=p.role,
            position=p.position,
            display_name=p.display_name,
            address=p.address,
            party=p.party,
            party_verified=p.party_verified,
        )
        for p in src_corr.participants.all()
    ])
    src_email = EmailMessage.objects.filter(correspondence=src_corr).first()
    if src_email is not None and version_pairs:
        version_map = {sv.pk: dv for sv, dv in version_pairs}
        dst_native = version_map.get(src_email.native_version_id) or version_pairs[0][1]
        dst_email = EmailMessage.objects.create(
            correspondence=dst_corr,
            native_version=dst_native,
            message_id_raw=src_email.message_id_raw,
            message_id=src_email.message_id,
            in_reply_to=src_email.in_reply_to,
            references=list(src_email.references),
            raw_header_block=src_email.raw_header_block,
            headers=list(src_email.headers),
            defects=list(src_email.defects),
            parser_version=src_email.parser_version,
            parse_status=src_email.parse_status,
            parse_message=src_email.parse_message,
        )
        part_map: dict[int, MimePart] = {}
        for part in src_email.parts.order_by("order", "id"):
            part_map[part.pk] = MimePart.objects.create(
                message=dst_email,
                parent=part_map.get(part.parent_id) if part.parent_id else None,
                path=part.path,
                order=part.order,
                content_type=part.content_type,
                content_type_detected=part.content_type_detected,
                disposition=part.disposition,
                filename_raw=part.filename_raw,
                filename=part.filename,
                content_id=part.content_id,
                charset=part.charset,
                transfer_encoding=part.transfer_encoding,
                size=part.size,
                sha256=part.sha256,
                role=part.role,
                child_item=None,
                extraction_status=part.extraction_status,
                note=part.note,
            )
        mail_threading.link_message(dst_email)
        mail_threading.assign_conversation(dst_email)
    return True


def relink_copied_family(copied_items: list[CopiedItem]) -> None:
    """Recreate FamilyLinks and MimePart.child_item pointers among a batch of copied items."""
    if len(copied_items) < 2:
        return
    from caseorg_core.correspondence.models import EmailMessage, MimePart

    item_map = {c.source.pk: c for c in copied_items}
    version_map: dict[int, DocumentVersion] = {}
    acq_map: dict[int, Acquisition] = {}
    for c in copied_items:
        for sv, dv in c.versions:
            version_map[sv.pk] = dv
        for sa, da in c.acquisitions:
            acq_map[sa.pk] = da

    links = (
        FamilyLink.objects.filter(
            parent_version_id__in=version_map.keys(),
            child_item_id__in=item_map.keys(),
        )
        .order_by("id")
    )
    for link in links:
        FamilyLink.objects.get_or_create(
            parent_version=version_map[link.parent_version_id],
            child_item=item_map[link.child_item_id].target,
            role=link.role,
            locator=link.locator,
            occurrence=link.occurrence,
            defaults={
                "child_version": version_map.get(link.child_version_id) if link.child_version_id else None,
                "child_acquisition": acq_map.get(link.child_acquisition_id) if link.child_acquisition_id else None,
            },
        )

    for c in copied_items:
        src_email = EmailMessage.objects.filter(correspondence__evidence_item=c.source).first()
        dst_email = EmailMessage.objects.filter(correspondence__evidence_item=c.target).first()
        if src_email is None or dst_email is None:
            continue
        for src_part in src_email.parts.filter(child_item_id__in=item_map.keys()):
            MimePart.objects.filter(message=dst_email, path=src_part.path).update(
                child_item=item_map[src_part.child_item_id].target
            )


def _copy_family_children(
    copied_parent: CopiedItem,
    *,
    source_proceeding: Proceeding,
    target_proceeding: Proceeding,
    user,
    basis: str,
    seen_item_ids: set[int],
) -> list[CopiedItem]:
    """Copy visible child attachments (recursively) of ``copied_parent`` and recreate their FamilyLinks."""
    child_copies: list[CopiedItem] = []
    visible_items = scope.visible_items(source_proceeding)
    for src_parent_v, _dst_parent_v in copied_parent.versions:
        links = (
            FamilyLink.objects.filter(
                parent_version=src_parent_v,
                child_item__in=visible_items,
            )
            .select_related("child_item", "child_version", "child_acquisition")
            .order_by("id")
        )
        for link in links:
            child_item = link.child_item
            if child_item.pk in seen_item_ids:
                continue
            seen_item_ids.add(child_item.pk)
            child_copied = copy_item_to_case(
                source_proceeding=source_proceeding,
                target_proceeding=target_proceeding,
                item=child_item,
                user=user,
                basis=basis,
            )
            child_copies.append(child_copied)
            child_copies.extend(
                _copy_family_children(
                    child_copied,
                    source_proceeding=source_proceeding,
                    target_proceeding=target_proceeding,
                    user=user,
                    basis=basis,
                    seen_item_ids=seen_item_ids,
                )
            )
    relink_copied_family([copied_parent, *child_copies])
    return child_copies


def _trash_moved(source: Proceeding, target: Proceeding, copies: list[CopiedItem], *, reason: str, user) -> None:
    """After a move, put the originals in the Trash: the item, and its attachments unless something that stays
    behind has them too."""
    from . import trash

    moved = {c.source.pk for c in copies}
    for i, c in enumerate(copies):
        if EvidenceItem.objects.filter(pk=c.source.pk, trashed_at__isnull=False).exists():
            continue
        if i and FamilyLink.objects.filter(child_item=c.source).exclude(
            parent_version__evidence_item_id__in=moved
        ).exists():
            continue
        trash.trash(source, c.source, reason=reason or f"Moved copy to {target.code} ({c.target.label})", user=user)


@transaction.atomic
def send_to_case(
    source_proceeding: Proceeding,
    target_proceeding: Proceeding,
    labels: list[str],
    *,
    user,
    include_family: bool = False,
    move: bool = False,
    reason: str = "",
    allow_duplicate: bool = False,
) -> dict:
    """Copy (or move) evidence items from ``source_proceeding`` to ``target_proceeding``.

    Returns:
        {
            "sent": [{"from_label": ..., "to_label": ..., "title": ..., "attachments": [...]}],
            "used": [...source labels sent...],          # backwards-compatible alias
            "already": [...source labels skipped...],
            "already_map": {source_label: target_label},
            "missing": [...source labels not visible...],
            "warnings": {source_label: [...]},
        }
    """
    if target_proceeding.trashed_at is not None:
        raise TransferError("That case is in the Trash.")
    if target_proceeding.pk == source_proceeding.pk:
        raise TransferError("Choose a different destination case.")

    sent: list[dict] = []
    used: list[str] = []
    already: list[str] = []
    already_map: dict[str, str] = {}
    missing: list[str] = []
    warnings: dict[str, list[str]] = {}

    basis_reason = (reason or "").strip()
    basis = (
        f"Copy sent from {source_proceeding.display_label}: {basis_reason}"
        if basis_reason
        else f"Copy sent from {source_proceeding.display_label}"
    )

    for label in dict.fromkeys(labels):
        item = scope.named_item(source_proceeding, label)
        if item is None:
            missing.append(label)
            continue

        if not allow_duplicate:
            dup_label = _already_there(source_proceeding, item, target_proceeding)
            if dup_label is not None:
                already.append(label)
                already_map[label] = dup_label
                continue

        copied = copy_item_to_case(
            source_proceeding=source_proceeding,
            target_proceeding=target_proceeding,
            item=item,
            user=user,
            basis=basis,
        )
        attachments: list[dict] = []
        children: list[CopiedItem] = []
        if include_family or item.area == "correspondence":
            children = _copy_family_children(
                copied,
                source_proceeding=source_proceeding,
                target_proceeding=target_proceeding,
                user=user,
                basis=basis,
                seen_item_ids={item.pk},
            )
            attachments = [
                {"from_label": c.source.label, "to_label": c.target.label, "title": c.target.title}
                for c in children
            ]
        if move:
            _trash_moved(source_proceeding, target_proceeding, [copied, *children], reason=basis_reason, user=user)

        sent.append({
            "from_label": item.label,
            "to_label": copied.target.label,
            "title": copied.target.title,
            "attachments": attachments,
        })
        used.append(label)
        if copied.warnings:
            warnings[label] = copied.warnings

    return {
        "target_case": target_proceeding.code,
        "sent": sent,
        "used": used,
        "already": already,
        "already_map": already_map,
        "missing": missing,
        "warnings": warnings,
    }


def origin_summary(item: EvidenceItem) -> dict | None:
    """Non-blocking provenance snapshot for an item received from another case."""
    if not item.origin_item_label and not item.origin_case_code:
        return None
    exists = bool(
        item.origin_proceeding_id
        and Proceeding.objects.filter(pk=item.origin_proceeding_id, trashed_at__isnull=True).exists()
    )
    return {
        "case_code": item.origin_case_code,
        "case_label": item.origin_case_label or item.origin_case_code,
        "item_label": item.origin_item_label,
        "version": item.origin_version,
        "sha256": item.origin_sha256,
        "case_exists": exists,
    }


def copies_and_origin(proceeding: Proceeding, item: EvidenceItem) -> dict:
    """Provenance (where this copy came from) and independent copies sent from this item to other cases.

    A copy its own case may not see now (sealed, permission withdrawn, in the Trash) is left out without a trace."""
    sent = (
        EvidenceItem.objects.filter(
            origin_proceeding=proceeding,
            origin_item_label__in=[item.label, *item.label_aliases.values_list("label", flat=True)],
            trashed_at__isnull=True,
            proceeding__isnull=False,
            proceeding__trashed_at__isnull=True,
        )
        .exclude(proceeding=proceeding)
        .select_related("proceeding")
        .order_by("proceeding__code", "label")
    )
    by_case: dict[Proceeding, list[int]] = {}
    for copy in sent:
        by_case.setdefault(copy.proceeding, []).append(copy.pk)
    seen = {pk for case, pks in by_case.items()
            for pk in scope.visible_items(case).filter(pk__in=pks).values_list("pk", flat=True)}
    outbound = [copy for copy in sent if copy.pk in seen]
    return {
        "origin": origin_summary(item),
        "sent_copies": [
            {
                "case_code": copy.proceeding.code,
                "case_label": copy.proceeding.display_label,
                "label": copy.label,
                "title": copy.title,
                "created_at": copy.created_at,
            }
            for copy in outbound
        ],
    }
