"""Read-only point-in-time reconstruction for register correspondence entries, requests, and imported emails."""

from __future__ import annotations

from datetime import date

from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant, MimePart
from caseorg_core.documents.models import FamilyLink

from .correspondence_access import source_items
from .correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion
from .request_access import visible_entry, visible_source
from .request_models import CorrespondenceRequest, CorrespondenceRequestActivity

_ATTACHMENT_PART_ROLES = frozenset({MimePart.Role.ATTACHMENT, MimePart.Role.EMBEDDED_MESSAGE})
_ATTACHMENT_LINK_ROLES = frozenset({FamilyLink.Role.ATTACHMENT, FamilyLink.Role.EMBEDDED_MESSAGE})


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _entry_status_as_of(
    entry: CorrespondenceEntry,
    versions_as_of: list[CorrespondenceEntryVersion],
    target_date: date,
) -> str:
    stages = {v.stage for v in versions_as_of}
    sent_as_of = (entry.sent_on is not None and entry.sent_on <= target_date) or (
        CorrespondenceEntryVersion.Stage.SENT_COPY in stages
    )
    signed_as_of = (entry.signed_on is not None and entry.signed_on <= target_date) or (
        CorrespondenceEntryVersion.Stage.SIGNED in stages
    )
    if entry.direction == CorrespondenceEntry.Direction.INCOMING:
        if entry.status == CorrespondenceEntry.Status.RECEIVED or CorrespondenceEntryVersion.Stage.RECEIVED_COPY in stages:
            return CorrespondenceEntry.Status.RECEIVED
        return CorrespondenceEntry.Status.DRAFT
    if sent_as_of:
        return CorrespondenceEntry.Status.SENT
    if signed_as_of:
        return CorrespondenceEntry.Status.SIGNED
    if CorrespondenceEntryVersion.Stage.FOR_SIGNATURE in stages:
        return CorrespondenceEntry.Status.READY_FOR_SIGNATURE
    if entry.sent_on is None and entry.signed_on is None:
        return entry.status
    return CorrespondenceEntry.Status.DRAFT


def _serialize_activity_as_of(
    act: CorrespondenceRequestActivity,
    visible_item_ids: set[int],
    visible_dv_ids: set[int],
) -> dict:
    entry = act.source_entry
    version = act.source_version
    source = None
    if entry:
        source = {"entry_id": entry.pk, "subject": entry.subject}
        if entry.source_email_id and entry.source_email_id in visible_item_ids:
            source["email_label"] = entry.source_email.label
        if version:
            source["version_id"] = version.pk
            source["version_number"] = version.version_number
            if (
                version.document_version_id
                and version.document_version_id in visible_dv_ids
                and version.document_version.evidence_item_id in visible_item_ids
            ):
                dv = version.document_version
                source["evidence_label"] = dv.evidence_item.label
                source["evidence_version"] = dv.number
    return {
        "id": act.pk,
        "kind": act.kind,
        "kind_label": act.get_kind_display(),
        "recorded_date": _iso(act.created_at.date()),
        "created_at": act.created_at.isoformat(),
        "source": source,
    }


def reconstruct_correspondence_as_of(
    proceeding: Proceeding,
    target_date: date,
    visible_item_ids: set[int],
    visible_dv_ids: set[int],
) -> tuple[list[dict], list[dict], list[dict]]:
    """Reconstruct visible CorrespondenceEntry and CorrespondenceRequest state as of target_date."""
    visible_item_ids = visible_item_ids.intersection(source_items(proceeding).values_list("pk", flat=True))
    entries_as_of: list[dict] = []
    undated_entries: list[dict] = []

    entry_qs = (
        CorrespondenceEntry.objects.filter(proceeding=proceeding)
        .select_related("source_email", "promoted_evidence")
        .prefetch_related("versions__document_version__evidence_item")
        .order_by("id")
    )
    for entry in entry_qs:
        if not visible_entry(entry, visible_item_ids):
            continue
        vis_versions = [
            v
            for v in entry.versions.all()
            if v.document_version_id is None
            or (
                v.document_version_id in visible_dv_ids
                and v.document_version.evidence_item_id in visible_item_ids
            )
        ]
        explicit_dates = [d for d in (entry.correspondence_date, entry.signed_on, entry.sent_on) if d is not None]
        explicit_dates.extend(v.dated_on for v in vis_versions if v.dated_on is not None)
        source_email = (
            {"label": entry.source_email.label, "title": entry.source_email.title}
            if entry.source_email_id and entry.source_email_id in visible_item_ids
            else None
        )
        promoted_evidence = (
            {"label": entry.promoted_evidence.label, "title": entry.promoted_evidence.title}
            if entry.promoted_evidence_id and entry.promoted_evidence_id in visible_item_ids
            else None
        )
        if not explicit_dates:
            undated_entries.append({
                "id": entry.id,
                "channel": entry.channel,
                "channel_label": entry.get_channel_display(),
                "direction": entry.direction,
                "direction_label": entry.get_direction_display(),
                "subject": entry.subject,
                "classification": entry.classification,
                "classification_label": entry.classification_label or entry.get_classification_display(),
                "source_email": source_email,
                "promoted_evidence": promoted_evidence,
                "status": "undated",
                "reason": "Correspondence date not recorded; presence cannot be assumed.",
            })
            continue
        earliest = min(explicit_dates)
        if earliest > target_date:
            continue
        versions_as_of = [v for v in vis_versions if v.dated_on is not None and v.dated_on <= target_date]
        status_as_of = _entry_status_as_of(entry, versions_as_of, target_date)
        entries_as_of.append({
            "id": entry.id,
            "channel": entry.channel,
            "channel_label": entry.get_channel_display(),
            "direction": entry.direction,
            "direction_label": entry.get_direction_display(),
            "subject": entry.subject,
            "delivery_method": entry.delivery_method,
            "delivery_method_label": entry.get_delivery_method_display(),
            "classification": entry.classification,
            "classification_label": entry.classification_label or entry.get_classification_display(),
            "effective_date": _iso(earliest),
            "correspondence_date": _iso(entry.correspondence_date)
            if entry.correspondence_date and entry.correspondence_date <= target_date
            else None,
            "signed_on": _iso(entry.signed_on) if entry.signed_on and entry.signed_on <= target_date else None,
            "sent_on": _iso(entry.sent_on) if entry.sent_on and entry.sent_on <= target_date else None,
            "status_as_of": status_as_of,
            "status_as_of_label": CorrespondenceEntry.Status(status_as_of).label,
            "source_email": source_email,
            "promoted_evidence": promoted_evidence,
            "versions_as_of": [
                {
                    "id": v.id,
                    "version_number": v.version_number,
                    "stage": v.stage,
                    "stage_label": v.get_stage_display(),
                    "dated_on": _iso(v.dated_on),
                    "summary": v.summary,
                    "evidence_label": v.document_version.evidence_item.label if v.document_version_id else None,
                    "evidence_version": v.document_version.number if v.document_version_id else None,
                }
                for v in versions_as_of
            ],
        })

    entries_as_of.sort(key=lambda r: (r["effective_date"] or "", r["id"]), reverse=True)

    req_qs = (
        CorrespondenceRequest.objects.filter(origin__proceeding=proceeding, asked_on__lte=target_date)
        .select_related("origin__source_email", "origin__promoted_evidence", "created_by")
        .order_by("asked_on", "id")
    )
    visible_requests = [req for req in req_qs if visible_entry(req.origin, visible_item_ids)]
    req_ids = [req.id for req in visible_requests]

    activities_by_req: dict[int, list[CorrespondenceRequestActivity]] = {}
    if req_ids:
        act_qs = (
            CorrespondenceRequestActivity.objects.filter(origin__proceeding=proceeding, request_id__in=req_ids)
            .select_related(
                "origin",
                "created_by",
                "source_entry__source_email",
                "source_version__document_version__evidence_item",
            )
            .order_by("created_at", "id")
        )
        for act in act_qs:
            if act.created_at.date() <= target_date and visible_source(act, visible_item_ids, visible_dv_ids):
                activities_by_req.setdefault(act.request_id, []).append(act)

    Kind = CorrespondenceRequestActivity.Kind
    Status = CorrespondenceRequest.Status
    requests_as_of: list[dict] = []
    for req in visible_requests:
        status_as_of = Status.OPEN
        serialized_acts: list[dict] = []
        for act in activities_by_req.get(req.id, ()):
            if act.kind in (Kind.CLOSE, Kind.NOT_REQUEST):
                status_as_of = Status.CLOSED
            elif act.kind == Kind.REOPEN:
                status_as_of = Status.OPEN
            elif act.kind == Kind.PARTIAL:
                status_as_of = Status.PARTIAL
            elif act.kind == Kind.RESPONSE and status_as_of != Status.CLOSED:
                status_as_of = Status.PARTIAL
            serialized_acts.append(_serialize_activity_as_of(act, visible_item_ids, visible_dv_ids))
        requests_as_of.append({
            "id": req.id,
            "origin_id": req.origin_id,
            "origin_subject": req.origin.subject,
            "origin_source_email": (
                {"label": req.origin.source_email.label, "title": req.origin.source_email.title}
                if req.origin.source_email_id and req.origin.source_email_id in visible_item_ids
                else None
            ),
            "subject": req.subject,
            "responsible_party": req.responsible_party,
            "asked_on": _iso(req.asked_on),
            "deadline": _iso(req.deadline),
            "deadline_source": req.deadline_source,
            "status_as_of": status_as_of,
            "status_as_of_label": Status(status_as_of).label,
            "current_status": req.status,
            "current_status_label": req.get_status_display(),
            "activities_as_of": serialized_acts,
        })

    return entries_as_of, undated_entries, requests_as_of


def _fmt_participant(p: CorrespondenceParticipant) -> str:
    name = (p.display_name or "").strip()
    addr = (p.address or "").strip()
    if name and addr and name.lower() != addr.lower():
        return f"{name} <{addr}>"
    return name or addr


def _extract_sender_and_recipients(corr: Correspondence) -> tuple[str, list[str]]:
    participants = list(corr.participants.all())
    sender = ""
    for role in (CorrespondenceParticipant.Role.FROM, CorrespondenceParticipant.Role.SENDER):
        for p in participants:
            if p.role == role:
                formatted = _fmt_participant(p)
                if formatted:
                    sender = formatted
                    break
        if sender:
            break
    recipients: list[str] = []
    for role in (CorrespondenceParticipant.Role.TO, CorrespondenceParticipant.Role.CC):
        for p in participants:
            if p.role == role:
                formatted = _fmt_participant(p)
                if formatted:
                    recipients.append(formatted)
    return sender, recipients


def _load_visible_email_attachments(
    emails: list[Correspondence],
    visible_item_ids: set[int],
    visible_dv_ids: set[int],
) -> dict[int, list[dict]]:
    """Load strictly scoped attachments for visible imported emails (zero restricted leakage)."""
    by_corr: dict[int, list[dict]] = {}
    msg_to_corr: dict[int, int] = {}
    nv_to_msg: dict[int, int] = {}
    msg_to_nv: dict[int, int] = {}
    for corr in emails:
        msg = getattr(corr, "email", None)
        if msg is not None:
            msg_to_corr[msg.id] = corr.id
            nv_to_msg[msg.native_version_id] = msg.id
            msg_to_nv[msg.id] = msg.native_version_id

    if not msg_to_corr:
        return by_corr

    parts_by_msg: dict[int, list[MimePart]] = {}
    for part in (
        MimePart.objects.filter(message_id__in=msg_to_corr)
        .select_related("child_item")
        .order_by("message_id", "order", "id")
    ):
        parts_by_msg.setdefault(part.message_id, []).append(part)

    links_by_parent: dict[int, list[FamilyLink]] = {}
    links_by_parent_locator: dict[tuple[int, str], list[FamilyLink]] = {}
    for link in (
        FamilyLink.objects.filter(parent_version_id__in=nv_to_msg)
        .select_related("child_item", "child_version")
        .order_by("parent_version_id", "occurrence", "id")
    ):
        links_by_parent.setdefault(link.parent_version_id, []).append(link)
        links_by_parent_locator.setdefault((link.parent_version_id, link.locator), []).append(link)

    def _link_visible(link: FamilyLink) -> bool:
        return (
            link.child_item_id in visible_item_ids
            and link.child_version_id is not None
            and link.child_version_id in visible_dv_ids
            and link.child_version.evidence_item_id == link.child_item_id
        )

    for msg_id, corr_id in msg_to_corr.items():
        nv_id = msg_to_nv[msg_id]
        msg_parts = parts_by_msg.get(msg_id, ())
        hidden_paths: set[str] = set()
        for part in msg_parts:
            if part.child_item_id is None:
                continue
            if part.child_item_id not in visible_item_ids:
                hidden_paths.add(part.path)
                continue
            matching_links = links_by_parent_locator.get((nv_id, part.path))
            if matching_links and not any(
                lk.child_item_id == part.child_item_id and _link_visible(lk) for lk in matching_links
            ):
                hidden_paths.add(part.path)

        def _is_hidden(path: str) -> bool:
            return any(path == hp or path.startswith(hp + ".") for hp in hidden_paths)

        attachments: list[dict] = []
        seen_locators: set[str] = set()
        for part in msg_parts:
            if part.role not in _ATTACHMENT_PART_ROLES or part.child_item_id is None:
                continue
            if _is_hidden(part.path):
                continue
            seen_locators.add(part.path)
            filename = part.filename or part.filename_raw or part.child_item.title or part.child_item.label
            attachments.append({"evidence_label": part.child_item.label, "filename": filename})

        for link in links_by_parent.get(nv_id, ()):
            if link.role not in _ATTACHMENT_LINK_ROLES or link.locator in seen_locators:
                continue
            if _is_hidden(link.locator) or not _link_visible(link):
                continue
            seen_locators.add(link.locator)
            filename = link.filename or link.child_item.title or link.child_item.label
            attachments.append({"evidence_label": link.child_item.label, "filename": filename})

        by_corr[corr_id] = attachments
    return by_corr


def reconstruct_emails_as_of(
    proceeding: Proceeding,
    target_date: date,
    visible_item_ids: set[int],
    visible_dv_ids: set[int],
) -> tuple[list[dict], list[dict]]:
    """Reconstruct unlogged visible imported emails as of target_date without double-counting register entries."""
    if not visible_item_ids:
        return [], []

    linked_source_email_ids = set(
        CorrespondenceEntry.objects.filter(
            proceeding=proceeding, source_email_id__in=visible_item_ids
        ).values_list("source_email_id", flat=True)
    )

    qs = (
        Correspondence.objects.filter(evidence_item_id__in=visible_item_ids)
        .filter(Q(type=Correspondence.Type.EMAIL) | Q(email__isnull=False))
        .exclude(evidence_item_id__in=linked_source_email_ids)
        .select_related("evidence_item", "email__native_version")
        .prefetch_related("participants")
        .order_by("id")
    )

    visible_emails: list[Correspondence] = []
    for corr in qs:
        msg = getattr(corr, "email", None)
        if msg is not None and (
            msg.native_version_id not in visible_dv_ids
            or msg.native_version.evidence_item_id != corr.evidence_item_id
        ):
            continue
        visible_emails.append(corr)

    attachments_by_corr = _load_visible_email_attachments(visible_emails, visible_item_ids, visible_dv_ids)

    emails_as_of: list[dict] = []
    undated_emails: list[dict] = []
    for corr in visible_emails:
        explicit_dt = corr.sent_at or corr.received_at
        sender, recipients = _extract_sender_and_recipients(corr)
        attachments = attachments_by_corr.get(corr.id, [])
        subject = corr.subject or corr.evidence_item.title or ""
        direction_label = corr.get_direction_display() if corr.direction else ""
        if explicit_dt is None:
            undated_emails.append({
                "id": corr.id,
                "evidence_label": corr.evidence_item.label,
                "subject": subject,
                "sender": sender,
                "recipients": recipients,
                "direction": corr.direction,
                "direction_label": direction_label,
                "attachment_count": len(attachments),
                "attachments": attachments,
                "status": "undated",
                "reason": "Email date not recorded; presence cannot be assumed.",
            })
            continue
        eff_date = explicit_dt.date()
        if eff_date > target_date:
            continue
        emails_as_of.append({
            "id": corr.id,
            "evidence_label": corr.evidence_item.label,
            "subject": subject,
            "sender": sender,
            "recipients": recipients,
            "effective_date": _iso(eff_date),
            "sent_at": corr.sent_at.isoformat() if corr.sent_at else None,
            "direction": corr.direction,
            "direction_label": direction_label,
            "attachment_count": len(attachments),
            "attachments": attachments,
        })

    emails_as_of.sort(key=lambda r: (r["effective_date"] or "", r["sent_at"] or "", r["id"]), reverse=True)
    undated_emails.sort(key=lambda r: r["id"])
    return emails_as_of, undated_emails
