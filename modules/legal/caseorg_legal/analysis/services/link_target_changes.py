"""Queue affected target revisions when party or pleading dependencies change."""

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save

from caseorg_core.cases.models import ClaimParty, PartyGroup, PartyGroupMember, PleadingVersion, ProceedingParty
from caseorg_core.cases.parties import membership_changed
from caseorg_core.platform.document_intelligence import Feature, enabled
from caseorg_legal.register.models import ResponseMatch

from ..models import ElementProposition
from .link_jobs import queue_targets

PARTY_STATUS = (ProceedingParty.Status.NAMED, ProceedingParty.Status.ADDED_BY_AMENDMENT)
WATCH = {
    "cases.PartyIdentifier": ("party_id", "kind", "value", "verified", "is_contact"),
    "cases.ProceedingParty": ("proceeding_id", "party_id", "role", "side", "order", "status"),
    "cases.ClaimParty": ("claim_id", "relation", "party_id", "group_id"),
    "cases.PartyGroupMember": ("group_id", "party_id"),
    "cases.PleadingParagraph": ("version_id", "label", "part", "text"),
}
DELETE = (
    *(label for label in WATCH if label != "cases.ProceedingParty"),
    "cases.ClaimParagraph", "cases.Position", "analysis.PropositionPosition",
    "register.ParagraphClaimLink", "register.ParagraphFactLink", "register.ResponseMatch",
)


def _after_commit(selector, using=None):
    transaction.on_commit(lambda: queue_targets(selector), using=using, robust=True)


def _claim_selection(*, parties=None, groups=None):
    links = ClaimParty.objects.none()
    if parties is not None:
        links = ClaimParty.objects.filter(party__in=parties, party__proceeding_id=F("claim__proceeding_id"))
    if groups is not None:
        links |= ClaimParty.objects.filter(group__in=groups, group__proceeding_id=F("claim__proceeding_id"))
    return Q(claim_id__in=links.values("claim_id"))


def _party_identifier(party_id):
    parties = ProceedingParty.objects.filter(party_id=party_id, status__in=PARTY_STATUS)
    custom = PartyGroupMember.objects.filter(
        party__in=parties, party__proceeding_id=F("group__proceeding_id"),
    ).values("group_id")
    role_members = parties.filter(proceeding_id=OuterRef("proceeding_id"), role=OuterRef("role"))
    groups = PartyGroup.objects.filter(Q(pk__in=custom) | Q(kind=PartyGroup.Kind.ROLE) & Exists(role_members))
    return _claim_selection(parties=parties, groups=groups)


def _case_party(pk, case_id, role, status):
    direct = (
        Q(claim__party_links__party_id=pk) | Q(claim__positions__party_id=pk)
        | Q(proposition__positions__party_id=pk) | Q(proposition__advanced_by_id=pk)
        | Q(claim__register_response_matches__responding_party_id=pk)
        | Q(claim__register_paragraph_links__paragraph__response_matches__responding_party_id=pk)
    )
    if status in PARTY_STATUS:
        groups = PartyGroup.objects.filter(proceeding_id=case_id).filter(
            Q(kind=PartyGroup.Kind.ROLE, role=role) | Q(kind=PartyGroup.Kind.CUSTOM, members__party_id=pk)
        )
        direct |= Q(claim__party_links__group__in=groups)
    return Q(claim__proceeding_id=case_id) & direct


def _legacy_paragraph(pk, version_id):
    case_id = PleadingVersion.objects.filter(pk=version_id).values("proceeding_id")
    return Q(claim__proceeding_id__in=case_id) & _legacy_paragraph_references(pk)


def _legacy_paragraph_references(pk):
    return (
        Q(claim__paragraph_links__paragraph_id=pk) | Q(claim__positions__paragraph_id=pk)
        | Q(proposition__paragraph_id=pk) | Q(proposition__positions__paragraph_id=pk)
    )


def register_paragraph_targets(pk, case_id, legacy_id=None):
    matches = ResponseMatch.objects.filter(Q(source_paragraph_id=pk) | Q(responding_paragraph_id=pk))
    inherited = matches.filter(target_claim__isnull=True).values("source_paragraph_id")
    selector = (
        Q(claim__register_paragraph_links__paragraph_id=pk)
        | Q(claim_id__in=matches.exclude(target_claim__isnull=True).values("target_claim_id"))
        | Q(claim__register_paragraph_links__paragraph_id__in=inherited)
    )
    if legacy_id is not None:
        selector |= _legacy_paragraph_references(legacy_id)
    selector |= Q(proposition__register_paragraph_links__paragraph_id=pk)
    return Q(claim__proceeding_id=case_id) & selector


def _selector(label, pk, values):
    if label == "cases.PartyIdentifier":
        return _party_identifier(values["party_id"]) if values["verified"] and not values["is_contact"] else None
    if label == "cases.ProceedingParty":
        return _case_party(pk, values["proceeding_id"], values["role"], values["status"])
    if label == "cases.PartyGroupMember":
        return _claim_selection(groups=PartyGroup.objects.filter(pk=values["group_id"]))
    if label == "cases.PleadingParagraph":
        return _legacy_paragraph(pk, values["version_id"])
    return Q(claim_id=values["claim_id"])


def _before_save(sender, instance, raw=False, using=None, update_fields=None, **kwargs):
    instance.__dict__.pop("_link_target_before", None)
    if raw or not enabled(Feature.EVIDENCE_LINKING):
        return
    fields = WATCH[sender._meta.label]
    attnames = set(fields) | {field.removesuffix("_id") for field in fields if field.endswith("_id")}
    if update_fields is not None and not attnames.intersection(update_fields):
        return
    before = sender.objects.using(using).filter(pk=instance.pk).values(*fields).first() if instance.pk else None
    instance._link_target_before = before


def _after_save(sender, instance, raw=False, using=None, **kwargs):
    if raw or not hasattr(instance, "_link_target_before"):
        return
    before = instance._link_target_before
    del instance._link_target_before
    label = sender._meta.label
    fields = WATCH[label]
    after = sender.objects.using(using).filter(pk=instance.pk).values(*fields).first()
    if before == after or after is None:
        return
    select = [value for row in (before, after) if row is not None
              and (value := _selector(label, instance.pk, row)) is not None]
    if select:
        _after_commit(select[0] | select[1] if len(select) == 2 else select[0], using)


def _after_delete(sender, instance, using=None, origin=None, **kwargs):
    if not enabled(Feature.EVIDENCE_LINKING):
        return
    root = getattr(origin, "model", type(origin))
    if root is not sender:
        return  # A cascading erase should not schedule reconstruction of the erased records.
    label = sender._meta.label
    if label in WATCH:
        selector = _selector(label, instance.pk, {field: getattr(instance, field) for field in WATCH[label]})
    elif label in ("analysis.PropositionPosition", "register.ParagraphFactLink"):
        selector = Q(proposition_id=instance.proposition_id)
    elif label == "register.ResponseMatch":
        case_id = ProceedingParty.objects.filter(pk=instance.responding_party_id).values("proceeding_id")
        selector = Q(claim__proceeding_id__in=case_id) & (
            Q(claim_id=instance.target_claim_id) if instance.target_claim_id
            else Q(claim__register_paragraph_links__paragraph_id=instance.source_paragraph_id)
        )
    else:
        selector = Q(claim_id=instance.claim_id)
    if selector is not None:
        _after_commit(selector, using)


def _before_dependency_delete(sender, instance, using=None, origin=None, **kwargs):
    if not enabled(Feature.EVIDENCE_LINKING) or getattr(origin, "model", type(origin)) is not sender:
        return
    if sender is ProceedingParty:
        selector = _case_party(instance.pk, instance.proceeding_id, instance.role, instance.status)
    else:
        selector = register_paragraph_targets(
            instance.pk, instance.family_version.family.proceeding_id, instance.pleading_paragraph_id,
        )
    # Capture dependencies before the collector removes member rows or clears response paragraph pointers.
    claims = tuple(ElementProposition.objects.using(using).filter(
        selector, claim__proceeding__link_automation__enabled=True,
    ).values_list("claim_id", flat=True).distinct())
    if claims:
        _after_commit(Q(claim_id__in=claims), using)


def _after_bulk_membership(sender, claim_id=None, group_id=None, **kwargs):
    if not enabled(Feature.EVIDENCE_LINKING):
        return
    selector = (Q(claim_id=claim_id) if sender is ClaimParty else
                _claim_selection(groups=PartyGroup.objects.filter(pk=group_id)))
    _after_commit(selector)


def register():
    for label in WATCH:
        pre_save.connect(_before_save, sender=label, dispatch_uid=f"analysis.link_target_before.{label}")
        post_save.connect(_after_save, sender=label, dispatch_uid=f"analysis.link_target_saved.{label}")
    for label in DELETE:
        post_delete.connect(_after_delete, sender=label, dispatch_uid=f"analysis.link_target_deleted.{label}")
    for label in ("cases.ProceedingParty", "register.ParagraphAnchor"):
        pre_delete.connect(_before_dependency_delete, sender=label, dispatch_uid=f"analysis.link_deleting.{label}")
    membership_changed.connect(_after_bulk_membership, dispatch_uid="analysis.link_bulk_membership")
