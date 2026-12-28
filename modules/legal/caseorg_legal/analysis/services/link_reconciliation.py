"""Recognize independently generated copies of the same pinned review."""

from caseorg_core.ai.models import Proposal
from caseorg_core.citations.models import Anchor
from caseorg_core.sync import applier, rows
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.arguments.evidence_link_proposals import evidence_link_uuids

from ..models import LinkBasis


def same_passage(first, second):
    if first == second:
        return True
    if not first or not second:
        return False
    # Both references have already been decoded against this copy's blocks.
    fields = ("version_id", "run_id", "rendition_id", "kind", "segments", "description",
              "page_start", "page_end", "quote", "quote_sha256", "origin")
    anchors = list(Anchor.objects.filter(pk__in=(first, second)).values(*fields))
    return len(anchors) == 2 and anchors[0] == anchors[1]


def _generated(basis):
    expected = evidence_link_uuids(uuid_for(basis.proceeding), basis.match_key, basis.input_digest)
    return (uuid_for(basis.proposal), uuid_for(basis)) == expected


def check_basis(pk, values, *, matched=False):
    """Ignore only creation provenance and equivalent anchor IDs on independent inserts."""
    basis = LinkBasis.objects.select_related("proposal", "proceeding").get(pk=pk)
    if not matched and not _generated(basis):
        return False
    differences = [key for key, value in values.items()
                   if key not in ("created_at", "actor_id", "anchor_id") and getattr(basis, key) != value]
    if not same_passage(basis.anchor_id, values.get("anchor_id")):
        differences.append("anchor")
    if differences:
        raise applier.Alarm(differences)
    return True


def reconcile_proposal(current, values, changed, *, matched=False):
    """Return the remaining differences and whether a first human review can advance."""
    if current["kind"] != Proposal.Kind.EVIDENCE_USE or not current["payload"].get("link_basis"):
        return changed, False
    basis = LinkBasis.objects.select_related("proposal", "proceeding").filter(proposal_id=current["id"]).first()
    if not basis or not (matched or _generated(basis)):
        return changed, False
    changed = [key for key in changed if key not in ("created_at", "created_by")]
    # A pending replica has no decision to send. Never downgrade a completed review.
    if values.get("status") == Proposal.Status.PENDING and current["status"] in (
        Proposal.Status.ACCEPTED, Proposal.Status.REJECTED,
    ) and values.get("proceeding_id") == current["proceeding_id"] and values.get("kind") == current["kind"]:
        return [], False
    # Independent creation is not a competing edit. Only the review fields may advance.
    review_fields = {
        "status", "reviewed_by", "reviewed_at", "review_notes", "payload", "created_summary",
        "created_object_id", "created_object_type",
    }
    advance = (
        current["status"] == Proposal.Status.PENDING
        and values.get("status") in (Proposal.Status.ACCEPTED, Proposal.Status.REJECTED)
        and set(changed) <= review_fields
    )
    return changed, advance


# ------------------------------------------------------------- separate links that may be the same link

# The matcher never merges two uses it cannot prove equivalent (for example an older link with a random ID and a
# generated one at the same passage). Each copy records such a pair as a local conflict for a person to decide.
SAME_LINK = "same_link:"
KEPT_SEPARATE = "evidence_use.kept_separate"
MERGED = "evidence_use.merged"
_PASSAGE = ("version_id", "run_id", "rendition_id", "kind", "segments", "description",
            "page_start", "page_end", "quote", "quote_sha256", "origin")
_TARGET = ("proceeding_id", "proposition_id", "claim_id", "acquisition_id", "evidence_item_id")


def pair_key(first_uuid, second_uuid):
    return sorted([str(first_uuid), str(second_uuid)])


def kept_separate(first_uuid, second_uuid):
    from caseorg_core.audit.models import AuditEvent

    return AuditEvent.objects.filter(action=KEPT_SEPARATE, detail__uses=pair_key(first_uuid, second_uuid)).exists()


def same_link_candidates(first, second):
    """Both uses are active, aim at the same target from the same copy and cite the same passage."""
    from caseorg_legal.arguments.models import EvidenceUse

    active = all(use.review_status != EvidenceUse.ReviewStatus.CONFLICT for use in (first, second))
    return (active and first.pk != second.pk
            and all(getattr(first, key) == getattr(second, key) for key in _TARGET)
            and same_passage(first.anchor_id, second.anchor_id))


class PrimedUuids(rows.UuidCache):
    """A ``UuidCache`` filled with one query per model, so encoding many rows costs no query per row."""

    def prime(self, model, pks):
        from caseorg_core.sync.models import SyncIdentity

        wanted = {str(pk) for pk in pks if pk is not None} - {
            key[1] for key in self._known if key[0] == model._meta.db_table}
        if not wanted:
            return
        found = dict(SyncIdentity.objects.filter(
            table_name=model._meta.db_table, row_pk__in=wanted, deleted_at__isnull=True,
        ).values_list("row_pk", "uuid"))
        for pk in wanted:
            self._known[(model._meta.db_table, pk)] = str(found[pk]) if pk in found else None

    def prime_rows(self, objs):
        """The rows' own UUIDs and those of every synced reference they hold."""
        if not objs:
            return
        model = type(objs[0])
        self.prime(model, [obj.pk for obj in objs])
        for field in rows.synced_fields(model):
            if field.is_relation and not rows.is_user_model(field.related_model):
                self.prime(field.related_model, [getattr(obj, field.attname) for obj in objs])


def duplicate_pairs(uuids=None):
    """(earlier, later) pairs of separate active uses that might be one link, not yet kept apart by a person.

    Runs a fixed number of queries however many uses a case has: one for uses that share a target, copy and
    source version with another use, one for the "keep both" decisions, and one per referenced model for UUIDs.
    """
    from django.db.models import Exists, OuterRef, Value
    from django.db.models.functions import Coalesce

    from caseorg_core.audit.models import AuditEvent
    from caseorg_legal.arguments.models import EvidenceUse

    uuids = uuids or PrimedUuids()
    keys = {"claim_key": Coalesce("claim_id", Value(0)), "proposition_key": Coalesce("proposition_id", Value(0))}
    active = EvidenceUse.objects.exclude(review_status=EvidenceUse.ReviewStatus.CONFLICT).annotate(**keys)
    twin = active.filter(
        proceeding_id=OuterRef("proceeding_id"), claim_key=OuterRef("claim_key"),
        proposition_key=OuterRef("proposition_key"), acquisition_id=OuterRef("acquisition_id"),
        evidence_item_id=OuterRef("evidence_item_id"), anchor__version_id=OuterRef("anchor__version_id"),
    ).exclude(pk=OuterRef("pk"))
    uses = list(active.filter(Exists(twin)).select_related("anchor", "proceeding", "author")
                .order_by("created_at", "pk"))
    if not uses:
        return []
    decided = {tuple(sorted(map(str, ids))) for ids in AuditEvent.objects.filter(action=KEPT_SEPARATE)
               .values_list("detail__uses", flat=True) if isinstance(ids, list)}
    uuids.prime_rows(uses)
    groups = {}
    for use in uses:
        passage = tuple(str(getattr(use.anchor, key)) for key in _PASSAGE)
        groups.setdefault((*(getattr(use, key) for key in _TARGET), passage), []).append(use)
    pairs = []
    for same in groups.values():
        for i, earlier in enumerate(same):
            for later in same[i + 1:]:
                ids = [uuids.get(EvidenceUse, use.pk) for use in (earlier, later)]
                if all(ids) and tuple(pair_key(*ids)) not in decided:
                    pairs.append((earlier, later))
    return pairs
