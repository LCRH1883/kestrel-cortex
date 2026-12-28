"""For ``documents.item_uses``: court documents and letters that keep a file, and the emails that delivered one."""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Exists, F, OuterRef, Q

from caseorg_core.correspondence.uses import message_use, visible_messages
from caseorg_core.documents import item_uses, scope
from caseorg_core.documents.models import EvidenceItem

from .correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion
from .kept_uses import ON_RECORD, _on_record_ids
from .visibility import visible_family_versions


def _entries(proceeding, version_ids):
    """Register versions whose file is one of these, and whose recorded copy is still permitted here."""
    return visible_family_versions(proceeding).filter(
        Q(acquisition__isnull=True) | Q(
            acquisition__in=scope.visible_acquisitions(proceeding),
            acquisition__evidence_item_id=F("document_version__evidence_item_id"),
            acquisition__blob_id=F("document_version__blob_id"),
        ),
        document_version_id__in=list(version_ids),
    ).select_related("family")


def court_documents(user, proceeding, versions) -> dict[int, list[dict]]:
    wanted = item_uses.by_item(item_uses.with_originals(proceeding, versions))
    entries = list(_entries(proceeding, wanted))
    on_record = _on_record_ids(entries) if entries else set()
    found: dict[int, dict[int, dict]] = defaultdict(dict)  # item id -> {family id: row}
    for entry in entries:
        locked = entry.id in on_record or (entry.meaningful_date is not None and entry.date_kind in ON_RECORD)
        when = f" · {entry.get_date_kind_display().lower()} {entry.meaningful_date}" if entry.meaningful_date else ""
        for item_id in wanted[entry.document_version_id]:
            had = found[item_id].get(entry.family_id)
            found[item_id][entry.family_id] = item_uses.use(
                "court_document", item_uses.RECORDS, entry.family.display_label,
                f"/c/{proceeding.code}/documents/{entry.family_id}", record=entry.family_id,
                detail=f"Court document, version {entry.version_number}{when}",
                locked=locked or bool(had and had["locked"]), heading="Court documents")
    return {item_id: list(rows.values()) for item_id, rows in found.items()}


def delivering_emails(user, proceeding, versions) -> dict[int, list[dict]]:
    """The email the register names as the source of a court document."""
    wanted = item_uses.by_item(item_uses.with_originals(proceeding, versions))
    of_source: dict[int, set[int]] = defaultdict(set)
    for source_id, version_id in _entries(proceeding, wanted).filter(
            source_correspondence__isnull=False).values_list("source_correspondence_id", "document_version_id"):
        of_source[source_id].update(wanted[version_id])
    out: dict[int, list[dict]] = defaultdict(list)
    if of_source:
        for message in visible_messages(proceeding).filter(correspondence__evidence_item_id__in=list(of_source)):
            row = message_use(proceeding, message)
            for item_id in of_source[message.correspondence.evidence_item_id]:
                out[item_id].append(row)
    return out


def letters(user, proceeding, versions) -> dict[int, list[dict]]:
    """Tracked emails are listed as emails. Letters without a stored file can be made evidence directly."""
    files = item_uses.with_originals(proceeding, versions)
    wanted = item_uses.by_item(files)
    of_letter: dict[int, set[int]] = defaultdict(set)
    for entry_id, version_id in CorrespondenceEntryVersion.objects.filter(
            entry__proceeding=proceeding, document_version_id__in=list(wanted)).values_list(
            "entry_id", "document_version_id"):
        of_letter[entry_id].update(wanted[version_id])
    copies = set(EvidenceItem.objects.filter(pk__in=list(versions), copied_from__isnull=False)
                 .values_list("pk", flat=True))
    direct = [pk for pk in versions if pk not in copies or len(files[pk]) > len(versions[pk])]
    # A blank draft alongside a hidden file must not re-expose that letter.
    stored = CorrespondenceEntryVersion.objects.filter(entry_id=OuterRef("pk"), document_version__isnull=False)
    for entry_id, item_id in CorrespondenceEntry.objects.filter(
            ~Exists(stored), proceeding=proceeding, promoted_evidence_id__in=direct).values_list(
            "pk", "promoted_evidence_id"):
        of_letter[entry_id].add(item_id)
    out: dict[int, list[dict]] = defaultdict(list)
    for letter in CorrespondenceEntry.objects.filter(
            pk__in=list(of_letter), proceeding=proceeding, source_email__isnull=True):
        row = item_uses.use(
            "letter", item_uses.CORRESPONDENCE, letter.subject,
            f"/c/{proceeding.code}/correspondence/letter-{letter.id}", record=letter.id,
            detail=letter.get_channel_display(), heading="Correspondence")
        for item_id in of_letter[letter.pk]:
            out[item_id].append(row)
    return out
