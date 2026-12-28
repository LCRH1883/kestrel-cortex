"""Read-only historical register reconstruction as of any court date.

Invariants:
- 100% read-only: never mutates historical or current database records.
- Never invents court dates for undated or history-unknown documents; those families
  are surfaced transparently in `undated_families` with an honest status.
- Enforces `visible_family_versions`, `visible_paragraphs`, `scope.visible_item_and_version_ids`,
  and policy-checked `register_paragraph_impact` on every read.
"""

from __future__ import annotations

from datetime import date, datetime, time

from django.db.models import Count, Prefetch, Q
from django.http import Http404

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.cases.roles import kept_roles
from caseorg_core.documents import scope
from caseorg_legal.binders.models import BinderLeaf, CaseAlias

from . import filers
from .amendment_impact import register_paragraph_impact
from .catalogue import CLASS_LABELS
from .endings import ending, is_addition, replacement, sentence, version_date as _effective_version_date
from .models import (
    DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ParagraphClaimLink,
    ParagraphMapping, ProceduralEvent, ResponseMatch,
)
from .operative import additions
from .reconstruction_activity import build_activity_timeline_as_of, collect_as_of_version_ids
from .reconstruction_correspondence import reconstruct_correspondence_as_of, reconstruct_emails_as_of
from .reconstruction_extras import (
    LEGACY_UNSUPPORTED_BRANCHES,
    build_branch_summary,
    build_related_children_as_of,
    load_lineage,
    load_proceeding_events,
    load_version_files,
    parse_branch,
    reconstruct_legacy_pleadings_as_of,
)
from .services import (
    _NON_OPERATIVE_VERSION_STATUSES, _fmt_para_label, _serialize_event,
    _serialize_version, resolve_version_as_of,
)
from .visibility import visible_family_versions, visible_paragraphs

_REJECTED_STATUSES = frozenset({DocumentFamilyVersion.Status.RETURNED, DocumentFamilyVersion.Status.WITHDRAWN})


def parse_as_of_date(raw: date | str | None) -> date:
    """Strictly parse a YYYY-MM-DD ISO date for historical reconstruction."""
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if not isinstance(raw, str):
        raise ValueError("Query parameter 'date' is required in YYYY-MM-DD format.")
    text = raw.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError(f"Invalid ISO date '{raw}'. Expected YYYY-MM-DD.")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date '{raw}'. Expected YYYY-MM-DD.") from exc


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _serialize_family_meta(fam: DocumentFamily) -> dict:
    filing_parties, filing_groups = filers.selection(fam)
    return {
        "id": fam.id, "display_label": fam.display_label, "official_title": fam.official_title,
        "short_name": fam.short_name, "other_names": fam.other_names or [],
        "home_class": fam.home_class, "home_class_label": CLASS_LABELS.get(fam.home_class, ""),
        "doc_type": {
            "id": fam.doc_type_id, "code": fam.doc_type.code, "name": fam.doc_type.name,
            "form_number": fam.form_number_override or fam.doc_type.form_number,
            "is_pleading": fam.doc_type.is_pleading, "is_application": fam.doc_type.is_application, "is_order": fam.doc_type.is_order,
        },
        "filers": filers.serialize(filing_parties, filing_groups),
        "party": {"id": fam.party_id, "name": fam.party.party.display_name, "role": fam.party.role, "role_label": fam.party.get_role_display()} if fam.party_id else None,
        "party_group": {"id": fam.party_group_id, "name": fam.party_group.name, "kind": fam.party_group.kind} if fam.party_group_id else None,
        "filed_by": fam.filed_by, "branch": fam.branch, "branch_label": fam.get_branch_display(),
        "related_family": {"id": fam.related_family_id, "display_label": fam.related_family.display_label} if fam.related_family_id else None,
        "is_paper_only": fam.is_paper_only,
    }


def _classify_family_as_of(fam: DocumentFamily, visible_versions: list[DocumentFamilyVersion], as_of_date: date, visible_dv_ids=()) -> tuple[str, DocumentFamilyVersion | None, date | None, str]:
    v_op = resolve_version_as_of(fam, as_of_date, even_ended=True)
    if ended := ending(v_op, visible_versions, fam.events.all(), as_of_date):
        other = replacement(ended, visible_dv_ids)
        return ("ended", None, ended.event_date, f"No longer in force: it {sentence(ended, other['label'] if other else None)}.")
    if v_op is not None:
        if v_op.history_unknown:
            return ("history_unknown", None, None, "Procedural history not reviewed (history_unknown=True).")
        return ("operative", v_op, _effective_version_date(v_op), "")
    candidates = [v for v in visible_versions if v.status not in _NON_OPERATIVE_VERSION_STATUSES and not is_addition(v)]
    pool = candidates or visible_versions
    if any(v.history_unknown for v in pool):
        return ("history_unknown", None, None, "Procedural history not reviewed (history_unknown=True).")
    if not pool:
        return ("undated", None, None, "No operative dated court version recorded.")
    dates = [_effective_version_date(v) for v in pool]
    if any(d is None for d in dates):
        return ("undated", None, None, "Court filing/effective date not recorded; presence cannot be assumed.")
    earliest = min(d for d in dates if d is not None)
    if earliest > as_of_date:
        return ("not_yet_existed", None, earliest, f"Earliest recorded court date ({earliest.isoformat()}) is after {as_of_date.isoformat()}.")
    return ("undated", None, None, "No operative dated court version recorded.")


def _classify_response_as_of(rm: ResponseMatch, as_of_date: date) -> tuple[str, dict]:
    resp_para = rm.responding_paragraph
    resp_ver = resp_para.family_version if resp_para is not None else None
    resp_date = _effective_version_date(resp_ver) if resp_ver is not None else None
    if resp_ver is None:
        bucket, effective, post_dated, date_unknown = "as_of", True, False, False
    elif resp_ver.status in _NON_OPERATIVE_VERSION_STATUSES:
        bucket, effective, post_dated, date_unknown = "undated", False, False, resp_date is None
    elif resp_date is not None and resp_date > as_of_date:
        bucket, effective, post_dated, date_unknown = "post_dated", False, True, False
    elif resp_date is None or resp_ver.history_unknown:
        bucket, effective, post_dated, date_unknown = "undated", False, False, True
    else:
        bucket, effective, post_dated, date_unknown = "as_of", True, False, False
    return bucket, {
        "id": rm.id, "responding_party_id": rm.responding_party_id, "responding_party": rm.responding_party.party.display_name,
        "stance": rm.stance, "stance_label": rm.get_stance_display(),
        "basis_kind": rm.basis_kind, "basis_kind_label": rm.get_basis_kind_display(),
        "rule_reference": rm.rule_reference, "qualification_text": rm.qualification_text, "summary": rm.summary,
        "responding_paragraph_id": rm.responding_paragraph_id,
        "responding_locator": f"{resp_ver.family.display_label} ¶ {resp_para.label}" if resp_para is not None else None,
        "responding_family_id": resp_ver.family_id if resp_ver is not None else None,
        "responding_version_id": resp_ver.id if resp_ver is not None else None,
        "responding_version_number": resp_ver.version_number if resp_ver is not None else None,
        "responding_version_date": _iso(resp_date),
        "effective_as_of": effective, "post_dated": post_dated, "responding_date_unknown": date_unknown,
    }


def _as_of_events(fam: DocumentFamily, as_of_date: date, vis_v_ids: set[int], vis_dv_ids: set[int], vis_item_ids: set[int]) -> list[dict]:
    events = [
        ev for ev in fam.events.all()
        if ev.event_date is not None and ev.event_date <= as_of_date
        and (ev.family_version_id is None or ev.family_version_id in vis_v_ids)
    ]
    events.sort(key=lambda ev: (ev.event_date, ev.event_time or time.min, ev.id))
    return [_serialize_event(ev, vis_dv_ids, vis_item_ids) for ev in events]


def _build_claims_as_of(
    proceeding: Proceeding, as_of_date: date, operative_pairs: list[tuple[DocumentFamily, list[DocumentFamilyVersion]]],
    paragraphs_by_version: dict[int, list[ParagraphAnchor]], visible_version_ids: set[int], vis_para_qs,
) -> list[dict]:
    claims_by_id: dict[int, ClaimIssue] = {}
    refs_by_claim: dict[int, list[dict]] = {}
    op_version_by_family: dict[int, DocumentFamilyVersion] = {}
    for fam, in_force in operative_pairs:  # the version in force, then its supplements
        op_version_by_family[fam.id] = in_force[0]
        for v_op, p in ((v, p) for v in in_force for p in paragraphs_by_version.get(v.id, [])):
            for cl in p.claim_links.all():
                if cl.claim.proceeding_id != proceeding.id:
                    continue
                claims_by_id[cl.claim_id] = cl.claim
                refs_by_claim.setdefault(cl.claim_id, []).append({
                    "family_id": fam.id, "family_label": fam.display_label, "version_id": v_op.id,
                    "version_number": v_op.version_number, "paragraph_id": p.id, "part": p.part,
                    "label": p.label, "locator": _fmt_para_label(p), "role": cl.role,
                    "role_label": cl.get_role_display(), "note": cl.note,
                })
    if not claims_by_id:
        return []

    claim_ids = set(claims_by_id)
    subsequent_mappings, from_para_ids, to_version_ids = [], set(), set()
    for m in (
        ParagraphMapping.objects.filter(
            family_id__in=op_version_by_family, status=ParagraphMapping.Status.CONFIRMED,
            from_version_id__in=visible_version_ids, to_version_id__in=visible_version_ids,
            old_paragraph_id__isnull=False,
        ).exclude(to_version__status__in=_REJECTED_STATUSES)
        .select_related("family", "from_version", "to_version").prefetch_related("to_version__events")
        .order_by("to_version__version_number", "id")
    ):
        v_op, to_date = op_version_by_family.get(m.family_id), _effective_version_date(m.to_version)
        if v_op is None or m.from_version.version_number < v_op.version_number or m.to_version.version_number <= m.from_version.version_number or (to_date is not None and to_date <= as_of_date):
            continue
        subsequent_mappings.append(m)
        from_para_ids.add(m.old_paragraph_id)
        to_version_ids.add(m.to_version_id)

    claims_by_old_para: dict[int, set[int]] = {}
    if from_para_ids:
        for pid, cid in ParagraphClaimLink.objects.filter(paragraph_id__in=from_para_ids, paragraph__in=vis_para_qs, claim_id__in=claim_ids).values_list("paragraph_id", "claim_id"):
            claims_by_old_para.setdefault(pid, set()).add(cid)
    claims_in_to_version: dict[int, set[int]] = {}
    if to_version_ids:
        for vid, cid in ParagraphClaimLink.objects.filter(paragraph__family_version_id__in=to_version_ids, paragraph__in=vis_para_qs, claim_id__in=claim_ids).values_list("paragraph__family_version_id", "claim_id"):
            claims_in_to_version.setdefault(vid, set()).add(cid)

    orphaned_meta: dict[tuple[int, int, int, int], tuple[ParagraphMapping, set[str]]] = {}
    for m in subsequent_mappings:
        for cid in claims_by_old_para.get(m.old_paragraph_id, ()):
            if cid not in claims_in_to_version.get(m.to_version_id, ()):
                orphaned_meta.setdefault((cid, m.family_id, m.from_version_id, m.to_version_id), (m, set()))[1].add(m.kind)

    orphaned_by_claim: dict[int, list[dict]] = {}
    for (cid, *_), (m, kinds) in sorted(orphaned_meta.items(), key=lambda kv: (kv[1][0].to_version.version_number, kv[0])):
        orphaned_by_claim.setdefault(cid, []).append({
            "family_id": m.family_id, "family_label": m.family.display_label, "from_version_id": m.from_version_id,
            "from_version_number": m.from_version.version_number, "to_version_id": m.to_version_id,
            "to_version_number": m.to_version.version_number, "to_version_date": _iso(_effective_version_date(m.to_version)),
            "mapping_kinds": sorted(kinds),
        })

    return [
        {
            "id": c.id, "local_id": c.local_id, "title": c.title,
            "current_status": c.status, "current_status_label": c.get_status_display(),
            "later_withdrawn": c.status == ClaimIssue.Status.WITHDRAWN,
            "later_struck": c.status == ClaimIssue.Status.STRUCK,
            "later_orphaned": bool(orphaned_by_claim.get(c.id)),
            "later_orphaned_in": orphaned_by_claim.get(c.id, []),
            "operative_paragraphs": refs_by_claim[c.id],
        }
        for c in sorted(claims_by_id.values(), key=lambda c: (c.order, c.local_id, c.id))
    ]


def reconstruct_register_as_of(
    proceeding: Proceeding, as_of_date: date | str, *, actor, family_id: int | None = None, branch: str | None = None,
) -> dict:
    """Reconstruct the full proceeding register (or one family / branch) as of `as_of_date` without mutating state."""
    target_date = parse_as_of_date(as_of_date)
    target_branch = parse_branch(branch)
    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)
    vis_versions_qs = (
        visible_family_versions(proceeding).select_related("document_version__evidence_item", "source_correspondence")
        .prefetch_related("events").annotate(paragraph_count=Count("paragraphs", distinct=True)).order_by("version_number", "id")
    )
    vis_para_qs = visible_paragraphs(proceeding)
    events_qs = ProceduralEvent.objects.select_related(
        "actor__party", "proof_version__evidence_item", "source_correspondence", "claim", "family_version", "family__doc_type", "replaced_by",
    ).prefetch_related("recipients__party__party", "recipients__proof_version__evidence_item")
    family_qs = (
        DocumentFamily.objects.filter(proceeding=proceeding).annotate(total_version_count=Count("versions", distinct=True))
        .select_related("doc_type", "party__party", "party_group", "related_family")
        .prefetch_related(filers.prefetch(), Prefetch("versions", queryset=vis_versions_qs), Prefetch("events", queryset=events_qs))
    )
    if family_id is not None:
        family_qs = family_qs.filter(id=family_id)
    if target_branch is not None:
        family_qs = family_qs.filter(branch=target_branch)

    visible_families, visible_version_ids, evaluated_family_ids = [], set(), set()
    for fam in family_qs:
        evaluated_family_ids.add(fam.id)
        v_list = list(fam.versions.all())
        if fam.total_version_count > 0 and not v_list:
            continue
        visible_families.append((fam, v_list))
        visible_version_ids.update(v.id for v in v_list)
    if family_id is not None and not visible_families:
        raise Http404("Document not found in this proceeding.")

    filers.show_kept([fam for fam, _versions in visible_families])
    aliases_by_item: dict[int, list[str]] = {}
    for ca in CaseAlias.objects.filter(proceeding=proceeding):
        aliases_by_item.setdefault(ca.evidence_item_id, []).append(ca.label)
    binder_counts_by_dv = dict(
        BinderLeaf.objects.filter(edition__binder__proceeding=proceeding, version_id__in=visible_dv_ids)
        .values("version_id").annotate(c=Count("id")).values_list("version_id", "c")
    )

    operative_pairs, undated_entries, not_yet_entries = [], [], []
    for fam, v_list in visible_families:
        status, v_op, marker_date, reason = _classify_family_as_of(fam, v_list, target_date, visible_dv_ids)
        fam_events = _as_of_events(fam, target_date, visible_version_ids, visible_dv_ids, visible_item_ids)
        if status == "operative" and v_op is not None:
            operative_pairs.append((fam, v_op, v_list, marker_date, fam_events))
        elif status in ("undated", "history_unknown", "ended"):
            undated_entries.append({
                **_serialize_family_meta(fam), "status": status, "reason": reason, "operative_version": None, "events": fam_events,
                "history_unknown": status == "history_unknown" or any(v.history_unknown for v in v_list),
                "versions": [_serialize_version(v, proceeding, visible_dv_ids, visible_item_ids, aliases_by_item, binder_counts_by_dv) for v in v_list],
            })
        else:
            not_yet_entries.append({
                **_serialize_family_meta(fam), "status": "not_yet_existed", "earliest_known_date": _iso(marker_date),
                "reason": reason, "operative_version": None, "events": fam_events,
            })

    supplements_by_family = {
        fam.id: additions(v_op, v_list, list(fam.events.all()), target_date) for fam, v_op, v_list, _, _ in operative_pairs}
    op_version_ids = {v_op.id for _, v_op, _, _, _ in operative_pairs}
    op_version_ids |= {v.id for rows in supplements_by_family.values() for v in rows}
    all_as_of_version_ids = op_version_ids | collect_as_of_version_ids(
        visible_families, target_date, _effective_version_date
    )
    version_files_by_ver = load_version_files(all_as_of_version_ids, visible_item_ids)
    related_children_by_parent = build_related_children_as_of(
        proceeding, target_date, operative_pairs, evaluated_family_ids, vis_versions_qs, _classify_family_as_of,
        need_extra_query=(family_id is not None or target_branch is not None),
    )

    paragraphs_by_version: dict[int, list[ParagraphAnchor]] = {}
    all_op_paragraphs: list[ParagraphAnchor] = []
    if op_version_ids:
        resp_qs = (
            ResponseMatch.objects.filter(Q(responding_paragraph__isnull=True) | Q(responding_paragraph__in=vis_para_qs), responding_party__proceeding=proceeding)
            .select_related("responding_party__party", "responding_paragraph__family_version__family", "target_claim")
            .prefetch_related("responding_paragraph__family_version__events").order_by("responding_party_id", "id")
        )
        for p in vis_para_qs.filter(family_version_id__in=op_version_ids).prefetch_related(
            Prefetch("claim_links", queryset=ParagraphClaimLink.objects.select_related("claim").order_by("id")),
            Prefetch("response_matches", queryset=resp_qs),
        ).order_by("family_version_id", "order", "id"):
            paragraphs_by_version.setdefault(p.family_version_id, []).append(p)
            all_op_paragraphs.append(p)

    kept = kept_roles(rm.responding_party for p in all_op_paragraphs for rm in p.response_matches.all())
    impact_by_para = register_paragraph_impact(actor, proceeding, all_op_paragraphs)
    origin_by_para, subsequent_by_para = load_lineage(
        op_version_ids, visible_version_ids, vis_para_qs, _effective_version_date
    )

    def paragraphs_of(version: DocumentFamilyVersion) -> list[dict]:
        serialized_paras: list[dict] = []
        for p in paragraphs_by_version.get(version.id, []):
            buckets: dict[str, list[dict]] = {"as_of": [], "post_dated": [], "undated": []}
            for rm in p.response_matches.all():
                bucket, row = _classify_response_as_of(rm, target_date)
                if role := kept.get(rm.responding_party_id):  # recorded for a merged person's own role
                    row["responding_party"] = role.party.display_name
                buckets[bucket].append(row)
            serialized_paras.append({
                "id": p.id, "part": p.part, "kind": p.kind, "level": p.level, "label": p.label,
                "locator": _fmt_para_label(p), "order": p.order, "text": p.text, "corrected_text": p.corrected_text,
                "page": p.page, "page_end": p.page_end, "anchor_id": p.anchor_id,
                "claims": [
                    {"link_id": cl.id, "id": cl.claim_id, "claim_id": cl.claim_id, "local_id": cl.claim.local_id, "title": cl.claim.title,
                     "current_status": cl.claim.status, "current_status_label": cl.claim.get_status_display(),
                     "role": cl.role, "role_label": cl.get_role_display(), "note": cl.note}
                    for cl in p.claim_links.all() if cl.claim.proceeding_id == proceeding.id
                ],
                "as_of_responses": buckets["as_of"], "post_dated_responses": buckets["post_dated"],
                "undated_responses": buckets["undated"], "origin_mappings": origin_by_para.get(p.id, []),
                "subsequent_mappings": subsequent_by_para.get(p.id, []), "impact": impact_by_para.get(p.id, []),
            })
        return serialized_paras

    operative_entries: list[dict] = []
    for fam, v_op, v_list, op_date, fam_events in operative_pairs:
        versions_as_of = [v for v in v_list if (d := _effective_version_date(v)) is not None and d <= target_date and not v.history_unknown]
        later_versions = [v for v in v_list if v.version_number > v_op.version_number and v.status not in _REJECTED_STATUSES
                          and v not in supplements_by_family[fam.id]]
        serialized_op_ver = {
            **_serialize_version(v_op, proceeding, visible_dv_ids, visible_item_ids, aliases_by_item, binder_counts_by_dv),
            "version_files": version_files_by_ver.get(v_op.id, []),
        }
        operative_entries.append({
            **_serialize_family_meta(fam), "status": "operative", "operative_version_date": _iso(op_date),
            "operative_version": serialized_op_ver,
            "related_children_as_of": related_children_by_parent.get(fam.id, []),
            "version_count_as_of": len(versions_as_of), "total_visible_version_count": len(v_list),
            "later_version_count": len(later_versions), "paragraphs": paragraphs_of(v_op), "events": fam_events,
            "supplements_as_of": [{
                **_serialize_version(v, proceeding, visible_dv_ids, visible_item_ids, aliases_by_item, binder_counts_by_dv),
                "version_date": _iso(_effective_version_date(v)), "paragraphs": paragraphs_of(v),
            } for v in supplements_by_family[fam.id]],
        })

    operative_entries.sort(key=lambda r: (r["operative_version_date"] or "", r["id"]), reverse=True)
    undated_entries.sort(key=lambda r: r["id"])
    not_yet_entries.sort(key=lambda r: (r["earliest_known_date"] or "", r["id"]))
    claims_as_of = _build_claims_as_of(
        proceeding, target_date, [(fam, [v_op, *supplements_by_family[fam.id]]) for fam, v_op, _, _, _ in operative_pairs],
        paragraphs_by_version, visible_version_ids, vis_para_qs,
    )
    proceeding_wide = family_id is None and target_branch is None
    proceeding_events = (
        load_proceeding_events(proceeding, target_date, visible_version_ids, visible_dv_ids, visible_item_ids)
        if proceeding_wide else []
    )
    corr_entries_as_of, undated_corr_entries, corr_requests_as_of = (
        reconstruct_correspondence_as_of(proceeding, target_date, visible_item_ids, visible_dv_ids)
        if proceeding_wide else ([], [], [])
    )
    corr_emails_as_of, undated_corr_emails = (
        reconstruct_emails_as_of(proceeding, target_date, visible_item_ids, visible_dv_ids)
        if proceeding_wide else ([], [])
    )
    legacy_pleadings_as_of, undated_legacy_pleadings = (
        reconstruct_legacy_pleadings_as_of(proceeding, target_date, branch=target_branch)
        if family_id is None else ([], [])
    )
    activity_timeline_as_of = build_activity_timeline_as_of(
        visible_families=visible_families,
        op_version_ids=op_version_ids,
        target_date=target_date,
        eff_date_fn=_effective_version_date,
        visible_dv_ids=visible_dv_ids,
        version_files_by_ver=version_files_by_ver,
        family_entries=[*operative_entries, *undated_entries, *not_yet_entries],
        proceeding_events=proceeding_events,
        legacy_pleadings_as_of=legacy_pleadings_as_of,
        corr_entries_as_of=corr_entries_as_of,
        corr_requests_as_of=corr_requests_as_of,
        corr_emails_as_of=corr_emails_as_of,
    )
    branch_summary = build_branch_summary(
        operative_entries, undated_entries, not_yet_entries, legacy_pleadings_as_of
    )
    family_event_count = sum(len(e["events"]) for e in (*operative_entries, *undated_entries, *not_yet_entries))
    result: dict = {
        "proceeding": proceeding.code, "as_of_date": target_date.isoformat(),
        "family_id": family_id, "branch": target_branch,
        "legacy_unsupported_branches": list(LEGACY_UNSUPPORTED_BRANCHES),
        "summary": {
            "operative_family_count": len(operative_entries), "undated_family_count": len(undated_entries),
            "not_yet_existed_family_count": len(not_yet_entries), "operative_paragraph_count": len(all_op_paragraphs),
            "claims_as_of_count": len(claims_as_of),
            "as_of_event_count": family_event_count + len(proceeding_events),
            "proceeding_event_count": len(proceeding_events),
            "correspondence_entry_count": len(corr_entries_as_of),
            "undated_correspondence_entry_count": len(undated_corr_entries),
            "correspondence_request_count": len(corr_requests_as_of),
            "correspondence_email_count": len(corr_emails_as_of),
            "undated_correspondence_email_count": len(undated_corr_emails),
            "legacy_pleading_count": len(legacy_pleadings_as_of),
            "undated_legacy_pleading_count": len(undated_legacy_pleadings),
            "activity_count": len(activity_timeline_as_of),
        },
        "branch_summary": branch_summary,
        "families": operative_entries, "undated_families": undated_entries,
        "not_yet_existed_families": not_yet_entries, "claims_as_of": claims_as_of,
        "proceeding_events": proceeding_events,
        "correspondence_entries_as_of": corr_entries_as_of,
        "undated_correspondence_entries": undated_corr_entries,
        "correspondence_requests_as_of": corr_requests_as_of,
        "correspondence_emails_as_of": corr_emails_as_of,
        "undated_correspondence_emails": undated_corr_emails,
        "legacy_pleadings_as_of": legacy_pleadings_as_of,
        "undated_legacy_pleadings": undated_legacy_pleadings,
        "activity_timeline_as_of": activity_timeline_as_of,
    }
    if family_id is not None:
        result["family"] = (operative_entries or undated_entries or not_yet_entries)[0]
    return result
