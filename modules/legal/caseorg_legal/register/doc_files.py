"""Files of a court document: drafts kept beside its versions, each version's other files, and deleting or moving a
version.

Delete means delete (the owner decided 2026-12-09): nothing is refused and no reason is asked for. A deleted
document, version, draft or file disappears at once; its files go to the Trash (restorable there) unless another
register entry still uses the same file, in which case only the link goes.
- Every file is an evidence item kept in the case under "Court documents", so the evidence list stays clean.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Max
from django.http import Http404

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents import trash as evidence_trash
from caseorg_core.documents.models import EvidenceItem

from .kept_uses import is_on_record
from .models import (
    DeletedPleading,
    DocumentDraft,
    DocumentFamily,
    DocumentFamilyVersion,
    ParagraphMapping,
    ProceduralEvent,
    VersionFile,
)
from .names import follow_current

AREA = "court_documents"


class FileError(ValueError):
    """A change refused; the message is safe to show."""


def _family(proceeding: Proceeding, family_id: int, lock: bool = False) -> DocumentFamily:
    qs = DocumentFamily.objects.filter(proceeding=proceeding, id=family_id)
    family = (qs.select_for_update() if lock else qs).first()
    if family is None:
        raise Http404("Document not found in this case.")
    return family


def _version(family: DocumentFamily, version_id) -> DocumentFamilyVersion:
    dfv = family.versions.filter(id=version_id).first()
    if dfv is None:
        raise Http404("Version not found.")
    return dfv


def _item(proceeding: Proceeding, label: str) -> EvidenceItem:
    label = (label or "").strip()
    if not label:
        raise FileError("Choose a file.")
    from .separate import make_court_file

    return make_court_file(scope.item_or_404(proceeding, label))


def _used_elsewhere(item: EvidenceItem, *, draft_id=None, file_id=None) -> bool:
    return (
        DocumentFamilyVersion.objects.filter(document_version__evidence_item=item).exists()
        or VersionFile.objects.filter(evidence_item=item).exclude(id=file_id).exists()
        or DocumentDraft.objects.filter(evidence_item=item).exclude(id=draft_id).exists()
    )


def _let_go(proceeding, item, row, reason: str, user, **exclude) -> str:
    """Remove the link ``row``; trash its file when nothing else here uses it. Returns what happened."""
    row.delete()
    if _used_elsewhere(item) or item.trashed_at is not None:
        return "unlinked"
    evidence_trash.trash(proceeding, item, reason=(reason or "").strip(), user=user)
    return "trashed"


# ------------------------------------------------------------------ drafts


@transaction.atomic
def add_draft(proceeding: Proceeding, family_id: int, payload: dict, user) -> DocumentDraft:
    family = _family(proceeding, family_id, lock=True)
    item = _item(proceeding, payload.get("evidence_label"))
    beside = _version(family, payload["beside_version_id"]) if payload.get("beside_version_id") else None
    title = " ".join(str(payload.get("title") or "").split())[:300] or item.title or family.display_label
    return DocumentDraft.objects.create(
        family=family, beside_version=beside, title=title, evidence_item=item,
        note=str(payload.get("note") or "").strip()[:300], created_by=user,
    )


def _draft(family: DocumentFamily, draft_id: int) -> DocumentDraft:
    draft = family.drafts.select_related("evidence_item").filter(id=draft_id).first()
    if draft is None:
        raise Http404("Draft not found.")
    return draft


@transaction.atomic
def update_draft(proceeding: Proceeding, family_id: int, draft_id: int, payload: dict) -> DocumentDraft:
    family = _family(proceeding, family_id)
    draft = _draft(family, draft_id)
    if "title" in payload:
        title = " ".join(str(payload.get("title") or "").split())[:300]
        if not title:
            raise FileError("A draft needs a title.")
        draft.title = title
    if "note" in payload:
        draft.note = str(payload.get("note") or "").strip()[:300]
    if "beside_version_id" in payload:
        vid = payload["beside_version_id"]
        draft.beside_version = _version(family, vid) if vid else None
    draft.save()
    return draft


@transaction.atomic
def delete_draft(proceeding: Proceeding, family_id: int, draft_id: int, reason: str, user) -> str:
    family = _family(proceeding, family_id)
    draft = _draft(family, draft_id)
    return _let_go(proceeding, draft.evidence_item, draft, reason, user, draft_id=draft.id)


@transaction.atomic
def make_version(proceeding: Proceeding, family_id: int, draft_id: int, payload: dict, user) -> DocumentFamilyVersion:
    """The draft's file becomes a new version. ``keep_draft`` (default on) keeps the draft beside it."""
    from .services import add_family_version

    family = _family(proceeding, family_id, lock=True)
    draft = _draft(family, draft_id)
    data = {k: v for k, v in payload.items() if k not in ("keep_draft", "evidence_label", "evidence_version")}
    data["evidence_label"] = draft.evidence_item.label
    data.setdefault("display_label", draft.title)
    dfv = add_family_version(proceeding, family.id, user, data)
    if payload.get("keep_draft", True):
        draft.beside_version = dfv
        draft.save(update_fields=["beside_version", "updated_at"])
    else:
        draft.delete()
    return dfv


# ------------------------------------------------------------------ a version's other files


@transaction.atomic
def add_version_file(proceeding: Proceeding, family_id: int, version_id: int, payload: dict, user) -> VersionFile:
    family = _family(proceeding, family_id)
    dfv = _version(family, version_id)
    kind = payload.get("kind") or VersionFile.Kind.OTHER
    if kind not in VersionFile.Kind.values:
        raise FileError("Unknown kind of file.")
    item = _item(proceeding, payload.get("evidence_label"))
    if dfv.document_version_id and dfv.document_version.evidence_item_id == item.id:
        raise FileError("That is already this version's main file.")
    row, created = VersionFile.objects.get_or_create(
        family_version=dfv, evidence_item=item,
        defaults={"kind": kind, "note": str(payload.get("note") or "").strip()[:300], "created_by": user},
    )
    if not created:
        raise FileError("That file is already part of this version.")
    return row


@transaction.atomic
def delete_version_file(proceeding, family_id: int, version_id: int, file_id: int, reason: str, user) -> str:
    family = _family(proceeding, family_id)
    dfv = _version(family, version_id)
    row = dfv.files.select_related("evidence_item").filter(id=file_id).first()
    if row is None:
        raise Http404("File not found.")
    return _let_go(proceeding, row.evidence_item, row, reason, user, file_id=row.id)


# ------------------------------------------------------------------ deleting or moving a version


def delete_preview(proceeding, family_id: int, version_id: int) -> dict:
    family = _family(proceeding, family_id)
    dfv = _version(family, version_id)
    return {
        "blocked": None,
        "on_record": is_on_record(dfv),
        "paragraphs": dfv.paragraphs.count(),
        "events": ProceduralEvent.objects.filter(family_version=dfv).count(),
        "files": dfv.files.count() + (1 if dfv.document_version_id else 0),
    }


def _version_items(dfv: DocumentFamilyVersion) -> list[EvidenceItem]:
    items = [f.evidence_item for f in dfv.files.select_related("evidence_item")]
    if dfv.document_version_id:
        items.append(dfv.document_version.evidence_item)
    return items


def _trash_unused(proceeding, items, reason: str, user) -> None:
    for item in {i.id: i for i in items}.values():
        item.refresh_from_db(fields=["trashed_at"])
        if item.trashed_at is None and not _used_elsewhere(item):
            evidence_trash.trash(proceeding, item, reason=reason, user=user)


def _pleading_drafts():
    """Our own pleading drafts (intake) point at documents; deleting a document lets go of them."""
    from django.apps import apps

    try:
        return apps.get_model("intake", "PleadingDraft")
    except LookupError:
        return None


def _drop_version(dfv: DocumentFamilyVersion, user=None) -> None:
    drafts = _pleading_drafts()
    if drafts is not None:
        drafts.objects.filter(filed_version=dfv).update(filed_version=None)
    if dfv.pleading_version_id:
        DeletedPleading.objects.get_or_create(pleading_version_id=dfv.pleading_version_id,
                                              defaults={"deleted_by": user})
    ParagraphMapping.objects.filter(from_version=dfv).delete()
    ParagraphMapping.objects.filter(to_version=dfv).delete()
    dfv.successors.update(predecessor=dfv.predecessor)
    ProceduralEvent.objects.filter(family_version=dfv).delete()
    dfv.delete()


@transaction.atomic
def delete_version(proceeding, family_id: int, version_id: int, reason: str, user) -> DocumentFamily | None:
    """Delete a version with its paragraphs, events and links; its files go to the Trash unless another entry uses
    them. Deleting the only version deletes the document (returns None)."""
    family = _family(proceeding, family_id, lock=True)
    dfv = _version(family, version_id)
    if family.versions.count() == 1:
        delete_document(proceeding, family.id, reason, user)
        return None
    items = _version_items(dfv)
    was_current = dfv.is_current
    _drop_version(dfv, user)
    _trash_unused(proceeding, items, reason or f"Deleted with version {dfv.version_number} of {family.display_label}",
                  user)
    if was_current:
        _make_newest_current(family)
    return family


@transaction.atomic
def delete_document(proceeding, family_id: int, reason: str, user) -> None:
    """Delete a court document: its versions, drafts, files, events and paragraphs. Its files go to the Trash."""
    family = _family(proceeding, family_id, lock=True)
    items = [d.evidence_item for d in family.drafts.select_related("evidence_item")]
    for dfv in family.versions.order_by("-version_number"):
        items += _version_items(dfv)
    family.drafts.all().delete()
    family.versions.update(predecessor=None)
    for dfv in list(family.versions.all()):
        _drop_version(dfv, user)
    ProceduralEvent.objects.filter(family=family).delete()
    DocumentFamily.objects.filter(related_family=family).update(related_family=None)
    drafts = _pleading_drafts()
    if drafts is not None:
        drafts.objects.filter(answers=family).update(answers=None)
        drafts.objects.filter(family=family).delete()
    family.delete()
    _trash_unused(proceeding, items, reason or f"Deleted with {family.display_label}", user)


def _make_newest_current(family: DocumentFamily) -> None:
    newest = family.versions.order_by("-version_number").first()
    if newest is None:
        return
    newest.is_current = True
    newest.status = DocumentFamilyVersion.Status.ACTIVE
    newest.save(update_fields=["is_current", "status"])
    follow_current(family)


@transaction.atomic
def move_version(proceeding, family_id: int, version_id: int, to_family_id: int, user) -> DocumentFamilyVersion:
    """Move a version under another document, e.g. an amended copy that was added as a document of its own.

    It becomes the target's newest, current version and names it. Moving a document's only version merges the
    document into the target: its drafts follow and the empty document is removed.
    """
    family = _family(proceeding, family_id, lock=True)
    target = _family(proceeding, to_family_id, lock=True)
    if target.id == family.id:
        raise FileError("Choose another document.")
    dfv = _version(family, version_id)
    if ParagraphMapping.objects.filter(from_version=dfv).exists() or ParagraphMapping.objects.filter(
        to_version=dfv
    ).exists():
        raise FileError(f"Version {dfv.version_number} has a reviewed comparison with another version here.")
    only = family.versions.count() == 1
    was_current = dfv.is_current
    dfv.successors.update(predecessor=dfv.predecessor)
    newest = target.versions.aggregate(n=Max("version_number"))["n"] or 0
    previous = target.versions.filter(is_current=True).first() or target.versions.order_by("-version_number").first()
    target.versions.filter(is_current=True).update(is_current=False, status=DocumentFamilyVersion.Status.SUPERSEDED)
    dfv.family = target
    dfv.version_number = newest + 1
    dfv.predecessor = previous
    dfv.is_current = True
    dfv.status = DocumentFamilyVersion.Status.ACTIVE
    if previous is not None and dfv.role == DocumentFamilyVersion.Role.PRIMARY_TEXT:
        dfv.role = DocumentFamilyVersion.Role.AMENDED
    dfv.save(update_fields=["family", "version_number", "predecessor", "is_current", "status", "role"])
    ProceduralEvent.objects.filter(family_version=dfv).update(family=target)
    DocumentDraft.objects.filter(beside_version=dfv).update(beside_version=None)
    follow_current(target)
    if only:
        DocumentDraft.objects.filter(family=family).update(family=target)
        ProceduralEvent.objects.filter(family=family).update(family=target)
        DocumentFamily.objects.filter(related_family=family).update(related_family=target)
        family.reply_dates.update(reply_to=target)
        pleading_drafts = _pleading_drafts()
        if pleading_drafts is not None:
            pleading_drafts.objects.filter(answers=family).update(answers=target)
            mine = pleading_drafts.objects.filter(family=family)
            if pleading_drafts.objects.filter(family=target).exists():
                mine.delete()
            else:
                mine.update(family=target)
        family.delete()
    elif was_current:
        _make_newest_current(family)
    return dfv
