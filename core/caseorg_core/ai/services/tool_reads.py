"""The tools that read the case: search, passages, claims, evidence uses, binder locations and authorities.

Each one checks ``review.policy`` for the user, the proceeding and the destination. Import from ``tools.py``.
"""

from __future__ import annotations

from typing import Any

from caseorg_core.cases import extensions
from caseorg_core.cases.groups import claim_side_texts
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope as doc_scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy

from caseorg_core.ai.services import embeddings as embedding_service
from caseorg_core.ai.services import scope as ai_scope

MAX_PASSAGE_CHARS = 4000
MAX_LIST_ITEMS = 25


def _clamp(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _tool_search_case(
    args: dict, *, user, proceeding: Proceeding, destination: str, privilege_override=None, **_
) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    limit = _clamp(args.get("limit"), 1, 20, 8)
    if not query:
        return {"results": [], "count": 0}
    passages = embedding_service.hybrid_retrieve(
        user, proceeding, query, destination=destination, limit=limit, privilege_override=privilege_override
    )
    return {"results": passages, "count": len(passages)}


def _passage_number(value):
    """Some local models encode integer tool arguments as JSON strings."""
    if isinstance(value, str) and 1 <= len(value) <= 19 and value.isascii() and value.isdecimal():
        return int(value)
    return value


def _tool_open_passage(
    args: dict, *, user, proceeding: Proceeding, destination: str, privilege_override=None, **_
) -> dict[str, Any]:
    label = str(args.get("label") or "").strip()
    ver_num = _passage_number(args.get("version", 1))
    page = _passage_number(args.get("page", 1))
    offset = _passage_number(args.get("offset", 0))
    block_id = _passage_number(args.get("block_id"))
    if any(type(n) is not int or not 1 <= n <= 2147483647 for n in (ver_num, page)) or (
        block_id is not None and (type(block_id) is not int or not 1 <= block_id <= 2**63 - 1)
    ) or type(offset) is not int or offset < 0:
        return {"error": "Invalid version, page, block or offset."}
    limit_chars = _clamp(args.get("limit_chars"), 100, MAX_PASSAGE_CHARS, 2000)
    if not label:
        return {"error": "label is required"}

    item = doc_scope.named_item(proceeding, label)
    if item is None:
        return {"error": "Document not found or not permitted in this scope."}
    version = doc_scope.visible_versions(proceeding, item).filter(number=ver_num).first()
    if version is None:
        return {"error": "Document version not found or not permitted in this scope."}

    decision = ai_scope.decide_version(
        user, version, proceeding, destination=destination, privilege_override=privilege_override
    )
    if not decision.allowed:
        return {"error": f"Access denied for destination {destination} ({decision.reason_code})."}

    run = current_run(version)
    if run is None:
        return {"error": "No READY extraction run for this document version."}

    if block_id is not None:
        block = run.blocks.filter(pk=block_id).first()
    else:
        block = run.blocks.filter(page=page).first()
        if block is None and not run.blocks.filter(page__isnull=False).exists():
            block = run.blocks.filter(page__isnull=True, order=page - 1).first()
    if block is None:
        return {"error": f"Page {page} not found."}

    if block.id in policy.blocked_blocks(version, run, destination):
        return {"error": f"Access denied for destination {destination} ({policy.MESSAGE_MARKED})."}
    if block.id in ai_scope.out_of_case_scope(proceeding, [block.id], version_ids=[version.id]):
        return {"error": "This chat message is out of the case scope (a scope window leaves it out)."}
    text = block.text or ""
    if offset > len(text):
        return {"error": "Offset exceeds the length of this passage."}
    truncated = len(text) > offset + limit_chars
    return {
        "passage_id": f"block:{block.id}",
        "label": item.label,
        "title": item.title,
        "version": version.number,
        "page": block.page or block.page_hint or block.order + 1,
        "block_id": block.id,
        "offset": offset,
        "next_offset": offset + limit_chars if truncated else None,
        "text": text[offset:offset + limit_chars],
        "truncated": truncated,
        "total_chars": len(text),
    }


def _tool_get_claim_brief(
    args: dict, *, user, proceeding: Proceeding, destination: str, privilege_override=None, **_
) -> dict[str, Any]:
    claim_local_id = str(args.get("claim_local_id") or "").strip()
    if not claim_local_id:
        return {"error": "claim_local_id is required"}

    claim = (
        ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id)
        .select_related("advanced_by__party")
        .prefetch_related("positions__party__party", "paragraph_links__paragraph__version")
        .first()
    )
    if claim is None:
        return {"error": f"Claim {claim_local_id!r} not found in proceeding {proceeding.code}."}

    positions = list(claim.positions.all())
    show_kept(([claim], "advanced_by"), (positions, "party"))
    uses = extensions.visible_uses(proceeding, claim=claim)
    permitted_uses = []
    for u in uses:
        if not ai_scope.is_anchor_allowed(
            user, u.anchor, proceeding, destination=destination, privilege_override=privilege_override
        ):
            continue
        if len(permitted_uses) == MAX_LIST_ITEMS:
            break
        permitted_uses.append({
            "use_id": u.id,
            "direction": u.direction,
            "label": u.evidence_item.label,
            "version": u.anchor.version.number,
            "page": u.anchor.page_start,
            "anchor_id": u.anchor_id,
            "quote": (u.anchor.quote or "")[:500],
            "explanation": (u.explanation or "")[:500],
        })

    return {
        "proceeding": proceeding.code,
        "local_id": claim.local_id,
        "title": claim.title,
        "status": claim.status,
        "advanced_by": claim.advanced_by.party.display_name if claim.advanced_by_id else "",
        **claim_side_texts(claim),
        "positions": [
            {
                "party": p.party.party.display_name,
                "stance": p.stance,
                "summary": (p.summary or "")[:400],
            }
            for p in positions
        ],
        "evidence_uses": permitted_uses[:MAX_LIST_ITEMS],
    }


def _tool_list_evidence_uses(
    args: dict, *, user, proceeding: Proceeding, destination: str, privilege_override=None, **_
) -> dict[str, Any]:
    claim_local_id = str(args.get("claim_local_id") or "").strip()
    limit = _clamp(args.get("limit"), 1, MAX_LIST_ITEMS, 20)
    filters: dict[str, Any] = {}
    if claim_local_id:
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id).first()
        if claim is None:
            return {"uses": [], "count": 0}
        filters["claim"] = claim

    uses = extensions.visible_uses(proceeding, **filters)
    out = []
    for u in uses:
        if not ai_scope.is_anchor_allowed(
            user, u.anchor, proceeding, destination=destination, privilege_override=privilege_override
        ):
            continue
        out.append({
            "use_id": u.id,
            "claim": u.claim.local_id if u.claim_id else None,
            "proposition": u.proposition.local_id if u.proposition_id else None,
            "direction": u.direction,
            "label": u.evidence_item.label,
            "version": u.anchor.version.number,
            "page": u.anchor.page_start,
            "anchor_id": u.anchor_id,
            "quote": (u.anchor.quote or "")[:400],
            "explanation": (u.explanation or "")[:400],
        })
        if len(out) >= limit:
            break
    return {"uses": out, "count": len(out)}


def _tool_resolve_binder_location(
    args: dict, *, user, proceeding: Proceeding, destination: str, privilege_override=None, **_
) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    if not query:
        return {"error": "query is required"}
    res = extensions.resolve_location(proceeding, query)
    # UI resolution also includes item metadata, aliases, notes and claim uses.
    # Return only locations backed by an exact permitted version.
    candidates = res.get("candidates", [])
    labels = {row.get("label") for row in candidates}
    versions = doc_scope.all_visible_versions(proceeding).filter(
        evidence_item__label__in=labels,
    ).select_related("evidence_item")
    permitted = {(v.evidence_item.label, v.number) for v in versions
                 if ai_scope.is_version_allowed(user, v, proceeding, destination)}
    fields = ("label", "version", "source_page", "edition", "binder", "volume", "tab", "leaf", "printed_label")
    rows = [{key: row.get(key) for key in fields} for row in candidates
            if (row.get("label"), row.get("version")) in permitted]
    return {"kind": res["kind"] if rows else "none", "candidates": rows[:MAX_LIST_ITEMS]}


def _tool_list_authority_pinpoints(
    args: dict, *, user, proceeding: Proceeding, destination: str, privilege_override=None, **_
) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    limit = _clamp(args.get("limit"), 1, MAX_LIST_ITEMS, 15)
    rows = extensions.list_authorities(proceeding, query, include_notes=False)[:limit]
    out = []
    for row in rows:
        detail = extensions.authority_detail(row["id"], proceeding)
        pins = []
        for pin in detail.get("pinpoints", []):
            pin_copy = {
                "pinpoint_id": pin["id"],
                "label": pin["label"],
                "proposition": (pin.get("proposition") or "")[:400],
            }
            # Only include anchored quote if copy is permitted for destination
            src = pin.get("source")
            if src and src.get("label"):
                ver = DocumentVersion.objects.filter(
                    evidence_item=doc_scope.find_item(proceeding, src["label"]), number=src.get("version", 1)
                ).first()
                if ver and ai_scope.is_version_allowed(
                    user, ver, proceeding, destination=destination, privilege_override=privilege_override
                ):
                    pin_copy["source"] = {"label": src["label"], "version": ver.number}
                    pin_copy["quote"] = (src.get("quote") or pin.get("quote") or "")[:400]
            pins.append(pin_copy)
        out.append({
            "authority_id": row["id"],
            "citation": row.get("citation") or row.get("style_of_cause"),
            "neutral_citation": row.get("neutral_citation", ""),
            "court": row.get("court", ""),
            "year": row.get("year"),
            "pinpoints": pins[:10],
        })
    return {"authorities": out, "count": len(out)}
