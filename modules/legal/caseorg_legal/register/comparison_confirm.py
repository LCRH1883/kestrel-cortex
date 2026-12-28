"""Confirming a comparison: carrying links over and opening the checks that follow."""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_core.cases.models import ClaimIssue

from . import amendment_carry, amendment_match, amendment_review
from .visibility import visible_paragraphs
from .models import (
    DocumentFamily, DocumentFamilyVersion, ParagraphClaimLink, ParagraphMapping, ResponseMatch, ReviewQueueItem,
)
from .paragraph_words import _fmt_para_label, _format_para_locator
from .version_compare import _mappings_queryset, _order_mappings, _refuse_supplement


def _allegation_review_copy(family: DocumentFamily, m: ParagraphMapping) -> tuple[str, str]:
    old_lbl = _fmt_para_label(m.old_paragraph) if m.old_paragraph_id else None
    new_lbl = _fmt_para_label(m.new_paragraph) if m.new_paragraph_id else None
    kind_label = m.get_kind_display()

    if old_lbl and new_lbl:
        title = f"{family.display_label}: {old_lbl} → {new_lbl} ({kind_label})"
    elif old_lbl:
        title = f"{family.display_label}: {old_lbl} ({kind_label})"
    elif new_lbl:
        title = f"{family.display_label}: {new_lbl} ({kind_label})"
    else:
        title = f"{family.display_label}: paragraph {kind_label.lower()}"

    parts: list[str] = []
    if m.summary:
        parts.append(m.summary)
    if m.old_paragraph_id:
        excerpt = (m.old_paragraph.text or "")[:160]
        parts.append(f"Old {old_lbl}: {excerpt}")
    if m.new_paragraph_id:
        excerpt = (m.new_paragraph.text or "")[:160]
        parts.append(f"New {new_lbl}: {excerpt}")
    if m.old_paragraph_id:
        from caseorg_legal.analysis.models import FactualProposition

        claims = ClaimIssue.objects.filter(proceeding=family.proceeding).filter(
            Q(register_paragraph_links__paragraph_id=m.old_paragraph_id)
            | Q(paragraph_links__paragraph__register_anchors__id=m.old_paragraph_id)
        ).order_by("local_id").values_list("local_id", flat=True).distinct()
        propositions = FactualProposition.objects.filter(
            proceeding=family.proceeding, paragraph__register_anchors__id=m.old_paragraph_id
        ).order_by("local_id").values_list("local_id", flat=True).distinct()
        affected = [*claims, *propositions]
        if affected:
            parts.append(
                f"Review evidence and reasoning links for {', '.join(affected)} against the amended wording. "
                "Earlier links are available with the historical version."
            )
    return title[:240], "\n".join(parts)


_REVIEW_TRIGGER_KINDS = frozenset(
    {
        ParagraphMapping.Kind.CHANGED,
        ParagraphMapping.Kind.SPLIT,
        ParagraphMapping.Kind.MERGED,
        ParagraphMapping.Kind.ADDED,
        ParagraphMapping.Kind.REMOVED,
        ParagraphMapping.Kind.UNCERTAIN,
    }
)


def _selected_ids(entry: dict, key: str, words: str, valid: set[int], old_pid, new_pid) -> set[int] | None:
    """The links ticked for one mapping, or None when the caller did not choose individually."""
    raw = entry.get(key)
    if raw is None:
        return None
    if not isinstance(raw, list) or any(isinstance(v, bool) or not isinstance(v, int) for v in raw):
        raise ValueError(f"{key} must be a list of {words}.")
    if raw and (old_pid is None or new_pid is None):
        raise ValueError(f"{key} requires both old_paragraph_id and new_paragraph_id.")
    invalid = [v for v in raw if v not in valid]
    if invalid:
        raise ValueError(f"{key} {invalid} are not linked to old_paragraph_id {old_pid}.")
    return set(raw)


_REMOVED_DISPOSITIONS = frozenset({"review", "retain_historical", "withdraw_orphaned_claims", "strike_orphaned_claims"})
# What a removed paragraph's allegations become when no paragraph of the new version still pleads them.
_ENDS = {
    "withdraw_orphaned_claims": (ClaimIssue.Status.WITHDRAWN, "withdrawing"),
    "strike_orphaned_claims": (ClaimIssue.Status.STRUCK, "marking as struck out"),
}


@transaction.atomic
def confirm_paragraph_comparison(
    family: DocumentFamily,
    from_version: DocumentFamilyVersion,
    to_version: DocumentFamilyVersion,
    mappings_data: list[dict],
    user,
    activate_version: bool = False,
) -> tuple[list[ParagraphMapping], list[ReviewQueueItem]]:
    """Confirm paragraph mappings, carry approved claim links, create review items, and optionally activate to_version."""
    from .amendment_impact import affected_frozen_editions

    if from_version.family_id != family.id or to_version.family_id != family.id:
        raise ValueError("Both versions must belong to the specified document family.")
    if not isinstance(mappings_data, list):
        raise ValueError("mappings must be a list.")

    if from_version.id == to_version.id:
        raise ValueError("Compare two different versions.")
    _refuse_supplement(from_version, to_version)
    # Serialize comparison confirmation and replay for this family.
    family = DocumentFamily.objects.select_for_update().get(pk=family.pk)
    if activate_version and family.versions.filter(is_current=True).exclude(
        id__in=(from_version.id, to_version.id)
    ).exists():
        raise ValueError("The operative version has changed. Compare against the current version.")
    old_by_id = {p.id: p for p in from_version.paragraphs.all()}
    new_by_id = {p.id: p for p in to_version.paragraphs.all()}
    now = timezone.now()

    held = amendment_carry.held_by(family.proceeding, old_by_id.values())
    old_claim_links_by_para = {pid: links.claims for pid, links in held.items()}
    plans: list[amendment_carry.Plan] = []

    confirmed_ids: list[int] = []
    confirmed_objs: list[ParagraphMapping] = []
    created_review_items: list[ReviewQueueItem] = []
    allegation_items_by_mapping: dict[int, ReviewQueueItem] = {}
    response_items_by_mapping: dict[int, ReviewQueueItem] = {}
    removed_dispositions: dict[int, str] = {}
    similar_checked: set[int] = set()
    permitted_paragraphs = visible_paragraphs(family.proceeding)

    for entry in mappings_data:
        kind = entry.get("kind")
        if kind not in ParagraphMapping.Kind.values:
            raise ValueError(f"Invalid mapping kind: {kind}")

        old_pid = entry.get("old_paragraph_id")
        new_pid = entry.get("new_paragraph_id")
        if old_pid is not None and old_pid not in old_by_id:
            raise ValueError(f"old_paragraph_id {old_pid} does not belong to from_version.")
        if new_pid is not None and new_pid not in new_by_id:
            raise ValueError(f"new_paragraph_id {new_pid} does not belong to to_version.")

        links = held.get(old_pid) or amendment_carry.Held()
        selected_claim_ids = _selected_ids(
            entry, "carry_claim_ids", "claim IDs", {cl.claim_id for cl in links.claims}, old_pid, new_pid
        )
        selected_fact_ids = _selected_ids(
            entry, "carry_fact_ids", "fact IDs", {f.id for f in links.facts}, old_pid, new_pid
        )
        selected_response_ids = _selected_ids(
            entry, "carry_response_ids", "response IDs", {r.id for r in links.responses}, old_pid, new_pid
        )

        raw_disposition = entry.get("removed_disposition")
        disposition = "review"
        if raw_disposition is not None:
            disposition = str(raw_disposition).strip() or "review"
            if disposition not in _REMOVED_DISPOSITIONS:
                raise ValueError(f"Invalid removed_disposition: {raw_disposition}")

        selections = [ids for ids in (selected_claim_ids, selected_fact_ids, selected_response_ids) if ids is not None]
        if selections:
            carry_links = any(selections)
        else:
            carry_links = bool(
                entry.get(
                    "carry_links",
                    kind in (ParagraphMapping.Kind.UNCHANGED, ParagraphMapping.Kind.RENUMBERED),
                )
            )
        summary = (entry.get("summary") or "").strip()

        mapping = None
        if entry.get("id"):
            mapping = ParagraphMapping.objects.filter(
                id=entry["id"],
                family=family,
                from_version=from_version,
                to_version=to_version,
            ).first()

        if mapping is None:
            mapping = ParagraphMapping.objects.filter(
                family=family, from_version=from_version, to_version=to_version,
                old_paragraph_id=old_pid, new_paragraph_id=new_pid, kind=kind,
                status=ParagraphMapping.Status.CONFIRMED,
            ).order_by("id").first()

        if mapping is not None:
            # A comparison confirmed before undo existed left no record of what it added.
            first_confirmation = mapping.status != ParagraphMapping.Status.CONFIRMED
            mapping.old_paragraph_id = old_pid
            mapping.new_paragraph_id = new_pid
            mapping.kind = kind
            mapping.carry_links = carry_links
            mapping.summary = summary
            mapping.status = ParagraphMapping.Status.CONFIRMED
            mapping.reviewed_by = user
            mapping.reviewed_at = now
            if first_confirmation:
                mapping.outcome = {"undoable": True}
            mapping.save(
                update_fields=[
                    "outcome",
                    "old_paragraph",
                    "new_paragraph",
                    "kind",
                    "carry_links",
                    "summary",
                    "status",
                    "reviewed_by",
                    "reviewed_at",
                ]
            )
        else:
            mapping = ParagraphMapping.objects.create(
                family=family,
                from_version=from_version,
                to_version=to_version,
                old_paragraph_id=old_pid,
                new_paragraph_id=new_pid,
                kind=kind,
                carry_links=carry_links,
                summary=summary,
                status=ParagraphMapping.Status.CONFIRMED,
                outcome={"undoable": True},
                reviewed_by=user,
                reviewed_at=now,
            )

        confirmed_ids.append(mapping.id)
        confirmed_objs.append(mapping)
        if mapping.kind == ParagraphMapping.Kind.REMOVED:
            removed_dispositions[mapping.id] = disposition
            if entry.get("similar_checked"):
                similar_checked.add(mapping.id)

        # Links are added to new_paragraph once every mapping is known; from_version keeps its own.
        whole = mapping.carry_links and not selections
        rest = None if whole else set()
        answers = None if whole and mapping.kind in amendment_carry.SAME_WORDING else set()
        plans.append(
            amendment_carry.Plan(
                mapping,
                claims=rest if selected_claim_ids is None else selected_claim_ids,
                facts=rest if selected_fact_ids is None else selected_fact_ids,
                responses=answers if selected_response_ids is None else selected_response_ids,
            )
        )

        # Generate allegation review item for non-trivial changes (avoiding duplicates per mapping+category).
        if mapping.kind in _REVIEW_TRIGGER_KINDS:
            title, detail = _allegation_review_copy(family, mapping)
            item, created = ReviewQueueItem.objects.get_or_create(
                mapping=mapping,
                category=ReviewQueueItem.Category.ALLEGATION,
                defaults={
                    "proceeding": family.proceeding,
                    "family": family,
                    "from_version": from_version,
                    "to_version": to_version,
                    "title": title,
                    "detail": detail,
                },
            )
            allegation_items_by_mapping[mapping.id] = item
            if created:
                created_review_items.append(item)

        # A changed response paragraph can invalidate the match as well as a changed allegation.
        if mapping.kind in _REVIEW_TRIGGER_KINDS and mapping.old_paragraph_id and ResponseMatch.objects.filter(
            Q(source_paragraph_id=mapping.old_paragraph_id) | Q(responding_paragraph_id=mapping.old_paragraph_id),
            Q(responding_paragraph__isnull=True) | Q(responding_paragraph__in=permitted_paragraphs),
            source_paragraph__in=permitted_paragraphs,
            responding_party__proceeding=family.proceeding,
        ).exists():
            old_lbl = _fmt_para_label(old_by_id[mapping.old_paragraph_id])
            resp_title = f"Prior response on {family.display_label} {old_lbl} ({mapping.get_kind_display()})"[:240]
            resp_item, created = ReviewQueueItem.objects.get_or_create(
                mapping=mapping,
                category=ReviewQueueItem.Category.RESPONSE,
                defaults={
                    "proceeding": family.proceeding,
                    "family": family,
                    "from_version": from_version,
                    "to_version": to_version,
                    "title": resp_title,
                    "detail": "Prior response exists — review under Rule 6-1(5)-(7) or record new response.",
                },
            )
            response_items_by_mapping[mapping.id] = resp_item
            if created:
                created_review_items.append(resp_item)

    carried_by_mapping = amendment_carry.carry(plans, held, user)

    # Evaluate split-group propagation and orphan warnings across all confirmed split children.
    split_groups: dict[int, list[ParagraphMapping]] = {}
    for m in confirmed_objs:
        if m.kind == ParagraphMapping.Kind.SPLIT and m.old_paragraph_id:
            split_groups.setdefault(m.old_paragraph_id, []).append(m)

    for old_pid, group in split_groups.items():
        old_lbl = _fmt_para_label(old_by_id[old_pid])
        target_labels = [_fmt_para_label(new_by_id[m.new_paragraph_id]) for m in group if m.new_paragraph_id]
        child_pids = [m.new_paragraph_id for m in group if m.new_paragraph_id]
        old_links = old_claim_links_by_para.get(old_pid, [])
        carried_claim_ids = set(
            ParagraphClaimLink.objects.filter(
                paragraph_id__in=child_pids, claim__proceeding=family.proceeding
            ).values_list("claim_id", flat=True)
        ) if child_pids else set()
        orphaned = [cl.claim.local_id for cl in old_links if cl.claim_id not in carried_claim_ids]

        for m in group:
            item = allegation_items_by_mapping.get(m.id)
            if item is not None and "Split group:" not in item.detail:
                extra: list[str] = []
                if target_labels:
                    extra.append(f"Split group: {old_lbl} → {', '.join(target_labels)}.")
                child_carried = carried_by_mapping.get(m.id, [])
                if child_carried and m.new_paragraph_id:
                    new_lbl = _fmt_para_label(new_by_id[m.new_paragraph_id])
                    extra.append(f"Carried claims onto {new_lbl}: {', '.join(child_carried)}.")
                if orphaned:
                    extra.append(
                        f"Unassigned claims from split: {', '.join(orphaned)} — link to an amended paragraph or withdraw."
                    )
                if extra:
                    item.detail = "\n".join([item.detail, *extra]) if item.detail else "\n".join(extra)
                    item.save(update_fields=["detail"])
            resp_item = response_items_by_mapping.get(m.id)
            if resp_item is not None and target_labels and "affected by split into" not in resp_item.detail:
                resp_item.detail = (
                    f"Prior response on {old_lbl} affected by split into {', '.join(target_labels)} — "
                    "review under Rule 6-1(5)-(7) or record new response."
                )
                resp_item.save(update_fields=["detail"])

    # Evaluate removed-paragraph dispositions after all links onto to_version have been carried.
    to_version_claim_ids = set(
        ParagraphClaimLink.objects.filter(
            paragraph__family_version=to_version, claim__proceeding=family.proceeding
        ).values_list("claim_id", flat=True)
    )
    for m in confirmed_objs:
        if m.kind != ParagraphMapping.Kind.REMOVED or not m.old_paragraph_id:
            continue
        disposition = removed_dispositions.get(m.id, "review")
        old_links = old_claim_links_by_para.get(m.old_paragraph_id, [])
        orphaned_links = [cl for cl in old_links if cl.claim_id not in to_version_claim_ids]
        retained_elsewhere = [cl.claim.local_id for cl in old_links if cl.claim_id in to_version_claim_ids]
        withdrawn_labels: list[str] = []
        withdrawn_before: dict[str, str] = {}

        if disposition in _ENDS:
            end, doing = _ENDS[disposition]
            if orphaned_links and m.id not in similar_checked:
                similar = amendment_match.similar_paragraphs(old_by_id[m.old_paragraph_id], new_by_id.values())
                if similar:
                    raise ValueError(
                        f"{_fmt_para_label(old_by_id[m.old_paragraph_id])} looks like it is still in "
                        f"{', '.join(_format_para_locator(p) for p in similar)}. "
                        f"Check that before {doing} its claims."
                    )
            earlier = m.outcome.get("withdrawn") or {}
            for cl in orphaned_links:
                if cl.claim.status not in ClaimIssue.NOT_ADVANCED:
                    withdrawn_before[cl.claim.local_id] = cl.claim.status
                    cl.claim.status = end
                    cl.claim.save(update_fields=["status"])
                elif cl.claim.local_id in earlier:
                    withdrawn_before[cl.claim.local_id] = earlier[cl.claim.local_id]
                withdrawn_labels.append(cl.claim.local_id)
        amendment_carry.restore_withdrawn(family.proceeding, m, keep=set(withdrawn_before))
        m.outcome = {**m.outcome, "removed_disposition": disposition, "withdrawn": withdrawn_before}
        m.save(update_fields=["outcome"])

        item = allegation_items_by_mapping.get(m.id)
        if item is not None:
            extra_lines: list[str] = []
            if withdrawn_labels:
                extra_lines.append(
                    f"Orphaned claims marked withdrawn: {', '.join(withdrawn_labels)}. "
                    "Historical links and evidence uses remain preserved."
                )
            elif orphaned_links:
                extra_lines.append(
                    f"When this was confirmed, no paragraph in v{to_version.version_number} pleaded: "
                    f"{', '.join(cl.claim.local_id for cl in orphaned_links)}."
                )
            if retained_elsewhere:
                extra_lines.append(
                    f"Claims still linked elsewhere in v{to_version.version_number}: {', '.join(retained_elsewhere)}."
                )
            if disposition == "retain_historical":
                extra_lines.append("Retained as historical record on prior version.")
            updated_fields: list[str] = []
            if extra_lines and extra_lines[0] not in item.detail:
                item.detail = "\n".join([item.detail, *extra_lines]) if item.detail else "\n".join(extra_lines)
                updated_fields.append("detail")
            if disposition == "retain_historical" and item.status == ReviewQueueItem.Status.OPEN:
                item.status = ReviewQueueItem.Status.RETAINED_HISTORICAL
                item.resolution_note = item.resolution_note or "Retained as historical record on prior version."
                item.resolved_by = user
                item.resolved_at = now
                updated_fields.extend(["status", "resolution_note", "resolved_by", "resolved_at"])
            if updated_fields:
                item.save(update_fields=updated_fields)

    # Create immutable-binder review items whenever affected paragraphs back evidence pinned in frozen editions.
    review_old_paras = [
        old_by_id[m.old_paragraph_id]
        for m in confirmed_objs
        if m.old_paragraph_id and m.kind in _REVIEW_TRIGGER_KINDS
    ]
    frozen_by_anchor = affected_frozen_editions(user, family.proceeding, review_old_paras)
    for m in confirmed_objs:
        if not m.old_paragraph_id or m.kind not in _REVIEW_TRIGGER_KINDS:
            continue
        editions = frozen_by_anchor.get(m.old_paragraph_id)
        if not editions:
            continue
        old_lbl = _fmt_para_label(old_by_id[m.old_paragraph_id])
        ed_summary = ", ".join(
            f"{ed['binder_title']} ed. {ed['edition_number']} ({', '.join(ed['facts'])})"
            for ed in editions
        )
        binder_title = f"Frozen binder impact on {family.display_label} {old_lbl} ({m.get_kind_display()})"[:240]
        binder_item, created = ReviewQueueItem.objects.get_or_create(
            mapping=m,
            category=ReviewQueueItem.Category.BINDER,
            defaults={
                "proceeding": family.proceeding,
                "family": family,
                "from_version": from_version,
                "to_version": to_version,
                "title": binder_title,
                "detail": (
                    f"Frozen binder edition(s) cite evidence tied to {old_lbl}: {ed_summary}. "
                    "Frozen editions remain immutable; prepare a new binder edition if amended wording changes cited facts."
                ),
            },
        )
        if created:
            created_review_items.append(binder_item)

    # Name the drafts and open applications that rely on an allegation whose paragraph changed.
    for m in confirmed_objs:
        if not m.old_paragraph_id or m.kind not in _REVIEW_TRIGGER_KINDS:
            continue
        for category, title, detail in amendment_review.citing_work(
            m, held[m.old_paragraph_id], _fmt_para_label(old_by_id[m.old_paragraph_id])
        ):
            work_item, created = ReviewQueueItem.objects.get_or_create(
                mapping=m,
                category=category,
                defaults={
                    "proceeding": family.proceeding,
                    "family": family,
                    "from_version": from_version,
                    "to_version": to_version,
                    "title": title,
                    "detail": detail,
                },
            )
            if created:
                created_review_items.append(work_item)

    if activate_version:
        if from_version.status == DocumentFamilyVersion.Status.ACTIVE or from_version.is_current:
            from_version.status = DocumentFamilyVersion.Status.SUPERSEDED
            from_version.is_current = False
            from_version.save(update_fields=["status", "is_current"])
        family.versions.filter(is_current=True).exclude(id=to_version.id).update(is_current=False)
        to_version.status = DocumentFamilyVersion.Status.ACTIVE
        to_version.is_current = True
        to_version.save(update_fields=["status", "is_current"])
        family.save(update_fields=["updated_at"])

    confirmed_mappings = _order_mappings(
        list(_mappings_queryset(family, from_version, to_version).filter(id__in=confirmed_ids))
    )
    return confirmed_mappings, created_review_items


def summarize_comparison_propagation(
    family: DocumentFamily,
    from_version: DocumentFamilyVersion,
    to_version: DocumentFamilyVersion,
    mappings: list[ParagraphMapping],
    *,
    actor,
) -> dict:
    """Read-only propagation summary for confirmed split, removed, and binder-impacted allegations."""
    from .amendment_impact import affected_frozen_editions

    old_ids = {m.old_paragraph_id for m in mappings if m.old_paragraph_id}
    old_links_by_para: dict[int, list[ParagraphClaimLink]] = {}
    if old_ids:
        for cl in ParagraphClaimLink.objects.filter(
            paragraph_id__in=old_ids, claim__proceeding=family.proceeding
        ).select_related("claim").order_by("claim__local_id", "id"):
            old_links_by_para.setdefault(cl.paragraph_id, []).append(cl)

    to_version_claim_ids = set(
        ParagraphClaimLink.objects.filter(
            paragraph__family_version=to_version, claim__proceeding=family.proceeding
        ).values_list("claim_id", flat=True)
    )

    split_by_old: dict[int, list[ParagraphMapping]] = {}
    removed_rows: list[dict] = []
    carried_new_para_ids = {m.new_paragraph_id for m in mappings if m.carry_links and m.new_paragraph_id}
    carried_claim_links = (
        ParagraphClaimLink.objects.filter(
            paragraph_id__in=carried_new_para_ids, claim__proceeding=family.proceeding
        ).count()
        if carried_new_para_ids
        else 0
    )

    for m in mappings:
        if m.kind == ParagraphMapping.Kind.SPLIT and m.old_paragraph_id:
            split_by_old.setdefault(m.old_paragraph_id, []).append(m)
        elif m.kind == ParagraphMapping.Kind.REMOVED and m.old_paragraph_id:
            links = old_links_by_para.get(m.old_paragraph_id, [])
            orphaned = [cl.claim.local_id for cl in links if cl.claim_id not in to_version_claim_ids]
            withdrawn = [
                cl.claim.local_id
                for cl in links
                if cl.claim_id not in to_version_claim_ids and cl.claim.status in ClaimIssue.NOT_ADVANCED
            ]
            retained = [cl.claim.local_id for cl in links if cl.claim_id in to_version_claim_ids]
            removed_rows.append({
                "old_paragraph_id": m.old_paragraph_id,
                "old_label": _fmt_para_label(m.old_paragraph),
                "orphaned_claims": orphaned,
                "withdrawn_claims": withdrawn,
                "retained_elsewhere_claims": retained,
            })

    split_rows: list[dict] = []
    for old_pid, group in split_by_old.items():
        old_para = group[0].old_paragraph
        child_pids = [m.new_paragraph_id for m in group if m.new_paragraph_id]
        carried_ids = set(
            ParagraphClaimLink.objects.filter(
                paragraph_id__in=child_pids, claim__proceeding=family.proceeding
            ).values_list("claim_id", flat=True)
        ) if child_pids else set()
        links = old_links_by_para.get(old_pid, [])
        split_rows.append({
            "old_paragraph_id": old_pid,
            "old_label": _fmt_para_label(old_para),
            "target_labels": [_fmt_para_label(m.new_paragraph) for m in group if m.new_paragraph_id],
            "carried_claims": [cl.claim.local_id for cl in links if cl.claim_id in carried_ids],
            "orphaned_claims": [cl.claim.local_id for cl in links if cl.claim_id not in carried_ids],
        })

    frozen_editions = affected_frozen_editions(
        actor,
        family.proceeding,
        [m.old_paragraph for m in mappings if m.old_paragraph_id and m.kind in _REVIEW_TRIGGER_KINDS],
    )
    unique_frozen_ids = {ed["edition_id"] for eds in frozen_editions.values() for ed in eds}

    return {
        "carried_claim_links": carried_claim_links,
        "split_groups": split_rows,
        "removed_paragraphs": removed_rows,
        "affected_frozen_editions": len(unique_frozen_ids),
        "accounting": amendment_carry.accounting(family.proceeding, mappings),
    }
