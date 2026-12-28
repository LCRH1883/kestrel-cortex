"""Apply evidence-link scope to portable proposal and basis rows."""

from uuid import UUID

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import ProposalError
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import text_sync
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.review import policy
from caseorg_core.sync import aliases, applier
from caseorg_core.sync.identity import pk_for_uuid
from caseorg_legal.arguments import evidence_link_proposals
from caseorg_legal.arguments.models import EvidenceUse

from ..models import FactualProposition, LinkBasis
from . import legacy_link_sync
from .link_reconciliation import check_basis, same_passage


def requires_snapshot(fields):
    # Foreign keys use the normal sync row encoding and dependency handling.
    return False


def receive(pk, uid, values, change, users, policy):
    if change.get("table") == Proposal._meta.db_table and (values.get("kind") == Proposal.Kind.EVENT):
        from caseorg_core.ai.services import planning_proposals

        planning_proposals.receive_event(values, users)
    if policy is not None and change.get("table") in (
        Proposal._meta.db_table, LinkBasis._meta.db_table, EvidenceUse._meta.db_table,
    ):
        # A pushed review, its basis and its use stand or fall together against the hub's current target.
        _check_pushed_review(pk if change.get("table") == Proposal._meta.db_table else None, values, policy,
                             change=change)
    if change.get("table") == EvidenceUse._meta.db_table:
        if _receive_use(pk, uid, values, policy):
            return True
        if pk:
            _keep_waiting(uid, values)
        elif values.get("proposition_id") and not values.get("claim_id"):
            _check_independent_use(values, users.actor, uid=uid, pulled=policy is None)
        return False
    if change.get("table") == Proposal._meta.db_table and pk:
        if policy is None and values.get("status") == Proposal.Status.REJECTED:
            _archive_local_result(pk)
        return False
    if change.get("table") != LinkBasis._meta.db_table:
        return False
    if (change.get("fields") or {}).get("claim") and values.get("claim_id") is None:
        raise applier.Skip("The source allegation is unavailable in this case.")
    proposal = Proposal.objects.filter(
        pk=values.get("proposal_id"), proceeding_id=values.get("proceeding_id"),
        kind=Proposal.Kind.EVIDENCE_USE, payload__link_basis=1,
    ).first()
    if proposal is None or not FactualProposition.objects.filter(
        pk=values.get("proposition_id"), proceeding_id=proposal.proceeding_id,
    ).exists():
        raise applier.Alarm(["proceeding", "proposal", "proposition"])
    return check_basis(pk, values, matched=isinstance(change, aliases.MatchedChange)) if pk else False


def prepare(obj, event, export_scope, uuids, change):
    if not _allowed(obj, export_scope):
        return False
    if uuids is not None:
        if isinstance(obj, Proposal) and obj.kind in (Proposal.Kind.TASK, Proposal.Kind.EVENT):
            if obj.kind == Proposal.Kind.EVENT:
                change["fields"]["citations"] = [{"anchor_id": None}]
            summary = dict(change["fields"].get("created_summary") or {})
            summary.pop("id", None)
            change["fields"]["created_summary"] = summary
        legacy_link_sync.prepare(obj, export_scope, uuids, change, event=event)
    return True


def _allowed(obj, export_scope):
    if isinstance(obj, EvidenceUse):
        return obj.review_status != EvidenceUse.ReviewStatus.CONFLICT and visible_use_conflict(obj, export_scope)
    if isinstance(obj, LinkBasis):
        basis, proposal = obj, obj.proposal
    else:
        proposal = obj
        if proposal.kind == Proposal.Kind.EVENT:
            # This reference lives in JSON, so FK-based export checks cannot see it.
            from caseorg_core.ai.services.planning_proposals import event_anchor_id
            from caseorg_core.ai.services.proposals import check_anchor_permitted

            anchor_id = event_anchor_id(proposal.payload)
            if not anchor_id or not export_scope.allowed(Anchor, {anchor_id}):
                return False
            try:
                check_anchor_permitted(export_scope.user, proposal.proceeding, anchor_id, destination=policy.UI)
            except ProposalError:
                return False
            return True
        if evidence_link_proposals.MARKER not in proposal.payload:
            return True
        basis = evidence_link_proposals._basis(proposal)
    if basis is None or not export_scope.allowed(LinkBasis, {basis.pk}):
        return False
    review = evidence_link_proposals.render_review(
        export_scope.user, proposal, policy.UI,
    )
    return review is not None and not review[2]


def prepare_anchor(anchor, export_scope, uuids, change):
    """Emit stable block UUIDs for text anchors a link basis relies on."""
    bases = LinkBasis.objects.filter(anchor=anchor).select_related("proceeding")
    if bases.exists():
        case_ids = [basis.proceeding_id for basis in bases if _allowed(basis, export_scope)]
    else:
        from ..models import SuggestionCitation
        from .timeline_sync import portable_review, prepare

        anchor_identity = uuids.get(Anchor, anchor.pk)
        planning = Proposal.objects.filter(kind=Proposal.Kind.EVENT, payload__anchor_uuid=anchor_identity)
        timeline = list(SuggestionCitation.objects.filter(anchor=anchor).select_related("suggestion__proceeding"))
        timeline = [citation for citation in timeline if portable_review(citation.suggestion)]
        if not planning.exists() and not timeline:
            return text_sync.prepare(anchor, export_scope, uuids, change)
        case_ids = [proposal.proceeding_id for proposal in planning if _allowed(proposal, export_scope)]
        case_ids.extend(citation.suggestion.proceeding_id for citation in timeline
                        if prepare(citation, None, export_scope, None, {}))
    return text_sync.prepare(anchor, export_scope, uuids, change, case_ids)


def reviewed_use(current):
    """Limit special comparison to the actual result of a pinned review."""
    if not current.get("proposition_id"):
        return False
    from caseorg_core.sync.identity import uuid_for_pk

    uid = uuid_for_pk(EvidenceUse, current["id"])
    return bool(uid) and LinkBasis.objects.filter(
        proceeding_id=current["proceeding_id"], proposition_id=current["proposition_id"],
        anchor_id=current["anchor_id"], acquisition_id=current["acquisition_id"],
        proposal__status=Proposal.Status.ACCEPTED, proposal__created_object_type=EvidenceUse._meta.label,
        proposal__created_object_id=str(uid),
    ).exists()


def compare_use(current, values, changed):
    # Creation metadata is local to each offline review. Preserve the server's attribution.
    metadata = {"created_at", "author"}
    if "anchor" in changed and same_passage(current["anchor_id"], values.get("anchor_id")):
        metadata.add("anchor")
    return [key for key in changed if key not in metadata]


def visible_use_conflict(obj, export_scope):
    from caseorg_legal.arguments.services import scoped_uses

    if not scoped_uses(obj.proceeding, pk=obj.pk).exists():
        return False
    decision = policy.decide(
        export_scope.user, obj.proceeding, version=obj.anchor.version,
        acquisition=obj.acquisition, destination=policy.UI,
    )
    return decision.allowed


def _archive_local_result(pk):
    """Retain a superseded desktop decision, never an independently created manual use."""
    proposal = Proposal.objects.filter(
        pk=pk, kind=Proposal.Kind.EVIDENCE_USE, status=Proposal.Status.ACCEPTED, payload__link_basis=1,
    ).first()
    if proposal is None:
        return
    uid = evidence_link_proposals.review_use_uuid(proposal)
    if proposal.created_object_id != str(uid):
        return
    EvidenceUse.objects.filter(pk=pk_for_uuid(EvidenceUse, uid), proceeding=proposal.proceeding).update(
        review_status=EvidenceUse.ReviewStatus.CONFLICT,
    )


def _receive_use(pk, uid, values, export_scope):
    """A desktop result must not create an effective use after a conflicting hub rejection."""
    if values.get("review_status") == EvidenceUse.ReviewStatus.CONFLICT:
        raise applier.Skip("A superseded review stays on the originating device.")
    if uid.version != 5:
        return False
    bases = LinkBasis.objects.select_related("proposal", "proceeding").filter(
        proceeding_id=values.get("proceeding_id"), proposition_id=values.get("proposition_id"),
        acquisition_id=values.get("acquisition_id"),
    )
    for basis in bases:
        if evidence_link_proposals.review_use_uuid(basis.proposal) != uid:
            continue
        if not same_passage(basis.anchor_id, values.get("anchor_id")):
            raise applier.Alarm(["anchor"])
        values["anchor_id"] = basis.anchor_id
        if export_scope is None or pk:
            return False
        proposal = Proposal.objects.select_for_update().get(pk=basis.proposal_id)
        review = evidence_link_proposals.render_review(export_scope.user, proposal, policy.UI)
        if not review or review[2] or review[3] or not export_scope.allowed(LinkBasis, {basis.pk}):
            raise applier.Skip("The original review is no longer available.")
        if proposal.status == Proposal.Status.REJECTED:
            # The proposal push records both decisions in SyncConflict. Do not insert its side effect.
            return True
        _lock_source(export_scope.user, basis)
        return False
    if export_scope is None or pk:
        return False
    raise applier.Skip("The original review is unavailable on this copy.")


class SamePassage(applier.Alarm):
    """A pushed link to a passage and target the hub already links, with no decision about the pair yet."""

    def __init__(self):
        super().__init__(["anchor", "uuid"])

    def __str__(self):
        return ("Two links to the same passage need a decision in Settings › Sync on the server "
                "(merge them, or keep both).")


def _keep_waiting(uid, values):
    """A pulled update of a link held aside on this copy stays held until a person decides about its pair."""
    from . import link_duplicates

    link_duplicates.keep_waiting(uid, values)


def _check_independent_use(values, user, *, uid=None, pulled=False):
    """Do not insert an independent ID over an existing passage under another anchor.

    Unless a synced "keep both" decision names exactly this pair of links. Without one, a pull keeps the link aside
    (``link_duplicates.hold``: inserted as superseded, so later rows citing it resolve, with a waiting record) and
    the page completes; a push stays refused with an integrity alarm and the desktop retries it on later syncs.
    """
    from caseorg_legal.arguments.services import scoped_uses

    case = Proceeding.objects.filter(pk=values.get("proceeding_id")).first()
    if not case:
        raise applier.Skip("The source case is unavailable.")
    anchor = Anchor.objects.filter(
        pk=values.get("anchor_id"), version__in=scope.all_visible_versions(case),
    ).select_related("version").first()
    acquisition = scope.visible_acquisitions(case).filter(pk=values.get("acquisition_id")).first()
    if (not anchor or not acquisition or acquisition.blob_id != anchor.version.blob_id
            or acquisition.evidence_item_id != anchor.version.evidence_item_id
            or acquisition.evidence_item_id != values.get("evidence_item_id")
            or not policy.decide(user, case, version=anchor.version, acquisition=acquisition,
                                 destination=policy.UI).allowed):
        raise applier.Skip("The source passage is unavailable.")
    # Match create_use's version lock so a concurrent local manual insert cannot
    # pass the same passage check. The identity comparison has already run.
    if not scope.all_visible_versions(case).select_for_update(no_key=True).filter(pk=anchor.version_id).exists():
        raise applier.Skip("The source version is unavailable.")
    existing = list(scoped_uses(case, proposition_id=values["proposition_id"]).filter(
        evidence_link_proposals._location(anchor),
    ))
    if not existing:
        return
    from . import link_duplicates

    if uid is not None and link_duplicates.kept_apart(uid, existing):
        return
    if pulled and uid is not None:
        link_duplicates.hold(values, uid, existing[0])
        return
    raise SamePassage()


def _check_pushed_review(pk, values, export_scope, *, change=None):
    """An offline reviewer may have lost access, or the hub may have changed or deleted the target meanwhile.

    The selection proof (``legacy_link_sync.MARKER``) travels on the proposal, its basis and its use, so each
    of them is judged against the same target. A deleted or changed target is a conflict for each row (never
    an error retried on every sync), so none of them is written and the hub holds no partial link.
    """
    marker = (change or {}).get(legacy_link_sync.MARKER)
    if isinstance(marker, dict):
        try:
            proposition_uid = UUID(str(marker.get("proposition")))
            claim_uid = UUID(str(marker["claim"])) if marker.get("claim") else None
        except (TypeError, ValueError) as exc:
            raise applier.Alarm([legacy_link_sync.MARKER]) from exc
        proposition = FactualProposition.objects.filter(pk=pk_for_uuid(FactualProposition, proposition_uid)).first()
        if proposition is None:
            from caseorg_core.sync.models import SyncIdentity

            if SyncIdentity.objects.filter(uuid=proposition_uid, deleted_at__isnull=False).exists():
                raise applier.Conflict(["proposition"])
            raise applier.Skip("The original review is unavailable on this copy.")
        from caseorg_core.cases.models import ClaimIssue

        claim = ClaimIssue.objects.filter(pk=pk_for_uuid(ClaimIssue, claim_uid)).first() if claim_uid else None
        if claim_uid and claim is None:
            raise applier.Conflict(["claim"])
        try:
            current = evidence_link_proposals._target_digest(proposition, claim)
        except ProposalError:
            current = None
        if current != marker.get("target_digest"):
            raise applier.Conflict(["target_digest"])
    if pk is None:
        # A new review: its source is locked when its use arrives (``_receive_use``).
        return
    proposal = Proposal.objects.filter(pk=pk, kind=Proposal.Kind.EVIDENCE_USE, payload__link_basis=1).first()
    if proposal is None:
        return
    review = evidence_link_proposals.render_review(export_scope.user, proposal, policy.UI)
    if not review or review[2] or review[3] or (
        values.get("proceeding_id") != proposal.proceeding_id
        or values.get("kind") != proposal.kind
        or (values.get("payload") or {}).get("link_basis") != 1
    ):
        raise applier.Skip("The original review is no longer available.")
    # A second device may have discovered the same review at a different time.
    values.pop("created_at", None)
    values.pop("created_by_id", None)
    if values.get("status") == Proposal.Status.ACCEPTED:
        basis = evidence_link_proposals._basis(proposal)
        result = values.get("created_object_id")
        # The use can follow its proposal in the same batch or on the next page.
        if values.get("created_object_type") != EvidenceUse._meta.label or not result:
            raise applier.Skip("The accepted review has no valid result.")
        if result != str(evidence_link_proposals.review_use_uuid(proposal)):
            # An existing manual use keeps its original identity.
            candidate = Proposal(id=pk, **values)
            if not evidence_link_proposals.resolve_review_result(candidate):
                raise applier.Skip("The original evidence link is unavailable.")
        if not export_scope.allowed(LinkBasis, {basis.pk}):
            raise applier.Skip("The original review is no longer available.")
        _lock_source(export_scope.user, basis)


def _lock_source(user, basis):
    """Recheck the grant under the row lock a hub acceptance takes, so a concurrent revocation waits or wins."""
    try:
        evidence_link_proposals._check_source(
            user, basis.proceeding, basis.anchor, basis.acquisition, policy.UI, lock=True,
        )
    except ProposalError as exc:
        raise applier.Skip("The original review is no longer available.") from exc


def apply_after(change):
    if change.get("table") != Proposal._meta.db_table or not legacy_link_sync.has_reference(change):
        return None
    # A new selection still needs the normal proposal-before-basis FK order.
    # A matching local selection can validate its result as soon as the use arrives.
    marker = change[legacy_link_sync.MARKER]
    if LinkBasis.objects.filter(
        match_key=marker.get("match_key"), input_digest=marker.get("input_digest"),
    ).exists():
        return EvidenceUse
    return None


def match_identity(change, model, scope, replica):
    """Translate only a selection verified against this replica's original source."""
    from caseorg_core.sync.models import SyncIdentity

    result = legacy_link_sync.match(change, model, scope)
    if not result:
        return None
    basis, mapping = result
    for remote, local in mapping.values():
        aliases.check_pair(replica, remote, local)
    fields = dict(change["fields"])
    if legacy_link_sync.has_reference(change):
        # Both replicas must use the same original UUID. Only the selection IDs translate.
        return {**change, "uuid": str(mapping[model][1]), "fields": fields}
    if model is LinkBasis:
        fields["proposal"] = str(mapping[Proposal][1])
    elif model is Proposal and fields.get("status") == Proposal.Status.ACCEPTED:
        remote, local = mapping[EvidenceUse]
        if fields.get("created_object_id") != str(remote):
            raise applier.Alarm(["created_object_id"])
        fields["created_object_id"] = str(local)
    if model in (EvidenceUse, Proposal):
        local = mapping[EvidenceUse][1]
        if SyncIdentity.objects.filter(uuid=local).exists():
            # The result can arrive on a page before its proposal update.
            existing = EvidenceUse.objects.filter(
                pk=pk_for_uuid(EvidenceUse, local), proceeding=basis.proceeding,
                proposition=basis.proposition, claim__isnull=True, acquisition=basis.acquisition,
            ).first()
            if (not existing or not same_passage(basis.anchor_id, existing.anchor_id)
                    or not visible_use_conflict(existing, scope)
                    or (basis.proposal.status == Proposal.Status.ACCEPTED
                        and evidence_link_proposals.resolve_review_result(basis.proposal) != str(existing.pk))):
                raise applier.Alarm(["created_object_id"])
            if (basis.proposal.status == Proposal.Status.PENDING and model is Proposal
                    and fields.get("status") == Proposal.Status.ACCEPTED
                    and fields["payload"].get("role") != existing.direction):
                raise applier.Alarm(["direction"])
    return {**change, "uuid": str(mapping[model][1]), "fields": fields}
