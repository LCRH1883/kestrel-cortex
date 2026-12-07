"""Scope and privilege enforcement for all AI and MCP read paths.

Every evidence item, document version, anchor, passage, snippet and citation is
checked at read time against ``review.policy.decide(user, proceeding, ..., destination)``.
Nothing is cached: revoking a grant or asserting privilege immediately hides
affected passages and derived snippets for disallowed destinations.
"""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope as doc_scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.review import policy

from caseorg_core.ai.models import Snippet


def decide_item(user, item: EvidenceItem, proceeding: Proceeding, destination: str = policy.LOCAL_AI) -> policy.Decision:
    return policy.decide(user, proceeding, item=item, destination=destination)


def decide_version(
    user, version: DocumentVersion, proceeding: Proceeding, destination: str = policy.LOCAL_AI
) -> policy.Decision:
    return policy.decide(user, proceeding, version=version, destination=destination)


def is_item_allowed(user, item: EvidenceItem, proceeding: Proceeding, destination: str = policy.LOCAL_AI) -> bool:
    return decide_item(user, item, proceeding, destination).allowed


def is_version_allowed(
    user, version: DocumentVersion, proceeding: Proceeding, destination: str = policy.LOCAL_AI
) -> bool:
    return decide_version(user, version, proceeding, destination).allowed


def is_anchor_allowed(user, anchor: Anchor, proceeding: Proceeding, destination: str = policy.LOCAL_AI) -> bool:
    return is_version_allowed(user, anchor.version, proceeding, destination)


def is_snippet_allowed(user, snippet: Snippet, proceeding: Proceeding, destination: str = policy.UI) -> bool:
    """A snippet is visible only if it belongs to ``proceeding`` and EVERY linked anchor is permitted."""
    if snippet.proceeding_id != proceeding.id:
        return False
    links = list(snippet.snippet_anchors.select_related("anchor__version__evidence_item").all())
    if not links:
        return False
    return all(is_anchor_allowed(user, link.anchor, proceeding, destination) for link in links)


def permitted_version_ids(user, proceeding: Proceeding, destination: str = policy.LOCAL_AI) -> set[int]:
    """Return DocumentVersion IDs currently permitted for ``(user, proceeding, destination)``."""
    visible_items = doc_scope.visible_items(proceeding)
    allowed_ids: set[int] = set()
    versions = (
        DocumentVersion.objects.filter(evidence_item__in=visible_items)
        .select_related("evidence_item")
        .order_by("id")
    )
    for version in versions:
        if is_version_allowed(user, version, proceeding, destination):
            allowed_ids.add(version.id)
    return allowed_ids


def filter_citations(
    user, proceeding: Proceeding, citations: list[dict], destination: str = policy.UI
) -> list[dict]:
    """Drop any citation whose underlying source version or anchor is no longer permitted."""
    if not citations:
        return []
    out: list[dict] = []
    version_cache: dict[tuple[str, int], bool] = {}
    anchor_cache: dict[int, bool] = {}

    for cite in citations:
        if not isinstance(cite, dict):
            continue
        anchor_id = cite.get("anchor_id")
        if anchor_id is not None:
            if anchor_id not in anchor_cache:
                anchor = Anchor.objects.select_related("version__evidence_item").filter(id=anchor_id).first()
                anchor_cache[anchor_id] = bool(anchor and is_anchor_allowed(user, anchor, proceeding, destination))
            if anchor_cache[anchor_id]:
                out.append(cite)
            continue

        label = cite.get("label")
        ver_num = cite.get("version")
        if label and ver_num:
            key = (str(label), int(ver_num))
            if key not in version_cache:
                version = (
                    DocumentVersion.objects.select_related("evidence_item")
                    .filter(evidence_item__label=label, number=ver_num)
                    .first()
                )
                version_cache[key] = bool(version and is_version_allowed(user, version, proceeding, destination))
            if version_cache[key]:
                out.append(cite)
    return out
