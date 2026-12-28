"""Undirected reachability across reviewed identities. Preserve original direction on every hop."""
from collections import Counter, defaultdict, deque

from django.http import Http404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .analyst_models import AuditEntry
from .api import _investigation
from .timeline import event_records, readable_events
from .relationship_api import _filtered_relationships
from .report_models import Finding
from .relationships import relationship_records


class Pair(serializers.Serializer):
    start = serializers.IntegerField(min_value=1, required=False)
    end = serializers.IntegerField(min_value=1, required=False)
    confidence = serializers.ChoiceField(choices=Finding.Confidence.choices, required=False)


def walk(adj, start, end=None):
    pending = deque([start])
    parent = {start: None}
    while pending:
        node = pending.popleft()
        if node == end:
            break
        for peer in adj.get(node, {}):
            if peer not in parent:
                parent[peer] = node
                pending.append(peer)
    return parent


def communities(adj):
    """Local modularity improvement on simple, undirected edges. Deterministic tie breaking."""
    labels = {n: n for n in adj}
    totals = {n: len(adj[n]) for n in adj}
    degree_sum = sum(totals.values())
    for _ in range(30):
        changed = False
        for node in sorted(adj):
            old, degree = labels[node], len(adj[node])
            totals[old] -= degree
            weights = Counter(labels[peer] for peer in adj[node])

            def score(group):
                return weights[group] * degree_sum - totals[group] * degree

            best = max(weights, key=lambda g: (score(g), -g), default=old)
            if score(best) > score(old):
                labels[node] = best
                changed = True
            totals[labels[node]] += degree
        if not changed:
            break
    groups = defaultdict(list)
    for node in sorted(labels):
        groups[labels[node]].append(node)
    return sorted(groups.values(), key=lambda group: (-len(group), group[0]))


def chronology(inv, user, links, checked):
    rows = readable_events(inv, user).filter(relationship_id__in=links.keys(), date_start__isnull=False)
    events = event_records(rows.order_by("date_start", "pk")[:201], inv, user, verified_originals=checked)
    changes = AuditEntry.objects.filter(owner_id=user.pk, investigation_id=inv.pk,
                                        action__contains="· relationships").exclude(
        action__startswith="Submit").order_by("-pk")
    edits = []
    for entry in changes.iterator():
        edge = entry.references.get("relationship_id") or entry.references.get("record")
        if edge in links:
            edits.append({"edge": edge, "at": entry.recorded_at, "action": entry.action})
        if len(edits) == 50:
            break
    return {"events": events[:200], "more_events": len(events) > 200, "changes": edits, "edges": links}


@never_cache
@api_view(["GET"])
def analyse(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    form = Pair(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    rows, resolved = _filtered_relationships(inv, request.user, {})
    if "confidence" in fields:
        rows = rows.filter(confidence=fields["confidence"])
    selected = rows.order_by("pk")[:2001]
    if selected.count() > 2000:
        raise serializers.ValidationError({"detail": "Select a confidence level to analyse up to 2,000 relationships."})
    checked, links = set(), {}
    records = relationship_records(selected, inv, request.user, resolved=resolved, verified_originals=checked)
    labels, adj = {}, {}
    for row in records:
        a, b = (row[k]["resolved_id"] for k in ("source", "target"))
        if a == b:
            continue
        for key in ("source", "target"):
            item = row[key]
            labels[item["resolved_id"]] = item["resolved_label"]
        link = {"edge": row["id"], "source": a, "target": b, "kind": row["kind"]}
        links[row["id"]] = link
        adj.setdefault(a, {}).setdefault(b, link)
        adj.setdefault(b, {}).setdefault(a, link)
    ranking = sorted(adj, key=lambda n: (-len(adj[n]), labels[n], n))
    seen, groups = set(), []
    for node in ranking:
        if node not in seen:
            members = walk(adj, node)
            seen.update(members)
            groups.append(list(members))
    result = {"labels": labels, "degrees": {n: len(adj[n]) for n in ranking},
              "leaders": ranking[:10], "groups": sorted(groups, key=len, reverse=True)}
    result["communities"] = communities(adj)
    result.update(chronology(inv, request.user, links, checked))
    if "start" in fields and "end" in fields:
        try:
            a, b = resolved[fields["start"]], resolved[fields["end"]]
        except KeyError:
            raise Http404
        if a == b:
            raise serializers.ValidationError({"detail": "Choose two different resolved entities."})
        parents = walk(adj, a, b)
        hops = []
        current = b
        while current in parents and current != a:
            prev = parents[current]
            hops.append(adj[prev][current])
            current = prev
        result.update(path=hops[::-1], common=sorted(set(adj.get(a, {})).intersection(adj.get(b, {}))))
    return Response(result)
