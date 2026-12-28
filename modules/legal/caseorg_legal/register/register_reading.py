"""Reading the register: the list, one document, the court timeline and the version on a day."""

from __future__ import annotations

from datetime import date

from django.db.models import Count, Prefetch, Q
from django.http import Http404

from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_core.documents import scope
from caseorg_legal.binders.models import BinderLeaf, CaseAlias

from . import answer_progress, endings, filers
from .names import drafts_for, file_prefetches, files_for
from .catalogue import CLASS_LABELS, DOCUMENT_CLASSES
from .models import DocumentFamily, DocumentFamilyVersion, ProceduralEvent, ReviewQueueItem
from .service_shared import _serialize_event, _serialize_version, _version_is_visible
from .document_types import ensure_catalogue
from .review_queue import visible_review_queue


def list_register(
    proceeding: Proceeding,
    *,
    shortcut: str = "",
    home_class: int | None = None,
    party_id: int | None = None,
    party_group_id: int | None = None,
    party_ids: tuple[int, ...] = (),
    group_ids: tuple[int, ...] = (),
    q: str = "",
    show_history: bool = False,
    as_of: date | None = None,
) -> dict:
    """Return the newest-first document register for a proceeding, enforcing scope on every linked file."""
    ensure_catalogue()

    matching_families = None
    if party_id or party_group_id or party_ids or group_ids:
        parties, groups = filers.filter_ids(proceeding, (*party_ids, party_id), (*group_ids, party_group_id))
        matching_families = set(
            DocumentFamily.objects.filter(filers.filter_query(parties, groups), proceeding=proceeding)
            .values_list("id", flat=True)
        )

    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)

    aliases_by_item: dict[int, list[str]] = {}
    for ca in CaseAlias.objects.filter(proceeding=proceeding):
        aliases_by_item.setdefault(ca.evidence_item_id, []).append(ca.label)

    binder_counts_by_dv = dict(
        BinderLeaf.objects.filter(
            edition__binder__proceeding=proceeding, version_id__in=visible_dv_ids
        )
        .values("version_id")
        .annotate(c=Count("id"))
        .values_list("version_id", "c")
    )

    families = list(
        DocumentFamily.objects.filter(proceeding=proceeding)
        .select_related("doc_type", "party__party", "party_group", "related_family")
        .prefetch_related(
            filers.prefetch(),
            Prefetch(
                "versions",
                queryset=DocumentFamilyVersion.objects.select_related(
                    "document_version__evidence_item", "source_correspondence"
                )
                .prefetch_related("events")
                .annotate(paragraph_count=Count("paragraphs", distinct=True))
                .order_by("-version_number", "-id"),
            ),
            *file_prefetches(proceeding),
            Prefetch(
                "events",
                queryset=ProceduralEvent.objects.select_related(
                    "actor__party",
                    "proof_version__evidence_item",
                    "source_correspondence",
                    "claim",
                    "family_version",
                    "replaced_by",
                ).prefetch_related("recipients__party__party", "recipients__proof_version__evidence_item"),
            ),
        )
    )

    filers.show_kept(families)
    # Counts across the whole proceeding before facet filters
    class_counts: dict[int, int] = {num: 0 for num, _, _ in DOCUMENT_CLASSES}
    shortcut_counts = {"all": 0, "pleadings": 0, "applications": 0, "orders": 0, "correspondence": 0}

    rows: list[dict] = []
    term = q.strip().lower()

    for fam in families:
        versions = list(fam.versions.all())
        # Hide a family entirely if every version points at an evidence file that is not permitted here.
        if versions and all(
            v.document_version_id is not None and v.document_version_id not in visible_dv_ids for v in versions
        ):
            continue

        if as_of is not None:
            current_v = resolve_version_as_of(fam, as_of, even_ended=True)  # it stays in the court file
            if current_v is None:
                continue
        else:
            current_v = next((v for v in versions if v.is_current), versions[0] if versions else None)

        class_counts[fam.home_class] = class_counts.get(fam.home_class, 0) + 1
        shortcut_counts["all"] += 1
        if fam.doc_type.is_pleading or fam.home_class == 1:
            shortcut_counts["pleadings"] += 1
        if fam.doc_type.is_application or fam.home_class == 2:
            shortcut_counts["applications"] += 1
        if fam.doc_type.is_order or fam.home_class == 7:
            shortcut_counts["orders"] += 1
        has_corr = any(v.source_correspondence_id in visible_item_ids for v in versions) or fam.doc_type.code == "correspondence_record"
        if has_corr:
            shortcut_counts["correspondence"] += 1

        # Apply filters
        if shortcut == "pleadings" and not (fam.doc_type.is_pleading or fam.home_class == 1):
            continue
        if shortcut == "applications" and not (fam.doc_type.is_application or fam.home_class == 2):
            continue
        if shortcut == "orders" and not (fam.doc_type.is_order or fam.home_class == 7):
            continue
        if shortcut == "correspondence" and not has_corr:
            continue
        if home_class is not None and fam.home_class != home_class:
            continue
        if matching_families is not None and fam.id not in matching_families:
            continue
        filing_parties, filing_groups = filers.selection(fam)

        form_num = fam.form_number_override or fam.doc_type.form_number
        ev_label = (
            current_v.document_version.evidence_item.label
            if current_v and current_v.document_version_id in visible_dv_ids
            else ""
        )
        if term:
            haystack = " ".join(
                [
                    fam.display_label,
                    fam.official_title,
                    fam.short_name,
                    *(fam.other_names or []),
                    fam.doc_type.name,
                    form_num,
                    f"form {form_num}" if form_num else "",
                    *filers.labels(filing_parties, filing_groups),
                    *(party.party.name for party in filing_parties),
                    ev_label,
                    # EV-labels of every visible version, so a file is findable after a
                    # later (e.g. paper-only) version becomes current.
                    *(
                        v.document_version.evidence_item.label
                        for v in versions
                        if v.document_version_id in visible_dv_ids
                    ),
                    # …and by the numbers those files had before (EV- before they became CD-).
                    *(
                        alias.label
                        for v in versions
                        if v.document_version_id in visible_dv_ids
                        for alias in v.document_version.evidence_item.label_aliases.all()
                    ),
                    *(fam.doc_type.aliases or []),
                ]
            ).lower()
            if term not in haystack:
                continue

        # Service summary across events
        served_parties: set[str] = set()
        for ev in fam.events.all():
            if ev.event_kind == ProceduralEvent.Kind.SERVED:
                for r in ev.recipients.all():
                    served_parties.add(r.recipient_name)
        earlier_count = max(0, len(versions) - 1)
        serialized_current = (
            _serialize_version(current_v, proceeding, visible_dv_ids, visible_item_ids, aliases_by_item, binder_counts_by_dv)
            if current_v
            else None
        )
        serialized_versions = (
            [
                serialized_current if v == current_v else _serialize_version(
                    v, proceeding, visible_dv_ids, visible_item_ids, aliases_by_item, binder_counts_by_dv
                )
                for v in versions
                if _version_is_visible(v.document_version_id, visible_dv_ids)
            ]
            if show_history
            else []
        )

        rows.append(
            {
                "id": fam.id,
                "display_label": fam.display_label,
                "official_title": fam.official_title,
                "short_name": fam.short_name,
                "other_names": fam.other_names or [],
                "home_class": fam.home_class,
                "home_class_label": CLASS_LABELS.get(fam.home_class, ""),
                "doc_type": {
                    "id": fam.doc_type_id,
                    "code": fam.doc_type.code,
                    "name": fam.doc_type.name,
                    "form_number": form_num,
                    "is_pleading": fam.doc_type.is_pleading,
                    "is_application": fam.doc_type.is_application,
                    "is_order": fam.doc_type.is_order,
                },
                "filers": filers.serialize(filing_parties, filing_groups),
                "party": (
                    {
                        "id": fam.party_id,
                        "name": fam.party.party.display_name,
                        "role": fam.party.role,
                        "role_label": fam.party.get_role_display(),
                    }
                    if fam.party_id
                    else None
                ),
                "party_group": (
                    {
                        "id": fam.party_group_id,
                        "name": fam.party_group.name,
                        "kind": fam.party_group.kind,
                    }
                    if fam.party_group_id
                    else None
                ),
                "filed_by": fam.filed_by,
                "branch": fam.branch,
                "branch_label": fam.get_branch_display(),
                "related_family": (
                    {"id": fam.related_family_id, "display_label": fam.related_family.display_label}
                    if fam.related_family_id
                    else None
                ),
                "is_paper_only": fam.is_paper_only,
                "current_version": serialized_current,
                "display_version": serialized_current,
                "meaningful_date": serialized_current["meaningful_date"] if serialized_current else None,
                "date_kind": serialized_current["date_kind"] if serialized_current else "unknown",
                "date_kind_label": serialized_current["date_kind_label"] if serialized_current else "Filing date unknown",
                "earlier_version_count": earlier_count,
                "version_count": len(versions),
                "served_recipient_count": len(served_parties),
                "event_count": len(list(fam.events.all())),
                "ended": endings.told(current_v, versions, fam.events.all(), visible_dv_ids, as_of),
                "has_correspondence": has_corr,
                "history": serialized_versions,
                # The thread under the row: drafts and each version's other files.
                "drafts": drafts_for(fam),
                "version_files": files_for(versions),
            }
        )

    answer_progress.add_to_register(proceeding, rows)

    # Newest first, including the most recently added document on a shared date.
    dated = [r for r in rows if r["meaningful_date"]]
    undated = [r for r in rows if not r["meaningful_date"]]
    dated.sort(key=lambda r: (r["meaningful_date"], r["id"]), reverse=True)
    undated.sort(key=lambda r: r["id"])

    open_review_count = visible_review_queue(proceeding).filter(status=ReviewQueueItem.Status.OPEN).count()

    return {
        "proceeding": proceeding.code,
        "as_of": as_of.isoformat() if as_of else None,
        "open_review_count": open_review_count,
        "classes": [
            {"id": num, "slug": slug, "label": label, "count": class_counts.get(num, 0)}
            for num, slug, label in DOCUMENT_CLASSES
        ],
        "shortcuts": shortcut_counts,
        "items": dated + undated,
        "dated_count": len(dated),
        "undated_count": len(undated),
    }


def get_family_detail(proceeding: Proceeding, family_id: int) -> dict:
    family = (
        DocumentFamily.objects.filter(proceeding=proceeding, id=family_id)
        .select_related("doc_type", "party__party", "party_group", "related_family")
        .prefetch_related(
            filers.prefetch(),
            Prefetch(
                "versions",
                queryset=DocumentFamilyVersion.objects.select_related(
                    "document_version__evidence_item", "source_correspondence"
                )
                .annotate(paragraph_count=Count("paragraphs", distinct=True))
                .order_by("-version_number", "-id"),
            ),
            *file_prefetches(proceeding),
            Prefetch(
                "events",
                queryset=ProceduralEvent.objects.select_related(
                    "actor__party",
                    "proof_version__evidence_item",
                    "source_correspondence",
                    "claim",
                    "family_version",
                    "family__doc_type",
                    "replaced_by",
                ).prefetch_related("recipients__party__party", "recipients__proof_version__evidence_item"),
            ),
            "related_children",
        )
        .first()
    )
    if family is None:
        raise Http404("Document not found in this proceeding.")
    filers.show_kept([family])

    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)

    versions = list(family.versions.all())
    if versions and all(
        v.document_version_id is not None and v.document_version_id not in visible_dv_ids for v in versions
    ):
        raise Http404("Document not available in this proceeding.")

    aliases_by_item: dict[int, list[str]] = {}
    for ca in CaseAlias.objects.filter(proceeding=proceeding):
        aliases_by_item.setdefault(ca.evidence_item_id, []).append(ca.label)
    binder_counts_by_dv = dict(
        BinderLeaf.objects.filter(edition__binder__proceeding=proceeding, version_id__in=visible_dv_ids)
        .values("version_id")
        .annotate(c=Count("id"))
        .values_list("version_id", "c")
    )

    form_num = family.form_number_override or family.doc_type.form_number
    return {
        "id": family.id,
        "proceeding": proceeding.code,
        "display_label": family.display_label,
        "official_title": family.official_title,
        "home_class": family.home_class,
        "home_class_label": CLASS_LABELS.get(family.home_class, ""),
        "doc_type": {
            "id": family.doc_type_id,
            "code": family.doc_type.code,
            "name": family.doc_type.name,
            "form_number": form_num,
            "default_route": family.doc_type.default_route,
            "is_pleading": family.doc_type.is_pleading,
            "is_application": family.doc_type.is_application,
            "is_order": family.doc_type.is_order,
        },
        "filers": filers.serialize(*filers.selection(family)),
        "party": (
            {
                "id": family.party_id,
                "name": family.party.party.display_name,
                "role": family.party.role,
                "role_label": family.party.get_role_display(),
            }
            if family.party_id
            else None
        ),
        "party_group": (
            {
                "id": family.party_group_id,
                "name": family.party_group.name,
                "kind": family.party_group.kind,
            }
            if family.party_group_id
            else None
        ),
        "filed_by": family.filed_by,
        "branch": family.branch,
        "branch_label": family.get_branch_display(),
        "related_family": (
            {"id": family.related_family_id, "display_label": family.related_family.display_label}
            if family.related_family_id
            else None
        ),
        "related_children": [
            {"id": c.id, "display_label": c.display_label, "home_class": c.home_class}
            for c in family.related_children.all()
        ],
        "is_paper_only": family.is_paper_only,
        "short_name": family.short_name,
        "other_names": family.other_names or [],
        "notes": family.notes,
        "drafts": drafts_for(family),
        "version_files": files_for(versions),
        "versions": [
            _serialize_version(v, proceeding, visible_dv_ids, visible_item_ids, aliases_by_item, binder_counts_by_dv)
            for v in versions
            if _version_is_visible(v.document_version_id, visible_dv_ids)
        ],
        "events": [_serialize_event(ev, visible_dv_ids, visible_item_ids) for ev in family.events.all()],
        "ended": endings.told(next((v for v in versions if v.is_current), None), versions, family.events.all(), visible_dv_ids),
        "created_at": family.created_at.isoformat(),
        "updated_at": family.updated_at.isoformat(),
    }


def court_timeline(
    proceeding: Proceeding,
    *,
    event_kind: str = "",
    home_class: int | None = None,
    party_id: int | None = None,
    party_ids: tuple[int, ...] = (),
    group_ids: tuple[int, ...] = (),
    claim_local_id: str = "",
    order_desc: bool = False,
) -> dict:
    """Return the Court Process Timeline (filings, service, correspondence deliveries, hearings, orders)."""
    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)

    qs = (
        ProceduralEvent.objects.filter(proceeding=proceeding)
        .select_related(
            "family__doc_type",
            "family_version__document_version__evidence_item",
            "actor__party",
            "proof_version__evidence_item",
            "source_correspondence",
            "claim",
        )
        .prefetch_related("recipients__party__party", "recipients__proof_version__evidence_item")
    )
    if event_kind:
        qs = qs.filter(event_kind=event_kind)
    if home_class is not None:
        qs = qs.filter(family__home_class=home_class)
    if party_id or party_ids or group_ids:
        parties, groups = filers.filter_ids(proceeding, (*party_ids, party_id), group_ids)
        qs = qs.filter(
            Q(actor_id__in=parties) | Q(recipients__party_id__in=parties) | filers.filter_query(parties, groups, "family__")
        ).distinct()
    if claim_local_id:
        qs = qs.filter(claim__local_id=claim_local_id)

    events = list(qs)
    show_kept((events, "actor"))
    items = []
    for ev in events:
        if (
            ev.family_version_id
            and ev.family_version.document_version_id is not None
            and ev.family_version.document_version_id not in visible_dv_ids
        ):
            continue
        row = _serialize_event(ev, visible_dv_ids, visible_item_ids)
        if ev.family_version_id and ev.family_version.document_version_id in visible_dv_ids:
            dv = ev.family_version.document_version
            row["evidence"] = {"label": dv.evidence_item.label, "version": dv.number}
        else:
            row["evidence"] = None
        items.append(row)

    dated = [i for i in items if i["event_date"]]
    undated = [i for i in items if not i["event_date"]]
    dated.sort(key=lambda i: (i["event_date"], i["event_time"] or "", i["id"]), reverse=order_desc)
    undated.sort(key=lambda i: i["id"])

    return {
        "proceeding": proceeding.code,
        "dated_count": len(dated),
        "undated_count": len(undated),
        "items": dated + undated,
    }


# ---------------------------------------------------------------------------
# As-of historical views, paragraph comparison and review queue
# ---------------------------------------------------------------------------

_NON_OPERATIVE_VERSION_STATUSES = frozenset(
    {
        DocumentFamilyVersion.Status.DRAFT,
        DocumentFamilyVersion.Status.PROPOSED,
        DocumentFamilyVersion.Status.RETURNED,
        DocumentFamilyVersion.Status.WITHDRAWN,
    }
)


def resolve_version_as_of(
    family: DocumentFamily, as_of_date: date, *, even_ended: bool = False,
) -> DocumentFamilyVersion | None:
    """Return the operative DocumentFamilyVersion of `family` as of `as_of_date`, or None.

    `even_ended` also returns the last version of a document that had been withdrawn, struck out or replaced by then.
    """
    candidates: list[tuple[date, int, int, DocumentFamilyVersion]] = []
    versions, events = list(family.versions.all()), list(family.events.all())
    dated_end = {ev.family_version_id for ev in events if ev.event_kind in endings.ENDS and ev.event_date}
    for v in versions:
        if endings.is_addition(v):
            continue
        # A withdrawn version was in force until the day its withdrawal is dated.
        if v.status in _NON_OPERATIVE_VERSION_STATUSES and not (
                v.status == DocumentFamilyVersion.Status.WITHDRAWN and v.id in dated_end):
            continue
        eff_date = endings.version_date(v)
        if eff_date is not None and eff_date <= as_of_date:
            candidates.append((eff_date, v.version_number, v.id, v))
    if not candidates:
        return None
    # Copies (stamped, filed, redacted, rescanned) never change the operative text, so a
    # later-dated copy must not displace the amended/primary version it copies.
    operative = [c for c in candidates if c[3].role not in _COPY_VERSION_ROLES]
    pool = operative or candidates
    pool.sort(key=lambda c: (c[0], c[1], c[2]))
    found = pool[-1][3]
    return None if not even_ended and endings.ending(found, versions, events, as_of_date) else found


_COPY_VERSION_ROLES = {
    DocumentFamilyVersion.Role.FILED_COPY,
    DocumentFamilyVersion.Role.STAMPED_COPY,
    DocumentFamilyVersion.Role.REDACTION,
    DocumentFamilyVersion.Role.BETTER_SCAN,
}
