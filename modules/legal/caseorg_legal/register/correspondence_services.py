"""Services for Case Correspondence (letters, emails, drafts, signed copies, templates, and evidence promotion)."""

from __future__ import annotations

from datetime import date
import hashlib
import io
import uuid

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils.text import slugify

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Correspondence
from caseorg_core.correspondence.services import receipt as receipt_svc
from caseorg_core.documents import copies, intake, placement, scope
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem

from .correspondence_access import source_or_404, visible_entries
from .correspondence_models import (
    CorrespondenceClassification,
    CorrespondenceEntry,
    CorrespondenceEntryVersion,
    DeliveryMethod,
    LetterTemplate,
)
from .letter_templates import render_letter_docx
from .correspondence_participants import (  # noqa: F401
    _enrich_participants, _is_recorded, _normalize_participants, list_recipient_options,
)
from .letter_template_services import (  # noqa: F401
    _parse_date, create_letter_template, delete_letter_template, download_template_docx, list_letter_templates,
    serialize_template, update_letter_template,
)
from .correspondence_reading import (  # noqa: F401
    _entry_matches_participant, _serialize_entry, _serialize_version, get_correspondence_entry,
    list_correspondence_entries,
)

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _visible_dv_for_label(proceeding: Proceeding, label: str, version_num: int | None = None) -> DocumentVersion:
    item = scope.item_or_404(proceeding, label)
    versions = scope.visible_versions(proceeding, item).select_related("blob").order_by("-number")
    dv = versions.filter(number=version_num).first() if version_num is not None else versions.first()
    if dv is None:
        raise Http404("No permitted file version for that evidence item in this case.")
    return dv


@transaction.atomic
def create_correspondence_entry(proceeding: Proceeding, actor, payload: dict) -> dict:
    subject = (payload.get("subject") or "").strip()
    if not subject:
        raise ValueError("Subject is required.")

    channel = (payload.get("channel") or CorrespondenceEntry.Channel.LETTER).strip()
    if channel not in CorrespondenceEntry.Channel.values:
        raise ValueError(f"Invalid channel '{channel}'.")

    direction = (payload.get("direction") or CorrespondenceEntry.Direction.OUTGOING).strip()
    if direction not in CorrespondenceEntry.Direction.values:
        raise ValueError(f"Invalid direction '{direction}'.")

    delivery = (payload.get("delivery_method") or (
        DeliveryMethod.EMAIL if channel == CorrespondenceEntry.Channel.EMAIL else DeliveryMethod.LETTER
    )).strip()
    if delivery not in DeliveryMethod.values:
        raise ValueError(f"Invalid delivery method '{delivery}'.")

    status = (payload.get("status") or CorrespondenceEntry.Status.DRAFT).strip()
    if status not in CorrespondenceEntry.Status.values:
        raise ValueError(f"Invalid status '{status}'.")

    classification = (payload.get("classification") or CorrespondenceClassification.NONE).strip()
    if classification not in CorrespondenceClassification.values:
        raise ValueError(f"Invalid classification '{classification}'.")

    from_entries = _normalize_participants(payload.get("from_entries"))
    to_entries = _normalize_participants(payload.get("to_entries"))
    cc_entries = _normalize_participants(payload.get("cc_entries"))

    corr_date = _parse_date(payload.get("correspondence_date"))
    signed_on = _parse_date(payload.get("signed_on"))
    sent_on = _parse_date(payload.get("sent_on"))

    template = None
    if payload.get("template_id"):
        template = LetterTemplate.objects.filter(
            Q(proceeding__isnull=True) | Q(proceeding=proceeding), id=payload["template_id"]
        ).first()

    source_email = None
    if payload.get("source_email_label"):
        source_email = source_or_404(proceeding, str(payload["source_email_label"]).strip())

    dv = None
    if payload.get("evidence_label"):
        dv = _visible_dv_for_label(
            proceeding,
            str(payload["evidence_label"]).strip(),
            version_num=payload.get("evidence_version"),
        )

    in_evidence = bool(payload.get("in_evidence", False))
    promoted_evidence = dv.evidence_item if (in_evidence and dv is not None) else None

    body_text = str(payload.get("body_text") or "")
    entry = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=channel,
        direction=direction,
        subject=subject[:300],
        delivery_method=delivery,
        status=status,
        classification=classification,
        classification_label=str(payload.get("classification_label") or "").strip()[:80],
        from_entries=from_entries,
        to_entries=to_entries,
        cc_entries=cc_entries,
        correspondence_date=corr_date,
        signed_on=signed_on,
        sent_on=sent_on,
        template=template,
        body_text=body_text,
        notes=str(payload.get("notes") or "").strip(),
        source_email=source_email,
        promoted_evidence=promoted_evidence,
        in_evidence=in_evidence,
        created_by=actor,
    )

    stage = (payload.get("version_stage") or "").strip()
    if stage not in CorrespondenceEntryVersion.Stage.values:
        if status == CorrespondenceEntry.Status.SIGNED:
            stage = CorrespondenceEntryVersion.Stage.SIGNED
        elif status == CorrespondenceEntry.Status.SENT:
            stage = CorrespondenceEntryVersion.Stage.SENT_COPY
        elif status == CorrespondenceEntry.Status.RECEIVED:
            stage = CorrespondenceEntryVersion.Stage.RECEIVED_COPY
        elif status == CorrespondenceEntry.Status.READY_FOR_SIGNATURE:
            stage = CorrespondenceEntryVersion.Stage.FOR_SIGNATURE
        else:
            stage = CorrespondenceEntryVersion.Stage.DRAFT

    CorrespondenceEntryVersion.objects.create(
        entry=entry,
        version_number=1,
        stage=stage,
        document_version=dv,
        body_snapshot=body_text,
        dated_on=corr_date,
        summary=str(payload.get("version_summary") or "").strip()[:300],
        is_current=True,
        created_by=actor,
    )

    return get_correspondence_entry(proceeding, entry.id)


@transaction.atomic
def update_correspondence_entry(proceeding: Proceeding, entry_id: int, payload: dict) -> dict:
    entry = visible_entries(proceeding).filter(id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")

    if "subject" in payload:
        subj = str(payload["subject"] or "").strip()
        if not subj:
            raise ValueError("Subject cannot be empty.")
        entry.subject = subj[:300]
    if "channel" in payload:
        ch = str(payload["channel"] or "").strip()
        if ch not in CorrespondenceEntry.Channel.values:
            raise ValueError(f"Invalid channel '{ch}'.")
        entry.channel = ch
    if "direction" in payload:
        d = str(payload["direction"] or "").strip()
        if d not in CorrespondenceEntry.Direction.values:
            raise ValueError(f"Invalid direction '{d}'.")
        entry.direction = d
    if "delivery_method" in payload:
        dm = str(payload["delivery_method"] or "").strip()
        if dm not in DeliveryMethod.values:
            raise ValueError(f"Invalid delivery method '{dm}'.")
        entry.delivery_method = dm
    if "status" in payload:
        st = str(payload["status"] or "").strip()
        if st not in CorrespondenceEntry.Status.values:
            raise ValueError(f"Invalid status '{st}'.")
        entry.status = st
    if "classification" in payload:
        cls = str(payload["classification"] or "").strip()
        if cls not in CorrespondenceClassification.values:
            raise ValueError(f"Invalid classification '{cls}'.")
        entry.classification = cls
    if "classification_label" in payload:
        entry.classification_label = str(payload["classification_label"] or "").strip()[:80]
    if "from_entries" in payload:
        entry.from_entries = _normalize_participants(payload["from_entries"])
    if "to_entries" in payload:
        entry.to_entries = _normalize_participants(payload["to_entries"])
    if "cc_entries" in payload:
        entry.cc_entries = _normalize_participants(payload["cc_entries"])
    if "correspondence_date" in payload:
        entry.correspondence_date = _parse_date(payload["correspondence_date"])
    if "signed_on" in payload:
        entry.signed_on = _parse_date(payload["signed_on"])
    if "sent_on" in payload:
        entry.sent_on = _parse_date(payload["sent_on"])
    if "body_text" in payload:
        entry.body_text = str(payload["body_text"] or "")
    if "notes" in payload:
        entry.notes = str(payload["notes"] or "").strip()
    if "in_evidence" in payload:
        entry.in_evidence = bool(payload["in_evidence"])

    entry.save()
    return get_correspondence_entry(proceeding, entry.id)


@transaction.atomic
def delete_correspondence_entry(proceeding: Proceeding, entry_id: int) -> None:
    entry = visible_entries(proceeding).filter(id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")
    entry.delete()


@transaction.atomic
def add_correspondence_version(proceeding: Proceeding, entry_id: int, actor, payload: dict) -> dict:
    """Attach a new draft revision, signed copy, or sent copy to a CorrespondenceEntry."""
    entry = visible_entries(proceeding).select_for_update().filter(id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")

    stage = (payload.get("stage") or CorrespondenceEntryVersion.Stage.SIGNED).strip()
    if stage not in CorrespondenceEntryVersion.Stage.values:
        raise ValueError(f"Invalid version stage '{stage}'.")

    dv = None
    if payload.get("evidence_label"):
        dv = _visible_dv_for_label(
            proceeding,
            str(payload["evidence_label"]).strip(),
            version_num=payload.get("evidence_version"),
        )

    body_snapshot = str(payload.get("body_snapshot") or entry.body_text)
    dated_on = _parse_date(payload.get("dated_on"))
    make_current = bool(payload.get("make_current", True))

    next_num = (
        entry.versions.order_by("-version_number").values_list("version_number", flat=True).first() or 0
    ) + 1
    if make_current:
        entry.versions.filter(is_current=True).update(is_current=False)

    CorrespondenceEntryVersion.objects.create(
        entry=entry,
        version_number=next_num,
        stage=stage,
        document_version=dv,
        body_snapshot=body_snapshot,
        dated_on=dated_on,
        summary=str(payload.get("summary") or "").strip()[:300],
        is_current=make_current,
        created_by=actor,
    )

    # Advance entry status & dates when attaching a signed or sent copy
    changed = []
    if stage == CorrespondenceEntryVersion.Stage.SIGNED:
        entry.status = CorrespondenceEntry.Status.SIGNED
        changed.append("status")
        if dated_on and not entry.signed_on:
            entry.signed_on = dated_on
            changed.append("signed_on")
    elif stage == CorrespondenceEntryVersion.Stage.SENT_COPY:
        entry.status = CorrespondenceEntry.Status.SENT
        changed.append("status")
        if dated_on and not entry.sent_on:
            entry.sent_on = dated_on
            changed.append("sent_on")
    elif stage == CorrespondenceEntryVersion.Stage.FOR_SIGNATURE:
        entry.status = CorrespondenceEntry.Status.READY_FOR_SIGNATURE
        changed.append("status")
    if "body_snapshot" in payload and payload["body_snapshot"]:
        entry.body_text = body_snapshot
        changed.append("body_text")
    if changed:
        entry.save(update_fields=[*changed, "updated_at"])

    return get_correspondence_entry(proceeding, entry.id)


def download_entry_docx(proceeding: Proceeding, entry_id: int, *, version_id: int | None = None) -> tuple[str, bytes]:
    """Render the working letter or a saved text snapshot. Vault copies use scoped file downloads."""
    entry = visible_entries(proceeding).filter(id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")
    body = entry.body_text
    letter_date = entry.correspondence_date
    stem = slugify(entry.subject)[:60] or f"correspondence-{entry.id}"
    if version_id is not None:
        version = entry.versions.filter(pk=version_id, document_version__isnull=True).first()
        if version is None:
            raise Http404("Letter version not found.")
        body = version.body_snapshot
        letter_date = version.dated_on or letter_date or version.created_at.date()
        stem += f"-v{version.version_number}"
    named = ([{**p, "as_written": _is_recorded(entry)} for p in part or []]
             for part in (entry.from_entries, entry.to_entries, entry.cc_entries))
    raw = render_letter_docx(
        proceeding,
        subject=entry.subject,
        body_text=body,
        **dict(zip(("from_entries", "to_entries", "cc_entries"), named)),
        delivery_method=entry.delivery_method,
        classification=entry.classification,
        classification_label=entry.classification_label,
        letter_date=letter_date or date.today(),
    )
    return f"{stem}.docx", raw


@transaction.atomic
def create_correspondence_from_email(proceeding: Proceeding, actor, payload: dict) -> dict:
    """Link an imported email (EV-label) as a Case Correspondence entry using the receipt cutoff rule."""
    label = str(payload.get("email_label") or payload.get("label") or "").strip()
    if not label:
        raise ValueError("email_label is required.")

    item = source_or_404(proceeding, label)
    corr = (Correspondence.objects.filter(evidence_item=item).select_related("email__native_version")
            .prefetch_related("participants__party").first())
    # One at a time for each email: nothing in the database stops two entries for the same one.
    EvidenceItem.objects.select_for_update(of=("self",)).get(pk=item.pk)
    existing = CorrespondenceEntry.objects.filter(proceeding=proceeding, source_email=item).order_by("id").first()
    if existing is not None:
        return get_correspondence_entry(proceeding, existing.id)

    deemed = receipt_svc.deemed_date_for_correspondence(corr) if corr else None
    corr_date = _parse_date(payload.get("correspondence_date")) or (deemed.date if deemed else None)

    from_entries = _normalize_participants(payload.get("from_entries"))
    to_entries = _normalize_participants(payload.get("to_entries"))
    cc_entries = _normalize_participants(payload.get("cc_entries"))

    if corr and not (from_entries or to_entries):
        for p in corr.participants.all():
            rec = {
                "kind": "person" if p.party_id else "custom",
                "id": p.party_id,
                "name": p.party.display_name if p.party_id else (p.display_name or p.address),
                "role_label": "",
                "email": p.address,
                "address": "",
            }
            if p.role in ("from", "sender"):
                from_entries.append(rec)
            elif p.role == "to":
                to_entries.append(rec)
            elif p.role == "cc":
                cc_entries.append(rec)

    direction = (payload.get("direction") or "").strip()
    if direction not in CorrespondenceEntry.Direction.values:
        if corr and corr.direction == Correspondence.Direction.OUTGOING:
            direction = CorrespondenceEntry.Direction.OUTGOING
        else:
            direction = CorrespondenceEntry.Direction.INCOMING

    status = (payload.get("status") or (
        CorrespondenceEntry.Status.SENT
        if direction == CorrespondenceEntry.Direction.OUTGOING
        else CorrespondenceEntry.Status.RECEIVED
    )).strip()

    classification = (payload.get("classification") or CorrespondenceClassification.NONE).strip()
    if classification not in CorrespondenceClassification.values:
        classification = CorrespondenceClassification.NONE

    notes = str(payload.get("notes") or "").strip()
    if deemed and deemed.reason and deemed.reason not in notes:
        notes = f"{notes}\n{deemed.reason}".strip() if notes else deemed.reason

    msg = getattr(corr, "email", None)
    dv = msg.native_version if msg else scope.visible_versions(proceeding, item).order_by("-number").first()
    subject = str(payload.get("subject") or (corr.subject if corr else "") or item.title or item.label).strip()

    entry = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=CorrespondenceEntry.Channel.EMAIL,
        direction=direction,
        subject=subject[:300],
        delivery_method=DeliveryMethod.EMAIL,
        status=status,
        classification=classification,
        classification_label=str(payload.get("classification_label") or "").strip()[:80],
        from_entries=from_entries,
        to_entries=to_entries,
        cc_entries=cc_entries,
        correspondence_date=corr_date,
        notes=notes,
        source_email=item,
        in_evidence=bool(payload.get("in_evidence", False)),
        promoted_evidence=item if payload.get("in_evidence") else None,
        created_by=actor,
    )
    CorrespondenceEntryVersion.objects.create(
        entry=entry,
        version_number=1,
        stage=(
            CorrespondenceEntryVersion.Stage.SENT_COPY
            if direction == CorrespondenceEntry.Direction.OUTGOING
            else CorrespondenceEntryVersion.Stage.RECEIVED_COPY
        ),
        document_version=dv,
        dated_on=corr_date,
        summary=f"Linked from email {item.label}",
        is_current=True,
        created_by=actor,
    )
    return get_correspondence_entry(proceeding, entry.id)


@transaction.atomic
def promote_correspondence_to_evidence(proceeding: Proceeding, entry_id: int, actor) -> dict:
    """Convert a letter into evidence: a separate evidence copy (EV-). The letter and its file stay in Correspondence."""
    entry = (
        visible_entries(proceeding).select_for_update(of=("self",)).filter(id=entry_id)
        .select_related("source_email", "promoted_evidence")
        .prefetch_related("versions__document_version__evidence_item")
        .first()
    )
    if entry is None:
        raise Http404("Correspondence item not found.")

    ev_item = entry.promoted_evidence or entry.source_email
    if ev_item is None:
        # Use the newest attached vault file (e.g. Signed copy PDF) if one exists.
        for v in entry.versions.order_by("-version_number"):
            if v.document_version_id:
                ev_item = v.document_version.evidence_item
                break

    if ev_item is None:
        # Commit the rendered DOCX through the standard write-once vault intake service.
        fname, docx_bytes = download_entry_docx(proceeding, entry.id)
        sender_summary = ", ".join(
            p.get("name", "") for p in (entry.from_entries or []) if p.get("name")
        )[:200]
        result = intake.import_file(
            user=actor,
            stream=io.BytesIO(docx_bytes),
            filename=fname,
            proceeding=proceeding,
            request_id=f"corr-{entry.id}-{uuid.uuid4().hex[:12]}",
            meta=intake.ImportMeta(
                title=entry.subject[:300],
                method=Acquisition.Method.OWN_RECORDS,
                received_from=sender_summary,
                received_on=entry.correspondence_date,
            ),
            kind=DocumentVersion.Kind.DOCX,
            media_type=DOCX_MEDIA_TYPE,
            area="correspondence",  # the letter's own file is correspondence; evidence gets a copy below
        )
        ev_item = result.version.evidence_item
        dv = result.version
        cur = entry.versions.filter(is_current=True).first()
        if cur and cur.document_version_id is None:
            cur.document_version = dv
            cur.save(update_fields=["document_version"])
    else:
        # Ensure it has an active APPROVED grant in this proceeding.
        scope.require_item(proceeding, ev_item)

    if ev_item.area:
        # A letter or an email filed as correspondence (COR-) stays there; evidence gets its own copy (EV-).
        ev_item = copies.evidence_copy(ev_item, user=actor, proceeding=proceeding)
    else:
        # An older file still numbered as evidence: it is working evidence again, whatever area it was moved to.
        placement.place(proceeding, ev_item, "", user=actor)
    entry.promoted_evidence = ev_item
    entry.in_evidence = True
    if entry.classification == CorrespondenceClassification.NONE:
        entry.classification = CorrespondenceClassification.EVIDENCE
    entry.save(update_fields=["promoted_evidence", "in_evidence", "classification", "updated_at"])
    if entry.source_email_id:
        Correspondence.objects.filter(evidence_item_id=entry.source_email_id).update(in_evidence=True)
    return get_correspondence_entry(proceeding, entry.id)


class UploadConflict(ValueError):
    """A save key was reused with a different file or version details."""


@transaction.atomic
def upload_correspondence_version_file(
    proceeding: Proceeding,
    entry_id: int,
    actor,
    *,
    stream,
    filename: str,
    stage: str = CorrespondenceEntryVersion.Stage.SIGNED,
    dated_on_raw: str | None = None,
    summary: str = "",
    idempotency_key: str | None = None,
) -> dict:
    """Upload a signed PDF, edited DOCX, or other file directly as a new CorrespondenceEntryVersion."""
    entry = visible_entries(proceeding).select_for_update().filter(id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")
    if stage not in CorrespondenceEntryVersion.Stage.values:
        raise ValueError(f"Invalid version stage '{stage}'.")

    # Intake and version creation commit together. Reuse intake's unique request ID rather
    # than storing a second retry key, scoped to the actor and this particular letter.
    if idempotency_key is None:
        idempotency_key = uuid.uuid4().hex
    elif not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 128:
        raise ValueError("idempotency_key must be between 1 and 128 characters.")
    key = f"{entry.id}:{actor.pk}:{idempotency_key}".encode()
    request_id = "corr-v-" + hashlib.sha256(key).hexdigest()[:56]
    summary = (summary or f"Uploaded {filename}")[:300]
    dated_on = _parse_date(dated_on_raw) if dated_on_raw else None
    sender_summary = ", ".join(
        p.get("name", "") for p in (entry.from_entries or []) if p.get("name")
    )[:200]
    result = intake.import_file(
        user=actor,
        stream=stream,
        filename=filename or f"correspondence-{entry.id}.bin",
        proceeding=proceeding,
        request_id=request_id,
        meta=intake.ImportMeta(
            title=f"{entry.subject[:240]} ({stage})",
            method=Acquisition.Method.OWN_RECORDS,
            received_from=sender_summary,
            received_on=dated_on or entry.correspondence_date,
        ),
        fallback_kind=DocumentVersion.Kind.OTHER,
        area="correspondence",  # a letter's own file is correspondence from the start, never evidence
    )
    if result.replayed:
        if not scope.visible_acquisitions(proceeding).filter(pk=result.acquisition.pk).exists():
            raise Http404("Letter version not found.")
        previous = entry.versions.filter(document_version=result.version, created_by=actor).first()
        if (
            previous is None
            or previous.stage != stage
            or previous.dated_on != dated_on
            or previous.summary != summary
            or hashlib.file_digest(stream, "sha256").hexdigest() != result.acquisition.blob.sha256
        ):
            raise UploadConflict("This save key has already been used for a different upload.")
        return get_correspondence_entry(proceeding, entry.id)
    return add_correspondence_version(
        proceeding,
        entry.id,
        actor,
        {
            "stage": stage,
            "evidence_label": result.version.evidence_item.label,
            "evidence_version": result.version.number,
            "dated_on": dated_on.isoformat() if dated_on else None,
            "summary": summary,
        },
    )
