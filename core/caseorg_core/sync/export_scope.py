"""Which rows may leave the hub for one paired desktop (S3 pull). Fails closed.

A row is tied to cases and evidence items by following its foreign keys (``owner_paths``), e.g.
``WorkingRevision → document → proceeding`` or ``DocumentVersion → evidence_item``. Then:

- **Files** (``documents.Blob``) follow ``blobs.is_blob_sync_allowed`` exactly.
- **Cases**: a row tied to cases is sent when at least one of them is in scope: not ``keep_local_only``
  and, when the desktop chose some cases, one of those.
- **Evidence items**: a row tied to an item is sent only when the item is not sealed, its privilege
  ("not for court") tags are allowed by every case they apply to (``allow_privileged_sync``, off by
  default, decision B6), and, when the item is in cases, one of them is in scope. An item with no case yet
  (the Evidence Inbox) is not held back by case scope.
- **Controls** (restrictions, privilege assessments, grants, marks and their logs) skip the item rules, so
  a seal or a tag made on the hub reaches a desktop that already holds the item. A desktop without the item
  skips them (their parent is missing).
- Anything tied to no case and no item (parties, public law, the activity log without a case) is sent.
- **A person's rows** (``registry.PERSONAL_FIELDS``, e.g. saved evidence views) go only to a device paired by
  their owner, on top of the case rules.

Sealing and privilege come from ``review.policy`` and the per-case rules from ``blobs``; nothing here
re-defines them.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache

from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.flags import visible_flags
from caseorg_core.documents.models import Blob, EvidenceFlag, EvidenceItem
from caseorg_core.review import policy
from caseorg_core.review.models import PrivilegeAssessment, Restriction

from . import blobs, registry, rows
from .identity import uuids_for

MAX_DEPTH = 4
CONTROL_MODELS = frozenset({
    "documents.UseGrant",
    "documents.UseGrantChange",
    "review.Restriction",
    "review.Restriction_proceedings",
    "review.RestrictionChange",
    "review.PrivilegeAssessment",
    "chats.ChatPrivilegeMark",
    "chats.ChatPrivilegeMarkLog",
})


_registered_scopes: dict[str, tuple[tuple[str, ...], tuple[str, ...], Callable[[set], set]]] = {}


def register_model_scope(
    model_label: str,
    case_paths: tuple[str, ...],
    item_paths: tuple[str, ...],
    filter_ids: Callable[[set], set],
) -> None:
    """Supply ownership paths and further narrow export under a product's access rules."""
    _registered_scopes[model_label] = case_paths, item_paths, filter_ids
    owner_paths.cache_clear()


@cache
def owner_paths(model) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(lookups reaching a case, lookups reaching an evidence item) for ``values_list``."""
    cases: list[str] = ["pk"] if model is Proceeding else []
    items: list[str] = ["pk"] if model is EvidenceItem else []
    if cases or items:
        return tuple(cases), tuple(items)
    if model._meta.label == "correspondence.AttachmentReceiptCorrection":
        return ("proceeding",), ("parent_acquisition__evidence_item", "child_acquisition__evidence_item")

    override = _registered_scopes.get(model._meta.label)
    if override is not None:
        return override[0], override[1]

    frontier, seen = [(model, "")], {model}
    for _ in range(MAX_DEPTH):
        nxt = []
        for current, prefix in frontier:
            for field in current._meta.concrete_fields:
                target = field.related_model if field.is_relation else None
                if not rows.is_synced_model(target) or target is Blob:
                    continue
                path = f"{prefix}{field.name}"
                if target is Proceeding:
                    cases.append(path)
                elif target is EvidenceItem:
                    items.append(path)
                elif target not in seen:
                    seen.add(target)
                    nxt.append((target, f"{path}__"))
        frontier = nxt
    return tuple(cases), tuple(items)


def _links(model, pks: set, lookups: tuple[str, ...]) -> dict:
    """{pk: set of linked ids} through every lookup (nulls dropped)."""
    out = {pk: set() for pk in pks}
    for lookup in lookups:
        for pk, linked in model._base_manager.filter(pk__in=pks).values_list("pk", lookup):
            if linked is not None:
                out[pk].add(linked)
    return out


class ExportScope:
    """Decides, per batch, which rows a device may receive. Caches case and item verdicts."""

    def __init__(self, user, proceeding_uuids: set | None = None, *, personal_only: bool = True):
        self.user = user
        # A person's rows (registry.PERSONAL_FIELDS) go only to a device paired by that person. A desktop's own
        # push sends all of them: the hub makes each one the paired user's (push.py).
        self.personal_only = personal_only
        self.subset = {str(u) for u in proceeding_uuids} if proceeding_uuids else None
        self._case_ok: dict[int, bool] = {}
        self._item_ok: dict[int, bool] = {}

    # -- cases

    def cases_in_scope(self, case_ids: set[int]) -> dict[int, bool]:
        missing = {c for c in case_ids if c not in self._case_ok}
        if missing:
            policies = blobs.case_policies(missing)
            uuids = uuids_for(Proceeding.objects.filter(pk__in=missing))
            for c in missing:
                in_subset = self.subset is None or str(uuids.get(c)) in self.subset
                self._case_ok[c] = in_subset and not policies[c].keep_local_only
        return {c: self._case_ok[c] for c in case_ids}

    # -- evidence items

    def items_allowed(self, item_ids: set[int]) -> dict[int, bool]:
        missing = {i for i in item_ids if i not in self._item_ok}
        if missing:
            self._item_ok.update(self._judge_items(missing))
        return {i: self._item_ok[i] for i in item_ids}

    def _judge_items(self, item_ids: set[int]) -> dict[int, bool]:
        sealed = set(
            policy.active_restrictions()
            .filter(category=Restriction.Category.SEALED)
            .filter(Q(item_id__in=item_ids) | Q(acquisition__evidence_item_id__in=item_ids))
            .values_list("item_id", "acquisition__evidence_item_id")
        )
        sealed_items = {i for pair in sealed for i in pair if i is not None}
        holding = list(
            policy.current_assessments()
            .filter(item_id__in=item_ids, state__in=PrivilegeAssessment.HOLDING)
            .values_list("item_id", "proceeding_id")
        )
        item_cases = blobs.cases_of_items(item_ids)
        all_cases = set().union(*item_cases.values(), {pid for _, pid in holding if pid})
        policies = blobs.case_policies(all_cases)
        in_scope = self.cases_in_scope(all_cases)

        verdict = {}
        for item_id in item_ids:
            cases = item_cases[item_id]
            verdict[item_id] = item_id not in sealed_items and (not cases or any(in_scope[c] for c in cases))
        for item_id, proceeding_id in holding:
            cases = {proceeding_id} if proceeding_id else item_cases[item_id]
            if not cases or not all(policies[c].allow_privileged_sync for c in cases):
                verdict[item_id] = False
        return verdict

    # -- rows

    def held_back_controls(self, model, pks: set) -> set:
        """Controls still travel to peers with an older copy of a now withheld item."""
        if model._meta.label not in CONTROL_MODELS or not pks:
            return set()
        links = _links(model, pks, owner_paths(model)[1])
        allowed = self.items_allowed(set().union(*links.values()))
        return {pk for pk, ids in links.items() if any(not allowed[i] for i in ids)}

    def allowed(self, model, pks: set) -> set:
        """The subset of ``pks`` (rows of ``model``) this device may receive."""
        if not pks:
            return set()
        if model is Blob:
            return {b.pk for b in Blob.objects.filter(pk__in=pks) if blobs.is_blob_sync_allowed(b, self.user)}
        owner = registry.personal_field(model)
        if owner and self.personal_only:
            owner_id = getattr(self.user, "pk", None)
            pks = set(model._base_manager.filter(pk__in=pks, **{f"{owner}_id": owner_id}).values_list("pk", flat=True))
            if not pks:
                return set()
        case_paths, item_paths = owner_paths(model)
        cases = _links(model, pks, case_paths)
        items = _links(model, pks, item_paths) if model._meta.label not in CONTROL_MODELS else {}
        case_ok = self.cases_in_scope(set().union(*cases.values()))
        item_ok = self.items_allowed(set().union(*items.values())) if items else {}
        out = set()
        for pk in pks:
            if cases[pk] and not any(case_ok[c] for c in cases[pk]):
                continue
            if items and not all(item_ok[i] for i in items[pk]):
                continue
            out.add(pk)
        override = _registered_scopes.get(model._meta.label)
        if override is not None and out:
            return out & override[2](out)
        if model is EvidenceFlag and out:
            # An item permitted in one case does not allow the flags from another.
            proceeding_ids = set().union(*(cases[pk] for pk in out))
            return {
                pk
                for proceeding in Proceeding.objects.filter(pk__in=proceeding_ids)
                for pk in visible_flags(proceeding).filter(pk__in=out).values_list("pk", flat=True)
            }
        if model._meta.label == "correspondence.AttachmentReceiptCorrection" and out:
            return {
                correction.pk
                for correction in model._base_manager.filter(pk__in=out).select_related(
                    "proceeding", "parent_acquisition__evidence_item", "parent_version",
                    "child_acquisition__evidence_item", "child_version",
                )
                if policy.decide(
                    self.user, correction.proceeding, acquisition=correction.parent_acquisition,
                    version=correction.parent_version,
                ).allowed and policy.decide(
                    self.user, correction.proceeding, acquisition=correction.child_acquisition,
                    version=correction.child_version,
                ).allowed
            }
        return out
