"""Additional destinations from evidence provenance and the case's existing use overview."""

from urllib.parse import quote

from caseorg_core.cases.links import linked_cases
from caseorg_core.documents import scope, shared_items
from caseorg_core.documents.api_links import related_types

from .api_overview import overview_groups
from .chat_records import copies, source_links


def destinations(catalog, kind, obj, ids):
    case = catalog.case
    item = obj.correspondence.evidence_item if kind == "mail" else obj
    if kind == "chat":
        ids["evidence"].add(item.pk)
    for group in overview_groups(case, item, record_ids=ids):
        heading = {"Allegations": "Claims", "Events": "Timeline"}.get(group["heading"], group["heading"])
        for row in group["links"]:
            yield {**row, "group": heading}

    related = related_types(case, item).get(item.pk, {})
    items = catalog.query("evidence")
    ids["evidence"].update(items.filter(label__in=related).values_list("pk", flat=True))
    ids["evidence"].update(items.filter(copied_from=item).values_list("pk", flat=True))
    if item.copied_from_id:
        originals = catalog.versions.filter(evidence_item_id=item.copied_from_id,
                                             blob_id__in=catalog.versions.filter(evidence_item=item).values("blob_id"))
        if item.copied_from_version:
            originals = originals.filter(number=item.copied_from_version)
        if originals.exists():
            ids["evidence"].add(item.copied_from_id)
            ids["file"].add(item.copied_from_id)

    for _, other in linked_cases(case):
        there = [match.item for match in shared_items.in_case(case, item, other)]
        flags = scope.flags_for_items(other, there)
        route = "correspondence" if kind in ("mail", "file") else "evidence"
        for copy in there:
            if flags.get(copy.pk):
                continue
            yield {"group": "Other cases", "url": f"/c/{other.code}/{route}/{quote(copy.label, safe='')}",
                   "title": other.label or other.title or "Linked case", "reference": f"{other.code} · {copy.label}"}

    if kind in ("evidence", "chat"):
        yield from source_links(catalog, item, ids["person"])
        for copy in copies(catalog, item):
            yield {"group": "Evidence", "title": copy["title"], "reference": copy["label"],
                   "url": f"/c/{case.code}/evidence/{quote(copy['label'], safe='')}"}
