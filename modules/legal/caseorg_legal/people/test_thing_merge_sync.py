"""Two records of one place merged on a server or a paired desktop, and undone on the other copy, where the same rows
have other ids. Synthetic data only."""

import pytest
from django.db import connection

from caseorg_core.cases import things_merge
from caseorg_core.cases.models import EventThing, Proceeding, ProceedingThing, Thing, ThingMerge
from caseorg_core.chronology.models import Event, EventLink
from caseorg_core.sync.identity import uuid_for

from .test_note_sync import pair  # noqa: F401


def links(pair, copy):
    with pair.on(copy):
        return sorted((type(r).__name__, r.thing.name, str(uuid_for(r))) for model in (EventThing, ProceedingThing)
                      for r in model.objects.select_related("thing"))


@pytest.mark.parametrize("merged, undone", [("desk", "hub"), ("hub", "desk"), ("desk", "desk"), ("hub", "hub")])
def test_undone_on_either_copy(pair, merged, undone):  # noqa: F811
    merged, undone = getattr(pair, merged), getattr(pair, undone)
    with pair.on(pair.desk), connection.cursor() as cursor:
        for model in (EventThing, ProceedingThing):  # the same rows get other ids on the desktop
            cursor.execute("SELECT setval(pg_get_serial_sequence(%s, 'id'), 5000)", [model._meta.db_table])
    with pair.on(pair.hub):
        case = Proceeding.objects.get()
        kept, extra = (Thing.objects.create(kind="place", name=name) for name in ("Pier 7", "Pier seven"))
        ProceedingThing.objects.create(proceeding=case, thing=extra)
        for thing, text in ((extra, "Containers seen"), (kept, "Gate closed")):
            event = Event.objects.create(description=text, precision="unknown", created_by=pair.hub.user)
            EventLink.objects.create(event=event, proceeding=case)
            EventThing.objects.create(event=event, thing=thing)
    pair.sync()
    before = links(pair, pair.hub)
    assert before == links(pair, pair.desk) and len(before) == 3
    with pair.on(merged):
        things_merge.merge(merged=Thing.objects.get(name="Pier seven"), kept=Thing.objects.get(name="Pier 7"),
                           user=merged.user)
    pair.sync()
    assert {name for _, name, _ in links(pair, undone)} == {"Pier 7"}
    with pair.on(undone):
        out = things_merge.undo(record=ThingMerge.objects.get(), user=undone.user)
        assert out["left"] == []
    pair.sync()
    assert links(pair, pair.hub) == links(pair, pair.desk) == before
