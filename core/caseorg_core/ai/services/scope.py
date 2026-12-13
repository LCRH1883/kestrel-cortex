"""Scope and privilege enforcement for all AI and MCP read paths.

Every evidence item, document version, anchor, passage, snippet and citation is
checked at read time against ``review.policy.decide(user, proceeding, ..., destination)``.
Nothing is cached: revoking a grant or asserting privilege immediately hides
affected passages and derived snippets for disallowed destinations.
"""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope as doc_scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.review import policy

from caseorg_core.ai.models import Snippet


def _override_sets(proceeding: Proceeding, privilege_override=None) -> tuple[set[int] | None, set[int] | None]:
    """Extract proceeding-scoped item/version ID sets from an AgentPrivilegeOverride, or (None, None)."""
    if privilege_override is None:
        return None, None
    if getattr(privilege_override, "proceeding_id", None) != proceeding.id:
        return None, None
    item_ids = {int(x) for x in (getattr(privilege_override, "evidence_item_ids", None) or []) if isinstance(x, int)}
    ver_ids = {int(x) for x in (getattr(privilege_override, "document_version_ids", None) or []) if isinstance(x, int)}
    return (item_ids or None), (ver_ids or None)


def decide_item(
    user,
    item: EvidenceItem,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    *,
    privilege_override=None,
) -> policy.Decision:
    override_items, override_versions = _override_sets(proceeding, privilege_override)
    return policy.decide(
        user,
        proceeding,
        item=item,
        destination=destination,
        override_item_ids=override_items,
        override_version_ids=override_versions,
    )


def decide_version(
    user,
    version: DocumentVersion,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    *,
    privilege_override=None,
) -> policy.Decision:
    override_items, override_versions = _override_sets(proceeding, privilege_override)
    return policy.decide(
        user,
        proceeding,
        version=version,
        destination=destination,
        override_item_ids=override_items,
        override_version_ids=override_versions,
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
        and not policy.anchor_blocked(anchor, destination)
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
    links = list(snippet.snippet_anchors.select_related("anchor__version__evidence_item").all())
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
    allowed_ids: set[int] = set()
    versions = doc_scope.all_visible_versions(proceeding).select_related("evidence_item").order_by("id")
    for version in versions.iterator(chunk_size=100):
        if is_version_allowed(user, version, proceeding, destination, privilege_override=privilege_override):
            allowed_ids.add(version.id)
    return allowed_ids


def filter_ranked_passages(user, proceeding, ranked, destination, *, privilege_override=None):
    """Recheck the shortlist after scoring. A long scan can outlive a grant or a reading."""
    if not ranked:
        return []
    blocks = {hit["block_id"]: hit for hit in ranked if hit["block_id"] is not None}
    snippets = {hit["snippet_id"]: hit for hit in ranked if hit["snippet_id"] is not None}
    keep = set()
    versions = doc_scope.all_visible_versions(proceeding).filter(
        extraction_runs__blocks__pk__in=blocks,
    ).select_related("evidence_item").distinct()
    for version in versions:
        if not is_version_allowed(user, version, proceeding, destination, privilege_override=privilege_override):
            continue
        run = current_run(version)
        if not run:
            continue
        permitted = blocks.keys() - policy.blocked_blocks(version, run, destination)
        for pk, text in run.blocks.filter(pk__in=permitted).values_list("pk", "text"):
            hit = blocks[pk]
            if (hit["version"] == version.number and hit["label"] == version.evidence_item.label
                    and hit["title"] == version.evidence_item.title and hit["quote"] == (text or "")[:1200]):
                keep.add(hit["passage_id"])

    approved = Snippet.objects.filter(proceeding=proceeding, status=Snippet.Status.APPROVED, pk__in=snippets)
    for snippet in approved:
        hit = snippets[snippet.pk]
        if (hit["explanation"] == snippet.explanation and hit["quote"] == snippet.verbatim_text[:1200]
                and snippet.snippet_anchors.filter(order=0, anchor_id=hit["anchor_id"]).exists()
                and is_snippet_allowed(user, snippet, proceeding, destination, privilege_override=privilege_override)):
            keep.add(hit["passage_id"])
    return [hit for hit in ranked if hit["passage_id"] in keep]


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
