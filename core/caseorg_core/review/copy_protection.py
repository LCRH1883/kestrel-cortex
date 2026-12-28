"""A copy made inside a case keeps up with the privilege tag and restrictions of its original.

``documents.safeguards`` gives a new copy the protection its original has that day. This module does the rest:

- protection added to the original later is added to its copies too (called by ``services.record_assessment`` and
  ``restrictions.create_restriction``). Protection is only ever added: lifting it stays a decision on each copy;
- ``gaps`` finds copies left without it (made before this existed, or on another computer before a sync), for a person
  to protect or to leave as they are.

Copies sent to another case are that case's own (``origin_*``, not ``copied_from``) and are not touched.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem

from . import policy
from .models import PrivilegeAssessment, Restriction

HOLDING = PrivilegeAssessment.HOLDING
LEFT = "Left as it is when its original was restricted"


def copies_of(item: EvidenceItem):
    return EvidenceItem.objects.filter(copied_from=item).order_by("id")


def _covers(mine: Restriction, theirs: Restriction) -> bool:
    """``mine`` keeps out at least what ``theirs`` keeps out, whatever the cases (the caller compares those)."""
    return (mine.category == theirs.category and mine.audience in (Restriction.Audience.ALL, theirs.audience)
            and (mine.effective_to is None or (theirs.effective_to is not None and mine.effective_to >= theirs.effective_to))
            and (mine.effective_from is None
                 or (theirs.effective_from is not None and mine.effective_from <= theirs.effective_from)))


def _same_copy(assessment: PrivilegeAssessment, copy: EvidenceItem) -> bool:
    """An assessment of one version is about the copies of that version only."""
    return not assessment.version_id or copy.copied_from_version in (None, assessment.version.number)


# ---------------------------------------------------------------- when the original is protected


def pass_on_assessment(assessment: PrivilegeAssessment) -> list[str]:
    """Tag the copies too, when the original goes from not privileged to privileged. Labels of the copies tagged."""
    from .services import record_assessment

    before = assessment.supersedes
    if assessment.state not in HOLDING or (before is not None and before.state in HOLDING):
        return []  # rewording a tag that was already there says nothing new about the copies
    done = []
    for copy in copies_of(assessment.item):
        case = assessment.proceeding
        if not _same_copy(assessment, copy) or (case is not None and not _in_case(copy, case)):
            continue
        held = policy.current_assessments().filter(item=copy, state__in=HOLDING, version=None, acquisition=None)
        if held.filter(Q(proceeding=None) | Q(proceeding=case) if case else Q(proceeding=None)).exists():
            continue
        made = _copy_assessment(assessment, copy, case, assessment.reviewer, record_assessment)
        done += [copy.label, *made.passed_to]
    return done


def _copy_assessment(a, copy, case, user, record):
    return record(item=copy, user=user, state=a.state, grounds=list(a.grounds or []), other_ground=a.other_ground,
                  private_rationale=a.private_rationale, approved_public_description=a.approved_public_description,
                  proceeding=case)


def pass_on_restriction(restriction: Restriction, cases: list[Proceeding], user) -> list[str]:
    """Restrict the copies too. Labels of the copies restricted."""
    item = restriction.item or restriction.acquisition.evidence_item
    done = []
    for copy in copies_of(item):
        here = [case for case in cases if _in_case(copy, case)]
        if cases and not here:
            continue
        wanted = {case.pk for case in here}
        covered: set[int] = set()
        for r in _on(copy).filter(active=True).prefetch_related("proceedings"):
            if _covers(r, restriction):
                scoped = {p.pk for p in r.proceedings.all()}
                if not scoped:
                    break
                covered |= scoped
        else:
            if not (wanted and wanted <= covered):
                done += [copy.label, *_copy_restriction(restriction, copy, here, user).passed_to]
    return done


def _copy_restriction(r: Restriction, copy: EvidenceItem, cases, user, **options) -> Restriction:
    from .restrictions import create_restriction

    return create_restriction(
        item=copy, category=r.category, proceedings=cases, audience=r.audience, basis=r.basis, other_text=r.other_text,
        effective_from=r.effective_from, effective_to=r.effective_to, user=user, **options)


def _in_case(item: EvidenceItem, case: Proceeding) -> bool:
    """Filed in the case or allowed there, also while it is sealed or in the Trash."""
    return item.proceeding_id == case.pk or item.acquisitions.filter(grants__proceeding=case).exists()


def _on(item: EvidenceItem):
    return Restriction.objects.filter(Q(item=item) | Q(acquisition__evidence_item=item)).distinct()


def still_restricted(restriction: Restriction) -> list[str]:
    """Copies that keep a restriction just lifted from their original: lifting never travels by itself."""
    item = restriction.item or restriction.acquisition.evidence_item
    return [copy.label for copy in copies_of(item) if _on(copy).filter(active=True, category=restriction.category).exists()]


def still_privileged(assessment: PrivilegeAssessment) -> list[str]:
    if assessment.state in HOLDING:
        return []
    held = policy.current_assessments().filter(state__in=HOLDING, item__copied_from=assessment.item)
    return sorted(set(held.values_list("item__label", flat=True)))


# ---------------------------------------------------------------- copies left behind


@dataclass
class Gap:
    copy: EvidenceItem
    original: EvidenceItem
    assessments: list[PrivilegeAssessment] = field(default_factory=list)
    restrictions: list[Restriction] = field(default_factory=list)


def gaps(case: Proceeding) -> list[Gap]:
    """Copies in this case without a tag or restriction their original has here, that nobody has decided about.
    A handful of queries, however many files the case has."""
    copies = list(scope.visible_items(case, review_mode=True).filter(copied_from__isnull=False)
                  .select_related("copied_from").order_by("label"))
    if not copies:
        return []
    ids = {c.pk for c in copies} | {c.copied_from_id for c in copies}
    held, seen = defaultdict(list), defaultdict(list)
    for a in policy.current_assessments().filter(Q(proceeding=None) | Q(proceeding=case), item_id__in=ids
                                                 ).select_related("version").order_by("id"):
        seen[a.item_id].append(a)
        if a.state in HOLDING:
            held[a.item_id].append(a)
    limits = defaultdict(list)
    for r in Restriction.objects.filter(
        Q(proceedings=None) | Q(proceedings=case), Q(item_id__in=ids) | Q(acquisition__evidence_item_id__in=ids),
    ).select_related("acquisition").distinct().order_by("id"):
        limits[r.item_id or r.acquisition.evidence_item_id].append(r)
    today, out = timezone.localdate(), []
    for copy in copies:
        gap = Gap(copy, copy.copied_from)
        if not seen[copy.pk]:
            gap.assessments = [a for a in held[copy.copied_from_id] if _same_copy(a, copy)][:1]
        for r in limits[copy.copied_from_id]:
            if not r.active or (r.effective_to and r.effective_to < today):
                continue
            decided = any((mine.active and _covers(mine, r))
                          or (not mine.active and mine.category == r.category and mine.lifted_at >= r.created_at)
                          for mine in limits[copy.pk])
            if not decided:
                gap.restrictions.append(r)
        if gap.assessments or gap.restrictions:
            out.append(gap)
    return out


@transaction.atomic
def close(case: Proceeding, labels, user, *, protect: bool) -> list[str]:
    """Give the named copies the protection of their originals, or record that they stay as they are. Each decision is
    an ordinary one on the copy: it is in the copy's history and the activity log, and can be changed there."""
    from .restrictions import lift_restriction
    from .services import record_assessment

    done = []
    for gap in gaps(case):
        if gap.copy.label not in labels:
            continue
        for a in gap.assessments:
            if protect:
                _copy_assessment(a, gap.copy, a.proceeding, user, record_assessment)
            else:
                record_assessment(item=gap.copy, user=user, proceeding=a.proceeding,
                                  state=PrivilegeAssessment.State.REVIEWED_NO_PRIVILEGE)
        for r in gap.restrictions:
            scoped = [case] if r.proceedings.exists() else []
            made = _copy_restriction(r, gap.copy, scoped, user, pass_on=protect)
            if not protect:
                lift_restriction(made, reason=LEFT, user=user)
        done.append(gap.copy.label)
    return done
