"""Auxiliary historical reconstruction helpers: branches, version files, proceeding events, correspondence, legacy pleadings."""

from __future__ import annotations

from datetime import date, time

from django.db.models import Count, Exists, OuterRef, Prefetch, Q

from caseorg_core.cases.models import PleadingParagraph, PleadingVersion, Proceeding
from caseorg_core.cases.roles import show_kept

from .catalogue import CLASS_LABELS
from .models import DeletedPleading, DocumentFamily, DocumentFamilyVersion, ParagraphMapping, ProceduralEvent, VersionFile
from .services import _fmt_para_label, _serialize_event
from .visibility import visible_legacy_pleadings

LEGACY_DOC_TYPES_BY_BRANCH: dict[str, tuple[str, ...]] = {
    DocumentFamily.Branch.MAIN: (
        PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM,
        PleadingVersion.DocType.RESPONSE_TO_CIVIL_CLAIM,
        PleadingVersion.DocType.REPLY,
    ),
    DocumentFamily.Branch.COUNTERCLAIM: (
        PleadingVersion.DocType.COUNTERCLAIM,
        PleadingVersion.DocType.RESPONSE_TO_COUNTERCLAIM,
    ),
    DocumentFamily.Branch.PETITION: (
        PleadingVersion.DocType.PETITION,
        PleadingVersion.DocType.RESPONSE_TO_PETITION,
    ),
}
LEGACY_BRANCH_BY_DOC_TYPE: dict[str, str] = {
    doc_type: branch
    for branch, doc_types in LEGACY_DOC_TYPES_BY_BRANCH.items()
    for doc_type in doc_types
}
LEGACY_UNSUPPORTED_BRANCHES: tuple[str, ...] = tuple(
    branch for branch in DocumentFamily.Branch.values if branch not in LEGACY_DOC_TYPES_BY_BRANCH
)


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def parse_branch(raw: str | None) -> str | None:
    """Validate an optional DocumentFamily.Branch value; raise ValueError when invalid."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"Invalid branch '{raw}'.")
    text = raw.strip()
    if not text:
        return None
    if text not in DocumentFamily.Branch.values:
        valid = ", ".join(DocumentFamily.Branch.values)
        raise ValueError(f"Invalid branch '{raw}'. Expected one of: {valid}.")
    return text


def load_version_files(op_version_ids: set[int], visible_item_ids: set[int]) -> dict[int, list[dict]]:
    """Load visible VersionFile rows for operative versions without leaking restricted items."""
    files_by_version: dict[int, list[dict]] = {}
    if not op_version_ids or not visible_item_ids:
        return files_by_version
    qs = (
        VersionFile.objects.filter(
            family_version_id__in=op_version_ids,
            evidence_item_id__in=visible_item_ids,
        )
        .select_related("evidence_item")
        .order_by("created_at", "id")
    )
    for vf in qs:
        files_by_version.setdefault(vf.family_version_id, []).append({
            "id": vf.id,
            "evidence_item_id": vf.evidence_item_id,
            "evidence_label": vf.evidence_item.label,
            "kind": vf.kind,
            "kind_label": vf.get_kind_display(),
            "note": vf.note,
        })
    return files_by_version


def build_related_children_as_of(
    proceeding: Proceeding,
    target_date: date,
    operative_pairs: list[tuple[DocumentFamily, DocumentFamilyVersion, list[DocumentFamilyVersion], date | None, list[dict]]],
    already_evaluated_ids: set[int],
    vis_versions_qs,
    classify_fn,
    *,
    need_extra_query: bool,
) -> dict[int, list[dict]]:
    """Map each operative family id to its visible child families that were also operative as of target_date."""
    op_family_ids = {fam.id for fam, *_ in operative_pairs}
    children_by_parent: dict[int, list[dict]] = {fid: [] for fid in op_family_ids}
    if not op_family_ids:
        return children_by_parent

    def _serialize_child(child: DocumentFamily, v_op: DocumentFamilyVersion, op_date: date | None) -> dict:
        return {
            "id": child.id,
            "display_label": child.display_label,
            "home_class": child.home_class,
            "home_class_label": CLASS_LABELS.get(child.home_class, ""),
            "branch": child.branch,
            "branch_label": child.get_branch_display(),
            "doc_type_code": child.doc_type.code,
            "doc_type_name": child.doc_type.name,
            "operative_version_id": v_op.id,
            "operative_version_number": v_op.version_number,
            "operative_version_date": _iso(op_date),
        }

    for fam, v_op, _, op_date, _ in operative_pairs:
        if fam.related_family_id in children_by_parent:
            children_by_parent[fam.related_family_id].append(_serialize_child(fam, v_op, op_date))

    if need_extra_query:
        extra_qs = (
            DocumentFamily.objects.filter(proceeding=proceeding, related_family_id__in=op_family_ids)
            .exclude(id__in=already_evaluated_ids)
            .annotate(total_version_count=Count("versions", distinct=True))
            .select_related("doc_type")
            .prefetch_related(Prefetch("versions", queryset=vis_versions_qs))
        )
        for child in extra_qs:
            v_list = list(child.versions.all())
            if child.total_version_count > 0 and not v_list:
                continue
            status, child_v_op, child_op_date, _ = classify_fn(child, v_list, target_date)
            if status == "operative" and child_v_op is not None and child.related_family_id in children_by_parent:
                children_by_parent[child.related_family_id].append(
                    _serialize_child(child, child_v_op, child_op_date)
                )

    for rows in children_by_parent.values():
        rows.sort(key=lambda r: (r["operative_version_date"] or "", r["id"]))
    return children_by_parent


def load_proceeding_events(
    proceeding: Proceeding,
    target_date: date,
    visible_version_ids: set[int],
    visible_dv_ids: set[int],
    visible_item_ids: set[int],
) -> list[dict]:
    """Load proceeding-level unattached ProceduralEvents (family__isnull=True) up to target_date."""
    qs = (
        ProceduralEvent.objects.filter(
            proceeding=proceeding,
            family__isnull=True,
            event_date__isnull=False,
            event_date__lte=target_date,
        )
        .select_related(
            "actor__party",
            "proof_version__evidence_item",
            "source_correspondence",
            "claim",
            "family_version",
            "family__doc_type",
        )
        .prefetch_related("recipients__party__party", "recipients__proof_version__evidence_item")
    )
    events = [ev for ev in qs if ev.family_version_id is None or ev.family_version_id in visible_version_ids]
    events.sort(key=lambda ev: (ev.event_date, ev.event_time or time.min, ev.id))
    show_kept((events, "actor"))
    return [_serialize_event(ev, visible_dv_ids, visible_item_ids) for ev in events]


def _serialize_mapping_ref(m: ParagraphMapping, eff_date_fn) -> dict:
    return {
        "mapping_id": m.id, "kind": m.kind, "kind_label": m.get_kind_display(),
        "from_version_id": m.from_version_id, "from_version_number": m.from_version.version_number,
        "from_version_date": _iso(eff_date_fn(m.from_version)),
        "old_paragraph_id": m.old_paragraph_id,
        "old_paragraph_label": _fmt_para_label(m.old_paragraph) if m.old_paragraph_id else None,
        "old_paragraph_part": m.old_paragraph.part if m.old_paragraph_id else "",
        "to_version_id": m.to_version_id, "to_version_number": m.to_version.version_number,
        "to_version_date": _iso(eff_date_fn(m.to_version)),
        "to_version_status": m.to_version.status,
        "new_paragraph_id": m.new_paragraph_id,
        "new_paragraph_label": _fmt_para_label(m.new_paragraph) if m.new_paragraph_id else None,
        "new_paragraph_part": m.new_paragraph.part if m.new_paragraph_id else "",
        "carry_links": m.carry_links, "summary": m.summary,
    }


def load_lineage(
    op_version_ids: set[int], visible_version_ids: set[int], vis_para_qs, eff_date_fn,
) -> tuple[dict[int, list[dict]], dict[int, list[dict]]]:
    origin_by_para: dict[int, list[dict]] = {}
    subsequent_by_para: dict[int, list[dict]] = {}
    if not op_version_ids:
        return origin_by_para, subsequent_by_para
    qs = (
        ParagraphMapping.objects.filter(
            Q(to_version_id__in=op_version_ids) | Q(from_version_id__in=op_version_ids),
            status=ParagraphMapping.Status.CONFIRMED,
            from_version_id__in=visible_version_ids, to_version_id__in=visible_version_ids,
        )
        .filter(Q(old_paragraph__isnull=True) | Q(old_paragraph__in=vis_para_qs))
        .filter(Q(new_paragraph__isnull=True) | Q(new_paragraph__in=vis_para_qs))
        .select_related("from_version", "to_version", "old_paragraph", "new_paragraph")
        .prefetch_related("from_version__events", "to_version__events")
        .order_by("to_version__version_number", "new_paragraph__order", "id")
    )
    for m in qs:
        ref = _serialize_mapping_ref(m, eff_date_fn)
        if m.to_version_id in op_version_ids and m.new_paragraph_id:
            origin_by_para.setdefault(m.new_paragraph_id, []).append(ref)
        if m.from_version_id in op_version_ids and m.old_paragraph_id:
            subsequent_by_para.setdefault(m.old_paragraph_id, []).append(ref)
    return origin_by_para, subsequent_by_para


def reconstruct_legacy_pleadings_as_of(
    proceeding: Proceeding,
    target_date: date,
    *,
    branch: str | None = None,
) -> tuple[list[dict], list[dict]]:
    """Reconstruct unmirrored, non-deleted FILED legacy PleadingVersions as of target_date."""
    if branch is not None and branch not in LEGACY_DOC_TYPES_BY_BRANCH:
        return [], []

    mirrored_dfv = DocumentFamilyVersion.objects.filter(
        family__proceeding=proceeding, pleading_version_id=OuterRef("pk")
    )
    mirrored_fam = DocumentFamily.objects.filter(
        proceeding=proceeding, pleading_version_id=OuterRef("pk")
    )
    deleted = DeletedPleading.objects.filter(pleading_version_id=OuterRef("pk"))
    qs = (
        PleadingVersion.objects.filter(proceeding=proceeding, status=PleadingVersion.Status.FILED)
        .filter(~Exists(mirrored_dfv), ~Exists(mirrored_fam), ~Exists(deleted))
        .select_related("author__party")
        .order_by("id")
    )
    if branch is not None:
        qs = qs.filter(doc_type__in=LEGACY_DOC_TYPES_BY_BRANCH[branch])

    pleadings = list(qs)
    if not pleadings:
        return [], []
    show_kept((pleadings, "author"))

    by_id = {pv.id: pv for pv in pleadings}
    children: dict[int, int] = {}
    for pv in pleadings:
        if pv.supersedes_id and pv.supersedes_id in by_id:
            children[pv.supersedes_id] = pv.id

    roots = [pv for pv in pleadings if not pv.supersedes_id or pv.supersedes_id not in by_id]
    chains: list[list[PleadingVersion]] = []
    seen: set[int] = set()
    for root in roots:
        chain: list[PleadingVersion] = []
        curr: PleadingVersion | None = root
        while curr is not None and curr.id not in seen:
            seen.add(curr.id)
            chain.append(curr)
            nxt_id = children.get(curr.id)
            curr = by_id.get(nxt_id) if nxt_id is not None else None
        if chain:
            chains.append(chain)

    operative_chains: list[tuple[PleadingVersion, list[PleadingVersion], int]] = []
    undated_rows: list[dict] = []
    for chain in chains:
        dated_as_of = [
            (pv.filed_on, idx, pv.id, pv)
            for idx, pv in enumerate(chain, start=1)
            if pv.filed_on is not None and pv.filed_on <= target_date
        ]
        if dated_as_of:
            dated_as_of.sort(key=lambda item: (item[0], item[1], item[2]))
            _, op_idx, _, pv_op = dated_as_of[-1]
            operative_chains.append((pv_op, chain, op_idx))
        elif any(pv.filed_on is None for pv in chain):
            pv = chain[-1]
            pv_branch = LEGACY_BRANCH_BY_DOC_TYPE.get(pv.doc_type, DocumentFamily.Branch.MAIN)
            undated_rows.append({
                "id": pv.id,
                "pleading_version_id": pv.id,
                "title": pv.title,
                "doc_type": pv.doc_type,
                "doc_type_label": pv.get_doc_type_display(),
                "branch": pv_branch,
                "branch_label": DocumentFamily.Branch(pv_branch).label,
                "author": {
                    "id": pv.author_id,
                    "name": pv.author.party.display_name,
                    "role": pv.author.role,
                    "role_label": pv.author.get_role_display(),
                },
                "status": "undated",
                "filed_on": None,
                "reason": "Legacy pleading filing date (filed_on) not recorded; presence cannot be assumed.",
            })

    op_pv_ids = [pv_op.id for pv_op, _, _ in operative_chains]
    paras_by_pv: dict[int, list[PleadingParagraph]] = {}
    if op_pv_ids:
        raw_para_ids = list(
            PleadingParagraph.objects.filter(version_id__in=op_pv_ids).values_list("id", flat=True)
        )
        if raw_para_ids:
            for p in visible_legacy_pleadings(proceeding, raw_para_ids).order_by("version_id", "order", "id"):
                paras_by_pv.setdefault(p.version_id, []).append(p)

    operative_rows: list[dict] = []
    for pv_op, chain, op_idx in operative_chains:
        pv_branch = LEGACY_BRANCH_BY_DOC_TYPE.get(pv_op.doc_type, DocumentFamily.Branch.MAIN)
        versions_as_of = [pv for pv in chain if pv.filed_on is not None and pv.filed_on <= target_date]
        later_versions = chain[op_idx:]
        operative_rows.append({
            "id": pv_op.id,
            "pleading_version_id": pv_op.id,
            "title": pv_op.title,
            "doc_type": pv_op.doc_type,
            "doc_type_label": pv_op.get_doc_type_display(),
            "branch": pv_branch,
            "branch_label": DocumentFamily.Branch(pv_branch).label,
            "author": {
                "id": pv_op.author_id,
                "name": pv_op.author.party.display_name,
                "role": pv_op.author.role,
                "role_label": pv_op.author.get_role_display(),
            },
            "status": "operative",
            "filed_on": _iso(pv_op.filed_on),
            "supersedes_id": pv_op.supersedes_id,
            "version_count_as_of": len(versions_as_of),
            "later_version_count": len(later_versions),
            "paragraphs": [
                {
                    "id": p.id,
                    "part": p.part,
                    "label": p.label,
                    "locator": f"¶ {p.label.strip().lstrip('¶').strip()}" if p.label.strip() else f"#{p.id}",
                    "order": p.order,
                    "text": p.text,
                }
                for p in paras_by_pv.get(pv_op.id, ())
            ],
        })

    operative_rows.sort(key=lambda r: (r["filed_on"] or "", r["id"]), reverse=True)
    undated_rows.sort(key=lambda r: r["id"])
    return operative_rows, undated_rows


def build_branch_summary(
    operative_entries: list[dict],
    undated_entries: list[dict],
    not_yet_entries: list[dict],
    legacy_pleadings_as_of: list[dict],
) -> list[dict]:
    """Summarize reconstructed counts across all 7 DocumentFamily.Branch values."""
    op_counts: dict[str, int] = {}
    undated_counts: dict[str, int] = {}
    not_yet_counts: dict[str, int] = {}
    legacy_counts: dict[str, int] = {}
    for row in operative_entries:
        op_counts[row["branch"]] = op_counts.get(row["branch"], 0) + 1
    for row in undated_entries:
        undated_counts[row["branch"]] = undated_counts.get(row["branch"], 0) + 1
    for row in not_yet_entries:
        not_yet_counts[row["branch"]] = not_yet_counts.get(row["branch"], 0) + 1
    for row in legacy_pleadings_as_of:
        legacy_counts[row["branch"]] = legacy_counts.get(row["branch"], 0) + 1

    return [
        {
            "branch": branch_value,
            "label": branch_label,
            "operative_count": op_counts.get(branch_value, 0),
            "undated_count": undated_counts.get(branch_value, 0),
            "not_yet_existed_count": not_yet_counts.get(branch_value, 0),
            "legacy_pleading_count": legacy_counts.get(branch_value, 0),
            "supports_legacy_pleading_model": branch_value in LEGACY_DOC_TYPES_BY_BRANCH,
        }
        for branch_value, branch_label in DocumentFamily.Branch.choices
    ]
