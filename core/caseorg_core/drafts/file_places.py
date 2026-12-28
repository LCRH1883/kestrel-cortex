"""For ``documents.file_places``: drafts and notes whose current text quotes or cites a file."""

from __future__ import annotations

from django.db.models import F

from caseorg_core.documents import scope

from . import policy
from .models import DocumentSourceLink


def places(user, proceeding, version_ids: set[int]) -> dict[int, list[dict]]:
    current = DocumentSourceLink.objects.filter(
        revision__document__proceeding=proceeding, revision_id=F("revision__document__head_id"))
    quoted: dict[int, dict] = {}  # version id -> {document id: document}
    revisions = {}
    for link in current.filter(version_id__in=version_ids).select_related("revision__document"):
        doc = link.revision.document
        quoted.setdefault(link.version_id, {})[doc.id] = doc
        revisions[doc.id] = link.revision
    if not quoted:
        return {}
    # A title can name a source that is hidden here. Only those drafts need the full decision.
    sources: dict[int, set[int]] = {}
    for document_id, version_id in current.filter(revision__document__in=revisions).values_list(
            "revision__document_id", "version_id"):
        sources.setdefault(document_id, set()).add(version_id)
    visible = set(scope.all_visible_versions(proceeding).filter(pk__in=set().union(*sources.values()))
                  .values_list("pk", flat=True))
    evaluator = policy.Evaluator(user, proceeding)
    names = {}
    for document_id, revision in revisions.items():
        doc = revision.document
        title = doc.title
        if doc.derived_from_id or not sources[document_id] <= visible:
            title = policy.mask_names(title, evaluator.evaluate(revision, policy.UI))
        names[document_id] = f"{doc.get_kind_display()} “{title}”" + (" (archived)" if doc.archived_at else "")
    return {
        version_id: [{"name": names[i], "url": f"/c/{proceeding.code}/drafts/{i}"} for i in sorted(docs)]
        for version_id, docs in quoted.items()
    }
