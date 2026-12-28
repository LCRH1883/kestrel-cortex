"""Giving each case its own copy of an item that several cases still share (from before evidence was per case).

A copy is only made when the other case loses nothing by it. Whatever that case has recorded against the shared item
(citations, exhibits, tags, notes, a frozen binder, …) points at the original row and cannot be moved safely, so such
an item stays shared, exactly as it works today, and is reported.
"""

from __future__ import annotations

from collections import defaultdict

from django.db import transaction
from django.db.models import Q

from caseorg_core.cases.models import Proceeding

from . import numbering, purge, scope, transfer
from .models import Acquisition, CaseEvidence, EvidenceItem, FamilyLink, LabelAlias, UseGrant

BASIS = "Separate copy made when evidence became per case"

# Rows the copy gets its own version of, or that only describe the file itself. They are followed, not counted.
CARRIED = {
    "documents.Acquisition", "documents.DocumentVersion", "documents.FamilyLink", "documents.LabelAlias",
    "extraction.ExtractionRun", "extraction.Rendition", "extraction.SourceBlock",
    "correspondence.Correspondence", "correspondence.CorrespondenceParticipant", "correspondence.EmailMessage",
    "correspondence.MimePart", "correspondence.ConversationLink",
    "search.ChunkEmbedding", "ai.PassageEmbedding",
}
# Handled by the split itself (permissions, placement, safeguards), or one reader's place in the file.
HANDLED = {
    "documents.CaseEvidence", "documents.UseGrant", "documents.UseGrantChange", "documents.EvidenceItem",
    "review.InboxEntry", "review.Restriction", "review.RestrictionChange", "review.PageView", "review.ReaderBookmark",
}


def records_in_case(item: EvidenceItem, case: Proceeding, *, strict: bool = True) -> list[str]:
    """Kinds of record that would be left behind if ``case`` got its own copy of ``item``. With ``strict``, a record
    that does not say which case it belongs to counts too."""
    found: set[str] = set()
    seen: dict = defaultdict(set)

    def walk(model, pks: set) -> None:
        pks = pks - seen[model]
        if not pks:
            return
        seen[model] |= pks
        for related, fk in purge._relations(model):
            name = related._meta.label
            if name in HANDLED:
                continue
            rows = related._base_manager.filter(**{f"{fk.name}__in": pks})
            if name in CARRIED:
                walk(related, set(rows.values_list("pk", flat=True)))
                continue
            if name == "review.PrivilegeAssessment":
                # Holds are carried to the copy; the case's own "no privilege" and "released" decisions are not.
                rows = rows.filter(proceeding=case, superseded_by__isnull=True).exclude(
                    state__in=[*related.HOLDING, related.State.NOT_ASSESSED])
            elif any(f.name == "proceeding" for f in related._meta.concrete_fields):
                rows = rows.filter(Q(proceeding=case) | Q(proceeding__isnull=True) if strict else Q(proceeding=case))
            elif not strict:
                continue
            if rows.exists():
                found.add(str(related._meta.verbose_name_plural))

    walk(EvidenceItem, {item.pk})
    return sorted(found)


def _reasons(item: EvidenceItem, case: Proceeding) -> list[str]:
    reasons = records_in_case(item, case)
    granted = Acquisition.objects.filter(
        evidence_item=item, grants__proceeding=case, grants__status=UseGrant.Status.APPROVED).distinct()
    if item.trashed_at is not None:
        reasons.append("it is in the Trash")
    elif not granted.exists():
        reasons.append("the case has no approved permission for it")
    elif granted.exclude(pk__in=scope.visible_acquisitions(case)).exists():
        reasons.append("a copy of it is sealed or withheld in the case")
    return reasons


def _families(items: list[EvidenceItem]) -> list[list[EvidenceItem]]:
    """Group items joined as email and attachment, so a family is split together or not at all."""
    by_pk = {i.pk: i for i in items}
    parent = {pk: pk for pk in by_pk}

    def root(pk: int) -> int:
        while parent[pk] != pk:
            pk = parent[pk]
        return pk

    for a, b in FamilyLink.objects.filter(
        parent_version__evidence_item_id__in=by_pk, child_item_id__in=by_pk
    ).values_list("parent_version__evidence_item_id", "child_item_id"):
        parent[root(b)] = root(a)
    groups = defaultdict(list)
    for pk, item in by_pk.items():
        groups[root(pk)].append(item)
    return list(groups.values())


def _shared() -> dict[int, list[EvidenceItem]]:
    """{case id: items it shares but does not own}."""
    pairs = set(CaseEvidence.objects.values_list("proceeding_id", "evidence_item_id")) | set(
        UseGrant.objects.filter(status=UseGrant.Status.APPROVED).values_list(
            "proceeding_id", "acquisition__evidence_item_id"))
    owners = dict(EvidenceItem.objects.filter(proceeding__isnull=False).values_list("pk", "proceeding_id"))
    wanted: dict[int, set] = defaultdict(set)
    for case_id, item_id in pairs:
        if item_id in owners and owners[item_id] != case_id:
            wanted[case_id].add(item_id)
    return {
        case_id: list(EvidenceItem.objects.filter(pk__in=ids).select_related("proceeding").order_by("pk"))
        for case_id, ids in sorted(wanted.items())
    }


def _split(item: EvidenceItem, case: Proceeding, actor) -> transfer.CopiedItem:
    from caseorg_core.review import grants

    # Its number is how people refer to it, so the copy keeps it unless the case already has another item with it.
    keep = numbering.is_free(item.label, case, ignore=item)
    copied = transfer.copy_item_to_case(
        source_proceeding=item.proceeding, target_proceeding=case, item=item, user=actor, basis=BASIS,
        seen_in=case, label=item.label if keep else None,
    )
    for old in item.label_aliases.values_list("label", flat=True):
        if numbering.is_free(old, case, ignore=item):
            LabelAlias.objects.create(proceeding=case, label=old, evidence_item=copied.target)
    for grant in UseGrant.objects.filter(
        proceeding=case, acquisition__evidence_item=item, status=UseGrant.Status.APPROVED
    ):
        grants.revoke(grant, reason=f"{BASIS}: {copied.target.label}", user=actor)
    CaseEvidence.objects.filter(proceeding=case, evidence_item=item).delete()
    return copied


def split_shared_items(actor, *, dry_run: bool) -> dict:
    """Split what can be split. ``kept_shared`` lists the rest with why; ``errors`` lists failures (nothing changed
    for those)."""
    out: dict = {"split": 0, "renumbered": [], "kept_shared": [], "errors": []}
    cases = {p.pk: p for p in Proceeding.all_objects.all()}
    for case_id, items in _shared().items():
        case = cases[case_id]
        for family in _families(items):
            why = {i.pk: _reasons(i, case) for i in family}
            if case.trashed_at is not None:
                why = {pk: [*r, "the case is in the Trash"] for pk, r in why.items()}
            if any(why.values()):
                out["kept_shared"] += [
                    {"case": case.code, "owner": i.proceeding.code, "label": i.label,
                     "why": why[i.pk] or ["it belongs with an email or attachment that stays shared"]}
                    for i in family
                ]
                continue
            if dry_run:
                out["split"] += len(family)
                continue
            try:
                if actor is None:
                    raise ValueError("No active user to record the change as")
                with transaction.atomic():
                    copies = [_split(i, case, actor) for i in family]
                    transfer.relink_copied_family(copies)
            except Exception as exc:  # noqa: BLE001 - reported; this family stays shared as it was
                out["errors"].append({"case": case.code, "labels": [i.label for i in family], "error": str(exc)})
                continue
            out["split"] += len(copies)
            out["renumbered"] += [
                {"case": case.code, "from": c.source.label, "to": c.target.label}
                for c in copies if c.source.label != c.target.label
            ]
    return out
