"""Suggest evidence-backed pairs without enumerating every pair of a common name."""

from collections import defaultdict

from django.http import Http404

from .entity_scope import match_groups, readable_entities
from .entity_service import compare


def pending_pairs(inv, user):
    groups = match_groups(inv, user)
    if len(groups.resolved) < 2:
        return []
    # Use the same normalized keys as the individual entity view. Within each bucket retain
    # one actual observation per resolved identity, so a comparison opens the matching evidence.
    identifiers = defaultdict(dict)
    names = defaultdict(dict)
    rows = readable_entities(inv, user).order_by("pk").values_list("pk", "kind", "identifier_key", "name_keys")
    for pk, kind, identifier, keys in rows.iterator():
        group = groups.resolved.get(pk)
        if group is None:
            continue
        if identifier:
            identifiers[kind, identifier].setdefault(group, pk)
        for name in keys:
            names[kind, name].setdefault(group, pk)

    # Prefer typed identifiers. Offer one earlier candidate per group and key. When a pair
    # is reviewed the next eligible pair surfaces, even for very large sets of namesakes.
    pairs = {}
    for index in (identifiers, names):
        for bucket in index.values():
            for group, right in bucket.items():
                for earlier, left in bucket.items():
                    if earlier == group:
                        break
                    pair = tuple(sorted((earlier, group)))
                    if pair not in groups.separate:
                        pairs.setdefault(pair, (left, right))
                        break
    return list(pairs.values())


def comparison_items(inv, user, pairs):
    ids = {pk for pair in pairs for pk in pair}
    observations = readable_entities(inv, user).in_bulk(ids)
    if observations.keys() != ids:
        raise Http404
    items = []
    for left_id, right_id in pairs:
        left = observations[left_id]
        right = observations[right_id]
        reasons, conflict = compare(left, right)
        items.append({
            "id": left.pk, "title": left.label, "other_id": right.pk, "other_title": right.label,
            "kind": left.get_kind_display(), "reasons": reasons, "identifier_conflict": conflict,
        })
    return items
