"""Scope and privilege enforcement for all AI and MCP read paths.

Every evidence item, document version, anchor, passage, snippet and citation is
checked at read time against ``review.policy.decide(user, proceeding, ..., destination)``.
Nothing is cached: revoking a grant or asserting privilege immediately hides
affected passages and derived snippets for disallowed destinations.
"""

from __future__ import annotations

from django.db.models import Q
from django.http import Http404

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import current_ready_runs
from caseorg_core.documents import scope as doc_scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy

from caseorg_core.ai.models import Snippet


def decide_item(
    user,
    item: EvidenceItem,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    *,
    privilege_override=None,
) -> policy.Decision:
    return policy.decide(
        user,
        proceeding,
        item=item,
        destination=destination,
    )


def decide_version(
    user,
    version: DocumentVersion,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    *,
    privilege_override=None,
) -> policy.Decision:
    return policy.decide(
        user,
        proceeding,
        version=version,
        destination=destination,
    )


def is_item_allowed(
    user,
    item: EvidenceItem,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    *,
    privilege_override=None,
) -> bool:
    return decide_item(user, item, proceeding, destination, privilege_override=privilege_override).allowed


def is_version_allowed(
    user,
    version: DocumentVersion,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    *,
    privilege_override=None,
) -> bool:
    return decide_version(user, version, proceeding, destination, privilege_override=privilege_override).allowed


def anchor_withheld(anchor: Anchor, proceeding: Proceeding, destination: str) -> bool:
    """Case time windows apply to both local and hosted AI, including saved passages."""
    if policy.anchor_blocked(anchor, destination):
        return True
    if destination not in (policy.LOCAL_AI, policy.HOSTED_AI) or anchor.version.kind != DocumentVersion.Kind.CHAT:
        return False
    blocks = [part["block_id"] for part in anchor.segments or [] if part.get("block_id")]
    return bool(out_of_case_scope(proceeding, blocks, version_ids=[anchor.version_id]))


def is_anchor_allowed(
    user,
    anchor: Anchor,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    *,
    privilege_override=None,
) -> bool:
    # A passage over chat messages marked not for court is kept from hosted AI like a privileged item.
    return (
        is_version_allowed(user, anchor.version, proceeding, destination, privilege_override=privilege_override)
        and not anchor_withheld(anchor, proceeding, destination)
    )


def authoritative_quote(anchors: list[Anchor]) -> str:
    parts = [anchor.quote or anchor.description or "" for anchor in anchors]
    return "\n\n".join(part for part in parts if part)


def is_snippet_allowed(
    user,
    snippet: Snippet,
    proceeding: Proceeding,
    destination: str = policy.UI,
    *,
    privilege_override=None,
) -> bool:
    """A snippet is visible only if it belongs to ``proceeding`` and EVERY linked anchor is permitted."""
    if snippet.proceeding_id != proceeding.id:
        return False
    links = list(snippet.snippet_anchors.all())
    if not links or any(link.order != i for i, link in enumerate(links)):
        return False
    if not all(
        is_anchor_allowed(user, link.anchor, proceeding, destination, privilege_override=privilege_override)
        for link in links
    ):
        return False
    # A purge or a partial sync can remove a source link without removing its
    # text from the immutable quote. Never serve the surviving links alone.
    return authoritative_quote([link.anchor for link in links]) == snippet.verbatim_text


def permitted_version_ids(
    user,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    *,
    privilege_override=None,
) -> set[int]:
    """Return DocumentVersion IDs currently permitted for ``(user, proceeding, destination)``."""
    versions = doc_scope.all_visible_versions(proceeding)
    return set(policy.readable_versions(user, proceeding, versions, destination).values_list("pk", flat=True))


def out_of_case_scope(proceeding: Proceeding, block_ids, *, version_ids=None) -> set[int]:
    """Ids among ``block_ids`` of text blocks that are chat messages out of the case scope
    (``chats.services.case_scope``). AI retrieval leaves them out; index building does not, so switching a scope
    window on or off takes effect at once."""
    from caseorg_core.chats.services import case_scope

    return case_scope.out_blocks(proceeding, block_ids, version_ids=version_ids)


def out_of_case_scope_query(proceeding: Proceeding):
    """The same for every block of the case, as a subquery for ``exclude(pk__in=...)``; None when nothing is out."""
    from caseorg_core.chats.services import case_scope

    return case_scope.out_block_query(proceeding)


def readable_blocks(user, proceeding, destination, *, labels=None, ids=None):
    """Fresh permission and current-reading checks for a scan or its shortlist, in batches."""
    versions = doc_scope.all_visible_versions(proceeding)
    if labels is not None:
        versions = versions.filter(evidence_item__label__in=labels)
    if ids is not None:
        versions = versions.filter(pk__in=SourceBlock.objects.filter(pk__in=ids).values("run__version_id"))
    allowed = policy.readable_versions(user, proceeding, versions, destination)
    runs = current_ready_runs(allowed.values_list("pk", flat=True)).select_related("version__evidence_item")
    by_run = {}
    held = set()
    for run in runs.iterator(chunk_size=100):
        by_run[run.pk] = run.version
        held.update(policy.blocked_blocks(run.version, run, destination))
    blocks = SourceBlock.objects.filter(run_id__in=by_run).exclude(pk__in=held)
    if ids is not None:
        blocks = blocks.filter(pk__in=ids)
    excluded = out_of_case_scope_query(proceeding)
    if excluded is not None:
        blocks = blocks.exclude(pk__in=excluded.filter(block_id__isnull=False))
    return by_run, blocks


def filter_ranked_passages(user, proceeding, ranked, destination, *, privilege_override=None):
    """Recheck the shortlist after scoring. A long scan can outlive a grant or a reading."""
    if not ranked:
        return []
    # A block may be sent as several pieces (``item_text``): each piece names where it starts with ``offset``.
    blocks: dict[int, list[dict]] = {}
    for hit in ranked:
        if hit["block_id"] is not None:
            blocks.setdefault(hit["block_id"], []).append(hit)
    snippets = {hit["snippet_id"]: hit for hit in ranked if hit["snippet_id"] is not None}
    keep = set()
    by_run, current = readable_blocks(user, proceeding, destination, ids=blocks.keys())
    for pk, run_id, text in current.values_list("pk", "run_id", "text"):
        version = by_run[run_id]
        for hit in blocks[pk]:
            start = hit.get("offset") or 0
            expected = (text or "")[start:start + 1200]
            if "offset" in hit and len(hit["quote"]) < len(expected):
                expected = expected[:len(hit["quote"])]
            if (hit["version"] == version.number and hit["label"] == version.evidence_item.label
                    and hit["title"] == version.evidence_item.title and hit["quote"] == expected):
                keep.add(hit["passage_id"])

    approved = Snippet.objects.filter(proceeding=proceeding, status=Snippet.Status.APPROVED, pk__in=snippets)
    for snippet in approved:
        hit = snippets[snippet.pk]
        if (hit["explanation"] == snippet.explanation and hit["quote"] == snippet.verbatim_text[:1200]
                and snippet.snippet_anchors.filter(order=0, anchor_id=hit["anchor_id"]).exists()
                and is_snippet_allowed(user, snippet, proceeding, destination, privilege_override=privilege_override)):
            keep.add(hit["passage_id"])
    return [hit for hit in ranked if hit["passage_id"] in keep]


def ui_citations(user, proceeding, records):
    """Resolve a page of question or proposal sources together, with no cross-request cache."""
    result = {row.pk: [] for row in records}
    if not getattr(user, "is_authenticated", False):
        return result
    entries = [(row.pk, c) for row in records for c in row.citations or [] if isinstance(c, dict)]
    anchor_ids = {c["anchor_id"] for _, c in entries if type(c.get("anchor_id")) is int}
    labels = {c["label"] for _, c in entries if not c.get("anchor_id") and isinstance(c.get("label"), str)}
    versions = policy.readable_versions(user, proceeding, doc_scope.all_visible_versions(proceeding), policy.UI)
    anchors = dict(Anchor.objects.filter(pk__in=anchor_ids, version__in=versions)
                   .values_list("pk", "version__evidence_item__label"))
    items = doc_scope.visible_items(proceeding).filter(Q(label__in=labels) | Q(label_aliases__label__in=labels))
    current = {}
    for label, alias in items.values_list("label", "label_aliases__label"):
        current[label] = label
        if alias:
            current.setdefault(alias, label)
    visible = set(versions.filter(evidence_item__label__in=set(current.values()))
                  .values_list("evidence_item__label", "number"))
    for pk, citation in entries:
        anchor = citation.get("anchor_id")
        if anchor is not None:
            label = anchors.get(anchor) if type(anchor) is int else None
        else:
            name = citation.get("label")
            label = current.get(name) if isinstance(name, str) else None
            number = citation.get("version")
            if number is not None and (type(number) is not int or (label, number) not in visible):
                continue
        if label:
            result[pk].append({**citation, "label": label})
    return result


def filter_citations(
    user, proceeding: Proceeding, citations: list[dict], destination: str = policy.UI
) -> list[dict]:
    """Drop any citation whose underlying source version or anchor is no longer permitted."""
    if not citations:
        return []
    out: list[dict] = []
    labels: dict[tuple[str, int | None], str | None] = {}
    anchor_cache: dict[int, bool] = {}

    for cite in citations:
        if not isinstance(cite, dict):
            continue
        anchor_id = cite.get("anchor_id")
        if anchor_id is not None:
            if anchor_id not in anchor_cache:
                anchor = Anchor.objects.select_related("version__evidence_item").filter(
                    id=anchor_id, version__in=doc_scope.all_visible_versions(proceeding)
                ).first()
                anchor_cache[anchor_id] = bool(anchor and is_anchor_allowed(user, anchor, proceeding, destination))
            if anchor_cache[anchor_id]:
                out.append(cite)
            continue

        label = cite.get("label")
        ver_num = cite.get("version")
        if not isinstance(label, str) or not label:
            continue
        if ver_num is not None and (type(ver_num) is not int or ver_num <= 0):
            continue
        key = (label, ver_num)
        if key not in labels:
            labels[key] = None
            try:
                item = doc_scope.item_or_404(proceeding, label)
            except Http404:
                continue
            if ver_num is None:
                allowed = is_item_allowed(user, item, proceeding, destination)
            else:
                version = doc_scope.visible_versions(proceeding, item).filter(number=ver_num).first()
                allowed = version and is_version_allowed(user, version, proceeding, destination)
            if allowed:
                labels[key] = item.label
        if labels[key]:
            out.append({**cite, "label": labels[key]})
    return out
