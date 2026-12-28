"""Two separate evidence links at the same passage and target: a person decides whether they are one link.

The sync matcher never merges uses it cannot prove equivalent (``link_reconciliation.duplicate_pairs``). Each copy
records such a pair as a local ``SyncConflict`` (no device, op ``U``, ``changed_fields == ["same_link:<earlier>"]``,
both rows' snapshots) so it appears in Settings → Sync. The decision itself travels between copies:

- "These are the same link" (``apply_desktop``): every record citing the later use moves to the earlier one, the
  later use is deleted and the merge is audited. Both copies receive these ordinary changes on their next sync.
- "Keep both" (``keep_server``): an audit event lists both UUIDs. Audit events sync, so the pair stops appearing
  on every copy that holds it. A copy that holds only one of the two still refuses the other on each sync
  (``link_basis_sync._check_independent_use``, an integrity alarm), so only a merge lets such a copy converge.

A merge is refused while a frozen record cites the newer use (``frozen_citation``); "Keep both" stays available.

A copy that receives the other copy's decision closes its own pending record on the next refresh.
"""

import json

from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from caseorg_core import audit
from caseorg_core.ai.models import Proposal
from caseorg_core.audit import actions
from caseorg_core.review import policy
from caseorg_core.sync import conflicts as sync_conflicts, hooks, rows
from caseorg_core.sync.conflicts import CHOICES, CannotResolve
from caseorg_core.sync.export_scope import ExportScope
from caseorg_core.sync.identity import pk_for_uuid, suppress_change_capture, uuid_for, uuid_for_pk
from caseorg_core.sync.models import SyncConflict
from caseorg_legal.arguments.models import EvidenceUse

from .link_basis_sync import visible_use_conflict
from .link_reconciliation import (
    KEPT_SEPARATE, MERGED, SAME_LINK, PrimedUuids, duplicate_pairs, kept_separate, same_link_candidates,
)

_CHANGED = "One of these links changed or is no longer available. Refresh and review them again."
_DIRECTIONS = ("These links point in different directions. Change one so they agree, or keep both.")
_NOTES = ("These links have different notes. Edit one so they match (or clear one), or keep both.")

actions.register(KEPT_SEPARATE, "Kept two evidence links at the same passage separate")
actions.register(MERGED, "Merged two evidence links at the same passage into one")


WAITING = "same_link_waiting:"


def is_waiting(c):
    """A pulled link this copy keeps aside until a person decides about its pair (``hold``)."""
    marker = c.changed_fields if isinstance(c.changed_fields, list) else []
    return (c.device_id is None and c.op == "U" and c.table_name == EvidenceUse._meta.db_table
            and len(marker) == 1 and isinstance(marker[0], str) and marker[0].startswith(WAITING))


def is_duplicate(c):
    marker = c.changed_fields if isinstance(c.changed_fields, list) else []
    return (c.device_id is None and c.op == "U" and c.table_name == EvidenceUse._meta.db_table
            and len(marker) == 1 and isinstance(marker[0], str) and marker[0].startswith(SAME_LINK))


def _earlier_uuid(c):
    return c.changed_fields[0][len(SAME_LINK):]


def _token(c):
    snapshot = [c.pk, str(c.row_uuid), c.changed_fields, c.server_fields, c.desktop_fields]
    return salted_hmac("sync.evidence-link-duplicate", json.dumps(snapshot, sort_keys=True),
                       algorithm="sha256").hexdigest()


# ------------------------------------------------------------------ recording and closing pending pairs


def _close(c, status):
    c.status, c.resolved_at = status, timezone.now()
    c.save(update_fields=["status", "resolved_at"])


@transaction.atomic
def record_pending():
    """Record each undecided pair once; close records another copy (or an edit) already settled."""
    table = EvidenceUse._meta.db_table
    pending = SyncConflict.objects.select_for_update(of=("self",)).filter(
        device__isnull=True, table_name=table, op="U", status=SyncConflict.Status.PENDING,
    )
    current = {}
    for c in pending:
        if is_duplicate(c):
            current[(str(c.row_uuid), _earlier_uuid(c))] = c
    cache = PrimedUuids()  # filled by duplicate_pairs: encoding below needs no query per use
    seen = set()
    for earlier, later in duplicate_pairs(cache):
        earlier_uid, later_uid = cache.get(EvidenceUse, earlier.pk), cache.get(EvidenceUse, later.pk)
        server, desktop = rows.encode_row(earlier, cache), rows.encode_row(later, cache)
        c = current.get((later_uid, earlier_uid))
        if c is None:
            c = SyncConflict.objects.create(
                table_name=table, model_label=EvidenceUse._meta.label, row_uuid=later_uid, device=None, op="U",
                proceeding_uuid=server["proceeding"], server_fields=server, desktop_fields=desktop,
                changed_fields=[f"{SAME_LINK}{earlier_uid}"],
            )
        elif (c.server_fields, c.desktop_fields) != (server, desktop):
            c.server_fields, c.desktop_fields = server, desktop  # a note or direction was edited meanwhile
            c.save(update_fields=["server_fields", "desktop_fields"])
        seen.add(c.pk)
    for c in current.values():
        if c.pk in seen:
            continue
        earlier_uid = _earlier_uuid(c)
        if kept_separate(earlier_uid, c.row_uuid):
            _close(c, SyncConflict.Status.KEEP_SERVER)
        elif None in (pk_for_uuid(EvidenceUse, earlier_uid), pk_for_uuid(EvidenceUse, c.row_uuid)):
            _close(c, SyncConflict.Status.APPLY_DESKTOP)  # merged on another copy
        else:
            _close(c, SyncConflict.Status.KEEP_SERVER)  # edited so they are no longer the same passage or target


sync_conflicts.register_refresh(record_pending)


# ------------------------------------------------------------------ describing and resolving one pair


def _live(c, *, lock=False):
    query = EvidenceUse.objects.order_by("pk").select_related("proceeding", "proposition", "claim", "evidence_item",
                                                              "author", "anchor__version")
    if lock:
        query = query.select_for_update(of=("self",))
    pks = [pk_for_uuid(EvidenceUse, uid) for uid in (_earlier_uuid(c), c.row_uuid)]
    found = {use.pk: use for use in query.filter(pk__in=[pk for pk in pks if pk])}
    earlier, later = (found.get(pk) for pk in pks)
    if earlier is None or later is None:
        raise CannotResolve(_CHANGED)
    return earlier, later


def _validate(c, earlier, later, user):
    cache = rows.UuidCache()
    if (rows.encode_row(earlier, cache) != c.server_fields or rows.encode_row(later, cache) != c.desktop_fields
            or not same_link_candidates(earlier, later) or kept_separate(uuid_for(earlier), uuid_for(later))):
        raise CannotResolve(_CHANGED)
    scope = ExportScope(user) if user else None
    for use in (earlier, later):
        if (scope is None or use.pk not in scope.allowed(EvidenceUse, {use.pk})
                or not visible_use_conflict(use, scope)):
            raise CannotResolve(_CHANGED)


def _merge_problem(earlier, later):
    if earlier.direction != later.direction:
        return _DIRECTIONS
    if earlier.explanation and later.explanation and earlier.explanation != later.explanation:
        return _NOTES
    return frozen_citation(later)


def frozen_citation(use):
    """Why ``use`` must never be deleted: a frozen record cites it. None when nothing frozen does.

    Reuses the two existing freeze rules: rows the sync registry marks immutable (filed pleadings and other
    append-only records, as ``cases.merge`` treats them) and frozen analysis exports, whose recorded IDs
    ``snapshot_clearance`` checks again before serving them (an export may be made for a frozen binder edition).
    """
    from caseorg_core.sync.registry import IMMUTABLE, REGISTRY

    from ..models import GraphSnapshot

    for rel in EvidenceUse._meta.related_objects:
        model = rel.related_model
        if (rel.one_to_many and rel.field.concrete and REGISTRY.get(model._meta.label) == IMMUTABLE
                and model._base_manager.filter(**{rel.field.name: use}).exists()):
            return (f"The newer link is cited by a {model._meta.verbose_name} that can never be changed, so the two "
                    "links cannot be merged. Keep both instead.")
    snap = (GraphSnapshot.objects.filter(proceeding_id=use.proceeding_id,
                                         data__revisions__records__contains=[{"kind": "evidence_use", "id": use.pk}])
            .exclude(status=GraphSnapshot.Status.FAILED).select_related("binder_edition__binder")
            .order_by("local_id").first())
    if snap is None:
        return None
    edition = snap.binder_edition
    made_for = f", made for edition {edition.number} of the binder “{edition.binder.title}”," if edition else ""
    return (f"The newer link is cited by the frozen export {snap.local_id} (“{snap.title}”){made_for} which never "
            "changes, so the two links cannot be merged. Keep both instead.")


def _citations(use):
    count = 0
    for rel in EvidenceUse._meta.related_objects:
        if rel.one_to_many and rel.field.concrete:
            count += rel.related_model._base_manager.filter(**{rel.field.name: use}).count()
    return count


def _link(use):
    return {
        "uuid": str(uuid_for(use)),
        "direction": str(EvidenceUse.Direction(use.direction).label),
        "note": use.explanation,
        "author": use.author.get_username() if use.author_id else None,
        "created_at": use.created_at.isoformat(),
        "reviewed": use.review_status == EvidenceUse.ReviewStatus.REVIEWED,
        "citations": _citations(use),
    }


def _target(use):
    if use.proposition_id:
        local = use.proposition.local_id
        return f"proposition {local}", f"analysis/matrix?proposition={local}"
    local = use.claim.local_id
    return f"claim {local}", f"claims/{local}"


def describe(c, user):
    if not user:
        return None
    try:
        earlier, later = _live(c)
        _validate(c, earlier, later, user)
    except CannotResolve:
        return None
    target, target_path = _target(earlier)
    first, second = _link(earlier), _link(later)
    problem = _merge_problem(earlier, later)
    return {
        "kind": "duplicate_link",
        "ids": [c.pk],
        "token": _token(c),
        "label": "Two links to the same passage",
        "server": f"{first['direction']} · {first['note']}" if first["note"] else first["direction"],
        "desktop": f"{second['direction']} · {second['note']}" if second["note"] else second["direction"],
        "case_code": earlier.proceeding.code,
        "evidence_label": earlier.evidence_item.label,
        "page": earlier.anchor.page_start,
        "target": target,
        "target_path": target_path,
        "links": [first, second],
        "merge_problem": problem,
    }


def _repoint(kept, removed):
    """Move every record citing ``removed`` to ``kept``. An identical citation already on ``kept`` is folded."""
    moved = {}
    for rel in EvidenceUse._meta.related_objects:
        if not (rel.one_to_many and rel.field.concrete):
            continue
        model, name = rel.related_model, rel.field.name
        for row in model._base_manager.select_for_update().filter(**{name: removed}).order_by("pk"):
            try:
                with transaction.atomic():
                    model._base_manager.filter(pk=row.pk).update(**{name: kept})
            except IntegrityError:
                if not _same_citation(model, row, name, kept):
                    raise CannotResolve(f"Both links are cited by the same {model._meta.verbose_name} in "
                                        "different ways. Review that record first, or keep both.") from None
                row.delete()
            label = str(model._meta.verbose_name)
            moved[label] = moved.get(label, 0) + 1
    return moved


def _same_citation(model, row, name, kept):
    skip = {model._meta.pk.attname, model._meta.get_field(name).attname}
    values = {f.attname: getattr(row, f.attname) for f in model._meta.concrete_fields if f.attname not in skip}
    return model._base_manager.filter(**{name: kept}, **values).exists()


def _merge(kept, removed, user):
    problem = _merge_problem(kept, removed)
    if problem:
        raise CannotResolve(problem)
    kept_uid, removed_uid = uuid_for(kept), uuid_for(removed)
    moved = _repoint(kept, removed)
    label = EvidenceUse._meta.label
    proposals = list(Proposal.objects.select_for_update().filter(
        created_object_type=label, created_object_id__in=[str(removed_uid), str(removed.pk)],
    ).values_list("pk", "created_object_id"))
    for pk, ref in proposals:
        Proposal.objects.filter(pk=pk).update(created_object_id=str(kept_uid) if ref == str(removed_uid) else str(kept.pk))
    update = []
    if not kept.explanation and removed.explanation:
        kept.explanation = removed.explanation
        update.append("explanation")
    if removed.review_status == EvidenceUse.ReviewStatus.REVIEWED and kept.review_status != removed.review_status:
        kept.review_status = EvidenceUse.ReviewStatus.REVIEWED
        update.append("review_status")
    if update:
        kept.save(update_fields=update)
    removed_record = {**_link(removed), "pk": removed.pk}
    try:
        with transaction.atomic():
            removed.delete()
    except ProtectedError:
        raise CannotResolve("Another record still cites the newer link. Review it first, or keep both.") from None
    event = audit.record(user, MERGED, target=kept, proceeding=kept.proceeding, detail={
        "kept": str(kept_uid), "removed": str(removed_uid), "removed_link": removed_record,
        "moved": moved, "reviews": [pk for pk, _ in proposals], "updated": update,
    })
    if event is None:
        raise CannotResolve("The decision could not be recorded. Nothing was changed.")


@transaction.atomic
def resolve(c, user, choice, token):
    if choice not in CHOICES or not isinstance(token, str):
        raise CannotResolve(_CHANGED)
    earlier, later = _live(c, lock=True)  # live rows first, as push does
    locked = SyncConflict.objects.select_for_update(of=("self",)).filter(
        pk=c.pk, status=SyncConflict.Status.PENDING,
    ).first()
    if locked is None or not is_duplicate(locked) or not constant_time_compare(_token(locked), token):
        raise CannotResolve(_CHANGED)
    _validate(locked, earlier, later, user)
    if choice == SyncConflict.Status.APPLY_DESKTOP:
        _merge(earlier, later, user)
    else:
        event = audit.record(user, KEPT_SEPARATE, target=earlier, proceeding=earlier.proceeding, detail={
            "uses": sorted([str(uuid_for(earlier)), str(uuid_for(later))]),
        })
        if event is None:
            raise CannotResolve("The decision could not be recorded. Nothing was changed.")
    locked.status, locked.resolved_by, locked.resolved_at = choice, user, timezone.now()
    locked.save(update_fields=["status", "resolved_by", "resolved_at"])
    return [locked.pk]


# ------------------------------------------------------------------ a pulled link waiting for the server's decision
#
# A copy that already links a passage and target receives another, separately created link to it (the server holds
# both). Without a "keep both" decision naming exactly this pair, it is inserted as superseded (hidden from active
# evidence and never sent back) with a waiting record, so the page and its cursor complete and rows citing it
# resolve. ``release_waiting`` runs at the start of each pull and restores it once the decision has arrived.


def kept_apart(uid, existing):
    """A synced "keep both" decision names this incoming link with every existing link at its passage."""
    ids = [uuid_for(use) for use in existing]
    return all(ids) and all(kept_separate(other, uid) for other in ids)


def _pending_waiting(uid):
    return SyncConflict.objects.select_for_update(of=("self",)).filter(
        device__isnull=True, table_name=EvidenceUse._meta.db_table, op="U", row_uuid=uid,
        status=SyncConflict.Status.PENDING, changed_fields__0__startswith=WAITING,
    ).first()


def _status(value):
    active = (EvidenceUse.ReviewStatus.DRAFT, EvidenceUse.ReviewStatus.REVIEWED)
    return value if value in active else EvidenceUse.ReviewStatus.DRAFT


def hold(values, uid, existing):
    """Insert the incoming link as superseded and record why (inside the applier's savepoint)."""
    original = _status(values.get("review_status"))
    values["review_status"] = EvidenceUse.ReviewStatus.CONFLICT
    c = _pending_waiting(uid) or SyncConflict(
        table_name=EvidenceUse._meta.db_table, model_label=EvidenceUse._meta.label, row_uuid=uid, device=None,
        op="U", proceeding_uuid=uuid_for_pk(EvidenceUse._meta.get_field("proceeding").related_model,
                                              values["proceeding_id"]),
    )
    c.changed_fields = [f"{WAITING}{uuid_for(existing)}"]
    c.server_fields, c.desktop_fields = {}, {"review_status": original}  # no source text is kept here
    c.save()


def keep_waiting(uid, values):
    """A later pulled update of a held link keeps it held; its newest status is restored on release."""
    c = _pending_waiting(uid)
    if c is None or values.get("review_status") is None:
        return
    c.desktop_fields = {"review_status": _status(values["review_status"])}
    c.save(update_fields=["desktop_fields"])
    values["review_status"] = EvidenceUse.ReviewStatus.CONFLICT


def _partners(use):
    """Other active links at the same passage and target, whatever this user may currently see."""
    from caseorg_legal.arguments import evidence_link_proposals

    return list(EvidenceUse.objects.filter(
        evidence_link_proposals._location(use.anchor), proceeding_id=use.proceeding_id,
        proposition_id=use.proposition_id, claim_id=use.claim_id,
    ).exclude(pk=use.pk).exclude(review_status=EvidenceUse.ReviewStatus.CONFLICT))


def _cleared(user, use):
    return bool(user) and policy.decide(user, use.proceeding, version=use.anchor.version,
                                        acquisition=use.acquisition, destination=policy.UI).allowed


def release_waiting(owner):
    """Restore held links whose pair now has a synced "keep both" decision (safe to run on every pull).

    Each record is handled in its own transaction. A deleted link (merged or deleted on the server) closes its
    record without replay. Without clearance for this copy's owner the link stays held.
    """
    ids = list(SyncConflict.objects.filter(
        device__isnull=True, table_name=EvidenceUse._meta.db_table, op="U", status=SyncConflict.Status.PENDING,
        changed_fields__0__startswith=WAITING,
    ).values_list("pk", flat=True))
    released = 0
    for pk in ids:
        with transaction.atomic(), suppress_change_capture():
            c = SyncConflict.objects.select_for_update(of=("self",)).filter(
                pk=pk, status=SyncConflict.Status.PENDING).first()
            if c is None:
                continue
            use = (EvidenceUse.objects.select_for_update(of=("self",))
                   .select_related("anchor__version", "acquisition", "proceeding")
                   .filter(pk=pk_for_uuid(EvidenceUse, c.row_uuid)).first())
            if use is None:
                _close(c, SyncConflict.Status.KEEP_SERVER)
                continue
            partners = _partners(use)
            if partners and not kept_apart(c.row_uuid, partners):
                continue
            if not _cleared(owner, use):
                continue
            EvidenceUse.objects.filter(pk=use.pk).update(review_status=_status(c.desktop_fields.get("review_status")))
            _close(c, SyncConflict.Status.KEEP_SERVER)
            released += 1
    return released


hooks.register_pull_replay(release_waiting)


def describe_waiting(c, user):
    use = (EvidenceUse.objects.select_related("anchor__version", "acquisition", "proceeding", "proposition",
                                              "claim", "evidence_item")
           .filter(pk=pk_for_uuid(EvidenceUse, c.row_uuid)).first())
    if use is None or not _cleared(user, use):
        return None
    target, target_path = _target(use)
    return {
        "kind": "waiting_link", "ids": [c.pk], "token": "", "label": "Two links to the same passage",
        "server": "", "desktop": "", "case_code": use.proceeding.code, "evidence_label": use.evidence_item.label,
        "page": use.anchor.page_start, "target": target, "target_path": target_path,
    }
