"""For ``documents.item_uses``: drafts and notes whose current text quotes a file, or that link to it."""

from __future__ import annotations

from collections import defaultdict

from django.db.models import F

from caseorg_core.documents import item_uses, scope
from caseorg_core.documents.models import EvidenceItem

from . import policy
from .models import DocumentSourceLink, NoteBlockLink, WorkingDocument


def _titles(user, proceeding, docs) -> dict[int, str]:
    """Titles as the drafts policy shows them. A title can name a source that is hidden here; only a draft with such
    a source, or made from another draft, needs the full decision."""
    sources: dict[int, set[int]] = defaultdict(set)
    for revision_id, version_id in DocumentSourceLink.objects.filter(
            revision__in=[doc.head_id for doc in docs]).values_list("revision_id", "version_id"):
        sources[revision_id].add(version_id)
    visible = set(scope.all_visible_versions(proceeding).filter(pk__in=set().union(*sources.values()))
                  .values_list("pk", flat=True)) if sources else set()
    evaluator = policy.Evaluator(user, proceeding)
    out = {}
    for doc in docs:
        title = doc.title
        if doc.derived_from_id or not sources[doc.head_id] <= visible:
            title = policy.mask_names(title, evaluator.evaluate(doc.head, policy.UI))
        out[doc.id] = title or "Untitled draft"
    return out


def shown(user, proceeding, versions) -> dict[int, list[dict]]:
    """Archived drafts are left out."""
    if user is None:  # titles are masked for a reader
        return {}
    of_version = item_uses.by_item(versions)
    quoting: dict[int, set[int]] = defaultdict(set)  # draft id -> item ids
    linking: dict[int, set[int]] = defaultdict(set)
    for doc_id, version_id in DocumentSourceLink.objects.filter(
            version_id__in=list(of_version), revision__document__proceeding=proceeding,
            revision_id=F("revision__document__head_id")).values_list("revision__document_id", "version_id"):
        quoting[doc_id].update(of_version[version_id])
    labels: dict[str, set[int]] = defaultdict(set)
    for item in EvidenceItem.objects.filter(pk__in=list(versions)).prefetch_related("label_aliases"):
        for label in (item.label, *(alias.label for alias in item.label_aliases.all())):
            labels[label].add(item.pk)
    for doc_id, ref in NoteBlockLink.objects.filter(
            document__proceeding=proceeding, target_ref__in=list(labels),
            target_kind__in=[NoteBlockLink.TargetKind.EVIDENCE, NoteBlockLink.TargetKind.CORRESPONDENCE],
            ).values_list("document_id", "target_ref"):
        linking[doc_id].update(labels[ref])
    if not quoting and not linking:
        return {}
    docs = list(
        WorkingDocument.objects.filter(proceeding=proceeding, archived_at__isnull=True, head__isnull=False,
                                       id__in=[*quoting, *linking])
        .select_related("head__document").order_by("title", "id")
    )
    titles = _titles(user, proceeding, docs)
    out: dict[int, list[dict]] = defaultdict(list)
    for doc in docs:
        for item_id in quoting[doc.id] | linking[doc.id]:
            how = "quotes this file" if item_id in quoting[doc.id] else "links to this file"
            out[item_id].append(item_uses.use(
                doc.kind, item_uses.WRITING, titles[doc.id], f"/c/{proceeding.code}/drafts/{doc.id}", record=doc.id,
                detail=f"{doc.get_kind_display()} · {how}", heading="Drafts"))
    return out
