"""For ``documents.item_uses``: the events that cite a file."""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Prefetch, Q

from caseorg_core.cases import extensions
from caseorg_core.documents import item_uses

from .models import EventAccount, EventRelation, RelationSource
from .services import View, visible_events


def shown(user, proceeding, versions) -> dict[int, list[dict]]:
    """An account may cite a bare passage or a permitted use. Relationships need every source to be visible."""
    of_version = item_uses.by_item(versions)
    of_use = {use.id: [use.evidence_item_id]
              for use in extensions.visible_uses(proceeding, evidence_item_id__in=list(versions))}
    cites = Q(anchor__version_id__in=list(of_version)) | Q(evidence_use_id__in=list(of_use))
    here = Q(proceeding=proceeding) | Q(proceeding__isnull=True)
    events = visible_events(proceeding)

    def items(version_id, use_id) -> list[int]:
        return [*of_version.get(version_id, []), *of_use.get(use_id, [])]

    found: dict[int, set[int]] = defaultdict(set)  # event id -> item ids
    for event_id, version_id, use_id in EventAccount.objects.filter(here, cites).values_list(
            "event_id", "anchor__version_id", "evidence_use_id"):
        found[event_id].update(items(version_id, use_id))
    of_relation: dict[int, set[int]] = defaultdict(set)
    for relation_id, version_id, use_id in RelationSource.objects.filter(cites).values_list(
            "relation_id", "anchor__version_id", "evidence_use_id"):
        of_relation[relation_id].update(items(version_id, use_id))
    if of_relation:
        view = View(proceeding)
        relations = (
            EventRelation.objects.filter(here, from_event__in=events, to_event__in=events, id__in=list(of_relation))
            .select_related("to_event")
            .prefetch_related("to_event__links", Prefetch("sources", queryset=RelationSource.objects.select_related(
                "evidence_use__anchor__version", "anchor__version")))
        )
        for relation in relations:
            if view.relation_visible(relation, relation.to_event):
                for event_id in (relation.from_event_id, relation.to_event_id):
                    found[event_id] |= of_relation[relation.id]
    out: dict[int, list[dict]] = defaultdict(list)
    for event in events.filter(id__in=list(found)) if found else ():
        row = item_uses.use(
            "event", item_uses.CHRONOLOGY, event.description, f"/c/{proceeding.code}/chronology?event={event.id}",
            record=event.id, reference=event.date_label, detail=event.date_label, heading="Events")
        for item_id in found[event.id]:
            out[item_id].append(row)
    return out
