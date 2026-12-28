"""Collect only the selected observations and their complete chain of evidence."""

from django.http import Http404

from .documents import scope
from .entity_scope import readable_entities
from .explorer import Results, scoped_rows, search_rows
from .relationships import readable_relationships

# Dependencies are acyclic. Resolve a whole level at once, keeping the original
# endpoint IDs even after a local identity review changes the graph's grouping.
KINDS = ("entities", "relationships", "events", "places")
DEPENDENCIES = {
    "places": (("place_entity", "entities", "entity_id"), ("event", "events", "event_id")),
    "events": (("relationship", "relationships", "relationship_id"),),
    "relationships": (("source", "entities", "source_id"), ("target", "entities", "target_id")),
    "entities": (),
}


def _section(kind):
    return "timeline" if kind == "events" else kind


def _linked(kind, row):
    for role, child_kind, field in DEPENDENCIES[kind]:
        if child_id := getattr(row, field):
            yield role, child_kind, child_id


def _graph(inv, user, kind, ids, *, for_report):
    graph = {}
    required = {family: set() for family in KINDS}
    required[kind].update(ids)
    for family in reversed(KINDS):
        if not required[family]:
            continue
        if family == "relationships":
            rows = readable_relationships(inv, user, for_report=for_report).select_related("source", "target")
        elif family == "entities":
            rows = readable_entities(inv, user, for_report=for_report)
        else:
            rows = scoped_rows(_section(family), inv, user)
        if family != "entities":
            rows = rows.prefetch_related("citations")
        found = rows.in_bulk(required[family])
        if found.keys() != required[family]:
            raise Http404
        graph[family] = found
        for row in found.values():
            for _, child_kind, child_id in _linked(family, row):
                required[child_kind].add(child_id)
    return graph


def _citations(graph, kind, pk, role):
    row = graph[kind][pk]
    if kind == "entities":
        yield role, pk, row.anchor_id
        if row.identifier_anchor_id and row.identifier_anchor_id != row.anchor_id:
            yield role + "_identifier", pk, row.identifier_anchor_id
        return
    refs = list(row.citations.all())
    if not refs:
        raise Http404
    for ref in refs:
        yield role, pk, ref.anchor_id
    for child_role, child_kind, child_id in _linked(kind, row):
        yield from _citations(graph, child_kind, child_id, child_role)


def selection(inv, user, kind, ids, *, for_report):
    graph = _graph(inv, user, kind, ids, for_report=for_report)
    records = [(graph[kind][pk], list(_citations(graph, kind, pk, "record"))) for pk in ids]
    # An edit to an indirectly cited record can leave its ID and citations unchanged.
    # Bind those edit times to the preview without adding private fields to the CSV.
    versions = [(family, pk, row.updated_at.isoformat())
                for family, rows in graph.items() for pk, row in sorted(rows.items())
                if getattr(row, "updated_at", None)]
    return records, versions


def choices(inv, user, kind, q, page):
    section = _section(kind)
    rows = search_rows(section, inv, user, q) if q else scoped_rows(section, inv, user)
    size, total = 20, rows.count()
    page = min(page, max(1, (total + size - 1) // size))
    ids = list(rows.order_by("-pk").values_list("pk", flat=True)[(page - 1) * size:page * size])
    records, _ = selection(inv, user, kind, ids, for_report=False)
    required = {anchor for _, refs in records for _, _, anchor in refs}
    anchors = scope.source_anchors(inv, user).in_bulk(required)
    if anchors.keys() != required:
        raise Http404
    items = []
    results = Results(inv, user)
    for row, refs in records:
        hit = results.describe(section, row)
        blocked = {}
        for _, _, pk in refs:
            source = anchors[pk].acquisition
            if not source.report_allowed:
                blocked[source.pk] = {"id": source.pk, "filename": source.filename, "version": source.version}
        items.append({"id": row.pk, "title": hit["title"], "label": hit["label"],
                      "confidence": getattr(row, "confidence", None), "citations": len(refs),
                      "blocked": list(blocked.values())})
    return {"items": items, "page_size": size, "total": total, "page": page}
