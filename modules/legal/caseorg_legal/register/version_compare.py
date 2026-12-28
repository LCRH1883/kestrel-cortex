"""Comparing two versions of a pleading paragraph by paragraph."""

from __future__ import annotations

import re

from django.db import transaction
from django.db.models import Count, Prefetch

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_legal.binders.models import BinderLeaf, CaseAlias

from . import amendment_carry, amendment_match, endings, paragraph_marks
from .models import DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ParagraphClaimLink, ParagraphMapping
from .service_shared import _serialize_version
from .paragraph_words import (
    _fmt_para_label, _format_para_locator, _normalize_para_label, _normalize_para_text, _split_overlap,
    _text_similarity,
)


def _order_mappings(mappings: list[ParagraphMapping]) -> list[ParagraphMapping]:
    return sorted(
        mappings,
        key=lambda m: (
            m.new_paragraph.order if m.new_paragraph_id else (m.old_paragraph.order if m.old_paragraph_id else 999999),
            m.old_paragraph.order if m.old_paragraph_id else 999999,
            m.id or 0,
        ),
    )


def _mappings_queryset(family: DocumentFamily, from_version: DocumentFamilyVersion, to_version: DocumentFamilyVersion):
    return (
        ParagraphMapping.objects.filter(
            family=family,
            from_version=from_version,
            to_version=to_version,
        )
        .exclude(status=ParagraphMapping.Status.DISMISSED)
        .select_related("old_paragraph", "new_paragraph", "reviewed_by")
        .prefetch_related(
            Prefetch("old_paragraph__claim_links", queryset=ParagraphClaimLink.objects.select_related("claim")),
            Prefetch("new_paragraph__claim_links", queryset=ParagraphClaimLink.objects.select_related("claim")),
            "old_paragraph__response_matches",
            "new_paragraph__response_matches",
        )
    )


@transaction.atomic
def _refuse_supplement(*versions) -> None:
    if any(endings.is_addition(v) for v in versions):
        raise ValueError("A supplement adds to a version and doesn't replace it, so there is nothing to compare.")


def propose_paragraph_comparison(
    family: DocumentFamily,
    from_version: DocumentFamilyVersion,
    to_version: DocumentFamilyVersion,
    user,
    *,
    recompute: bool = False,
) -> list[ParagraphMapping]:
    """Compare paragraphs between two versions of `family` and return proposed/confirmed ParagraphMappings."""
    if from_version.family_id != family.id or to_version.family_id != family.id:
        raise ValueError("Both versions must belong to the specified document family.")
    if from_version.id == to_version.id:
        raise ValueError("Cannot compare a version to itself.")

    _refuse_supplement(from_version, to_version)
    existing_qs = ParagraphMapping.objects.filter(
        family=family, from_version=from_version, to_version=to_version
    ).exclude(status=ParagraphMapping.Status.DISMISSED)

    if existing_qs.exists() and not recompute:
        return _order_mappings(list(_mappings_queryset(family, from_version, to_version)))

    if recompute:
        ParagraphMapping.objects.filter(
            family=family,
            from_version=from_version,
            to_version=to_version,
            status=ParagraphMapping.Status.PROPOSED,
        ).delete()

    confirmed_old_ids = set(
        ParagraphMapping.objects.filter(
            family=family,
            from_version=from_version,
            to_version=to_version,
            status=ParagraphMapping.Status.CONFIRMED,
            old_paragraph__isnull=False,
        ).values_list("old_paragraph_id", flat=True)
    )
    confirmed_new_ids = set(
        ParagraphMapping.objects.filter(
            family=family,
            from_version=from_version,
            to_version=to_version,
            status=ParagraphMapping.Status.CONFIRMED,
            new_paragraph__isnull=False,
        ).values_list("new_paragraph_id", flat=True)
    )

    # Paragraphs recorded before struck-out text was kept get theirs worked out first, so wording an
    # amendment struck out is not compared as if it were still pleaded.
    for version in (from_version, to_version):
        rows = list(version.paragraphs.all())
        if any(p.marks is None for p in rows):
            paragraph_marks.refresh(family.proceeding, version, rows, only_missing=True)
            ParagraphAnchor.objects.bulk_update(rows, ["marks"])

    # Left-out rows (a title page) are not part of either version's content.
    old_paras = [p for p in from_version.paragraphs.filter(left_out=False).order_by("order", "id") if p.id not in confirmed_old_ids]
    new_paras = [p for p in to_version.paragraphs.filter(left_out=False).order_by("order", "id") if p.id not in confirmed_new_ids]

    to_create = match_paragraphs(family, from_version, to_version, old_paras, new_paras)
    if to_create:
        ParagraphMapping.objects.bulk_create(to_create)

    return _order_mappings(list(_mappings_queryset(family, from_version, to_version)))


def match_paragraphs(family, from_version, to_version, old_paras, new_paras) -> list[ParagraphMapping]:
    """Work out how the paragraphs correspond. The mappings are unsaved proposals; nothing is written."""
    old_norm = {p.id: _normalize_para_text(p) for p in old_paras}
    new_norm = {p.id: _normalize_para_text(p) for p in new_paras}
    old_lbl = {p.id: _normalize_para_label(p.label) for p in old_paras}
    new_lbl = {p.id: _normalize_para_label(p.label) for p in new_paras}

    matched_old: set[int] = set()
    matched_new: set[int] = set()
    to_create: list[ParagraphMapping] = []

    # Reserve explicit one-to-one renumberings before matching repeated boilerplate.
    printed = amendment_match.printed_predecessors(old_paras, new_paras, old_lbl)
    by_id = {p.id: p for p in old_paras}
    for np in new_paras:
        candidates = printed.get(np.id, set())
        if len(candidates) != 1:
            continue
        op = by_id[next(iter(candidates))]
        if any(op.id in ids for key, ids in printed.items() if key != np.id):
            continue
        kind = ParagraphMapping.Kind.CHANGED
        if old_norm[op.id] == new_norm[np.id]:
            kind = (ParagraphMapping.Kind.UNCHANGED if old_lbl[op.id] == new_lbl[np.id]
                    else ParagraphMapping.Kind.RENUMBERED)
        to_create.append(ParagraphMapping(
            family=family, from_version=from_version, to_version=to_version,
            old_paragraph=op, new_paragraph=np, kind=kind,
            status=ParagraphMapping.Status.PROPOSED, carry_links=True,
            summary=f"The PDF prints the old number {op.label} struck out beside this paragraph."[:300],
        ))
        matched_old.add(op.id)
        matched_new.add(np.id)

    # Pass 1: Exact normalized text & same paragraph number -> unchanged (carry_links=True)
    for op in old_paras:
        if op.id in matched_old:
            continue
        for np in new_paras:
            if np.id in matched_new or np.id in printed:
                continue
            if old_norm[op.id] == new_norm[np.id] and old_lbl[op.id] == new_lbl[np.id] and (
                not op.part or not np.part or op.part.strip().lower() == np.part.strip().lower()
            ):
                to_create.append(
                    ParagraphMapping(
                        family=family,
                        from_version=from_version,
                        to_version=to_version,
                        old_paragraph=op,
                        new_paragraph=np,
                        kind=ParagraphMapping.Kind.UNCHANGED,
                        status=ParagraphMapping.Status.PROPOSED,
                        carry_links=True,
                    )
                )
                matched_old.add(op.id)
                matched_new.add(np.id)
                break

    # Pass 2: Exact normalized text & different paragraph number -> renumbered (carry_links=True)
    for op in old_paras:
        if op.id in matched_old:
            continue
        best_np = None
        for np in new_paras:
            if np.id in matched_new or np.id in printed:
                continue
            if old_norm[op.id] == new_norm[np.id]:
                if op.part.strip().lower() == np.part.strip().lower():
                    best_np = np
                    break
                if best_np is None:
                    best_np = np
        if best_np is not None:
            to_create.append(
                ParagraphMapping(
                    family=family,
                    from_version=from_version,
                    to_version=to_version,
                    old_paragraph=op,
                    new_paragraph=best_np,
                    kind=ParagraphMapping.Kind.RENUMBERED,
                    status=ParagraphMapping.Status.PROPOSED,
                    carry_links=True,
                )
            )
            matched_old.add(op.id)
            matched_new.add(best_np.id)

    # Pass 3a: several old paragraphs joined into one new paragraph -> merged. Checked before "changed", which would
    # pair one of them and report the others as removed.
    for np, pieces in amendment_match.merged_groups(
        [p for p in old_paras if p.id not in matched_old],
        [p for p in new_paras if p.id not in matched_new],
        old_norm,
        new_norm,
    ):
        for op in pieces:
            to_create.append(
                ParagraphMapping(
                    family=family,
                    from_version=from_version,
                    to_version=to_version,
                    old_paragraph=op,
                    new_paragraph=np,
                    kind=ParagraphMapping.Kind.MERGED,
                    status=ParagraphMapping.Status.PROPOSED,
                    carry_links=False,
                )
            )
            matched_old.add(op.id)
        matched_new.add(np.id)

    # Pass 3b: Split detection (one old paragraph overlapping >= 2 new paragraphs)
    rem_old = [p for p in old_paras if p.id not in matched_old]
    rem_new = [p for p in new_paras if p.id not in matched_new]
    closest = amendment_match.closest_old(rem_old, rem_new, old_norm, new_norm)
    for op in rem_old:
        if op.id in matched_old:
            continue
        pieces = [
            np for np in rem_new
            if np.id not in matched_new and op.id in closest[np.id]
            and _split_overlap(old_norm[op.id], new_norm[np.id])
        ]
        if len(pieces) >= 2:
            for np in pieces:
                to_create.append(
                    ParagraphMapping(
                        family=family,
                        from_version=from_version,
                        to_version=to_version,
                        old_paragraph=op,
                        new_paragraph=np,
                        kind=ParagraphMapping.Kind.SPLIT,
                        status=ParagraphMapping.Status.PROPOSED,
                        carry_links=False,
                    )
                )
                matched_new.add(np.id)
            matched_old.add(op.id)

    # Pass 4: High similarity (>= 0.45) 1-to-1 -> changed (carry_links=False)
    scored_pairs: list[tuple[float, ParagraphAnchor, ParagraphAnchor]] = []
    for op in old_paras:
        if op.id in matched_old:
            continue
        for np in new_paras:
            if np.id in matched_new:
                continue
            if np.id in printed and op.id not in printed[np.id]:
                continue
            score = _text_similarity(old_norm[op.id], new_norm[np.id])
            if score >= 0.45:
                scored_pairs.append((score, op, np))
    scored_pairs.sort(key=lambda item: item[0], reverse=True)
    for _score, op, np in scored_pairs:
        if op.id in matched_old or np.id in matched_new:
            continue
        to_create.append(
            ParagraphMapping(
                family=family,
                from_version=from_version,
                to_version=to_version,
                old_paragraph=op,
                new_paragraph=np,
                kind=ParagraphMapping.Kind.CHANGED,
                status=ParagraphMapping.Status.PROPOSED,
                # Words struck out of it or underlined into it in the PDF: the same paragraph, amended, so its
                # links are proposed for it. Wording that merely looks alike is left for the user to tick.
                carry_links=np.id not in printed and _amended_in_pdf(np),
            )
        )
        matched_old.add(op.id)
        matched_new.add(np.id)

    # Pass 5: Remaining unmatched old -> removed (carry_links=False)
    for op in old_paras:
        if op.id in matched_old:
            continue
        to_create.append(
            ParagraphMapping(
                family=family,
                from_version=from_version,
                to_version=to_version,
                old_paragraph=op,
                new_paragraph=None,
                kind=ParagraphMapping.Kind.REMOVED,
                status=ParagraphMapping.Status.PROPOSED,
                carry_links=False,
            )
        )

    # Pass 6: Remaining unmatched new -> added (carry_links=False)
    for np in new_paras:
        if np.id in matched_new:
            continue
        to_create.append(
            ParagraphMapping(
                family=family,
                from_version=from_version,
                to_version=to_version,
                old_paragraph=None,
                new_paragraph=np,
                kind=ParagraphMapping.Kind.ADDED,
                status=ParagraphMapping.Status.PROPOSED,
                carry_links=False,
            )
        )

    return to_create


def _amended_in_pdf(p: ParagraphAnchor) -> bool:
    marks = p.marks or {}
    return bool(marks.get("struck") or marks.get("underlined"))


def struck_text(paras) -> str:
    """Everything the version prints struck out, normalised, for asking "is this old paragraph in there?"."""
    pieces = []
    for p in paras:
        chars = list(p.text)
        pieces += ["".join(chars[a:b]) for a, b in (p.marks or {}).get("struck") or []]
    return re.sub(r"\s+", " ", " ".join(pieces)).lower()


def _serialize_compare_paragraph(p: ParagraphAnchor | None) -> dict | None:
    if p is None:
        return None
    return {
        "id": p.id,
        "part": p.part,
        "label": p.label,
        "paragraph_number": p.label,
        "order": p.order,
        "text": p.text,
        "marks": paragraph_marks.shown(p),
        "corrected_text": p.corrected_text,
        "page": p.page,
        "page_label": f"p. {p.page}" if p.page is not None else "",
        "claim_links": [
            {
                "id": cl.id,
                "claim_id": cl.claim_id,
                "local_id": cl.claim.local_id,
                "title": cl.claim.title,
                "role": cl.role,
                "role_label": cl.get_role_display(),
                "note": cl.note,
            }
            for cl in p.claim_links.all()
        ],
        "response_count": len(list(p.response_matches.all())),
    }


def _serialize_mapping(m: ParagraphMapping) -> dict:
    return {
        "id": m.id,
        "family_id": m.family_id,
        "from_version_id": m.from_version_id,
        "to_version_id": m.to_version_id,
        "old_paragraph_id": m.old_paragraph_id,
        "new_paragraph_id": m.new_paragraph_id,
        "old_paragraph": _serialize_compare_paragraph(m.old_paragraph),
        "new_paragraph": _serialize_compare_paragraph(m.new_paragraph),
        "kind": m.kind,
        "kind_label": m.get_kind_display(),
        "status": m.status,
        "status_label": m.get_status_display(),
        "carry_links": m.carry_links,
        "summary": m.summary,
        "reviewed_by": m.reviewed_by.username if m.reviewed_by_id else None,
        "reviewed_at": m.reviewed_at.isoformat() if m.reviewed_at else None,
        "created_at": m.created_at.isoformat(),
    }


def serialize_comparison(
    proceeding: Proceeding,
    family: DocumentFamily,
    from_version: DocumentFamilyVersion,
    to_version: DocumentFamilyVersion,
    mappings: list[ParagraphMapping],
    *,
    actor,
) -> dict:
    from .amendment_impact import register_paragraph_impact

    impact = register_paragraph_impact(
        actor,
        proceeding,
        [m.old_paragraph for m in mappings if m.old_paragraph_id],
    )
    split_targets: dict[int, list[str]] = {}
    merged_from: dict[int, list[str]] = {}
    for mapping in mappings:
        if not (mapping.old_paragraph_id and mapping.new_paragraph_id):
            continue
        if mapping.kind == ParagraphMapping.Kind.SPLIT:
            split_targets.setdefault(mapping.old_paragraph_id, []).append(_fmt_para_label(mapping.new_paragraph))
        elif mapping.kind == ParagraphMapping.Kind.MERGED:
            merged_from.setdefault(mapping.new_paragraph_id, []).append(_fmt_para_label(mapping.old_paragraph))
    held = amendment_carry.held_by(
        proceeding,
        {p.id: p for m in mappings for p in (m.old_paragraph, m.new_paragraph) if p is not None}.values(),
    )
    new_paragraphs = (
        list(to_version.paragraphs.filter(left_out=False).order_by("order", "id"))
        if any(m.kind == ParagraphMapping.Kind.REMOVED for m in mappings) else []
    )
    held = amendment_carry.serialize_all(held)
    struck = struck_text(new_paragraphs)
    serialized = []
    for mapping in mappings:
        row = _serialize_mapping(mapping)
        for side in ("old_paragraph", "new_paragraph"):
            if row[side] is not None:
                links = held[row[side]["id"]]
                row[side].update(facts=links["facts"], responses=links["responses"])
        if mapping.kind == ParagraphMapping.Kind.MERGED and mapping.new_paragraph_id:
            row["merged_from"] = merged_from.get(mapping.new_paragraph_id, [])
        if mapping.kind == ParagraphMapping.Kind.REMOVED and mapping.old_paragraph_id:
            row["removed_disposition"] = mapping.outcome.get("removed_disposition") or "review"
            # The new version's PDF still prints this paragraph, struck out: the amendment took it out.
            gone = _normalize_para_text(mapping.old_paragraph)
            row["struck_in_pdf"] = bool(gone) and gone in struck
            row["similar_new"] = [
                {"id": p.id, "label": _format_para_locator(p), "text": p.effective_text}
                for p in amendment_match.similar_paragraphs(mapping.old_paragraph, new_paragraphs)
            ]
        if mapping.old_paragraph_id:
            row["old_paragraph"]["impact"] = impact.get(mapping.old_paragraph_id, [])
        if mapping.kind == ParagraphMapping.Kind.SPLIT and mapping.old_paragraph_id:
            row["split_targets"] = split_targets.get(mapping.old_paragraph_id, [])
        serialized.append(row)
    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)
    aliases_by_item: dict[int, list[str]] = {}
    for ca in CaseAlias.objects.filter(proceeding=proceeding):
        aliases_by_item.setdefault(ca.evidence_item_id, []).append(ca.label)
    binder_counts_by_dv = dict(
        BinderLeaf.objects.filter(edition__binder__proceeding=proceeding, version_id__in=visible_dv_ids)
        .values("version_id")
        .annotate(c=Count("id"))
        .values_list("version_id", "c")
    )
    return {
        "family_id": family.id,
        "from_version": _serialize_version(
            from_version, proceeding, visible_dv_ids, visible_item_ids, aliases_by_item, binder_counts_by_dv
        ),
        "to_version": _serialize_version(
            to_version, proceeding, visible_dv_ids, visible_item_ids, aliases_by_item, binder_counts_by_dv
        ),
        "mappings": serialized,
        "can_undo": amendment_carry.can_undo(to_version, mappings),
    }
