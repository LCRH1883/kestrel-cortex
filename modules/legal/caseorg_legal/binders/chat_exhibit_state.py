"""The state of the sources of exhibit copies, read once per request.

A list of copies asks the same questions again and again: is this chat visible here, is it tagged, restricted or
sealed, which of its messages are marked, which files did it send. ``Reader`` answers each question once and keeps the
answer for the rest of the request, so a page of copies costs a few queries per source chat (and reading), not per
copy, and nothing per evidence item that is not a copy. Nothing is kept between requests: every request reads the
grants, tags, restrictions and marks in force through ``documents.scope`` and ``review.policy``.
"""

from __future__ import annotations

import hashlib

from django.db.models import Prefetch, Q, QuerySet

from caseorg_core.chats.models import ChatMediaLink, ChatSource
from caseorg_core.chats.services import marks, media_links, translations, visible
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review import policy

from .models import ChatExhibit, ChatExhibitSource


def records() -> QuerySet[ChatExhibit]:
    """Copies with everything a list row needs, so a row asks nothing more about the copy itself."""
    sources = ChatExhibitSource.objects.select_related("source_version__evidence_item").order_by("id")
    return (ChatExhibit.objects.select_related("evidence_item", "version", "created_by", "excerpt", "proceeding")
            .prefetch_related(Prefetch("source_rows", queryset=sources)))


def rows_of(exhibit: ChatExhibit) -> list[ChatExhibitSource]:
    if "source_rows" in getattr(exhibit, "_prefetched_objects_cache", {}):
        return list(exhibit.source_rows.all())
    return list(exhibit.source_rows.select_related("source_version__evidence_item").order_by("id"))


def media_key(media, seq: int) -> str:
    """Stable within this source reading. Reconfirming the exact same link restores it."""
    return hashlib.sha256(f"{seq}:{media.path_sha256}:{media.sha256}".encode()).hexdigest()


def translation_files(layers) -> list[dict]:
    """Keep stable file references inside the copy's facts, independent of local layer IDs."""
    files = []
    for layer in layers:
        ref = translations.origin(layer)
        if layer.imported_version_id:
            version = layer.imported_version
            ref = {"evidence": str(version), "sha256": version.blob.sha256}
        if ref:
            stored = {"evidence": ref["evidence"], "sha256": ref["sha256"]}
            if stored not in files:
                files.append(stored)
    return files


class Reader:
    def __init__(self):
        self._memo: dict[tuple, object] = {}

    def _once(self, key: tuple, read):
        if key not in self._memo:
            self._memo[key] = read()
        return self._memo[key]

    def visible(self, proceeding, version: DocumentVersion) -> bool:
        return self._once(("visible", proceeding.id, version.id), lambda: scope.visible_versions(
            proceeding, version.evidence_item).filter(id=version.id).exists())

    def items_here(self, proceeding, item_ids) -> set[int]:
        """Which of these items the proceeding can see, in one query for all of them."""
        ids = frozenset(item_ids)
        return self._once(("items", proceeding.id, ids), lambda: set(
            scope.visible_items(proceeding).filter(id__in=ids).values_list("id", flat=True)))

    def block(self, proceeding, *, version: DocumentVersion | None = None,
              item: EvidenceItem | None = None) -> str | None:
        """``policy.shared_use_block``: a privilege flag, restricted, sealed, no_grant, or None."""
        key = ("block", proceeding.id, "v" if version is not None else "i", (version or item).id)
        return self._once(key, lambda: policy.shared_use_block(proceeding, item=item, version=version))

    def media_here(self, proceeding, chat):
        return self._once(("media", proceeding.pk, chat.pk), lambda: set(
            visible.media(proceeding).filter(source=chat).values_list("pk", flat=True)))

    def translation_inputs(self, exhibit):
        """Older copies recorded just the chosen layer. Resolve it only in the original chat and case."""
        if "translation_files" in exhibit.facts:
            return exhibit.facts["translation_files"]
        ids = frozenset(s["layer"] for s in exhibit.sources if s.get("layer"))
        if not ids:
            return []
        versions = frozenset(row.source_version_id for row in rows_of(exhibit))

        def read():
            layers = visible.layers(exhibit.proceeding).filter(pk__in=ids, source__version_id__in=versions)
            return translation_files(layers) if len(layers) == len(ids) else None

        return self._once(("layers", exhibit.proceeding_id, versions, ids), read)

    def translation_version(self, proceeding, ref):
        key = ("translation", proceeding.pk, ref["evidence"], ref["sha256"])
        return self._once(key, lambda: visible.translation_file(
            proceeding, ref["evidence"], ref["sha256"]).select_related("evidence_item").first())

    def lost_since(self, proceeding, item: EvidenceItem, made_at) -> bool:
        """This case used the item and its use was withdrawn after ``made_at`` (a withdrawal with no date counts)."""
        return self._once(("lost", proceeding.id, item.id, made_at), lambda: UseGrant.objects.filter(
            acquisition__evidence_item=item, proceeding=proceeding, status=UseGrant.Status.REVOKED)
            .filter(Q(reviewed_at__isnull=True) | Q(reviewed_at__gt=made_at)).exists())

    def chat(self, version_id: int) -> ChatSource | None:
        return self._once(("chat", version_id), lambda: ChatSource.objects.filter(version_id=version_id).first())

    def run_id(self, version: DocumentVersion, generation: int) -> int | None:
        return self._once(("run", version.id, generation), lambda: (
            version.extraction_runs.filter(generation=generation).values_list("id", flat=True).order_by("-id").first()))

    def marked(self, chat: ChatSource, run_id: int) -> set[int]:
        """Numbers of the messages of this reading that carry a "not for court" mark in force."""
        return self._once(("marked", chat.id, run_id), lambda: set(policy.marked_messages(chat, run_id=run_id)))

    def files(self, chat: ChatSource, run_id: int) -> list[tuple[ChatMediaLink, int]]:
        """Confirmed files, including original ZIP members that have not become separate items."""
        def read():
            links = list(ChatMediaLink.objects.filter(source=chat, status=ChatMediaLink.Status.CONFIRMED)
                         .select_related("media__added_item").order_by("media__name", "id"))
            at = media_links.resolve(links, run_id) if links else {}
            return [(k, at[k.id]) for k in links if k.id in at]
        return self._once(("files", chat.id, run_id), read)

    def printed(self, row: ChatExhibitSource, chat: ChatSource, run_id: int, made_at, recorded):
        """Match only printed links. Older copies have just a time and a range to check against."""
        if recorded == []:
            return [], False
        links = [(k, seq) for k, seq in self.files(chat, run_id) if row.from_seq <= seq <= row.to_seq]
        if recorded is None:
            return [k.media for k, _ in links if k.media.added_item_id and k.created_at <= made_at
                    and (k.decided_at is None or k.decided_at <= made_at)], False
        current = {media_key(k.media, seq): k.media for k, seq in links}
        matched = [current[key] for key in recorded if key in current]
        return [f for f in matched if f.added_item_id], len(matched) != len(recorded)


def span(row: ChatExhibitSource) -> str:
    return marks.runs_text(range(row.from_seq, row.to_seq + 1))
