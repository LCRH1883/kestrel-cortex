"""Canonical access policy: may this actor use this source, in this proceeding, for this destination?

Every read, search, AI and export path asks here (directly through `decide`, or
through documents.scope, whose querysets embed the same rules). Nothing is
cached: each call reads the current grants, assessments and restrictions, so a
changed review takes effect on the very next request.

Destinations
------------
- ``ui``             ordinary case work in the app, inside one proceeding.
- ``review``         private intake/review by the signed-in local reviewer (the
                     inbox and review panel). Sees everything, including sealed
                     and unassigned material; nothing leaves the machine.
- ``local_ai``       a model running on this machine.
- ``hosted_ai``      any model or tool outside this machine (cloud API, external MCP client).
- ``export_private`` a private copy for the user (e.g. own hearing notes).
- ``export_shared``  anything given to the court or other parties (binder, production).

Rules, in order
---------------
(a) Grant. A proceeding sees an item only through an APPROVED UseGrant on one of
    the item's acquisitions, for that proceeding. Grants attach to acquisitions,
    never to bytes, so identical bytes obtained elsewhere never widen access.
    Reason ``no_grant``.
(d) Inbox. Material imported without a proceeding has no grant, so it is
    invisible in every proceeding until the reviewer assigns it (rule (a)).
(e) Sealed. An active ``sealed`` restriction on the item or the acquisition (in
    scope for the proceeding) denies every destination, including ``ui``. Only
    the explicit ``review`` destination can see it. Reason ``sealed``.
(c) Privilege, the item's own state (current, non-superseded assessments that
    apply to the acquisition/version/proceeding; the most restrictive wins).
    Privilege is the user's own tag meaning "keep this out of court". It never
    hides anything from the user:
      - ``asserted`` / ``potential`` / ``disputed``: ``ui``, ``export_private`` and
        ``local_ai`` allowed, flagged (the UI badges it and lists it apart);
        ``export_shared`` (anything for the court or other parties) and
        ``hosted_ai`` (leaves this machine) denied.
      - ``not_assessed``, ``reviewed_no_privilege``, ``released``: no effect.
    Reason ``privilege_asserted`` / ``privilege_disputed`` / ``privilege_potential``.
    Court-facing paths (shareable binders, court exhibits) use ``privilege_block``.
    The same tag can sit on a run of messages inside a chat: see "marks on messages inside a chat" below.
    Other restrictions (not sealed) behave like ``potential``: ``ui`` flagged
    ``restricted``; hosted/shared denied; local AI denied unless the setting.
    A restriction with audience ``shared`` only blocks hosted AI and shared export.
(b) Family notice. Families are FamilyLink trees (parent_version -> child_item).
    An email and each attachment are tagged separately (owner decision,
    2026-12-06): a privileged or restricted member never blocks the others. If
    any OTHER member of the family has a holding privilege state or an active
    restriction, the acquisition only gets the informational flag
    ``family_hold`` so the user sees it before using the item; no destination
    is denied for it, and no state or ground is copied across. Membership is per acquisition: a child
    is in the family through FamilyLink.child_acquisition (when that is null the
    whole child item is treated as a member - fail closed). An independently
    acquired copy (its own acquisition and grant, no link from the held parent)
    is NOT held, even when it is the same item or has identical bytes.
Shared export additionally needs a grant whose audience is ``shareable``
(reason ``not_shareable``).

When several acquisitions of the item are granted in the proceeding, the item
is allowed if any one of them is allowed; the Decision names that acquisition,
and an export must use exactly that copy.

The privilege vocabulary records the user's own review; the software never makes
a legal determination about privilege, waiver or disclosure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.conf import settings
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, FamilyLink, UseGrant
from caseorg_core.platform.access import READ_EVIDENCE, can

from .models import PrivilegeAssessment, Restriction

UI = "ui"
REVIEW = "review"
LOCAL_AI = "local_ai"
HOSTED_AI = "hosted_ai"
EXPORT_PRIVATE = "export_private"
EXPORT_SHARED = "export_shared"
DESTINATIONS = (UI, REVIEW, LOCAL_AI, HOSTED_AI, EXPORT_PRIVATE, EXPORT_SHARED)

# Reason codes. Allowed decisions use "ok", "private_review" or the most
# significant flag; denied decisions use the deciding rule.
OK = "ok"
PRIVATE_REVIEW = "private_review"
NOT_AUTHENTICATED = "not_authenticated"
NO_PROCEEDING = "no_proceeding"
NO_GRANT = "no_grant"
SEALED = "sealed"
PRIVILEGE_ASSERTED = "privilege_asserted"
PRIVILEGE_DISPUTED = "privilege_disputed"
PRIVILEGE_POTENTIAL = "privilege_potential"
RESTRICTED = "restricted"
FAMILY_HOLD = "family_hold"
NOT_SHAREABLE = "not_shareable"

# Most significant first.
PRIORITY = [
    SEALED, PRIVILEGE_ASSERTED, PRIVILEGE_DISPUTED, PRIVILEGE_POTENTIAL, RESTRICTED, FAMILY_HOLD, NOT_SHAREABLE,
]

FLAG_LABELS = {
    SEALED: "Sealed — hidden from case work",
    PRIVILEGE_ASSERTED: "Privilege claimed (your review)",
    PRIVILEGE_DISPUTED: "Privilege disputed",
    PRIVILEGE_POTENTIAL: "Possible privilege — needs review",
    RESTRICTED: "Restricted use",
    FAMILY_HOLD: "Its email or an attachment is marked privileged or restricted",
    NOT_SHAREABLE: "Not approved for sharing",
}

_STATE_FLAG = {
    PrivilegeAssessment.State.ASSERTED: PRIVILEGE_ASSERTED,
    PrivilegeAssessment.State.DISPUTED: PRIVILEGE_DISPUTED,
    PrivilegeAssessment.State.POTENTIAL: PRIVILEGE_POTENTIAL,
}

MAX_FAMILY_DEPTH = 12


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason_code: str
    flags: tuple[str, ...] = ()
    acquisition_id: int | None = None

    def __bool__(self) -> bool:
        return self.allowed


# ---------------------------------------------------------------- querysets


def approved_grants(proceeding: Proceeding) -> QuerySet[UseGrant]:
    return UseGrant.objects.filter(proceeding=proceeding, status=UseGrant.Status.APPROVED)


def active_restrictions(proceeding: Proceeding | None = None) -> QuerySet[Restriction]:
    """Restrictions in force today; with a proceeding, those whose scope includes it."""
    today = timezone.localdate()
    qs = Restriction.objects.filter(active=True).filter(
        Q(effective_from__isnull=True) | Q(effective_from__lte=today),
        Q(effective_to__isnull=True) | Q(effective_to__gte=today),
    )
    if proceeding is not None:
        qs = qs.filter(Q(proceedings=None) | Q(proceedings=proceeding))
    return qs


def current_assessments() -> QuerySet[PrivilegeAssessment]:
    """Latest row per subject: the rows no other row supersedes."""
    return PrivilegeAssessment.objects.filter(superseded_by__isnull=True)


def not_sealed_acquisitions(proceeding: Proceeding) -> Q:
    """Filter for Acquisition querysets excluding sealed copies (rule e)."""
    sealed = active_restrictions(proceeding).filter(category=Restriction.Category.SEALED)
    return ~Exists(sealed.filter(acquisition=OuterRef("pk"))) & ~Exists(
        sealed.filter(item=OuterRef("evidence_item"))
    )


def granted_acquisitions(proceeding: Proceeding) -> QuerySet[Acquisition]:
    """Rule (a)/(d): acquisitions with an approved grant for the proceeding."""
    return Acquisition.objects.filter(Exists(approved_grants(proceeding).filter(acquisition=OuterRef("pk"))))


def _ui_candidate_acquisitions(proceeding, *, review_mode=False):
    qs = granted_acquisitions(proceeding).filter(evidence_item__trashed_at__isnull=True)
    return qs if review_mode else qs.filter(not_sealed_acquisitions(proceeding))


def ui_acquisitions(proceeding: Proceeding, *, review_mode: bool = False) -> QuerySet[Acquisition]:
    """What documents.scope exposes for ordinary case work, including exact source access for derivatives."""
    qs = _ui_candidate_acquisitions(proceeding, review_mode=review_mode)
    derived = DocumentVersion.objects.filter(requires_parent_access=True).filter(Exists(qs.filter(
        evidence_item_id=OuterRef("evidence_item_id"), blob_id=OuterRef("blob_id"),
    ))).select_related("parent")
    blocked = [
        Q(evidence_item_id=version.evidence_item_id, blob_id=version.blob_id)
        for version in derived.iterator() if _source_denial(proceeding, version, UI) is not None
    ]
    return qs.exclude(Q(*blocked, _connector=Q.OR)) if blocked else qs


# ---------------------------------------------------------------- decide


def readable_versions(actor, proceeding, versions, destination):
    """Bulk allow/deny for scoped versions. Match the same copy's grant, restrictions and assessments.

    UI and AI only. Family notices and private-use flags do not deny access here.
    Call decide() for the reasons or to check a single source again before use.
    """
    if not proceeding or not can(actor, READ_EVIDENCE, proceeding):
        return versions.none()
    if destination not in (UI, LOCAL_AI, HOSTED_AI):
        raise ValueError("Unsupported destination for bulk evidence reads")
    acquisitions = ui_acquisitions(proceeding) if destination == UI else _ui_candidate_acquisitions(proceeding)
    copies = acquisitions.filter(evidence_item_id=OuterRef("evidence_item_id"), blob_id=OuterRef("blob_id"))
    if destination == HOSTED_AI or (
        destination == LOCAL_AI and not getattr(settings, "REVIEW_POLICY_LOCAL_AI_PROTECTED", False)
    ):
        restrictions = active_restrictions(proceeding)
        if destination == LOCAL_AI:
            restrictions = restrictions.filter(audience=Restriction.Audience.ALL)
        copies = copies.exclude(Exists(restrictions.filter(
            Q(acquisition_id=OuterRef("pk")) | Q(item_id=OuterRef("evidence_item_id"))
        )))
    if destination == HOSTED_AI:
        # This subquery sits inside the acquisition query, two levels below the version.
        holds = current_assessments().filter(
            Q(acquisition__isnull=True) | Q(acquisition_id=OuterRef("pk")),
            Q(proceeding__isnull=True) | Q(proceeding=proceeding),
            Q(version__isnull=True) | Q(version_id=OuterRef(OuterRef("pk"))),
            item_id=OuterRef("evidence_item_id"), state__in=PrivilegeAssessment.HOLDING,
        )
        copies = copies.exclude(Exists(holds))
    visible = versions.filter(Exists(copies))
    if destination == UI:
        return visible
    # Normal versions stay on the bulk query. A derived version needs its
    # exact source chain checked against the same destination.
    blocked = [
        v.pk for v in visible.filter(requires_parent_access=True).select_related("parent").iterator()
        if _source_denial(proceeding, v, destination) is not None
    ]
    return visible.exclude(pk__in=blocked)


def decide(
    actor,
    proceeding: Proceeding | None,
    *,
    item: EvidenceItem | None = None,
    version: DocumentVersion | None = None,
    acquisition: Acquisition | None = None,
    destination: str = UI,
    # Accepted for older callers only. Historical waivers never authorize access.
    override_item_ids: set[int] | frozenset[int] | None = None,
    override_version_ids: set[int] | frozenset[int] | None = None,
) -> Decision:
    if destination not in DESTINATIONS:
        raise ValueError(f"Unknown destination {destination!r}")
    if not can(actor, READ_EVIDENCE, proceeding):
        return Decision(False, NOT_AUTHENTICATED)
    return _decide(
        proceeding,
        item=item,
        version=version,
        acquisition=acquisition,
        destination=destination,
    )


def _decide(
    proceeding,
    *,
    item=None,
    version=None,
    acquisition=None,
    destination=UI,
    check_sources=True,
) -> Decision:
    candidates = _candidates(item, version, acquisition)

    if destination == REVIEW:
        flags: set[str] = set()
        for acq in candidates:
            flags |= set(_evaluate(acq, proceeding, version).flags)
        return Decision(True, PRIVATE_REVIEW, _ordered(flags))

    if proceeding is None:
        return Decision(False, NO_PROCEEDING)
    granted = [a for a in candidates if _granted(a, proceeding)]
    if not granted:
        return Decision(False, NO_GRANT)

    # Derivatives retain the source's current restrictions and require an
    # independently approved grant for their own bytes.
    if version is not None:
        inherited = _source_denial(proceeding, version, destination) if check_sources else None
        if inherited is not None:
            return inherited
        source_by_blob = {}
    else:
        source_by_blob = {
            (v.evidence_item_id, v.blob_id): v
            for v in DocumentVersion.objects.filter(
                evidence_item_id=granted[0].evidence_item_id,
                blob_id__in=[a.blob_id for a in granted],
                requires_parent_access=True,
            ).select_related("parent")
        }
    results = []
    for candidate in granted:
        derivative = source_by_blob.get((candidate.evidence_item_id, candidate.blob_id))
        inherited = _source_denial(proceeding, derivative, destination) if derivative else None
        decision = _apply(_evaluate(candidate, proceeding, version), destination) if inherited is None else inherited
        results.append(decision)
    allowed = [d for d in results if d.allowed]
    if allowed:
        return min(allowed, key=lambda d: (len(d.flags), d.acquisition_id or 0))
    return min(results, key=lambda d: PRIORITY.index(d.reason_code) if d.reason_code in PRIORITY else 99)


def _source_denial(proceeding, version, destination):
    while version.requires_parent_access:
        parent = version.parent
        if parent is None or parent.evidence_item_id != version.evidence_item_id or parent.number >= version.number:
            return Decision(False, NO_GRANT)
        decision = _decide(proceeding, version=parent, destination=destination, check_sources=False)
        if not decision.allowed:
            return Decision(False, decision.reason_code, decision.flags)
        version = parent
    return None


def _candidates(item, version, acquisition) -> list[Acquisition]:
    # An item in the Trash is used nowhere: nothing may read it until it is restored.
    return [a for a in _all_candidates(item, version, acquisition) if a.evidence_item.trashed_at is None]


def _all_candidates(item, version, acquisition) -> list[Acquisition]:
    if acquisition is not None:
        if item is not None and acquisition.evidence_item_id != item.id:
            return []
        if version is not None and (
            acquisition.evidence_item_id != version.evidence_item_id or acquisition.blob_id != version.blob_id
        ):
            return []
        return [acquisition]
    if version is not None:
        if item is not None and version.evidence_item_id != item.id:
            return []
        return list(Acquisition.objects.select_related("evidence_item").filter(evidence_item_id=version.evidence_item_id, blob_id=version.blob_id))
    if item is None:
        raise ValueError("decide() needs an item, version or acquisition")
    return list(Acquisition.objects.select_related("evidence_item").filter(evidence_item=item))


def _granted(acq: Acquisition, proceeding: Proceeding) -> bool:
    return approved_grants(proceeding).filter(acquisition=acq).exists()


@dataclass
class _State:
    acquisition: Acquisition
    flags: tuple[str, ...]
    sealed: bool = False
    privilege: str | None = None  # flag code of the most restrictive holding state
    restricted_all: bool = False  # restriction affecting every non-UI destination
    restricted_shared: bool = False  # restriction affecting hosted AI / shared export only
    family_hold: bool = False
    shareable: bool = False
    details: dict = field(default_factory=dict)


def _evaluate(acq: Acquisition, proceeding: Proceeding | None, version: DocumentVersion | None = None) -> _State:
    """Everything that applies to one acquisition, read fresh from the database."""
    restrictions = list(
        active_restrictions(proceeding).filter(Q(item_id=acq.evidence_item_id) | Q(acquisition=acq)).distinct()
    )
    sealed = any(r.category == Restriction.Category.SEALED for r in restrictions)
    restricted_all = any(
        r.category != Restriction.Category.SEALED and r.audience == Restriction.Audience.ALL for r in restrictions
    )
    restricted_shared = any(r.category != Restriction.Category.SEALED for r in restrictions)

    privilege = _privilege_flag(
        _applicable_assessments(acq.evidence_item_id, [acq.id], proceeding, version, acq.blob_id)
    )
    family_hold = _family_held(acq, proceeding)
    shareable = proceeding is not None and approved_grants(proceeding).filter(
        acquisition=acq, audience=UseGrant.Audience.SHAREABLE
    ).exists()

    flags = set()
    if sealed:
        flags.add(SEALED)
    if privilege:
        flags.add(privilege)
    if restricted_shared:
        flags.add(RESTRICTED)
    if family_hold:
        flags.add(FAMILY_HOLD)
    return _State(
        acquisition=acq,
        flags=_ordered(flags),
        sealed=sealed,
        privilege=privilege,
        restricted_all=restricted_all,
        restricted_shared=restricted_shared,
        family_hold=family_hold,
        shareable=shareable,
    )


def _apply(state: _State, destination: str) -> Decision:
    acq_id = state.acquisition.id
    flags = state.flags

    def deny(reason):
        return Decision(False, reason, flags, acq_id)

    def allow():
        return Decision(True, flags[0] if flags else OK, flags, acq_id)

    if state.sealed:
        return deny(SEALED)

    if destination == UI:
        return allow()

    # Privilege is the user's own "not for court" tag: it never limits the user's
    # own work (UI, private export, local AI). A family notice never denies.
    if destination == EXPORT_PRIVATE:
        return allow()

    if destination == LOCAL_AI:
        if getattr(settings, "REVIEW_POLICY_LOCAL_AI_PROTECTED", False):
            return allow()
        if state.restricted_all:
            return deny(RESTRICTED)
        return allow()

    # HOSTED_AI and EXPORT_SHARED: fail closed on anything protected.
    if state.privilege:
        return deny(state.privilege)
    if state.restricted_shared:
        return deny(RESTRICTED)
    if destination == EXPORT_SHARED and not state.shareable:
        return deny(NOT_SHAREABLE)
    return allow()


def _ordered(flags) -> tuple[str, ...]:
    return tuple(sorted(flags, key=lambda f: PRIORITY.index(f) if f in PRIORITY else 99))


# ---------------------------------------------------------------- privilege


def _applicable_assessments(item_id, acquisition_ids, proceeding, version, blob_id=None) -> QuerySet:
    qs = current_assessments().filter(item_id=item_id)
    qs = qs.filter(Q(acquisition__isnull=True) | Q(acquisition_id__in=acquisition_ids))
    qs = qs.filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding)) if proceeding else qs
    if version is not None:
        qs = qs.filter(Q(version__isnull=True) | Q(version=version))
    elif blob_id is not None:
        # Item-level question about one copy: version-scoped rows apply to that copy's bytes.
        qs = qs.filter(Q(version__isnull=True) | Q(version__blob_id=blob_id))
    return qs


def _privilege_flag(assessments: QuerySet) -> str | None:
    states = set(assessments.filter(state__in=PrivilegeAssessment.HOLDING).values_list("state", flat=True))
    for state in (PrivilegeAssessment.State.ASSERTED, PrivilegeAssessment.State.DISPUTED, PrivilegeAssessment.State.POTENTIAL):
        if state in states:
            return _STATE_FLAG[state]
    return None


# ---------------------------------------------------------------- families


@dataclass
class Family:
    items: set[int]
    acquisitions: set[int]
    links: set[int]


def _occurrence_links(acq_ids: set[int], item_ids: set[int]) -> QuerySet[FamilyLink]:
    """Links where one of these acquisitions (or, for links without a recorded
    child acquisition, one of these items) is the child occurrence."""
    return FamilyLink.objects.filter(
        Q(child_acquisition_id__in=acq_ids) | Q(child_acquisition__isnull=True, child_item_id__in=item_ids)
    ).select_related("parent_version")


def family_of(acq: Acquisition) -> Family:
    """The family tree this acquisition belongs to: up to its root container(s), then
    every descendant. Independent copies of a child are not reached from the parent."""
    items = {acq.evidence_item_id}
    acqs = {acq.id}
    links: set[int] = set()
    container_versions: set[int] = set(
        DocumentVersion.objects.filter(evidence_item_id=acq.evidence_item_id, blob_id=acq.blob_id)
        .filter(family_children__isnull=False)
        .values_list("id", flat=True)
    )

    # Upwards: which containers carried this copy (and, recursively, carried them)?
    frontier_acqs, frontier_items = {acq.id}, {acq.evidence_item_id}
    for _ in range(MAX_FAMILY_DEPTH):
        new_acqs, new_items = set(), set()
        for link in _occurrence_links(frontier_acqs, frontier_items):
            if link.id in links:
                continue
            links.add(link.id)
            pv = link.parent_version
            container_versions.add(pv.id)
            items.add(pv.evidence_item_id)
            new_items.add(pv.evidence_item_id)
            for pa in Acquisition.objects.filter(
                evidence_item_id=pv.evidence_item_id, blob_id=pv.blob_id
            ).values_list("id", flat=True):
                if pa not in acqs:
                    acqs.add(pa)
                    new_acqs.add(pa)
        if not new_items:
            break
        frontier_acqs, frontier_items = new_acqs, new_items

    # Downwards from every container on the path (siblings included).
    seen_versions: set[int] = set()
    frontier_versions = set(container_versions)
    for _ in range(MAX_FAMILY_DEPTH):
        frontier_versions -= seen_versions
        if not frontier_versions:
            break
        seen_versions |= frontier_versions
        next_versions = set()
        for link in FamilyLink.objects.filter(parent_version_id__in=frontier_versions):
            links.add(link.id)
            items.add(link.child_item_id)
            if link.child_acquisition_id:
                # Only the copy that came out of this container; independent copies stay outside.
                acqs.add(link.child_acquisition_id)
            else:
                acqs |= set(
                    Acquisition.objects.filter(evidence_item_id=link.child_item_id).values_list("id", flat=True)
                )
            if link.child_version_id:
                next_versions.add(link.child_version_id)
        frontier_versions = next_versions
    return Family(items=items, acquisitions=acqs, links=links)


def _family_held(acq: Acquisition, proceeding: Proceeding | None) -> bool:
    family = family_of(acq)
    if not family.links:
        return False
    others = family.items - {acq.evidence_item_id}
    other_acqs = family.acquisitions - {acq.id}
    # Privilege state of any other member (its own rows; acquisition-scoped rows only
    # count when that acquisition is part of this family).
    holding = current_assessments().filter(state__in=PrivilegeAssessment.HOLDING, item_id__in=others).filter(
        Q(acquisition__isnull=True) | Q(acquisition_id__in=other_acqs)
    )
    if proceeding is not None:
        holding = holding.filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding))
    if holding.exists():
        return True
    # Same item reached through another occurrence (e.g. a copy of the parent elsewhere
    # in the tree) only counts through acquisition-scoped rows.
    if current_assessments().filter(
        state__in=PrivilegeAssessment.HOLDING, acquisition_id__in=other_acqs
    ).exists():
        return True
    restricted = active_restrictions(proceeding).filter(
        Q(item_id__in=others) | Q(acquisition_id__in=other_acqs)
    )
    return restricted.exists()


def family_members(item: EvidenceItem) -> dict:
    """Parents and children of an item, for the private review panel."""
    parents = (
        FamilyLink.objects.filter(child_item=item)
        .select_related("parent_version__evidence_item")
        .order_by("id")
    )
    children = (
        FamilyLink.objects.filter(parent_version__evidence_item=item).select_related("child_item").order_by("id")
    )
    return {
        "parents": [
            {
                "label": link.parent_version.evidence_item.label,
                "title": link.parent_version.evidence_item.title,
                "role": link.role,
                "filename": link.filename,
                "child_acquisition_id": link.child_acquisition_id,
            }
            for link in parents
        ],
        "children": [
            {
                "label": link.child_item.label,
                "title": link.child_item.title,
                "role": link.role,
                "filename": link.filename,
                "child_acquisition_id": link.child_acquisition_id,
            }
            for link in children
        ],
    }


# ---------------------------------------------------------------- helpers for callers


PRIVILEGE_FLAGS = (PRIVILEGE_ASSERTED, PRIVILEGE_DISPUTED, PRIVILEGE_POTENTIAL)


def privilege_block(proceeding: Proceeding, *, item: EvidenceItem | None = None,
                    version: DocumentVersion | None = None) -> str | None:
    """The item's own privilege flag in this proceeding, or None. Court-facing
    paths (shareable binders, court exhibits) refuse an item that has one."""
    decision = _decide(proceeding, item=item, version=version, destination=UI)
    return next((f for f in PRIVILEGE_FLAGS if f in decision.flags), None)


def shared_use_block(proceeding: Proceeding, *, item: EvidenceItem | None = None,
                     version: DocumentVersion | None = None) -> str | None:
    """Why something made from this item can't be handed on from this proceeding right now, or None: its privilege
    flag, ``restricted``, ``sealed``, or ``no_grant`` when the proceeding has no approved use of it (any more).
    "Not approved for sharing" is not a reason here: that is about handing over the item itself."""
    flag = privilege_block(proceeding, item=item, version=version)
    if flag is not None:
        return flag
    decision = _decide(proceeding, item=item, version=version, destination=EXPORT_SHARED)
    return None if decision.allowed or decision.reason_code == NOT_SHAREABLE else decision.reason_code



def flags_for(proceeding: Proceeding | None, item: EvidenceItem) -> list[dict]:
    """Badges for an item in a proceeding (or in private review when proceeding is None)."""
    if proceeding is None:
        decision = _decide(None, item=item, destination=REVIEW)
    else:
        decision = _decide(proceeding, item=item, destination=UI)
        if not decision.allowed and decision.reason_code != SEALED:
            return []
        if decision.reason_code == SEALED:
            decision = Decision(False, SEALED, (SEALED,))
    return [{"code": f, "label": FLAG_LABELS.get(f, f)} for f in decision.flags]


def private_review_flags(items: list[EvidenceItem]) -> dict[int, list[dict]]:
    return flags_for_items(None, items)


def flags_for_items(proceeding: Proceeding | None, items: list[EvidenceItem]) -> dict[int, list[dict]]:
    """Find possible protections in bulk, then apply the exact policy to each affected item.

    These are badges only. The caller must separately check access to the item and version.
    """
    wanted = {item.pk: item for item in items}
    if not wanted:
        return {}
    holding = current_assessments().filter(state__in=PrivilegeAssessment.HOLDING).order_by()
    restrictions = active_restrictions().order_by()
    affected = {
        pk for rows in (holding, restrictions)
        for targets in rows.values_list("item_id", "acquisition__evidence_item_id")
        for pk in targets if pk is not None
    }
    frontier = affected.copy()
    # Taking every link endpoint as reachable can overcount candidate flags. The exact policy below still applies
    # the acquisition-scoped rules. Its family traversal goes up and then back down.
    endpoints = ("parent_version__evidence_item_id", "child_item_id", "child_acquisition__evidence_item_id",
                 "child_version__evidence_item_id")
    for _ in range(2 * MAX_FAMILY_DEPTH):
        if not frontier or wanted.keys() <= affected:
            break
        linked = FamilyLink.objects.filter(
            Q(parent_version__evidence_item_id__in=frontier) | Q(child_item_id__in=frontier)
            | Q(child_acquisition__evidence_item_id__in=frontier) | Q(child_version__evidence_item_id__in=frontier)
        ).order_by().values_list(*endpoints)
        frontier = {pk for targets in linked for pk in targets if pk is not None} - affected
        affected.update(frontier)
    return {pk: flags_for(proceeding, wanted[pk]) for pk in wanted.keys() & affected}


def permitted_items(proceeding: Proceeding, destination: str, items: QuerySet | None = None) -> QuerySet[EvidenceItem]:
    """Items usable for a destination (e.g. hosted_ai) in a proceeding. Evaluated now."""
    qs = items if items is not None else EvidenceItem.objects.all()
    qs = qs.filter(Exists(ui_acquisitions(proceeding).filter(evidence_item=OuterRef("pk"))))
    ok = [i.pk for i in qs if _decide(proceeding, item=i, destination=destination).allowed]
    return EvidenceItem.objects.filter(pk__in=ok)


# ---------------------------------------------------------------- marks on messages inside a chat

# A chat can carry the same "not for court" tag on some of its messages only (chats.ChatPrivilegeMark). Like the
# item's tag it never limits the user's own work: ``ui``, ``export_private`` and ``local_ai`` are unaffected. For
# ``hosted_ai`` and ``export_shared`` the marked messages (and the files they sent, until one is added as evidence
# of its own) are left out, or the whole request is refused with the list of them; the rest of the chat passes.
MESSAGE_MARKED = "message_marked"
FLAG_LABELS[MESSAGE_MARKED] = "Messages marked not for court"
MARKS_APPLY = (HOSTED_AI, EXPORT_SHARED)


def marked_messages(source, *, run_id: int | None = None, seqs=None) -> list[int]:
    """Numbers of the messages of a chat (``chats.ChatSource``) that carry a mark in force, in the reading
    ``run_id`` (default: the current one); with ``seqs``, only those among them."""
    from caseorg_core.chats.services import marks

    found = marks.marked_seqs(source, run_id or source.current_run_id)
    return sorted(found if seqs is None else found & set(seqs))


def skipped_for(source, destination: str, run_id: int | None = None) -> set[int]:
    """The messages a sender to ``destination`` must leave out. Empty for the user's own work and a local AI."""
    if destination not in MARKS_APPLY:
        return set()
    return set(marked_messages(source, run_id=run_id))


def _chat_of(version_id: int):
    from caseorg_core.chats.models import ChatSource

    return ChatSource.objects.filter(version_id=version_id).first()


def marked_in_anchor(anchor) -> list[int]:
    """Marked messages a passage cites; empty for a passage that is not over chat messages."""
    from caseorg_core.chats.models import ChatMessage

    if anchor is None or anchor.run_id is None:
        return []
    block_keys = [s["block_key"] for s in anchor.segments or [] if s.get("block_key")]
    seqs = list(ChatMessage.objects.filter(
        run_id=anchor.run_id, block__run_id=anchor.run_id, block__block_key__in=block_keys,
    ).values_list("seq", flat=True))
    if not seqs:
        return []
    source = _chat_of(anchor.version_id)
    # The whole run from the first to the last cited message: a photo between two texts is part of it.
    return [] if source is None else marked_messages(source, run_id=anchor.run_id,
                                                     seqs=range(min(seqs), max(seqs) + 1))


def anchor_blocked(anchor, destination: str) -> bool:
    return destination in MARKS_APPLY and bool(marked_in_anchor(anchor))


def marked_in_excerpt(excerpt) -> list[dict]:
    """Per chat of an excerpt (``chats.ChatExcerpt``) with marked messages in it: its label, version and reading,
    and their numbers. Empty when the excerpt holds none."""
    out = []
    for part in excerpt.parts.select_related("source__version__evidence_item", "anchor__run"):
        run = part.anchor.run
        seqs = marked_messages(part.source, run_id=run.id, seqs=range(part.from_seq, part.to_seq + 1))
        if seqs:
            version = part.source.version
            out.append({"label": version.evidence_item.label, "version": version.number,
                        "generation": run.generation, "seqs": seqs})
    return out


def blocked_blocks(version: DocumentVersion, run, destination: str) -> set[int]:
    """Ids of the text blocks of ``run`` that are marked messages and so are not read out to ``destination``."""
    from caseorg_core.chats.models import ChatMessage

    if destination not in MARKS_APPLY or run is None or version.kind != DocumentVersion.Kind.CHAT:
        return set()
    source = _chat_of(version.id)
    seqs = marked_messages(source, run_id=run.id) if source is not None else []
    return set(ChatMessage.objects.filter(run=run, seq__in=seqs).values_list("block_id", flat=True)) if seqs else set()
