"""Scoped search provider for the Case Document Register (families and paragraph anchors)."""

from __future__ import annotations

from django.db.models import Prefetch, Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_core.extraction.pdf import normalize_for_search

from .models import DocumentFamily, DocumentFamilyVersion
from .visibility import visible_family_versions, visible_paragraphs

_QUOTES = "\"'“”‘’「」『』"
_HISTORICAL_STATUSES = frozenset(
    {
        DocumentFamilyVersion.Status.SUPERSEDED,
        DocumentFamilyVersion.Status.HISTORICAL,
    }
)


def _is_quoted(q: str) -> bool:
    q = (q or "").strip()
    return len(q) >= 2 and q[0] in _QUOTES and q[-1] in _QUOTES


def _matches(haystack_norm: str, normalized: str, tokens: list[str], literal: bool) -> bool:
    if literal:
        return normalized in haystack_norm
    return all(t in haystack_norm for t in tokens)


def search_case_documents(
    *, user, proceeding: Proceeding, query: str, normalized: str, limit: int
) -> list[dict]:
    """Search registered document families and paragraph anchors strictly within ``proceeding``."""
    tokens = [t for t in (normalized or "").split() if t]
    if not tokens:
        return []
    literal = _is_quoted(query)
    hits: list[dict] = []

    # As in the register, an empty family is visible, but a family with only restricted
    # versions is hidden. Its label must never point to an inaccessible current version.
    permitted = visible_family_versions(proceeding)
    families = (
        DocumentFamily.objects.filter(proceeding=proceeding)
        .filter(Q(versions__isnull=True) | Q(versions__in=permitted))
        .distinct()
        .select_related("doc_type", "party__party")
        .prefetch_related(Prefetch("versions", queryset=permitted, to_attr="permitted_versions"))
    )
    show_kept((families, "party"))
    for fam in families:
        dt = fam.doc_type
        form_num = (fam.form_number_override or dt.form_number or "").strip()
        aliases = [str(a) for a in (dt.aliases or []) if a]
        parts = [
            fam.display_label,
            fam.official_title,
            fam.short_name,
            *(fam.other_names or []),
            fam.notes,
            fam.branch,
            fam.get_branch_display(),
            dt.name,
            dt.code,
            form_num,
            f"Form {form_num}" if form_num else "",
            *aliases,
            fam.party.party.display_name if fam.party_id else "",
        ]
        hay = normalize_for_search(" ".join(p for p in parts if p))
        if not _matches(hay, normalized, tokens, literal):
            continue

        score = sum(hay.count(t) for t in tokens) + 2
        if form_num and normalize_for_search(form_num) in normalized:
            score += 6
        if normalize_for_search(dt.code) == normalized or any(
            normalize_for_search(a) == normalized for a in aliases
        ):
            score += 5
        if normalized in normalize_for_search(fam.display_label):
            score += 4

        versions = fam.permitted_versions
        curr = next((v for v in versions if v.is_current), versions[-1] if versions else None)
        ver_tag = f"v{curr.version_number}" if curr else ""
        label_bits = [f"Form {form_num}" if form_num else "", dt.name, ver_tag]
        label = " · ".join(b for b in label_bits if b)
        snippet_bits = [fam.official_title if fam.official_title and fam.official_title != fam.display_label else "", fam.notes]
        snippet = " — ".join(b for b in snippet_bits if b) or label

        hits.append(
            {
                "kind": "case_document",
                "id": f"family-{fam.id}",
                "title": fam.display_label,
                "label": label,
                "snippet": snippet[:240],
                "url": f"/c/{proceeding.code}/documents/{fam.id}",
                "score": score,
                "family_id": fam.id,
            }
        )

    paragraphs = (
        visible_paragraphs(proceeding).filter(left_out=False)  # a left-out row (title page) is not searched
        .select_related("family_version__family__doc_type")
        .order_by("family_version__family_id", "-family_version__version_number", "order", "id")
    )
    for para in paragraphs:
        ver = para.family_version
        fam = ver.family
        clean_num = (para.label or "").strip().lstrip("¶").strip()
        para_body = para.effective_text or ""  # without what an amendment struck out
        para_loc = f"{para.part} ¶{clean_num}".strip() if clean_num else para.part.strip()
        parts = [
            para.part,
            clean_num,
            f"¶{clean_num}" if clean_num else "",
            para_body,
            fam.display_label,
            f"v{ver.version_number}",
        ]
        hay = normalize_for_search(" ".join(p for p in parts if p))
        if not _matches(hay, normalized, tokens, literal):
            continue

        is_historical = ver.status in _HISTORICAL_STATUSES
        hist_tag = " [Historical]" if is_historical else ""
        score = sum(hay.count(t) for t in tokens) + (1 if is_historical else 3)
        if clean_num and normalize_for_search(clean_num) in normalized:
            score += 5

        title = f"{fam.display_label} v{ver.version_number} · {para_loc}{hist_tag}"
        label = f"v{ver.version_number}{hist_tag} · {para_loc}"
        hits.append(
            {
                "kind": "case_document",
                "id": f"para-{para.id}",
                "title": title,
                "label": label,
                "snippet": para_body[:240],
                "url": f"/c/{proceeding.code}/documents/{fam.id}",
                "score": score,
                "family_id": fam.id,
                "version_id": ver.id,
                "version_number": ver.version_number,
                "version_status": ver.status,
                "is_historical": is_historical,
                "paragraph_id": para.id,
            }
        )

    hits.sort(key=lambda h: -(h.get("score") or 0))
    return hits[:limit]
