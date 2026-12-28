"""Links to claims on transcript lines and moments of a recording: named by page:line and time, never "PDF p. N"."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.citations.models import Anchor
from caseorg_core.transcripts.models import Transcript
from caseorg_core.transcripts.test_transcripts import T, client, three, user  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db
USES = "/api/proceedings/C1/evidence-uses"


def link(client, transcript, span):
    anchor = client.post(f"{T}/{transcript['id']}/anchor", {"range": span}, format="json").json()["anchor_id"]
    resp = client.post(USES, {"claim": "A2", "anchor_id": anchor, "direction": "supports"}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


def test_a_linked_line_is_called_by_page_and_line_in_a_fixed_number_of_queries(client, three):
    def listed():
        with CaptureQueriesContext(connection) as seen:
            rows = client.get(f"{USES}?label={three['evidence_label']}&v=1").json()
        return [r["locator_label"] for r in rows if r["label"] == three["evidence_label"]], len(seen)

    assert link(client, three, "45:4–45:5")["locator_label"] == f"{three['label']} 45:4–45:5"
    one, few = listed()
    for span in ("45:6", "45:9–46:2", "46:3"):
        link(client, three, span)
    more, many = listed()
    assert one == [f"{three['label']} 45:4–45:5"]
    assert more == [f"{three['label']} {r}" for r in ("45:4–45:5", "45:6", "45:9–46:2", "46:3")]
    assert few == many


def test_a_use_says_where_its_words_come_from(client, three):
    use = link(client, three, "45:4")
    assert use["origin_label"] == Anchor.objects.get(id=use["anchor_id"]).get_origin_display() == "Embedded text"


def test_the_words_to_choose_from_leave_out_the_files_line_numbers(client, three):
    use = link(client, three, "45:4–45:5")
    saved = Anchor.objects.get(id=use["anchor_id"]).quote
    assert use["quote"] == saved and "   5   " in saved  # the quotation stays the text of the file
    lines = Transcript.objects.get().lines.filter(page=45, line__in=(4, 5)).order_by("line")
    assert use["words"] == "\n".join(ln.text for ln in lines) and "   5   " not in use["words"]
    rows = client.get(USES).json()
    assert [("words" in r) for r in rows] == [r["id"] == use["id"] for r in rows]  # every other source: its quotation
