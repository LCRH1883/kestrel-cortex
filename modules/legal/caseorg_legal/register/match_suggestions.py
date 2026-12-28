"""Suggested allegations and answers for the paragraphs of a pleading version."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date

from django.db.models import Prefetch, Q

from caseorg_core.cases.models import ClaimIssue, Proceeding

from .visibility import current_pleading_versions, permitted_pleading_paragraphs
from .models import (
    DocumentClass, DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ParagraphClaimLink, ResponseMatch,
)
from .paragraph_references import ParagraphIndex
from .paragraph_words import (
    _content_tokens, _normalize_para_label, _normalize_para_text, _read_refs,
)


# A prefilled response must be the writer's direct, unqualified position. In particular,
# a partial denial does not say which of the other facts, if any, the writer admits.
_UNCERTAIN = re.compile(
    r"""[?"“”‘]|(?<!\w)'|\b(?:not|never|neither|nor|cannot|unable|unwilling|refus\w*|fail\w*|"""
    r"untrue|false|insufficient|without|no admission|no denial|non[- ]admission|"
    r"except|excluding|save|but|however|subject to|other than|insofar|to the extent|only|"
    r"if|unless|assuming|alternatively|may|might|could|would|should|will|"
    r"alleges?|alleged (?:that|to)|says?|said|state(?:s|d)? that|claims? that|reported|reportedly|contends?|"
    r"disputes?|whether|no one|according to|previous|to (?:admit|deny)|asserts?|quotes?|quoted|witness|"
    r"(?:letter|email|document)\s+(?:admits?|denies|reads?)|previously|formerly|withdraw\w*)\b|"
    r"\b\w+n['’]t\b"
)
_PARTIAL = re.compile(r"\b(?:(?:only )?in part(?!\s+(?:\d|[ivxlcdm]+\b|[a-z]\b))|partly|partially|part of)\b")


def _infer_stance(text: str) -> str | None:
    low = " ".join((text or "").casefold().split())
    partial = _PARTIAL.search(low)
    if _UNCERTAIN.search(_PARTIAL.sub("", low)):
        return None
    has_admit = bool(re.search(r"\badmit(?:s|ted|ting)?\b", low))
    has_deny = bool(re.search(r"\bden(?:y|ies|ied|ying)\b", low))
    has_no_know = bool(re.search(r"\b(?:no knowledge|outside (?:\S+ ){0,4}knowledge)\b", low))
    if sum((has_admit, has_deny, has_no_know)) != 1:
        return None
    if partial:
        return ResponseMatch.Stance.PARTLY if has_admit else None
    if has_no_know:
        return ResponseMatch.Stance.NO_KNOWLEDGE
    return ResponseMatch.Stance.DENIES if has_deny else ResponseMatch.Stance.ADMITS


def _leading_int(label: str) -> int | None:
    m = re.match(r"^(\d{1,6})(?!\d)", _normalize_para_label(label))
    return int(m.group(1)) if m else None


def _resolve_para_ref(ref: str, target_paras: list[ParagraphAnchor]) -> list[ParagraphAnchor]:
    return ParagraphIndex(target_paras).resolve(ref)


def _ref_hits(paragraphs: list[ParagraphAnchor], tparas: list[ParagraphAnchor]) -> int:
    """How many complete paragraph references in the response resolve in this pleading."""
    index = ParagraphIndex(tparas)
    return sum(bool(index.resolve(ref, part)) for p in paragraphs for ref, part in _read_refs(p.effective_text)[0])


def _one_target_per_type(paragraphs, target_entries):
    """Without a related document, a response citing "paragraph 3" would match every claim of the
    same type (e.g. a duplicate import). Keep, per document type, the one its references fit best;
    on a tie, the one whose paragraphs carry allegations (where positions get recorded), then the
    newest. Types its references don't fit at all are kept whole for keyword matching."""
    by_type: dict[int, list] = {}
    for entry in target_entries:
        by_type.setdefault(entry[0].doc_type_id, []).append(entry)
    kept = []
    for entries in by_type.values():
        # The operative text and its supplements belong to the same pleading.
        families = {}
        for entry in entries:
            families.setdefault(entry[0].id, []).append(entry)
        scored = [(_ref_hits(paragraphs, [p for e in group for p in e[2]]), group[0]) for group in families.values()]
        best = max(score for score, _ in scored)
        if len(entries) == 1 or best == 0:
            kept.extend(entries)
            continue
        top = [e for score, e in scored if score == best]
        linked = {
            e[1].id: ParagraphClaimLink.objects.filter(paragraph__family_version=e[1]).count() for e in top
        }
        top.sort(key=lambda e: (linked[e[1].id], e[1].meaningful_date or date.min, e[0].id))
        kept.extend(families[top[-1][0].id])
    return kept


def _excerpt(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _review_key(row: dict, source: str, targets: list[str]) -> str:
    """Includes the full wording, even when the review shows only the opening lines."""
    data = json.dumps([row, source, targets], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _answers(common, family, version, targets, stance, index, *, explicit, source, uncertain=False):
    # A bare reference can mean ¶1 of the facts or ¶1 of the relief. Also let the
    # reviewer answer each paragraph separately if one sentence states several positions.
    different_parts = len({p.part for p in targets}) > 1
    separate = uncertain or different_parts or not stance or not explicit
    for group in ([[p] for p in targets] if separate else [targets]):
        labels = [index.display(p) for p in group]
        words = [p.effective_text.strip() for p in group]
        row = {
            **common, "kind": "response_match",
            "confidence": "high" if explicit and not different_parts and not uncertain else "medium",
            "reason": ("One or more references are missing or ambiguous. Check this paragraph separately."
                       if uncertain else f"Refers to {', '.join(labels)} of {family.display_label}" if explicit
                       else f"Keyword overlap with {family.display_label}"),
            "target_family_id": family.id, "target_family_title": family.display_label,
            "target_version_id": version.id, "target_version_number": version.version_number,
            "target_paragraph_ids": [p.id for p in group], "target_paragraph_labels": labels,
            "target_passages": [_excerpt(text, 360) for text in words],
        }
        if stance and not separate:
            row["suggested_stance"] = stance
        row["review_key"] = _review_key(row, source, words)
        yield row


def suggest_version_matches(
    proceeding: Proceeding, family: DocumentFamily, version: DocumentFamilyVersion
) -> dict:
    """Propose read-only claim-link and response-match suggestions for ``version`` paragraphs."""
    result = {"version_id": version.id, "version_number": version.version_number,
              "extraction_method": "local_rule_matcher", "suggestions": []}
    active = current_pleading_versions(proceeding)
    if not active.filter(pk=version.pk).exists():
        return result
    eligible = permitted_pleading_paragraphs(proceeding, active).filter(
        left_out=False, kind=ParagraphAnchor.Kind.PARAGRAPH,
    )
    paragraphs = list(
        eligible.filter(family_version=version)
        .prefetch_related("claim_links")
        .order_by("order", "id")
    )
    claims = list(ClaimIssue.objects.filter(proceeding=proceeding).exclude(
        status__in=ClaimIssue.NOT_ADVANCED,
    ).order_by("order", "local_id"))

    other_families_qs = (
        DocumentFamily.objects.filter(proceeding=proceeding)
        .exclude(id=family.id)
        .filter(
            Q(doc_type__is_pleading=True)
            | Q(home_class=DocumentClass.PLEADINGS)
            | Q(id=family.related_family_id)
        )
        .select_related("doc_type")
        .prefetch_related(
            Prefetch(
                "versions",
                queryset=active.prefetch_related(
                    Prefetch("paragraphs", queryset=eligible.order_by("order", "id"))
                ).order_by("-is_current", "-version_number"),
            )
        )
    )
    # A response answers the claim, not another response: skip families of the same document type.
    other_families = [f for f in other_families_qs if f.doc_type_id != family.doc_type_id]
    if family.related_family_id:
        # It says which document it answers: match against that one only.
        other_families = [f for f in other_families if f.id == family.related_family_id]

    target_entries: list[tuple[DocumentFamily, DocumentFamilyVersion, list[ParagraphAnchor], dict[int, set[str]]]] = []
    for ofam in other_families:
        for tver in ofam.versions.all():
            tparas = [p for p in tver.paragraphs.all() if p.effective_text.strip()]
            if tparas:
                tp_tokens = {tp.id: _content_tokens(_normalize_para_text(tp)) for tp in tparas}
                target_entries.append((ofam, tver, tparas, tp_tokens))

    if not family.related_family_id:
        target_entries = _one_target_per_type(paragraphs, target_entries)

    suggestions = result["suggestions"]
    sources = ParagraphIndex(paragraphs)
    index = ParagraphIndex([p for _, _, group, _ in target_entries for p in group])

    for para in paragraphs:
        para_raw = para.effective_text.strip()
        if not para_raw:
            continue
        para_norm = _normalize_para_text(para)
        para_tokens = _content_tokens(para_norm)
        source_label = sources.display(para)
        common = {
            "source_version_id": version.id, "source_version_number": version.version_number,
            "source_paragraph_id": para.id, "source_paragraph_label": source_label,
            "quoted_passage": _excerpt(para_raw, 220), "extraction_method": "local_rule_matcher",
        }
        linked_claim_ids = {cl.claim_id for cl in para.claim_links.all()}

        # 1. Claim link suggestions
        for claim in claims:
            if claim.id in linked_claim_ids:
                continue
            claim_title_norm = re.sub(r"\s+", " ", (claim.title or "").strip().lower())
            claim_full_norm = re.sub(
                r"\s+", " ", f"{claim.title or ''} {claim.notes or ''}".strip().lower()
            )
            claim_tokens = _content_tokens(claim_full_norm)
            shared = para_tokens & claim_tokens

            local_id_hit = bool(
                claim.local_id
                and re.search(rf"\b{re.escape(claim.local_id)}\b", para_raw, re.IGNORECASE)
            )
            substring_hit = len(claim_title_norm) >= 6 and claim_title_norm in para_norm

            if not (local_id_hit or substring_hit or len(shared) >= 2):
                continue

            if local_id_hit:
                confidence = "high"
                reason = f"Mentions claim {claim.local_id}"
            elif substring_hit:
                confidence = "high"
                reason = f"Matches claim text '{claim.title[:80]}'"
            else:
                confidence = "high" if len(shared) >= 3 else "medium"
                reason = f"Keyword overlap ({len(shared)} terms): {', '.join(sorted(shared)[:5])}"

            row = {
                **common, "kind": "claim_link", "confidence": confidence, "reason": reason,
                "claim_id": claim.id, "claim_local_id": claim.local_id, "claim_summary": claim.title,
            }
            row["review_key"] = _review_key(row, para_raw, [claim.notes])
            suggestions.append(row)

        # 2. Response match suggestions
        refs, incomplete = _read_refs(para_raw)
        stance = _infer_stance(para_raw)
        if refs or incomplete:
            # The same printed number may occur in a supplement, in several Parts or in
            # another current pleading. In that case let the reviewer choose separately.
            by_version = {}
            for ref, part in refs:
                resolved = index.resolve(ref, part)
                if index.ambiguous(resolved):
                    incomplete = True
                for target in resolved:
                    by_version.setdefault(target.family_version_id, {})[target.id] = target
            for ofam, tver, _, _ in target_entries:
                if matched := by_version.get(tver.id):
                    suggestions.extend(_answers(common, ofam, tver, list(matched.values()), stance, index,
                                                explicit=True, source=para_raw, uncertain=incomplete))
            continue

        for ofam, tver, tparas, tp_tokens in target_entries:
            if not para_tokens:
                continue

            overlap_scored: list[tuple[int, ParagraphAnchor]] = []
            for tp in tparas:
                t_toks = tp_tokens[tp.id]
                if not t_toks:
                    continue
                shared = para_tokens & t_toks
                if len(shared) >= 3 or (
                    len(shared) >= 2 and len(shared) / min(len(para_tokens), len(t_toks)) >= 0.5
                ):
                    overlap_scored.append((len(shared), tp))

            if overlap_scored:
                overlap_scored.sort(key=lambda item: (-item[0], item[1].order, item[1].id))
                top_tps = [tp for _, tp in overlap_scored[:3]]
                suggestions.extend(_answers(common, ofam, tver, top_tps, stance, index, explicit=False, source=para_raw))

    return result


def require_current_review(proceeding, key, source, *, target_ids=None, claim_id=None):
    """At Apply, repeat the permitted search and require the exact choice the person saw."""
    version = source.family_version
    rows = suggest_version_matches(proceeding, version.family, version)["suggestions"]
    if not any(
        row["review_key"] == key and row["source_paragraph_id"] == source.id
        and row.get("target_paragraph_ids") == target_ids and row.get("claim_id") == claim_id
        for row in rows
    ):
        raise ValueError("The proposed match changed. Find matches again to review the current words.")
