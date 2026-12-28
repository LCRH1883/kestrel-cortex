"""Targeted relationship map benchmark. Run with pytest -s to see the measurements."""
from io import BytesIO
import json
from time import perf_counter
from tracemalloc import get_traced_memory, start, stop

from fpdf import FPDF
import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event, EventAccount, EventLink, EventRelation
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.intake import import_file
from .models import Incident, IncidentEvent
from .services import projection


@pytest.mark.django_db
@pytest.mark.parametrize("size", [100, 500, 2000])
def test_neighbourhood_and_source_at_scale(size, tmp_path, settings):
    settings.VAULT_DIR = tmp_path
    case = Proceeding.objects.create(code="SCALE", title="Synthetic scale case", is_synthetic=True)
    user = get_user_model().objects.create_user("scale")
    incident = Incident.objects.create(proceeding=case, local_id="INC-1", label="Synthetic incident", created_by=user)
    events = Event.objects.bulk_create([
        Event(description=f"Synthetic event {i}", precision="unknown", created_by=user) for i in range(size - 2)
    ])
    EventLink.objects.bulk_create([EventLink(event=e, proceeding=case) for e in events])
    IncidentEvent.objects.bulk_create([IncidentEvent(incident=incident, event=e) for e in events])
    EventRelation.objects.bulk_create([
        EventRelation(from_event=a, to_event=b, kind="precedes", proceeding=case, created_by=user)
        for a, b in zip(events, events[1:])
    ])
    document = FPDF()
    document.add_page()
    document.set_font("Helvetica", size=12)
    document.cell(text="Synthetic benchmark passage")
    pdf = bytes(document.output())
    imported = import_file(user=user, proceeding=case, stream=BytesIO(pdf), filename="scale.pdf",
                           request_id="scale-source", synthetic=True)
    version = imported.version
    item = version.evidence_item
    anchor = Anchor.objects.create(version=version, kind="pages", page_start=1, page_end=1, created_by=user)
    EventAccount.objects.create(event=events[0], anchor=anchor, precision="unknown", created_by=user)
    root = f"incident:{incident.pk}"
    client = APIClient()
    client.force_authenticate(user)

    def expanded():
        return projection.graph(projection.build(case), [root], 2, max_nodes=size, max_edges=size * 3)

    t = perf_counter()
    with CaptureQueriesContext(connection) as queries:
        payload = expanded()
    graph_ms = round((perf_counter() - t) * 1000)
    assert len(payload["nodes"]) == size and not payload["truncated"]
    assert len(payload["edges"]) == 2 * (size - 2)
    query_count = len(queries)
    assert 0 < query_count < 65
    # Measure allocation separately so instrumentation does not distort latency.
    start()
    try:
        expanded()
        peak = get_traced_memory()[1]
    finally:
        stop()
    t = perf_counter()
    response = client.get(f"/api/proceedings/SCALE/analysis/graph?root={root}&depth=2")
    capped_ms = round((perf_counter() - t) * 1000)
    assert response.status_code == 200
    assert len(response.json()["nodes"]) == min(size, projection.MAX_NODES)
    t = perf_counter()
    source = client.get(f"/api/proceedings/SCALE/evidence/{item.label}/versions/1/file")
    assert source.status_code == 200 and b"".join(source.streaming_content) == pdf
    print(json.dumps(dict(nodes=size, edges=len(payload["edges"]), expanded_ms=graph_ms,
                          queries=query_count, python_peak_mib=round(peak / 2**20, 2),
                          capped_api_ms=capped_ms, source_bytes_ms=round((perf_counter() - t) * 1000))))
