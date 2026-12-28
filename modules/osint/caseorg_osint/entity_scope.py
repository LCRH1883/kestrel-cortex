"""Resolve identity within the requesting analyst's visible evidence and current destination."""

from collections import defaultdict

from django.db.models import Q

from .documents import scope
from .entity_models import Entity, EntityMatch


def readable_entities(investigation, user, *, for_report=False):
    anchors = scope.source_anchors(investigation, user, for_report=for_report).values("pk")
    return Entity.objects.filter(investigation=investigation, anchor_id__in=anchors).filter(
        Q(identifier_anchor_id__isnull=True) | Q(identifier_anchor_id__in=anchors),
    )


def entity_evidence(entity, investigation, user, *, for_report=False, verified_originals=None):
    ids = dict.fromkeys(i for i in (entity.anchor_id, entity.identifier_anchor_id) if i)
    if verified_originals is None:
        verified_originals = set()
    return [scope.verify_anchor(i, investigation, user, for_report=for_report,
                                verified_originals=verified_originals) for i in ids]


def readable_matches(investigation, allowed):
    ids = allowed.values("pk")
    return EntityMatch.objects.filter(investigation=investigation, left_id__in=ids, right_id__in=ids)


class MatchGroups:
    """Apply explicit separations first. Returning source access cannot silently overrule a rejection."""

    def __init__(self, entities, reviews):
        self.resolved = {}
        roots = {}
        members = {}
        for pk in entities:
            roots[pk] = pk
            members[pk] = {pk}
        rejected = defaultdict(set)
        for left, right, decision, _ in reviews:
            if decision == EntityMatch.Decision.REJECT:
                rejected[left].add(right)
                rejected[right].add(left)
        self.blocked = set()
        for left, right, decision, review_id in reviews:
            if decision != EntityMatch.Decision.ACCEPT:
                continue
            small, large = roots[left], roots[right]
            if small == large:
                continue
            if len(members[small]) > len(members[large]):
                small, large = large, small
            if any(not rejected[node].isdisjoint(members[large]) for node in members[small]):
                self.blocked.add(review_id)
                continue
            for node in members[small]:
                roots[node] = large
            members[large].update(members.pop(small))
        for group in members.values():
            representative = min(group)
            self.resolved.update(dict.fromkeys(group, representative))
        self.separate = {tuple(sorted((self.resolved[left], self.resolved[right])))
                         for left, right, decision, _ in reviews if decision == EntityMatch.Decision.REJECT}


def match_groups(investigation, user, *, for_report=False):
    allowed = readable_entities(investigation, user, for_report=for_report)
    reviews = list(readable_matches(investigation, allowed).filter(undone_at__isnull=True).order_by("pk")
                   .values_list("left_id", "right_id", "decision", "pk"))
    # A source can be withdrawn between the two queries. Omit any edge missing a current endpoint.
    ids = set(allowed.values_list("pk", flat=True))
    return MatchGroups(ids, [edge for edge in reviews if edge[0] in ids and edge[1] in ids])


def resolved_ids(investigation, user, *, for_report=False):
    return match_groups(investigation, user, for_report=for_report).resolved
