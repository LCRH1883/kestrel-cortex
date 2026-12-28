"""Which version of a pleading is in force now, and in what order its versions took effect.

``is_current`` is the user's own mark and is followed, with two exceptions where the marked version has no wording of
its own to follow: a stamped, filed, redacted or rescanned copy stands for the version it copies, and an amendment the
registry returned never took effect, so the version before it is still in force. A supplement never replaces the version
it adds to, and nothing is in force once the document was withdrawn, struck out or replaced (see ``endings``).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from django.db.models import Exists, OuterRef, Q

from .endings import ENDS, ending, is_addition, version_date
from .models import DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ProceduralEvent
from .services import _COPY_VERSION_ROLES, _NON_OPERATIVE_VERSION_STATUSES

Branch, Role, Status = DocumentFamily.Branch, DocumentFamilyVersion.Role, DocumentFamilyVersion.Status

# The branch a document's own type puts it in, when it can only belong to one.
BRANCH_BY_TYPE = {
    "counterclaim": Branch.COUNTERCLAIM, "response_counterclaim": Branch.COUNTERCLAIM,
    "third_party_notice": Branch.THIRD_PARTY, "response_third_party": Branch.THIRD_PARTY,
    "petition": Branch.PETITION, "response_petition": Branch.PETITION,
}


def branch_for(type_code: str, related: DocumentFamily | None = None) -> str:
    """The branch to file a new document under when nobody chose one."""
    return BRANCH_BY_TYPE.get(type_code) or (related.branch if related is not None else Branch.MAIN)


def is_copy(version: DocumentFamilyVersion) -> bool:
    return version.role in _COPY_VERSION_ROLES


def took_effect(version: DocumentFamilyVersion) -> bool:
    return (version.status not in _NON_OPERATIVE_VERSION_STATUSES and not is_copy(version)
            and version.role not in (Role.PROPOSED, Role.DRAFT_LETTER))


def replaces(version: DocumentFamilyVersion) -> bool:
    """Whether a version took the place of the one before it, instead of adding to it."""
    return took_effect(version) and not is_addition(version)


def _before(version, versions) -> DocumentFamilyVersion | None:
    """The version in force before this one: its recorded predecessors first, else the nearest lower number."""
    by_id, seen = {v.id: v for v in versions}, set()
    step = by_id.get(version.predecessor_id)
    while step is not None and step.id not in seen:
        if replaces(step):
            return step
        seen.add(step.id)
        step = by_id.get(step.predecessor_id)
    earlier = [v for v in versions if v.version_number < version.version_number and replaces(v)]
    return max(earlier, key=lambda v: v.version_number, default=None)


def text_version(version, versions, with_text: set[int]) -> DocumentFamilyVersion:
    """The version whose wording this one carries: itself, unless it is a copy with no paragraphs of its own."""
    if is_copy(version) and version.id not in with_text:
        return _before(version, versions) or version
    return version


@dataclass(frozen=True)
class InForce:
    """What is in force of one document now. ``last`` stays known after the document has ended."""

    last: DocumentFamilyVersion | None = None
    ended: ProceduralEvent | None = None
    added: tuple[DocumentFamilyVersion, ...] = ()  # supplements read together with it

    @property
    def operative(self) -> DocumentFamilyVersion | None:
        return None if self.ended else self.last


def _marked(versions, with_text: set[int]) -> DocumentFamilyVersion | None:
    """The version the user's own mark leads to, before looking at whether the document has ended."""
    current = next((v for v in versions if v.is_current), None)
    if current is None or current.role in (Role.PROPOSED, Role.DRAFT_LETTER):
        return None
    if current.status == Status.ACTIVE:
        if is_addition(current):
            return _before(current, versions) or current
        return text_version(current, versions, with_text)
    if current.status == Status.RETURNED:
        return _before(current, versions)
    return None


def additions(base, versions, events, day=None) -> tuple[DocumentFamilyVersion, ...]:
    """The supplements in force together with ``base``, on a day or now."""
    if base is None:
        return ()
    return tuple(v for v in versions if is_addition(v) and v.id != base.id and took_effect(v)
                 and _before(v, versions) == base and not ending(v, versions, events, day)
                 and (day is None or ((dated := version_date(v)) is not None and dated <= day)))


def in_force(versions, with_text: set[int], events) -> InForce:
    """What is in force now among all versions of one document. ``events`` are the document's own court events."""
    last = _marked(versions, with_text)
    ended = ending(last, versions, events)
    if ended is None and last is not None:
        return InForce(last, None, additions(last, versions, events))
    if last is None:
        # A version marked withdrawn, with the event that says when: the document ended.
        current = next((v for v in versions if v.is_current and v.status == Status.WITHDRAWN), None)
        ended = ending(current, versions, events)
        return InForce(current if ended else None, ended)
    return InForce(last, ended)


def _events_of(family_ids) -> dict[int, list[ProceduralEvent]]:
    out = defaultdict(list)
    for event in ProceduralEvent.objects.filter(family_id__in=set(family_ids)).select_related("replaced_by"):
        out[event.family_id].append(event)
    return out


def standing_in(proceeding) -> tuple[set[int], set[int]]:
    """(current versions to pass over, versions in force instead of or beside them). Nearly always both empty."""
    unmapped_copy = Q(status=Status.ACTIVE, role__in=_COPY_VERSION_ROLES) & ~Exists(
        ParagraphAnchor.objects.filter(family_version_id=OuterRef("pk")))
    over = Exists(ProceduralEvent.objects.filter(family_id=OuterRef("family_id"), event_kind__in=ENDS))
    odd = set(DocumentFamilyVersion.objects.filter(
        (Q(is_current=True) & (Q(status=Status.RETURNED) | unmapped_copy | over))
        | Q(role=Role.SUPPLEMENT, version_number__gt=1), family__proceeding=proceeding,
    ).order_by().values_list("family_id", flat=True))
    if not odd:
        return set(), set()
    passed, instead = set(), set()
    for versions, state in _states(odd):
        marked = {v.id for v in versions if v.is_current}
        found = state.operative
        if found is None:
            passed |= marked if state.ended else set()
            continue
        if found.id not in marked:
            passed |= marked
            instead.add(found.id)
        instead |= {v.id for v in state.added}
    return passed, instead


def _states(family_ids):
    families: dict[int, list] = {}
    for version in DocumentFamilyVersion.objects.filter(family_id__in=set(family_ids)).select_related(
            "family").prefetch_related("events").order_by("version_number", "id"):
        families.setdefault(version.family_id, []).append(version)
    with_text = set(ParagraphAnchor.objects.filter(family_version__family_id__in=families)
                    .values_list("family_version_id", flat=True))
    events = _events_of(families)
    return [(versions, in_force(versions, with_text, events[pk])) for pk, versions in families.items()]


def in_order(versions, ended=None) -> list[DocumentFamilyVersion]:
    """Versions that replaced one another, oldest first: by date, with an undated one after the version numbered before it.

    ``ended``: the last version of a document that is over, which may itself be marked withdrawn.
    """
    real = [v for v in versions if replaces(v) or v == ended]
    out = sorted((v for v in real if version_date(v)), key=lambda v: (version_date(v), v.version_number))
    for version in sorted((v for v in real if not version_date(v)), key=lambda v: v.version_number):
        lower = [i for i, v in enumerate(out) if v.version_number < version.version_number]
        out.insert(lower[-1] + 1 if lower else 0, version)
    return out


def in_force_by_family(family_ids) -> dict[int, InForce]:
    """{document id: what is in force of it now}, whether or not this case may open those versions' files."""
    return {versions[0].family_id: state for versions, state in _states(family_ids)}


STANDING_LABELS = {
    "in_force": "In force now", "added": "Adds to the version in force", "ended": "No longer in force",
    "replaced": "Replaced by a newer version", "copy": "Copy of another version",
    "returned": "Returned by the registry, never took effect", "withdrawn": "Withdrawn",
    "proposed": "Not filed, not in force", "not_marked": "Not marked as the current version",
    "added_before": "Added to an earlier version",
}


def standing(version: DocumentFamilyVersion, state: InForce) -> str:
    """How a version stands against what is in force, as a key of ``STANDING_LABELS``."""
    last = state.last
    if last is not None and version.id == last.id:
        return "ended" if state.ended else "in_force"
    if any(version.id == v.id for v in state.added):
        return "added"
    if version.status == Status.RETURNED:
        return "returned"
    if version.status == Status.WITHDRAWN:
        return "withdrawn"
    if version.status in (Status.DRAFT, Status.PROPOSED) or version.role in (Role.PROPOSED, Role.DRAFT_LETTER):
        return "proposed"
    if is_copy(version):
        return "copy"
    if last is None:
        return "not_marked"
    if is_addition(version):
        return "added_before"
    mine, theirs = version_date(version), version_date(last)
    later = mine > theirs if mine and theirs and mine != theirs else version.version_number > last.version_number
    return "not_marked" if later else "replaced"
