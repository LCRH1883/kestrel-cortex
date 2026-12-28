"""A chat's files as the user sees them, and making one an evidence item of its own.

Until it is added, a file is part of the chat's evidence and carries the chat's review flags. **Add as evidence**
streams the member into the normal intake (``documents.intake.import_file``) and records one
``documents.FamilyLink`` (role archive member, locator = the member path) back to the chat. The request id is derived
from the chat's version and the member path, so doing it twice adds nothing. From then on the file is an item like
any other, with flags of its own: flagging it never flags the chat, and the other way round (``review.policy``).
A file sent by a message marked not for court follows that mark in the same way, until it is added.
"""

from __future__ import annotations

import hashlib
import posixpath

from django.db import transaction

from caseorg_core.documents import scope
from caseorg_core.documents.detect import MEDIA as MEDIA_EXTENSIONS
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import DocumentVersion, FamilyLink
from caseorg_core.review import policy

from ..models import ChatMediaFile, ChatMediaIndex, ChatMediaLink, ChatSource
from . import marks, media_files, media_links, visible

# Types the intake recognises by itself; anything else is stored as it was found in the export.
DETECTED = {"image/png", "image/jpeg", "image/tiff", "image/webp", "image/gif", "image/bmp", "application/pdf"}
# Sound and video the intake plays: only with an extension it knows (a WhatsApp voice note is .opus, kept as found).
DETECTED_MEDIA = {"audio/mpeg", "audio/wav", "audio/x-wav", "audio/mp4", "audio/x-m4a", "video/mp4", "video/quicktime"}


def _detected(media: ChatMediaFile) -> bool:
    if media.media_type in DETECTED:
        return True
    return media.media_type in DETECTED_MEDIA and posixpath.splitext(media.name)[1].lower() in MEDIA_EXTENSIONS
FLAGS_MAX = 300  # added files whose own flags are read for one listing; the rest show theirs on their own page


class AddError(Exception):
    pass


def request_id(version_id: int, path: str) -> str:
    return "chatm-" + hashlib.sha256(f"{version_id}:{path}".encode("utf-8", "surrogatepass")).hexdigest()[:40]


def locator(media: ChatMediaFile) -> str:
    return media.path if len(media.path) <= 200 else f"{media.path[:150]}#{media.path_sha256[:40]}"


def add(*, proceeding, source: ChatSource, media: ChatMediaFile, user) -> bool:
    """Make one file its own evidence item. Returns False when it already was one."""
    if media.added_item_id:
        return False
    version = source.version
    parent = (scope.visible_acquisitions(proceeding)
              .filter(evidence_item_id=version.evidence_item_id, blob_id=version.blob_id).order_by("id").first())
    if parent is None:
        raise AddError("This chat is not available in this case.")
    known = {} if media.kind == ChatMediaFile.Kind.OTHER or _detected(media) else {
        "kind": DocumentVersion.Kind.OTHER, "media_type": media.media_type}
    try:
        stream = media_files.open_media(media)
    except media_files.MediaError as exc:
        raise AddError(str(exc)) from exc
    try:
        with transaction.atomic():
            result = import_file(
                user=user, stream=stream, filename=media.name, proceeding=proceeding,
                request_id=request_id(version.id, media.path),
                meta=ImportMeta(title=media.name, method=parent.method, received_from=parent.received_from,
                                received_on=parent.received_on, conditions=parent.conditions,
                                origin_proceeding=parent.origin_proceeding),
                synthetic=version.evidence_item.is_synthetic, fallback_kind=DocumentVersion.Kind.OTHER,
                max_bytes=media_files.MAX_MEMBER_BYTES, **known,
            )
            if result.version.blob.sha256 != media.sha256:
                raise AddError("The file read from the export is not the one that was listed; nothing was added.")
            where = locator(media)
            if not FamilyLink.objects.filter(parent_version=version, locator=where).exists():
                FamilyLink.objects.create(
                    parent_version=version, child_item=result.acquisition.evidence_item,
                    child_version=result.version, child_acquisition=result.acquisition,
                    role=FamilyLink.Role.ARCHIVE_MEMBER, locator=where, filename=media.name,
                    occurrence=FamilyLink.objects.filter(parent_version=version).count() + 1,
                )
            added = ChatMediaFile.objects.filter(id=media.id, added_item__isnull=True).update(
                added_item=result.acquisition.evidence_item)
    finally:
        stream.close()
    media.added_item = result.acquisition.evidence_item
    return bool(added) and not result.replayed


def listing(proceeding, source: ChatSource, run) -> dict:
    """Everything the chat view needs: the files with their links, what is unmatched, what is missing."""
    index = ChatMediaIndex.objects.filter(source=source).first()
    allowed = visible.media(proceeding).filter(source=source)
    files = list(allowed.select_related("added_item"))
    # The index describes the whole export. Do not count withheld files or tell the user
    # that a name in the chat was absent from the original when it is only out of scope.
    unavailable = list(ChatMediaFile.objects.filter(source=source, added_item__isnull=False)
                       .exclude(pk__in=allowed).values_list("name", flat=True))
    links = list(ChatMediaLink.objects.filter(source=source, media_id__in=[f.id for f in files]))
    run_id = run.id if run is not None else None
    at = media_links.resolve(links, run_id)
    by_file: dict[int, list[dict]] = {}
    for k in links:
        if k.id in at:
            by_file.setdefault(k.media_id, []).append({
                "id": k.id, "seq": at[k.id], "match": k.match, "match_label": k.get_match_display(),
                "status": k.status, "status_label": k.get_status_display()})
    chat_item = source.version.evidence_item
    chat_flags = scope.flags_for(proceeding, chat_item)
    part_of = {"label": chat_item.label, "title": source.title or chat_item.title}
    added_ids = {f.added_item_id for f in files if f.added_item_id}
    here = set(scope.visible_items(proceeding).filter(id__in=added_ids).values_list("id", flat=True))
    flagged = set(sorted(here)[:FLAGS_MAX])
    own_flags = {f.added_item_id: scope.flags_for(proceeding, f.added_item)
                 for f in files if f.added_item_id in flagged}
    marked = marks.marked_seqs(source, run_id)
    mark_flag = {"code": policy.MESSAGE_MARKED, "label": "Not for court (its message is marked)"}
    out = []
    for f in files:
        mine = by_file.get(f.id, [])
        of_marked = any(k["seq"] in marked and k["status"] in media_links.LIVE for k in mine)
        added = None
        if f.added_item_id:
            own = f.added_item_id in here
            added = {"here": own, "label": f.added_item.label if own else None,
                     "title": f.added_item.title if own else None}
        out.append({
            "id": f.id, "name": f.name, "path": f.path, "size": f.size, "kind": f.kind,
            "kind_label": f.get_kind_display(), "media_type": f.media_type, "sha256": f.sha256, "added": added,
            # Not added: part of the chat, so the chat's flags.
            # A file sent by a marked message follows the mark, until it is an item of its own.
            "flags": own_flags.get(f.added_item_id) if added and added["here"] else
            chat_flags + ([mark_flag] if of_marked and f.added_item_id not in here else []),
            "not_for_court": of_marked and f.added_item_id not in here,
            "links": mine, "matched": any(k["status"] in media_links.LIVE for k in mine),
        })
    done = index is not None and index.status == ChatMediaIndex.Status.DONE
    return {
        "index": {"status": index.status if index else "none",
                  "status_label": index.get_status_display() if index else "Not listed yet",
                  "detail": index.detail if index else "", "entries": max(0, index.entries - len(unavailable)) if index else 0,
                  "skipped": index.skipped if index else [], "finished_at": index.finished_at if index else None},
        "part_of": part_of, "chat_flags": chat_flags, "files": out,
        "unmatched": [f["id"] for f in out if not f["matched"]],
        "missing": media_links.missing_names(run_id, {f.name for f in files}, {
            posixpath.basename(s["path"]): s["reason"] for s in (index.skipped or [])},
            unavailable=set(unavailable)) if done else [],
        "generation": run.generation if run is not None else None,
    }
