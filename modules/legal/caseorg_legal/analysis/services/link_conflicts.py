"""Resolve two offline acceptances of the same acquisition-pinned evidence review.

Also offers a person the choice the matcher never makes on its own: whether two separately created evidence links
at the same passage and target are one link (merge) or two (keep both). See ``link_duplicates``.
"""

import json
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import ProposalError
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import verify_anchor
from caseorg_core.review import policy
from caseorg_core.sync import rows
from caseorg_core.sync.conflicts import CHOICES, CannotResolve
from caseorg_core.sync.export_scope import ExportScope
from caseorg_core.sync.identity import pk_for_uuid, uuid_for
from caseorg_core.sync.models import SyncConflict
from caseorg_legal.arguments import evidence_link_proposals as reviews
from caseorg_legal.arguments.models import EvidenceUse

from ..models import FactualProposition, LinkBasis
from . import link_duplicates
from .link_basis_sync import visible_use_conflict
from .link_reconciliation import same_passage

_UNAVAILABLE = "The paired review changed or is unavailable. Refresh conflicts before trying again."


def _result_uuid(fields):
    payload = fields.get("payload")
    if (
        fields.get("kind") != Proposal.Kind.EVIDENCE_USE
        or fields.get("status") != Proposal.Status.ACCEPTED
        or fields.get("created_object_type") != EvidenceUse._meta.label
        or not isinstance(payload, dict) or payload.get(reviews.MARKER) != 1
    ):
        return None
    try:
        return UUID(str(fields.get("created_object_id")))
    except ValueError:
        return None


def _pair(c):
    if not c.device_id or not c.proceeding_uuid or c.status != SyncConflict.Status.PENDING or c.op != "U":
        return None
    pending = SyncConflict.objects.filter(
        device_id=c.device_id, proceeding_uuid=c.proceeding_uuid, status=SyncConflict.Status.PENDING, op="U",
    )
    if c.table_name == Proposal._meta.db_table:
        proposals = [c]
        use_uuid = _result_uuid(c.server_fields)
    elif c.table_name == EvidenceUse._meta.db_table:
        use_uuid = c.row_uuid
        proposals = pending.filter(table_name=Proposal._meta.db_table, server_fields__created_object_id=str(use_uuid))
    else:
        return None
    if not use_uuid:
        return None
    for proposal in proposals:
        if _result_uuid(proposal.server_fields) != use_uuid or _result_uuid(proposal.desktop_fields) != use_uuid:
            continue
        if proposal.server_fields["payload"] == proposal.desktop_fields["payload"]:
            continue
        if c.table_name == EvidenceUse._meta.db_table:
            return proposal, c
        use = pending.filter(table_name=EvidenceUse._meta.db_table, row_uuid=use_uuid).first()
        if use:
            return proposal, use
    return None


def candidate(c):
    """Identify a pair even when its snapshots no longer match the live review."""
    return link_duplicates.is_duplicate(c) or link_duplicates.is_waiting(c) or _pair(c) is not None


def kind(c):
    """How Settings explains this record, even after the rows it compared are gone."""
    if link_duplicates.is_waiting(c):
        return "waiting_link"
    return "duplicate_link" if link_duplicates.is_duplicate(c) else "linked_review"


def independent(c):
    """Offered whether or not the use is a completed review (core ``conflicts.describe``)."""
    return link_duplicates.is_duplicate(c) or link_duplicates.is_waiting(c)


def _token(pair):
    snapshots = [
        [c.pk, c.device_id, c.table_name, str(c.row_uuid), str(c.proceeding_uuid), c.op,
         c.server_fields, c.desktop_fields, c.changed_fields]
        for c in pair
    ]
    return salted_hmac(
        "sync.evidence-link-review", json.dumps(snapshots, sort_keys=True), algorithm="sha256",
    ).hexdigest()


def _review_values(proposal_fields, use_fields):
    payload = proposal_fields["payload"]
    direction, note = payload.get("role"), payload.get("note")
    if (
        direction not in EvidenceUse.Direction.values or not isinstance(note, str)
        or payload != {reviews.MARKER: 1, "role": direction, "note": note}
        or use_fields.get("direction") != direction or use_fields.get("explanation") != note
    ):
        raise CannotResolve(_UNAVAILABLE)
    return direction, note


def _desktop_uses_same_source(c, anchor):
    server, desktop = c.server_fields, c.desktop_fields
    refs = ("proceeding", "proposition", "claim", "evidence_item", "acquisition", "review_status")
    if any(key not in desktop or desktop[key] != server[key] for key in refs):
        return False
    try:
        desktop_anchor = pk_for_uuid(Anchor, UUID(str(desktop.get("anchor"))))
    except ValueError:
        return False
    return (
        Anchor.objects.filter(pk=desktop_anchor, version_id=anchor.version_id).exists()
        and same_passage(anchor.pk, desktop_anchor)
    )


def _live(model, conflict, lock):
    query = model.objects.order_by()
    if lock:
        query = query.select_for_update(of=("self",))
    obj = query.filter(pk=pk_for_uuid(model, conflict.row_uuid)).first()
    if obj is None:
        raise CannotResolve(_UNAVAILABLE)
    return obj


def _validate(pair, proposal, use, user, *, lock=False):
    proposal_conflict, use_conflict = pair
    cache = rows.UuidCache()
    if (
        rows.encode_row(proposal, cache) != proposal_conflict.server_fields
        or rows.encode_row(use, cache) != use_conflict.server_fields
        or proposal_conflict.desktop_fields.get("proceeding") != str(proposal_conflict.proceeding_uuid)
        or uuid_for(proposal.proceeding) != proposal_conflict.proceeding_uuid
        or reviews.review_use_uuid(proposal) != use_conflict.row_uuid
    ):
        raise CannotResolve(_UNAVAILABLE)
    server = _review_values(proposal_conflict.server_fields, use_conflict.server_fields)
    desktop = _review_values(proposal_conflict.desktop_fields, use_conflict.desktop_fields)
    if server == desktop:
        raise CannotResolve(_UNAVAILABLE)

    basis_query = LinkBasis.objects
    prop_query = FactualProposition.objects
    claim_query = ClaimIssue.objects
    if lock:
        basis_query = basis_query.select_for_update()
        prop_query = prop_query.select_for_update()
        claim_query = claim_query.select_for_update()
    basis = basis_query.filter(proposal=proposal).first()
    if (
        basis is None or use.claim_id is not None or use.review_status == EvidenceUse.ReviewStatus.CONFLICT
        or use.proceeding_id != proposal.proceeding_id or basis.proceeding_id != proposal.proceeding_id
        or use.proposition_id != basis.proposition_id or use.acquisition_id != basis.acquisition_id
        or use.evidence_item_id != basis.anchor.version.evidence_item_id
    ):
        raise CannotResolve(_UNAVAILABLE)
    proposition = prop_query.filter(pk=basis.proposition_id, proceeding=proposal.proceeding).first()
    claim = claim_query.filter(pk=basis.claim_id, proceeding=proposal.proceeding).first() if basis.claim_id else None
    if proposition is None or (basis.claim_id and claim is None):
        raise CannotResolve(_UNAVAILABLE)
    try:
        device_user = proposal_conflict.device.user
        for actor in (user, device_user):
            export_scope = ExportScope(actor)
            if (
                not actor
                or any(obj.pk not in export_scope.allowed(type(obj), {obj.pk}) for obj in (proposal, use, basis))
                or not visible_use_conflict(use, export_scope)
            ):
                raise CannotResolve(_UNAVAILABLE)
            reviews._check_source(actor, proposal.proceeding, basis.anchor, basis.acquisition, policy.UI, lock=lock)
        target_digest = reviews._target_digest(proposition, claim)
        if (
            target_digest != basis.target_digest
            or reviews._input_digest(basis.anchor, target_digest) != basis.input_digest
            or verify_anchor(basis.anchor)["status"] == "unresolved"
            or not same_passage(use.anchor_id, basis.anchor_id)
            or not _desktop_uses_same_source(use_conflict, basis.anchor)
        ):
            raise CannotResolve(_UNAVAILABLE)
    except ProposalError as exc:
        raise CannotResolve(_UNAVAILABLE) from exc
    return server, desktop


def describe(c, user):
    if link_duplicates.is_waiting(c):
        return link_duplicates.describe_waiting(c, user)
    if link_duplicates.is_duplicate(c):
        return link_duplicates.describe(c, user)
    pair = _pair(c)
    if pair is None or not user:
        return None
    try:
        proposal, use = (_live(model, item, False) for model, item in zip((Proposal, EvidenceUse), pair))
        server, desktop = _validate(pair, proposal, use, user)
    except CannotResolve:
        return None

    return {
        "ids": [item.pk for item in pair],
        "token": _token(pair),
        "label": "Evidence link review",
        "server": _label(*server),
        "desktop": _label(*desktop),
    }


def _label(direction, note):
    label = EvidenceUse.Direction(direction).label
    return f"{label} · {note}" if note else str(label)


@transaction.atomic
def resolve(c, user, choice, token):
    if link_duplicates.is_waiting(c):
        raise CannotResolve("This link waits for a decision on the server. Choose there; this computer follows.")
    if link_duplicates.is_duplicate(c):
        return link_duplicates.resolve(c, user, choice, token)
    pair = _pair(c)
    if pair is None or choice not in CHOICES or not isinstance(token, str):
        raise CannotResolve(_UNAVAILABLE)
    models_and_conflicts = sorted(zip((Proposal, EvidenceUse), pair), key=lambda entry: rows.dependency_rank(entry[0]))
    # Push locks the live rows by dependency rank before it writes their conflict snapshots.
    live = {model: _live(model, item, True) for model, item in models_and_conflicts}
    locked = {
        item.pk: item for item in SyncConflict.objects.select_for_update(of=("self",)).order_by("pk")
        .filter(pk__in=[item.pk for item in pair])
    }
    if len(locked) != 2:
        raise CannotResolve(_UNAVAILABLE)
    pair = tuple(locked[item.pk] for item in pair)
    current = _pair(locked[c.pk])
    if current is None or tuple(item.pk for item in current) != tuple(item.pk for item in pair):
        raise CannotResolve(_UNAVAILABLE)
    if not constant_time_compare(_token(pair), token):
        raise CannotResolve(_UNAVAILABLE)
    proposal, use = live[Proposal], live[EvidenceUse]
    _, (direction, note) = _validate(pair, proposal, use, user, lock=True)
    if choice == SyncConflict.Status.APPLY_DESKTOP:
        proposal.payload = {**proposal.payload, "role": direction, "note": note}
        proposal.created_summary = {**proposal.created_summary, "direction": direction}
        proposal.save(update_fields=["payload", "created_summary", "updated_at"])
        use.direction, use.explanation = direction, note
        use.save(update_fields=["direction", "explanation"])
    ids = [item.pk for item in pair]
    SyncConflict.objects.filter(pk__in=ids).update(status=choice, resolved_by=user, resolved_at=timezone.now())
    return ids
