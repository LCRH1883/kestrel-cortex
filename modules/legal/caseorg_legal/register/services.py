"""Domain services for the Case Document Register, Court Process Timeline, and Pleading Worksheet.

Security & provenance invariants:
- Every read involving an EvidenceItem or DocumentVersion goes through
  `caseorg_core.documents.scope` (visible_items / visible_versions / flags_for).
- Linking a DocumentVersion or source correspondence item checks visibility in
  the target proceeding and rejects cross-case links without an APPROVED grant.
- File upload timestamps are never promoted to court filing/service dates.
- Existing legacy PleadingVersion rows can be mirrored non-destructively into
  the register with `history_unknown=True` when no filing date was recorded.
"""

from __future__ import annotations

from datetime import date, time
import difflib
import re

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.http import Http404
from django.utils import timezone
from django.utils.text import slugify

from caseorg_core.cases.models import (
    ClaimIssue,
    ClaimParagraph,
    PleadingVersion,
    Position,
    Proceeding,
    ProceedingParty,
)
from caseorg_core.cases.parties import group_members
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, FamilyLink
from caseorg_legal.binders.models import BinderLeaf, CaseAlias

from . import filers, paragraph_detect, paragraph_edit, paragraph_numbering, paragraph_pages
from .kept_uses import is_on_record
from .names import drafts_for, file_prefetches, files_for
from .visibility import visible_family_versions, visible_paragraphs
from .catalogue import CLASS_LABELS, DOCUMENT_CLASSES, SEED_DOCUMENT_TYPES
from .models import (
    DeletedPleading,
    DocumentClass,
    DocumentFamily,
    DocumentFamilyVersion,
    DocumentType,
    ParagraphAnchor,
    ParagraphClaimLink,
    ParagraphMapping,
    ProceduralEvent,
    ProceduralRecipient,
    ResponseMatch,
    ReviewQueueItem,
)

PLEADING_DOC_TYPE_MAP: dict[str, str] = {
    PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM: "nocc",
    PleadingVersion.DocType.RESPONSE_TO_CIVIL_CLAIM: "response_civil_claim",
    PleadingVersion.DocType.COUNTERCLAIM: "counterclaim",
    PleadingVersion.DocType.RESPONSE_TO_COUNTERCLAIM: "response_counterclaim",
    PleadingVersion.DocType.REPLY: "reply_pleading",
    PleadingVersion.DocType.PETITION: "petition",
    PleadingVersion.DocType.RESPONSE_TO_PETITION: "response_petition",
}


def ensure_catalogue() -> None:
    """Idempotently seed the 8-class BC Supreme Court civil document catalogue."""
    existing = set(DocumentType.objects.values_list("code", flat=True))
    to_create = []
    for entry in SEED_DOCUMENT_TYPES:
        if entry["code"] in existing:
            continue
        to_create.append(
            DocumentType(
                code=entry["code"],
                name=entry["name"],
                home_class=entry["home_class"],
                form_number=entry.get("form_number", ""),
                aliases=entry.get("aliases", []),
                default_route=entry.get("default_route", ""),
                is_pleading=entry.get("is_pleading", False),
                is_application=entry.get("is_application", False),
                is_order=entry.get("is_order", False),
                sort_order=entry.get("sort_order", 50),
            )
        )
    if to_create:
        DocumentType.objects.bulk_create(to_create, ignore_conflicts=True)


_CLASS_SLUG_TO_NUM: dict[str, int] = {slug: num for num, slug, _ in DOCUMENT_CLASSES}
_CLASS_LABEL_TO_NUM: dict[str, int] = {label.lower(): num for num, _, label in DOCUMENT_CLASSES}
_CLASS_NUM_TO_SLUG: dict[int, str] = {num: slug for num, slug, _ in DOCUMENT_CLASSES}


def _serialize_document_type(dt: DocumentType) -> dict:
    return {
        "id": dt.id,
        "code": dt.code,
        "name": dt.name,
        "home_class": dt.home_class,
        "doc_class": _CLASS_NUM_TO_SLUG.get(dt.home_class, ""),
        "home_class_label": CLASS_LABELS.get(dt.home_class, ""),
        "form_number": dt.form_number,
        "aliases": dt.aliases or [],
        "default_route": dt.default_route,
        "is_pleading": dt.is_pleading,
        "is_application": dt.is_application,
        "is_order": dt.is_order,
        "is_custom": dt.is_custom,
    }


def _parse_doc_class(raw) -> int:
    if isinstance(raw, bool) or raw is None or raw == "":
        raise ValueError("A valid doc_class / home_class (1-8 or class slug) is required.")
    if isinstance(raw, int):
        if raw in DocumentClass.values:
            return raw
        raise ValueError(f"Invalid doc_class: {raw}")
    s = str(raw).strip()
    if s.isdigit():
        num = int(s)
        if num in DocumentClass.values:
            return num
    low = s.lower()
    if low in _CLASS_SLUG_TO_NUM:
        return _CLASS_SLUG_TO_NUM[low]
    if low in _CLASS_LABEL_TO_NUM:
        return _CLASS_LABEL_TO_NUM[low]
    raise ValueError(f"Invalid doc_class: {raw}")


def list_document_types(q: str = "") -> list[dict]:
    ensure_catalogue()
    qs = DocumentType.objects.all()
    rows = []
    term = q.strip().lower()
    for dt in qs:
        haystack = " ".join([dt.name, dt.form_number, dt.code, dt.default_route, *(dt.aliases or [])]).lower()
        if term and term not in haystack:
            continue
        rows.append(_serialize_document_type(dt))
    return rows


@transaction.atomic
def create_document_type(payload: dict) -> dict:
    """Create a custom DocumentType in the data-driven catalogue."""
    ensure_catalogue()
    if not isinstance(payload, dict):
        raise ValueError("Invalid request body.")
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("Document type name is required.")

    raw_class = payload.get("home_class")
    if raw_class is None or raw_class == "":
        raw_class = payload.get("doc_class")
    home_class = _parse_doc_class(raw_class)

    raw_code = (payload.get("code") or "").strip()
    if raw_code:
        code = slugify(raw_code).replace("-", "_")[:50]
        if not code:
            raise ValueError("Invalid document type code.")
        if DocumentType.objects.filter(code=code).exists():
            raise ValueError(f"Document type code '{code}' already exists.")
    else:
        base = (slugify(name).replace("-", "_") or "custom_type")[:45]
        code = base
        suffix = 2
        while DocumentType.objects.filter(code=code).exists():
            tag = f"_{suffix}"
            code = f"{base[: 50 - len(tag)]}{tag}"
            suffix += 1

    raw_aliases = payload.get("aliases")
    if isinstance(raw_aliases, list):
        aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
    elif isinstance(raw_aliases, str):
        aliases = [a.strip() for a in re.split(r"[,;]+", raw_aliases) if a.strip()]
    else:
        aliases = []

    default_route = (payload.get("default_route") or payload.get("rule_reference") or "").strip()[:80]
    form_number = (payload.get("form_number") or "").strip()[:20]

    dt = DocumentType.objects.create(
        code=code,
        name=name[:200],
        home_class=home_class,
        form_number=form_number,
        aliases=aliases,
        default_route=default_route,
        is_pleading=bool(payload.get("is_pleading", home_class == DocumentClass.PLEADINGS)),
        is_application=bool(payload.get("is_application", home_class == DocumentClass.APPLICATIONS)),
        is_order=bool(payload.get("is_order", home_class == DocumentClass.DECISIONS)),
        is_custom=True,
        sort_order=int(payload.get("sort_order") or 90),
    )
    return _serialize_document_type(dt)


def _visible_version_for_item(proceeding: Proceeding, label: str, version_num: int | None = None) -> tuple[DocumentVersion, Acquisition | None]:
    """Resolve an EvidenceItem + version strictly through documents.scope."""
    item = scope.item_or_404(proceeding, label)
    versions = scope.visible_versions(proceeding, item).select_related("blob").order_by("-number")
    if version_num is not None:
        dv = versions.filter(number=version_num).first()
    else:
        dv = versions.first()
    if dv is None:
        raise Http404("No permitted version for this evidence item in this proceeding.")
    acq = (
        scope.visible_acquisitions(proceeding)
        .filter(evidence_item=item, blob_id=dv.blob_id)
        .order_by("created_at")
        .first()
    )
    return dv, acq


def _detect_parent_correspondence(proceeding: Proceeding, dv: DocumentVersion) -> EvidenceItem | None:
    """If this DocumentVersion was extracted from a correspondence email, return that parent email (if visible)."""
    link = (
        FamilyLink.objects.filter(
            Q(child_version=dv) | Q(child_item_id=dv.evidence_item_id),
            parent_version__in=scope.all_visible_versions(proceeding),
        )
        .select_related("parent_version__evidence_item")
        .order_by("created_at")
        .first()
    )
    if link is None:
        return None
    return link.parent_version.evidence_item


@transaction.atomic
def sync_existing_pleadings(proceeding: Proceeding, actor) -> int:
    """Non-destructively mirror existing PleadingVersion chains into DocumentFamily / DocumentFamilyVersion.

    Preserves exact filed_on dates where recorded; marks undated items as
    date_kind=UNKNOWN and history_unknown=True without inventing court dates.
    """
    linked = DocumentFamilyVersion.objects.filter(family__proceeding=proceeding)
    pending = PleadingVersion.objects.filter(proceeding=proceeding).filter(
        ~Exists(linked.filter(pleading_version_id=OuterRef("pk"))),
        ~Exists(DeletedPleading.objects.filter(pleading_version_id=OuterRef("pk"))),
    )
    if not pending.exists():
        return 0

    # Register and timeline can open together. Recheck after locking so only one mirrors a chain.
    Proceeding.objects.select_for_update().only("pk").get(pk=proceeding.pk)
    pleadings = list(
        pending.select_related("author__party", "superseded_by")
        .prefetch_related("paragraphs")
        .order_by("id")
    )
    if not pleadings:
        return 0

    ensure_catalogue()
    created_count = 0
    by_id = {pv.id: pv for pv in pleadings}
    parents = {pv.supersedes_id for pv in pleadings if pv.supersedes_id} - by_id.keys()
    version_by_pv = {
        dfv.pleading_version_id: dfv
        for dfv in linked.filter(pleading_version_id__in=parents).select_related("family")
    }

    # Process parents before children
    ordered: list[PleadingVersion] = []
    visited: set[int] = set()

    def visit(pv: PleadingVersion):
        if pv.id in visited:
            return
        visited.add(pv.id)
        if pv.supersedes_id and pv.supersedes_id in by_id:
            visit(by_id[pv.supersedes_id])
        ordered.append(pv)

    for pv in pleadings:
        visit(pv)

    for pv in ordered:
        # A missing (including deliberately deleted) parent starts a new family at this version.
        parent_dfv = version_by_pv.get(pv.supersedes_id) if pv.supersedes_id else None
        if parent_dfv:
            family = parent_dfv.family
            next_num = (family.versions.order_by("-version_number").values_list("version_number", flat=True).first() or 0) + 1
        else:
            type_code = PLEADING_DOC_TYPE_MAP.get(pv.doc_type, "nocc")
            dt = DocumentType.objects.filter(code=type_code).first() or DocumentType.objects.get(code="other_unclassified")
            branch = DocumentFamily.Branch.MAIN
            if pv.doc_type in (PleadingVersion.DocType.COUNTERCLAIM, PleadingVersion.DocType.RESPONSE_TO_COUNTERCLAIM):
                branch = DocumentFamily.Branch.COUNTERCLAIM
            elif pv.doc_type in (PleadingVersion.DocType.PETITION, PleadingVersion.DocType.RESPONSE_TO_PETITION):
                branch = DocumentFamily.Branch.PETITION
            family = DocumentFamily.objects.create(
                proceeding=proceeding,
                doc_type=dt,
                home_class=dt.home_class,
                display_label=pv.title,
                official_title=pv.title,
                party=pv.author,
                branch=branch,
                pleading_version=pv,
                is_paper_only=True,
                created_by=actor,
            )
            next_num = 1
            created_count += 1

        is_curr = pv.is_current
        if is_curr and parent_dfv:
            family.versions.filter(is_current=True).update(
                is_current=False, status=DocumentFamilyVersion.Status.SUPERSEDED
            )
            family.display_label = pv.title
            family.save(update_fields=["display_label", "updated_at"])

        role = DocumentFamilyVersion.Role.AMENDED if parent_dfv else DocumentFamilyVersion.Role.PRIMARY_TEXT
        status = (
            DocumentFamilyVersion.Status.DRAFT
            if pv.status == PleadingVersion.Status.DRAFT
            else (DocumentFamilyVersion.Status.ACTIVE if is_curr else DocumentFamilyVersion.Status.SUPERSEDED)
        )
        dfv = DocumentFamilyVersion.objects.create(
            family=family,
            version_number=next_num,
            role=role,
            predecessor=parent_dfv,
            pleading_version=pv,
            meaningful_date=pv.filed_on,
            date_kind=DocumentFamilyVersion.DateKind.FILED if pv.filed_on else DocumentFamilyVersion.DateKind.UNKNOWN,
            status=status,
            is_current=is_curr,
            history_unknown=pv.filed_on is None,
            summary=pv.title,
            title=pv.title[:300],
            created_by=actor,
        )
        version_by_pv[pv.id] = dfv

        if pv.filed_on and pv.status == PleadingVersion.Status.FILED:
            ProceduralEvent.objects.create(
                proceeding=proceeding,
                family=family,
                family_version=dfv,
                event_kind=ProceduralEvent.Kind.FILED,
                actor=pv.author,
                actor_label=pv.author.party.display_name,
                event_date=pv.filed_on,
                certainty=ProceduralEvent.Certainty.CONFIRMED,
                title=f"Filed {pv.title}",
                recorded_by=actor,
            )

        # Mirror paragraphs and claim links so the pleading worksheet works immediately.
        para_map: dict[int, ParagraphAnchor] = {}
        for pp in pv.paragraphs.all():
            pa = ParagraphAnchor.objects.create(
                family_version=dfv,
                pleading_paragraph=pp,
                part=pp.part,
                label=pp.label,
                order=pp.order,
                text=pp.text,
                created_by=actor,
            )
            para_map[pp.id] = pa
        for cl in ClaimParagraph.objects.filter(paragraph_id__in=para_map.keys()).select_related("claim"):
            ParagraphClaimLink.objects.get_or_create(
                paragraph=para_map[cl.paragraph_id],
                claim=cl.claim,
                defaults={"role": ParagraphClaimLink.Role.MATERIAL_FACT, "created_by": actor},
            )

    return created_count


def _version_is_visible(dv_id: int | None, visible_dv_ids: set[int]) -> bool:
    return dv_id is None or dv_id in visible_dv_ids


def _serialize_version(
    dfv: DocumentFamilyVersion,
    proceeding: Proceeding,
    visible_dv_ids: set[int],
    visible_item_ids: set[int],
    aliases_by_item: dict[int, list[str]],
    binder_counts_by_dv: dict[int, int],
) -> dict:
    dv = dfv.document_version if _version_is_visible(dfv.document_version_id, visible_dv_ids) else None
    corr = dfv.source_correspondence if (dfv.source_correspondence_id in visible_item_ids) else None
    flags = scope.flags_for(proceeding, dv.evidence_item) if dv else []
    ev_info = None
    if dv:
        ev_info = {
            "label": dv.evidence_item.label,
            "title": dv.evidence_item.title,
            "version": dv.number,
            "kind": dv.kind,
            "original_name": dv.original_name,
            "aliases": aliases_by_item.get(dv.evidence_item_id, []),
            "binder_leaves": binder_counts_by_dv.get(dv.id, 0),
            "flags": flags,
        }
    elif dfv.document_version_id is not None:
        # Underlying file exists but is restricted/not granted in this proceeding.
        ev_info = {"restricted": True}

    return {
        "id": dfv.id,
        "version_number": dfv.version_number,
        "role": dfv.role,
        "role_label": dfv.get_role_display(),
        "predecessor_id": dfv.predecessor_id,
        "meaningful_date": dfv.meaningful_date.isoformat() if dfv.meaningful_date else None,
        "date_kind": dfv.date_kind,
        "date_kind_label": dfv.get_date_kind_display(),
        "status": dfv.status,
        "status_label": dfv.get_status_display(),
        "is_current": dfv.is_current,
        "history_unknown": dfv.history_unknown,
        "summary": dfv.summary,
        "title": dfv.title,
        "on_record": is_on_record(dfv),
        "evidence": ev_info,
        "source_correspondence": (
            {"label": corr.label, "title": corr.title} if corr else None
        ),
        "paragraph_count": getattr(dfv, "paragraph_count", None)
        if hasattr(dfv, "paragraph_count")
        else dfv.paragraphs.count(),
        "created_at": dfv.created_at.isoformat(),
    }


def _serialize_event(ev: ProceduralEvent, visible_dv_ids: set[int], visible_item_ids: set[int]) -> dict:
    proof = ev.proof_version if (ev.proof_version_id in visible_dv_ids) else None
    corr = ev.source_correspondence if (ev.source_correspondence_id in visible_item_ids) else None
    recipients = []
    for r in ev.recipients.all():
        r_proof = r.proof_version if (r.proof_version_id in visible_dv_ids) else None
        recipients.append(
            {
                "id": r.id,
                "party_id": r.party_id,
                "recipient_name": r.recipient_name,
                "method": r.method,
                "method_label": r.get_method_display(),
                "served_on": r.served_on.isoformat() if r.served_on else None,
                "acknowledged": r.acknowledged,
                "notes": r.notes,
                "proof": (
                    {"label": r_proof.evidence_item.label, "version": r_proof.number} if r_proof else None
                ),
            }
        )
    return {
        "id": ev.id,
        "family_id": ev.family_id,
        "family_label": ev.family.display_label if ev.family_id else None,
        "family_class": ev.family.home_class if ev.family_id else None,
        "family_doc_type": ev.family.doc_type.name if ev.family_id else None,
        "family_form_number": (
            ev.family.form_number_override or ev.family.doc_type.form_number
            if ev.family_id
            else ""
        ),
        "family_version_id": ev.family_version_id,
        "version_number": ev.family_version.version_number if ev.family_version_id else None,
        "event_kind": ev.event_kind,
        "event_kind_label": ev.get_event_kind_display(),
        "actor_id": ev.actor_id,
        "actor_label": ev.actor.party.display_name if ev.actor_id else ev.actor_label,
        "event_date": ev.event_date.isoformat() if ev.event_date else None,
        "event_time": ev.event_time.strftime("%H:%M") if ev.event_time else None,
        "timezone": ev.timezone,
        "certainty": ev.certainty,
        "certainty_label": ev.get_certainty_display(),
        "title": ev.title,
        "notes": ev.notes,
        "proof": {"label": proof.evidence_item.label, "version": proof.number} if proof else None,
        "source_correspondence": {"label": corr.label, "title": corr.title} if corr else None,
        "claim": (
            {"id": ev.claim_id, "local_id": ev.claim.local_id, "title": ev.claim.title}
            if ev.claim_id
            else None
        ),
        "recipients": recipients,
        "recorded_at": ev.recorded_at.isoformat(),
    }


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
    """Return chronological document register for a proceeding, enforcing scope on every linked file."""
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
                ).prefetch_related("recipients__party__party", "recipients__proof_version__evidence_item"),
            ),
        )
    )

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
            current_v = resolve_version_as_of(fam, as_of)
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
                "has_correspondence": has_corr,
                "history": serialized_versions,
                # The thread under the row: drafts and each version's other files.
                "drafts": drafts_for(fam),
                "version_files": files_for(versions),
            }
        )

    # Sort chronologically: dated items ascending, then explicit undated group at the bottom.
    dated = [r for r in rows if r["meaningful_date"]]
    undated = [r for r in rows if not r["meaningful_date"]]
    dated.sort(key=lambda r: (r["meaningful_date"], r["id"]))
    undated.sort(key=lambda r: r["id"])

    open_review_count = ReviewQueueItem.objects.filter(
        proceeding=proceeding, status=ReviewQueueItem.Status.OPEN
    ).count()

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
                ).prefetch_related("recipients__party__party", "recipients__proof_version__evidence_item"),
            ),
            "related_children",
        )
        .first()
    )
    if family is None:
        raise Http404("Document not found in this proceeding.")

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
        "created_at": family.created_at.isoformat(),
        "updated_at": family.updated_at.isoformat(),
    }


def filed_by_for(raw, parties=(), groups=()) -> str:
    """'us' / 'other' as given, else from the filing party or group's side; '' when nothing says."""
    if raw in (DocumentFamily.FiledBy.US, DocumentFamily.FiledBy.OTHER):
        return raw
    if raw not in (None, ""):
        raise ValueError("Who filed it must be 'us' or 'other'.")
    sides = {party.side for party in parties if party.side}
    sides.update(member.side for group in groups for member in group_members(group) if member.side)
    if sides == {ProceedingParty.Side.OURS}:
        return DocumentFamily.FiledBy.US
    if sides == {ProceedingParty.Side.OPPOSING}:
        return DocumentFamily.FiledBy.OTHER
    return DocumentFamily.FiledBy.NOT_STATED


@transaction.atomic
def create_family(proceeding: Proceeding, actor, payload: dict) -> DocumentFamily:
    ensure_catalogue()
    type_code = (payload.get("doc_type_code") or "other_unclassified").strip()
    dt = DocumentType.objects.filter(code=type_code).first()
    if dt is None:
        raise ValueError(f"Unknown document type '{type_code}'.")

    # Fall back to the official title, then the type name (the drawer shows it as the placeholder).
    display_label = (
        (payload.get("display_label") or "").strip()
        or (payload.get("official_title") or "").strip()
        or dt.name
    )

    home_class = int(payload.get("home_class") or dt.home_class)
    if home_class not in CLASS_LABELS:
        raise ValueError("Invalid document class.")

    filing_parties, filing_groups = filers.resolve(proceeding, payload)

    related_family = None
    if payload.get("related_family_id"):
        related_family = DocumentFamily.objects.filter(
            proceeding=proceeding, id=payload["related_family_id"]
        ).first()
        if related_family is None:
            raise ValueError("Related document does not belong to this proceeding.")

    dv = None
    acq = None
    ev_label = (payload.get("evidence_label") or "").strip()
    if ev_label:
        dv, acq = _visible_version_for_item(
            proceeding, ev_label, version_num=payload.get("evidence_version")
        )

    corr_item = None
    corr_label = (payload.get("source_correspondence_label") or "").strip()
    if corr_label:
        corr_item = scope.item_or_404(proceeding, corr_label)
    elif dv is not None:
        corr_item = _detect_parent_correspondence(proceeding, dv)

    is_paper_only = bool(payload.get("is_paper_only", dv is None))
    filed_by = filed_by_for(payload.get("filed_by"), filing_parties, filing_groups)
    branch = payload.get("branch") or DocumentFamily.Branch.MAIN
    if branch not in DocumentFamily.Branch.values:
        branch = DocumentFamily.Branch.MAIN

    family = DocumentFamily.objects.create(
        proceeding=proceeding,
        doc_type=dt,
        home_class=home_class,
        display_label=display_label,
        official_title=(payload.get("official_title") or "").strip(),
        form_number_override=(payload.get("form_number_override") or "").strip(),
        filed_by=filed_by,
        branch=branch,
        related_family=related_family,
        is_paper_only=is_paper_only,
        notes=(payload.get("notes") or "").strip(),
        created_by=actor,
    )
    if filing_parties or filing_groups:
        filers.write(family, filing_parties, filing_groups)
    actor_label = filers.actor_label(filing_parties, filing_groups)

    meaningful_date = _parse_date(payload.get("meaningful_date"))
    date_kind = payload.get("date_kind") or (
        DocumentFamilyVersion.DateKind.FILED if meaningful_date else DocumentFamilyVersion.DateKind.UNKNOWN
    )
    if date_kind not in DocumentFamilyVersion.DateKind.values or meaningful_date is None:
        # A date kind without a date would show as e.g. "Filed" on an undated version.
        date_kind = DocumentFamilyVersion.DateKind.UNKNOWN
    role = payload.get("role") or DocumentFamilyVersion.Role.PRIMARY_TEXT
    if role not in DocumentFamilyVersion.Role.values:
        role = DocumentFamilyVersion.Role.PRIMARY_TEXT
    status = payload.get("status") or (
        DocumentFamilyVersion.Status.PROPOSED
        if role == DocumentFamilyVersion.Role.PROPOSED
        else DocumentFamilyVersion.Status.ACTIVE
    )
    if status not in DocumentFamilyVersion.Status.values:
        raise ValueError("Invalid version status.")

    dfv = DocumentFamilyVersion.objects.create(
        family=family,
        version_number=1,
        role=role,
        document_version=dv,
        acquisition=acq,
        source_correspondence=corr_item,
        meaningful_date=meaningful_date,
        date_kind=date_kind,
        status=status,
        is_current=True,
        summary=(payload.get("summary") or "").strip(),
        title=family.display_label,
        created_by=actor,
    )
    if dfv.document_version_id:
        from .separate import make_court_file

        make_court_file(dfv.document_version.evidence_item)  # court documents are not evidence
        dfv.refresh_from_db()

    # Create a matching procedural event when a documented court step date or correspondence delivery is provided.
    if meaningful_date and date_kind in (
        DocumentFamilyVersion.DateKind.FILED,
        DocumentFamilyVersion.DateKind.SERVED,
        DocumentFamilyVersion.DateKind.SWORN,
        DocumentFamilyVersion.DateKind.RECEIVED,
        DocumentFamilyVersion.DateKind.ISSUED,
        DocumentFamilyVersion.DateKind.PRONOUNCED,
        DocumentFamilyVersion.DateKind.ENTERED,
    ):
        ProceduralEvent.objects.create(
            proceeding=proceeding,
            family=family,
            family_version=dfv,
            event_kind=date_kind,
            actor=family.party,
            actor_label=actor_label,
            event_date=meaningful_date,
            certainty=ProceduralEvent.Certainty.CONFIRMED,
            title=f"{dfv.get_date_kind_display()} {family.display_label}",
            source_correspondence=corr_item,
            recorded_by=actor,
        )
    elif corr_item is not None:
        ProceduralEvent.objects.create(
            proceeding=proceeding,
            family=family,
            family_version=dfv,
            event_kind=ProceduralEvent.Kind.RECEIVED,
            actor=family.party,
            actor_label=actor_label,
            event_date=meaningful_date,
            certainty=(
                ProceduralEvent.Certainty.CONFIRMED if meaningful_date else ProceduralEvent.Certainty.UNKNOWN
            ),
            title=f"Received {family.display_label} via correspondence {corr_item.label}",
            source_correspondence=corr_item,
            recorded_by=actor,
        )

    return family


def amended_title(title: str) -> str:
    """The title of an amendment: "X" -> "Amended X" -> "Further Amended X" (kept from then on)."""
    t = title.strip()
    low = t.lower()
    if low.startswith("further amended "):
        return t
    if low.startswith("amended "):
        return f"Further {t}"
    return f"Amended {t}" if t else t


@transaction.atomic
def add_family_version(proceeding: Proceeding, family_id: int, actor, payload: dict) -> DocumentFamilyVersion:
    family = DocumentFamily.objects.select_for_update().filter(proceeding=proceeding, id=family_id).first()
    if family is None:
        raise Http404("Document family not found.")

    role = payload.get("role") or DocumentFamilyVersion.Role.AMENDED
    if role not in DocumentFamilyVersion.Role.values:
        raise ValueError("Invalid version role.")

    dv = None
    acq = None
    ev_label = (payload.get("evidence_label") or "").strip()
    if ev_label:
        dv, acq = _visible_version_for_item(
            proceeding, ev_label, version_num=payload.get("evidence_version")
        )
        if family.is_paper_only:
            family.is_paper_only = False
            family.save(update_fields=["is_paper_only", "updated_at"])

    corr_item = None
    corr_label = (payload.get("source_correspondence_label") or "").strip()
    if corr_label:
        corr_item = scope.item_or_404(proceeding, corr_label)
    elif dv is not None:
        corr_item = _detect_parent_correspondence(proceeding, dv)

    predecessor = None
    if payload.get("predecessor_id"):
        predecessor = family.versions.filter(id=payload["predecessor_id"]).first()
    else:
        predecessor = family.versions.filter(is_current=True).first() or family.versions.order_by("-version_number").first()

    next_num = (family.versions.order_by("-version_number").values_list("version_number", flat=True).first() or 0) + 1
    make_current = payload.get("make_current")
    if make_current is None:
        # Proposed drafts stay in preparation; amendments/filed copies become current by default.
        make_current = role != DocumentFamilyVersion.Role.PROPOSED

    if make_current:
        family.versions.filter(is_current=True).update(
            is_current=False,
            status=(
                DocumentFamilyVersion.Status.SUPERSEDED
                if role in (DocumentFamilyVersion.Role.AMENDED, DocumentFamilyVersion.Role.CORRECTION)
                else DocumentFamilyVersion.Status.HISTORICAL
            ),
        )

    meaningful_date = _parse_date(payload.get("meaningful_date"))
    date_kind = payload.get("date_kind") or (
        DocumentFamilyVersion.DateKind.FILED if meaningful_date else DocumentFamilyVersion.DateKind.UNKNOWN
    )
    if date_kind not in DocumentFamilyVersion.DateKind.values or meaningful_date is None:
        # A date kind without a date would show as e.g. "Filed" on an undated version.
        date_kind = DocumentFamilyVersion.DateKind.UNKNOWN

    status = (
        DocumentFamilyVersion.Status.PROPOSED
        if role == DocumentFamilyVersion.Role.PROPOSED
        else (DocumentFamilyVersion.Status.ACTIVE if make_current else DocumentFamilyVersion.Status.HISTORICAL)
    )
    # Honour an explicit non-default status choice (draft, historical, returned...); "active" is
    # the form default, so it never overrides the current/non-current decision above.
    requested_status = payload.get("status")
    if requested_status and requested_status != DocumentFamilyVersion.Status.ACTIVE:
        if requested_status not in DocumentFamilyVersion.Status.values:
            raise ValueError("Invalid version status.")
        status = requested_status

    # The document is called by its current version's title. An amendment is retitled by default
    # ("Notice of Civil Claim" -> "Amended Notice of Civil Claim"); the old title is kept as another name.
    new_label = " ".join((payload.get("display_label") or "").split())[:300]
    if not new_label and role == DocumentFamilyVersion.Role.AMENDED:
        new_label = amended_title(family.display_label)[:300]
    version_title = new_label or family.display_label
    if make_current and role == DocumentFamilyVersion.Role.AMENDED and family.official_title:
        family.official_title = amended_title(family.official_title)[:300]
        family.save(update_fields=["official_title", "updated_at"])

    dfv = DocumentFamilyVersion.objects.create(
        family=family,
        version_number=next_num,
        role=role,
        predecessor=predecessor,
        document_version=dv,
        acquisition=acq,
        source_correspondence=corr_item,
        meaningful_date=meaningful_date,
        date_kind=date_kind,
        status=status,
        is_current=bool(make_current),
        summary=(payload.get("summary") or "").strip(),
        title=version_title,
        created_by=actor,
    )
    if dfv.document_version_id:
        from .separate import make_court_file

        make_court_file(dfv.document_version.evidence_item)  # court documents are not evidence
        dfv.refresh_from_db()
    if make_current:
        from .names import follow_current

        follow_current(family)

    if meaningful_date or corr_item is not None:
        ev_kind = (
            date_kind
            if date_kind
            in (
                ProceduralEvent.Kind.FILED,
                ProceduralEvent.Kind.SERVED,
                ProceduralEvent.Kind.SWORN,
                ProceduralEvent.Kind.RECEIVED,
                ProceduralEvent.Kind.ISSUED,
                ProceduralEvent.Kind.PRONOUNCED,
                ProceduralEvent.Kind.ENTERED,
            )
            else ProceduralEvent.Kind.RECEIVED
        )
        ProceduralEvent.objects.create(
            proceeding=proceeding,
            family=family,
            family_version=dfv,
            event_kind=ev_kind,
            actor=family.party,
            actor_label=filers.actor_label(*filers.selection(family)),
            event_date=meaningful_date,
            certainty=ProceduralEvent.Certainty.CONFIRMED if meaningful_date else ProceduralEvent.Certainty.UNKNOWN,
            title=f"{dfv.get_role_display()} (v{next_num}): {family.display_label}",
            notes=(payload.get("summary") or "").strip(),
            source_correspondence=corr_item,
            recorded_by=actor,
        )

    return dfv


def write_recipients(proceeding: Proceeding, ev: ProceduralEvent, recipients: list, ev_date) -> None:
    """Add the served recipients of an event (service on whom, how and when)."""
    for rec in recipients:
        r_party = None
        if rec.get("party_id"):
            r_party = ProceedingParty.objects.filter(proceeding=proceeding, id=rec["party_id"]).first()
        r_name = (rec.get("recipient_name") or (r_party.party.display_name if r_party else "")).strip()
        if not r_name:
            continue
        r_method = rec.get("method") or ProceduralRecipient.Method.EMAIL
        if r_method not in ProceduralRecipient.Method.values:
            r_method = ProceduralRecipient.Method.OTHER
        r_proof = None
        if (rec.get("proof_label") or "").strip():
            r_proof, _ = _visible_version_for_item(proceeding, rec["proof_label"].strip())
        ProceduralRecipient.objects.create(
            event=ev,
            party=r_party,
            recipient_name=r_name,
            method=r_method,
            served_on=_parse_date(rec.get("served_on")) or ev_date,
            proof_version=r_proof,
            acknowledged=bool(rec.get("acknowledged", False)),
            notes=(rec.get("notes") or "").strip(),
        )


@transaction.atomic
def record_procedural_event(proceeding: Proceeding, actor, payload: dict, family_id: int | None = None) -> ProceduralEvent:
    family = None
    fam_id = family_id or payload.get("family_id")
    if fam_id:
        family = DocumentFamily.objects.filter(proceeding=proceeding, id=fam_id).first()
        if family is None:
            raise Http404("Document family not found.")

    family_version = None
    if payload.get("family_version_id") and family:
        family_version = family.versions.filter(id=payload["family_version_id"]).first()
    elif family:
        family_version = family.versions.filter(is_current=True).first()

    event_kind = payload.get("event_kind")
    if event_kind not in ProceduralEvent.Kind.values:
        raise ValueError("Invalid procedural event kind.")

    actor_party = None
    if payload.get("actor_id"):
        actor_party = ProceedingParty.objects.filter(proceeding=proceeding, id=payload["actor_id"]).first()
    elif family and family.party_id:
        actor_party = family.party

    proof_dv = None
    if (payload.get("proof_label") or "").strip():
        proof_dv, _ = _visible_version_for_item(proceeding, payload["proof_label"].strip())

    corr_item = None
    if (payload.get("source_correspondence_label") or "").strip():
        corr_item = scope.item_or_404(proceeding, payload["source_correspondence_label"].strip())

    claim = None
    if payload.get("claim_local_id"):
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=payload["claim_local_id"]).first()

    ev_date = _parse_date(payload.get("event_date"))
    ev_time = _parse_time(payload.get("event_time"))
    certainty = payload.get("certainty") or (
        ProceduralEvent.Certainty.CONFIRMED if ev_date else ProceduralEvent.Certainty.UNKNOWN
    )
    if certainty not in ProceduralEvent.Certainty.values:
        certainty = ProceduralEvent.Certainty.CONFIRMED

    title = (payload.get("title") or "").strip()
    if not title:
        label = family.display_label if family else proceeding.code
        title = f"{ProceduralEvent.Kind(event_kind).label}: {label}"

    ev = ProceduralEvent.objects.create(
        proceeding=proceeding,
        family=family,
        family_version=family_version,
        event_kind=event_kind,
        actor=actor_party,
        actor_label=(payload.get("actor_label") or (actor_party.party.display_name if actor_party else "")).strip(),
        event_date=ev_date,
        event_time=ev_time,
        timezone=(payload.get("timezone") or "America/Vancouver").strip(),
        certainty=certainty,
        title=title,
        notes=(payload.get("notes") or "").strip(),
        proof_version=proof_dv,
        source_correspondence=corr_item,
        claim=claim,
        recorded_by=actor,
    )

    write_recipients(proceeding, ev, payload.get("recipients") or [], ev_date)

    # If filing a document whose current version previously had an unknown date, update the version's meaningful date.
    if (
        family_version is not None
        and ev_date is not None
        and event_kind in (ProceduralEvent.Kind.FILED, ProceduralEvent.Kind.PRONOUNCED, ProceduralEvent.Kind.ENTERED)
        and (family_version.meaningful_date is None or event_kind == ProceduralEvent.Kind.FILED)
    ):
        family_version.meaningful_date = ev_date
        family_version.date_kind = event_kind
        family_version.history_unknown = False
        family_version.save(update_fields=["meaningful_date", "date_kind", "history_unknown"])

    return ev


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


def list_version_paragraphs(proceeding: Proceeding, family_id: int, version_id: int) -> dict:
    dfv = (
        visible_family_versions(proceeding).filter(family_id=family_id, id=version_id)
        .select_related("family__doc_type", "document_version__evidence_item")
        .prefetch_related(
            Prefetch(
                "paragraphs",
                queryset=ParagraphAnchor.objects.prefetch_related(
                    Prefetch("claim_links", queryset=ParagraphClaimLink.objects.select_related("claim")),
                    Prefetch(
                        "response_matches",
                        queryset=ResponseMatch.objects.filter(
                            Q(responding_paragraph__isnull=True)
                            | Q(responding_paragraph__family_version__in=visible_family_versions(proceeding))
                        ).select_related(
                            "responding_party__party",
                            "responding_paragraph__family_version__family",
                            "target_claim",
                        ),
                    ),
                ).order_by("order", "id"),
            )
        )
        .first()
    )
    if dfv is None:
        raise Http404("Document version not found.")

    paragraphs = []
    for p in dfv.paragraphs.all():
        paragraphs.append(
            {
                "id": p.id,
                "part": p.part,
                "kind": p.kind,
                "level": p.level,
                "label": p.label,
                "label_pinned": p.label_pinned,
                "source_label": p.source_label,
                "order": p.order,
                "text": p.text,
                "corrected_text": p.corrected_text,
                "page": p.page,
                "page_end": p.page_end,
                "page_manual": p.page_manual,
                "page_verified": bool(p.page_manual or p.page_spans),
                "anchor_id": p.anchor_id,
                "claims": [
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
                "responses": [
                    {
                        "id": rm.id,
                        "responding_party_id": rm.responding_party_id,
                        "responding_party": rm.responding_party.party.display_name,
                        "stance": rm.stance,
                        "stance_label": rm.get_stance_display(),
                        "basis_kind": rm.basis_kind,
                        "basis_kind_label": rm.get_basis_kind_display(),
                        "rule_reference": rm.rule_reference,
                        "qualification_text": rm.qualification_text,
                        "summary": rm.summary,
                        "responding_paragraph_id": rm.responding_paragraph_id,
                        "responding_locator": (
                            f"{rm.responding_paragraph.family_version.family.display_label} ¶ {rm.responding_paragraph.label}"
                            if rm.responding_paragraph_id
                            else None
                        ),
                    }
                    for rm in p.response_matches.all()
                ],
            }
        )

    return {
        "family_id": dfv.family_id,
        "family_label": dfv.family.display_label,
        "version_id": dfv.id,
        "version_number": dfv.version_number,
        "evidence": (
            {"label": dfv.document_version.evidence_item.label, "version": dfv.document_version.number}
            if dfv.document_version_id
            else None
        ),
        "paragraph_styles": {
            part: paragraph_numbering.style_for(dfv.paragraph_styles, part)
            for part in dict.fromkeys(p["part"] for p in paragraphs)
        },
        "paragraphs": paragraphs,
    }


def create_paragraph(
    proceeding: Proceeding, family_id: int, version_id: int, actor, payload: dict, *, dry_run: bool = False
) -> list[dict]:
    """Add a paragraph where it belongs in the document. Returns the label changes it caused.

    Placement: `after_id` (0 = at the start), else by PDF position (`page`, `offset`), else at the end.
    A typed `label` is kept as given (pinned); without one the paragraph is numbered automatically.
    `parse_label` reads a printed label ("9.", "(c)") off the start of the text.
    """
    text = (payload.get("text") or "").strip()
    if not text:
        raise ValueError("Paragraph text is required.")
    level = payload.get("level")
    source_label = (payload.get("source_label") or "").strip()[:30]
    if payload.get("parse_label"):
        guessed, printed, rest = paragraph_numbering.guess_level_and_label(text, None)
        if printed and rest:
            text, source_label = rest, printed
            level = guessed if level is None else level
    page = _int_or_none(payload.get("page"))
    offset = _int_or_none(payload.get("offset"))
    fields = {
        "text": text,
        "label": (payload.get("label") or "").strip(),
        "source_label": source_label,
        "corrected_text": (payload.get("corrected_text") or "").strip(),
        "level": max(0, min(int(level or 0), paragraph_numbering.MAX_LEVEL)),
        "page": page,
        "source_offset": offset,
    }
    if payload.get("part") is not None and str(payload.get("part")).strip():
        fields["part"] = str(payload["part"]).strip()[:80]
    if payload.get("anchor_id"):
        fields["anchor"] = Anchor.objects.filter(id=payload["anchor_id"]).first()
    after_id = _int_or_none(payload.get("after_id"))
    pages: list[tuple[int, str]] = []
    if page and after_id is None:
        try:  # to place it in PDF order, rows without an offset are looked up in the page text
            pages = paragraph_detect.version_pages(proceeding, family_id, version_id)[1]
        except ValueError:
            pages = []

    def change(edit):
        if after_id == 0:
            new = edit.insert(fields, at_start=True)
        elif after_id:
            new = edit.insert(fields, after=edit.get(after_id))
        elif page:
            paragraph_pages.fill_offsets(edit.paras, pages)
            new = edit.insert(fields, position=(page, offset))
        else:
            new = edit.insert(fields)
        prev = edit.paras[edit.index(new) - 1] if edit.index(new) > 0 else None
        if new.level and (prev is None or prev.part != new.part):
            new.level = 0
        elif prev is not None and new.level > prev.level + 1:
            new.level = prev.level + 1

    return paragraph_edit.run(proceeding, family_id, version_id, actor, change, dry_run=dry_run)


def _int_or_none(value) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _next_claim_local_id(proceeding: Proceeding) -> str:
    existing = ClaimIssue.objects.filter(proceeding=proceeding).values_list("local_id", flat=True)
    max_num = 0
    for lid in existing:
        m = re.match(r"^A(\d+)$", lid)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"A{max_num + 1}"


@transaction.atomic
def link_paragraphs_to_claim(proceeding: Proceeding, actor, payload: dict) -> dict:
    """Link one or more ParagraphAnchors to an existing ClaimIssue or create a new ClaimIssue."""
    para_ids = payload.get("paragraph_ids") or []
    if not para_ids:
        raise ValueError("Select at least one paragraph.")
    paragraphs = list(
        visible_paragraphs(proceeding).filter(id__in=para_ids).select_related(
            "family_version__family__party"
        )
    )
    if len(paragraphs) != len(set(para_ids)):
        raise ValueError("One or more paragraphs were not found in this proceeding.")

    claim = None
    if payload.get("claim_local_id"):
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=payload["claim_local_id"]).first()
        if claim is None:
            raise ValueError("Claim not found in this proceeding.")
    else:
        title = (payload.get("new_claim_title") or "").strip()
        if not title:
            raise ValueError("Provide either claim_local_id or new_claim_title.")
        advanced_by = None
        if payload.get("advanced_by_id"):
            advanced_by = ProceedingParty.objects.filter(
                proceeding=proceeding, id=payload["advanced_by_id"]
            ).first()
        if advanced_by is None:
            advanced_by = paragraphs[0].family_version.family.party or ProceedingParty.objects.filter(
                proceeding=proceeding
            ).first()
        if advanced_by is None:
            raise ValueError("Add at least one party to the proceeding before creating a claim.")
        claim = ClaimIssue.objects.create(
            proceeding=proceeding,
            local_id=_next_claim_local_id(proceeding),
            title=title,
            advanced_by=advanced_by,
            order=(ClaimIssue.objects.filter(proceeding=proceeding).count() + 1),
            notes=(payload.get("note") or "").strip(),
        )

    role = payload.get("role") or ParagraphClaimLink.Role.MATERIAL_FACT
    if role not in ParagraphClaimLink.Role.values:
        role = ParagraphClaimLink.Role.MATERIAL_FACT

    linked = 0
    for p in paragraphs:
        _, created = ParagraphClaimLink.objects.get_or_create(
            paragraph=p,
            claim=claim,
            defaults={"role": role, "note": (payload.get("note") or "").strip(), "created_by": actor},
        )
        if created:
            linked += 1

    return {"claim": {"id": claim.id, "local_id": claim.local_id, "title": claim.title}, "linked": linked}


@transaction.atomic
def match_response_to_paragraphs(proceeding: Proceeding, actor, payload: dict) -> list[dict]:
    """Record a responding party's stance across one or more source paragraphs (range expansion supported)."""
    para_ids = payload.get("source_paragraph_ids") or []
    if not para_ids:
        raise ValueError("Select at least one source paragraph.")
    source_paras = list(
        visible_paragraphs(proceeding).filter(id__in=para_ids).prefetch_related(
            "claim_links__claim"
        )
    )
    if len(source_paras) != len(set(para_ids)):
        raise ValueError("One or more source paragraphs were not found in this proceeding.")

    party = ProceedingParty.objects.filter(proceeding=proceeding, id=payload.get("responding_party_id")).first()
    if party is None:
        raise ValueError("Valid responding_party_id is required.")

    stance = payload.get("stance")
    if stance not in ResponseMatch.Stance.values:
        raise ValueError("Invalid stance.")

    basis_kind = payload.get("basis_kind") or ResponseMatch.BasisKind.EXPRESS
    if basis_kind not in ResponseMatch.BasisKind.values:
        basis_kind = ResponseMatch.BasisKind.EXPRESS

    resp_para = None
    if payload.get("responding_paragraph_id"):
        resp_para = visible_paragraphs(proceeding).filter(id=payload["responding_paragraph_id"]).first()
        if resp_para is None:
            raise ValueError("Responding paragraph not found in this proceeding.")

    # Map register stances to legacy ClaimIssue Position stances when syncing claims.
    legacy_stance_map = {
        ResponseMatch.Stance.ADMITS: Position.Stance.ADMITS,
        ResponseMatch.Stance.DENIES: Position.Stance.DENIES,
        ResponseMatch.Stance.PARTLY: Position.Stance.PARTLY,
        ResponseMatch.Stance.NO_KNOWLEDGE: Position.Stance.NO_KNOWLEDGE,
        ResponseMatch.Stance.CONSENTS: Position.Stance.ADMITS,
        ResponseMatch.Stance.OPPOSES: Position.Stance.DENIES,
        ResponseMatch.Stance.NO_POSITION: Position.Stance.NO_KNOWLEDGE,
    }

    out = []
    for sp in source_paras:
        rm, _ = ResponseMatch.objects.update_or_create(
            source_paragraph=sp,
            responding_party=party,
            defaults={
                "responding_paragraph": resp_para,
                "stance": stance,
                "basis_kind": basis_kind,
                "rule_reference": (payload.get("rule_reference") or "").strip(),
                "qualification_text": (payload.get("qualification_text") or "").strip(),
                "summary": (payload.get("summary") or "").strip(),
                "reviewed_by": actor,
            },
        )
        # Sync linked ClaimIssue positions when express or rule-reviewed
        if basis_kind in (ResponseMatch.BasisKind.EXPRESS, ResponseMatch.BasisKind.DEEMED_RULE):
            legacy_stance = legacy_stance_map.get(stance)
            if legacy_stance:
                for cl in sp.claim_links.all():
                    Position.objects.update_or_create(
                        claim=cl.claim,
                        party=party,
                        defaults={
                            "stance": legacy_stance,
                            "summary": (rm.summary or rm.qualification_text or rm.rule_reference)[:500],
                            "paragraph": resp_para.pleading_paragraph if resp_para and resp_para.pleading_paragraph_id else None,
                        },
                    )
        out.append(
            {
                "id": rm.id,
                "source_paragraph_id": sp.id,
                "responding_party": party.party.display_name,
                "stance": rm.stance,
                "stance_label": rm.get_stance_display(),
                "basis_kind": rm.basis_kind,
                "basis_kind_label": rm.get_basis_kind_display(),
                "rule_reference": rm.rule_reference,
            }
        )
    return out


def _parse_date(val) -> date | None:
    if not val:
        return None
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date: {val}") from exc


def _parse_time(val) -> time | None:
    if not val:
        return None
    if isinstance(val, time):
        return val
    try:
        return time.fromisoformat(str(val).strip())
    except ValueError as exc:
        raise ValueError(f"Invalid time: {val}") from exc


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

_STOP_WORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "at",
        "by",
        "for",
        "with",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "that",
        "this",
        "these",
        "those",
        "as",
        "it",
        "its",
        "from",
        "into",
        "upon",
        "under",
        "not",
        "no",
        "nor",
        "but",
    }
)


def resolve_version_as_of(family: DocumentFamily, as_of_date: date) -> DocumentFamilyVersion | None:
    """Return the operative DocumentFamilyVersion of `family` as of `as_of_date`, or None."""
    candidates: list[tuple[date, int, int, DocumentFamilyVersion]] = []
    for v in family.versions.all():
        if v.status in _NON_OPERATIVE_VERSION_STATUSES:
            continue
        eff_date = v.meaningful_date
        if eff_date is None:
            event_dates = [ev.event_date for ev in v.events.all() if ev.event_date is not None]
            eff_date = min(event_dates) if event_dates else None
        if eff_date is not None and eff_date <= as_of_date:
            candidates.append((eff_date, v.version_number, v.id, v))
    if not candidates:
        return None
    # Copies (stamped, filed, redacted, rescanned) never change the operative text, so a
    # later-dated copy must not displace the amended/primary version it copies.
    operative = [c for c in candidates if c[3].role not in _COPY_VERSION_ROLES]
    pool = operative or candidates
    pool.sort(key=lambda c: (c[0], c[1], c[2]))
    return pool[-1][3]


_COPY_VERSION_ROLES = {
    DocumentFamilyVersion.Role.FILED_COPY,
    DocumentFamilyVersion.Role.STAMPED_COPY,
    DocumentFamilyVersion.Role.REDACTION,
    DocumentFamilyVersion.Role.BETTER_SCAN,
}


def _normalize_para_text(p: ParagraphAnchor) -> str:
    raw = (p.corrected_text or p.text or "").strip().lower()
    return re.sub(r"\s+", " ", raw)


def _normalize_para_label(label: str) -> str:
    return (label or "").strip().lstrip("¶").strip().lower()


def _fmt_para_label(p: ParagraphAnchor) -> str:
    clean = (p.label or "").strip().lstrip("¶").strip()
    return f"¶ {clean}" if clean else f"#{p.id}"


def _tokens(norm_text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", norm_text))


def _content_tokens(norm_text: str) -> set[str]:
    return {t for t in _tokens(norm_text) if t not in _STOP_WORDS and len(t) > 1}


def _text_similarity(a_norm: str, b_norm: str) -> float:
    if not a_norm or not b_norm:
        return 0.0
    seq = difflib.SequenceMatcher(None, a_norm, b_norm).ratio()
    ta, tb = _tokens(a_norm), _tokens(b_norm)
    jaccard = (len(ta & tb) / len(ta | tb)) if (ta or tb) else 0.0
    return max(seq, jaccard)


def _split_overlap(old_norm: str, new_norm: str) -> bool:
    """Return True if `new_norm` appears to be a split piece of `old_norm`."""
    if not old_norm or not new_norm:
        return False
    if len(new_norm) >= 12 and new_norm in old_norm:
        return True
    old_ct = _content_tokens(old_norm)
    new_ct = _content_tokens(new_norm)
    if not old_ct or not new_ct:
        return False
    shared = old_ct & new_ct
    if len(shared) < 2:
        return False
    containment = len(shared) / len(new_ct)
    if containment >= 0.55 and len(old_norm) >= len(new_norm) * 0.9:
        return True
    seq = difflib.SequenceMatcher(None, old_norm, new_norm).ratio()
    return containment >= 0.45 and seq >= 0.35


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

    old_paras = [p for p in from_version.paragraphs.all().order_by("order", "id") if p.id not in confirmed_old_ids]
    new_paras = [p for p in to_version.paragraphs.all().order_by("order", "id") if p.id not in confirmed_new_ids]

    old_norm = {p.id: _normalize_para_text(p) for p in old_paras}
    new_norm = {p.id: _normalize_para_text(p) for p in new_paras}
    old_lbl = {p.id: _normalize_para_label(p.label) for p in old_paras}
    new_lbl = {p.id: _normalize_para_label(p.label) for p in new_paras}

    matched_old: set[int] = set()
    matched_new: set[int] = set()
    to_create: list[ParagraphMapping] = []

    # Pass 1: Exact normalized text & same paragraph number -> unchanged (carry_links=True)
    for op in old_paras:
        for np in new_paras:
            if np.id in matched_new:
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
            if np.id in matched_new:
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

    # Pass 3: Split detection (one old paragraph overlapping >= 2 new paragraphs)
    rem_old = [p for p in old_paras if p.id not in matched_old]
    rem_new = [p for p in new_paras if p.id not in matched_new]
    for op in rem_old:
        if op.id in matched_old:
            continue
        pieces = [np for np in rem_new if np.id not in matched_new and _split_overlap(old_norm[op.id], new_norm[np.id])]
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
                carry_links=False,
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

    if to_create:
        ParagraphMapping.objects.bulk_create(to_create)

    return _order_mappings(list(_mappings_queryset(family, from_version, to_version)))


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
) -> dict:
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
        "mappings": [_serialize_mapping(m) for m in mappings],
    }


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
    if from_version.family_id != family.id or to_version.family_id != family.id:
        raise ValueError("Both versions must belong to the specified document family.")
    if not isinstance(mappings_data, list):
        raise ValueError("mappings must be a list.")

    old_by_id = {p.id: p for p in from_version.paragraphs.all()}
    new_by_id = {p.id: p for p in to_version.paragraphs.all()}
    now = timezone.now()

    confirmed_ids: list[int] = []
    created_review_items: list[ReviewQueueItem] = []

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

        if mapping is not None:
            mapping.old_paragraph_id = old_pid
            mapping.new_paragraph_id = new_pid
            mapping.kind = kind
            mapping.carry_links = carry_links
            mapping.summary = summary
            mapping.status = ParagraphMapping.Status.CONFIRMED
            mapping.reviewed_by = user
            mapping.reviewed_at = now
            mapping.save(
                update_fields=[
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
                reviewed_by=user,
                reviewed_at=now,
            )

        confirmed_ids.append(mapping.id)

        # Carry approved claim links onto new_paragraph without touching historical links on from_version.
        if mapping.carry_links and mapping.old_paragraph_id and mapping.new_paragraph_id:
            for cl in ParagraphClaimLink.objects.filter(paragraph_id=mapping.old_paragraph_id):
                ParagraphClaimLink.objects.get_or_create(
                    paragraph_id=mapping.new_paragraph_id,
                    claim_id=cl.claim_id,
                    defaults={
                        "role": cl.role,
                        "note": cl.note,
                        "created_by": user,
                    },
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
            if created:
                created_review_items.append(item)

        # Generate response review item if old_paragraph had any prior ResponseMatch rows.
        if mapping.old_paragraph_id and ResponseMatch.objects.filter(
            source_paragraph_id=mapping.old_paragraph_id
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
            if created:
                created_review_items.append(resp_item)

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


def _serialize_review_item(item: ReviewQueueItem) -> dict:
    return {
        "id": item.id,
        "proceeding": item.proceeding.code,
        "family_id": item.family_id,
        "family_label": item.family.display_label if item.family_id else None,
        "from_version_id": item.from_version_id,
        "from_version_number": item.from_version.version_number if item.from_version_id else None,
        "to_version_id": item.to_version_id,
        "to_version_number": item.to_version.version_number if item.to_version_id else None,
        "mapping_id": item.mapping_id,
        "mapping_kind": item.mapping.kind if item.mapping_id else None,
        "category": item.category,
        "category_label": item.get_category_display(),
        "title": item.title,
        "detail": item.detail,
        "status": item.status,
        "status_label": item.get_status_display(),
        "resolution_note": item.resolution_note,
        "resolved_by": item.resolved_by.username if item.resolved_by_id else None,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
        "created_at": item.created_at.isoformat(),
    }


def list_review_queue(
    proceeding: Proceeding,
    *,
    status: str = "open",
    category: str = "",
    family_id: int | None = None,
) -> dict:
    base_qs = ReviewQueueItem.objects.filter(proceeding=proceeding)

    status_counts = {s: 0 for s in ReviewQueueItem.Status.values}
    for row in base_qs.values("status").annotate(c=Count("id")):
        status_counts[row["status"]] = row["c"]

    qs = base_qs.select_related(
        "proceeding", "family", "from_version", "to_version", "mapping", "resolved_by"
    )
    if status and status != "all":
        qs = qs.filter(status=status)
    if family_id is not None:
        qs = qs.filter(family_id=family_id)

    by_category: dict[str, int] = {}
    for row in qs.values("category").annotate(c=Count("id")):
        by_category[row["category"]] = row["c"]

    if category:
        qs = qs.filter(category=category)

    items = [_serialize_review_item(item) for item in qs]
    return {
        "proceeding": proceeding.code,
        "items": items,
        "counts": {
            **status_counts,
            "by_category": by_category,
        },
    }


@transaction.atomic
def resolve_review_item(item: ReviewQueueItem, status: str, note: str, user) -> ReviewQueueItem:
    if status not in ReviewQueueItem.Status.values:
        raise ValueError(f"Invalid review queue status: {status}")
    item.status = status
    item.resolution_note = (note or "").strip()
    if status == ReviewQueueItem.Status.OPEN:
        item.resolved_by = None
        item.resolved_at = None
    else:
        item.resolved_by = user
        item.resolved_at = timezone.now()
    item.save(update_fields=["status", "resolution_note", "resolved_by", "resolved_at"])
    return item


# ---------------------------------------------------------------------------
# Offline reviewable match suggestions (read-only, non-destructive)
# ---------------------------------------------------------------------------

_PARA_ITEM = r"\d+(?:\([a-z0-9]+\))?"
# "paragraph 3", "paras 1-4", "paragraphs 1 and 2", "¶¶ 1, 3 and 5 to 7", optionally "… of Part 1".
_PARA_REF_RE = re.compile(
    rf"(?:para(?:graph)?s?\.?|¶¶?)\s*({_PARA_ITEM}(?:\s*(?:,|&|\band\b|\bto\b|[-–])\s*{_PARA_ITEM})*)"
    r"(?:\s+(?:of|in)\s+part\s+(\d+))?",
    re.IGNORECASE,
)


def _split_para_refs(ref: str) -> list[str]:
    """ "1, 2 and 5 to 7" -> ["1", "2", "5-7"]."""
    ref = re.sub(r"\s*\bto\b\s*", "-", ref, flags=re.IGNORECASE)
    return [p.strip() for p in re.split(r"\s*(?:,|&|\band\b)\s*", ref, flags=re.IGNORECASE) if p.strip()]


def _para_refs(text: str) -> list[tuple[str, str | None]]:
    """Paragraph references in ``text`` as (label-or-range, part number or None)."""
    out: list[tuple[str, str | None]] = []
    for m in _PARA_REF_RE.finditer(text or ""):
        for item in _split_para_refs(m.group(1)):
            if (item, m.group(2)) not in out:
                out.append((item, m.group(2)))
    return out


def _format_para_locator(para: ParagraphAnchor) -> str:
    clean = (para.label or "").strip().lstrip("¶").strip()
    if para.part and clean:
        return f"{para.part} ¶ {clean}"
    if clean:
        return f"¶ {clean}"
    return para.part.strip() or f"#{para.id}"


def _infer_stance(text: str) -> str:
    low = (text or "").lower()
    has_admit = bool(re.search(r"\badmit(?:s|ted|ting)?\b", low))
    has_deny = bool(re.search(r"\bden(?:y|ies|ied|ying)\b", low))
    has_no_know = ("no knowledge" in low) or ("outside" in low and "knowledge" in low)
    if "admits in part" in low or "partly" in low or (has_admit and has_deny):
        return ResponseMatch.Stance.PARTLY
    if has_no_know:
        return ResponseMatch.Stance.NO_KNOWLEDGE
    if has_deny:
        return ResponseMatch.Stance.DENIES
    if has_admit:
        return ResponseMatch.Stance.ADMITS
    return ResponseMatch.Stance.PARTLY


def _leading_int(label: str) -> int | None:
    m = re.match(r"^(\d+)", _normalize_para_label(label))
    return int(m.group(1)) if m else None


def _resolve_para_ref(ref: str, target_paras: list[ParagraphAnchor]) -> list[ParagraphAnchor]:
    cleaned = re.sub(r"\s+", "", (ref or "").strip())
    if not cleaned:
        return []
    range_parts = re.split(r"[-–]", cleaned, maxsplit=1)
    if len(range_parts) == 2 and range_parts[0] and range_parts[1]:
        start_lbl = _normalize_para_label(range_parts[0])
        end_lbl = _normalize_para_label(range_parts[1])
        if start_lbl.isdigit() and end_lbl.isdigit():
            lo, hi = int(start_lbl), int(end_lbl)
            if lo <= hi:
                return [
                    tp
                    for tp in target_paras
                    if (n := _leading_int(tp.label)) is not None and lo <= n <= hi
                ]
        start_idx = next(
            (i for i, tp in enumerate(target_paras) if _normalize_para_label(tp.label) == start_lbl),
            None,
        )
        end_idx = next(
            (i for i, tp in enumerate(target_paras) if _normalize_para_label(tp.label) == end_lbl),
            None,
        )
        if start_idx is not None and end_idx is not None and start_idx <= end_idx:
            return target_paras[start_idx : end_idx + 1]
        return []

    want = _normalize_para_label(cleaned)
    return [tp for tp in target_paras if _normalize_para_label(tp.label) == want]


def _ref_hits(paragraphs: list[ParagraphAnchor], tparas: list[ParagraphAnchor]) -> int:
    """How many paragraph references in ``paragraphs`` resolve in ``tparas``."""
    hits = 0
    for para in paragraphs:
        for ref, part_no in _para_refs(para.corrected_text or para.text or ""):
            in_part = (
                [tp for tp in tparas if re.match(rf"part\s+{part_no}\b", tp.part or "", re.IGNORECASE)]
                if part_no
                else tparas
            )
            hits += bool(_resolve_para_ref(ref, in_part))
    return hits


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
        scored = [(_ref_hits(paragraphs, e[2]), e) for e in entries]
        best = max(score for score, _ in scored)
        if len(entries) == 1 or best == 0:
            kept.extend(entries)
            continue
        top = [e for score, e in scored if score == best]
        linked = {
            e[1].id: ParagraphClaimLink.objects.filter(paragraph__family_version=e[1]).count() for e in top
        }
        top.sort(key=lambda e: (linked[e[1].id], e[1].meaningful_date or date.min, e[0].id))
        kept.append(top[-1])
    return kept


def suggest_version_matches(
    proceeding: Proceeding, family: DocumentFamily, version: DocumentFamilyVersion
) -> dict:
    """Propose read-only claim-link and response-match suggestions for ``version`` paragraphs."""
    paragraphs = list(
        version.paragraphs.all()
        .prefetch_related("claim_links")
        .order_by("order", "id")
    )
    claims = list(ClaimIssue.objects.filter(proceeding=proceeding).order_by("order", "local_id"))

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
                queryset=visible_family_versions(proceeding).prefetch_related(
                    Prefetch("paragraphs", queryset=ParagraphAnchor.objects.order_by("order", "id"))
                ).order_by("-is_current", "-version_number"),
            )
        )
    )
    # A response answers the claim, not another response: skip families of the same document type.
    other_families = [f for f in other_families_qs if f.doc_type_id != family.doc_type_id]
    if family.related_family_id:
        # It says which document it answers: match against that one only.
        other_families = [f for f in other_families if f.id == family.related_family_id] or other_families

    target_entries: list[tuple[DocumentFamily, DocumentFamilyVersion, list[ParagraphAnchor], dict[int, set[str]]]] = []
    for ofam in other_families:
        versions = list(ofam.versions.all())
        if not versions:
            continue
        tver = next((v for v in versions if v.is_current), versions[0])
        tparas = list(tver.paragraphs.all())
        if not tparas:
            continue
        tp_tokens = {tp.id: _content_tokens(_normalize_para_text(tp)) for tp in tparas}
        target_entries.append((ofam, tver, tparas, tp_tokens))

    if not family.related_family_id:
        target_entries = _one_target_per_type(paragraphs, target_entries)

    suggestions: list[dict] = []

    for para in paragraphs:
        para_raw = (para.corrected_text or para.text or "").strip()
        para_norm = _normalize_para_text(para)
        para_tokens = _content_tokens(para_norm)
        source_label = _format_para_locator(para)
        quoted = para_raw[:220]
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

            suggestions.append(
                {
                    "kind": "claim_link",
                    "source_version_id": version.id,
                    "source_version_number": version.version_number,
                    "source_paragraph_id": para.id,
                    "source_paragraph_label": source_label,
                    "quoted_passage": quoted,
                    "extraction_method": "local_rule_matcher",
                    "confidence": confidence,
                    "reason": reason,
                    "claim_id": claim.id,
                    "claim_local_id": claim.local_id,
                    "claim_summary": claim.title,
                }
            )

        # 2. Response match suggestions
        refs = _para_refs(para_raw)
        stance = _infer_stance(para_raw)

        for ofam, tver, tparas, tp_tokens in target_entries:
            matched_tps: list[ParagraphAnchor] = []
            seen_tp_ids: set[int] = set()

            if refs:
                for ref, part_no in refs:
                    in_part = (
                        [tp for tp in tparas if re.match(rf"part\s+{part_no}\b", tp.part or "", re.IGNORECASE)]
                        if part_no
                        else tparas
                    )
                    for tp in _resolve_para_ref(ref, in_part):
                        if tp.id not in seen_tp_ids:
                            seen_tp_ids.add(tp.id)
                            matched_tps.append(tp)

            if matched_tps:
                suggestions.append(
                    {
                        "kind": "response_match",
                        "source_version_id": version.id,
                        "source_version_number": version.version_number,
                        "source_paragraph_id": para.id,
                        "source_paragraph_label": source_label,
                        "quoted_passage": quoted,
                        "extraction_method": "local_rule_matcher",
                        "confidence": "high",
                        "reason": f"Refers to {', '.join(_format_para_locator(tp) for tp in matched_tps)} of {ofam.display_label}",
                        "target_family_id": ofam.id,
                        "target_family_title": ofam.display_label,
                        "target_version_id": tver.id,
                        "target_paragraph_ids": [tp.id for tp in matched_tps],
                        "target_paragraph_labels": [_format_para_locator(tp) for tp in matched_tps],
                        "suggested_stance": stance,
                    }
                )
                continue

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
                suggestions.append(
                    {
                        "kind": "response_match",
                        "source_version_id": version.id,
                        "source_version_number": version.version_number,
                        "source_paragraph_id": para.id,
                        "source_paragraph_label": source_label,
                        "quoted_passage": quoted,
                        "extraction_method": "local_rule_matcher",
                        "confidence": "medium",
                        "reason": f"Keyword overlap with {ofam.display_label}",
                        "target_family_id": ofam.id,
                        "target_family_title": ofam.display_label,
                        "target_version_id": tver.id,
                        "target_paragraph_ids": [tp.id for tp in top_tps],
                        "target_paragraph_labels": [_format_para_locator(tp) for tp in top_tps],
                        "suggested_stance": stance,
                    }
                )

    return {
        "version_id": version.id,
        "version_number": version.version_number,
        "extraction_method": "local_rule_matcher",
        "suggestions": suggestions,
    }
