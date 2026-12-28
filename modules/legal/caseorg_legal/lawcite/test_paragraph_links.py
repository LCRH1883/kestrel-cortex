"""A paragraph cited in a draft without a saved pinpoint: the picker's rows and the table of authorities. Made up."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.citations.testing import make_source
from caseorg_core.review.models import Restriction

from .sync_links import export_links, import_links
from .tests import client, law, make_draft, search, toa, user  # noqa: F401 - pytest fixtures


@pytest.fixture
def copy(law, user):  # noqa: F811
    """Bhasin has a copy with numbered paragraphs, readable in C1 only."""
    pages = [("\n".join(f"[{n}] The parties disagree about the lease and the letters." for n in range(1, 8)), "embedded")]
    item, *_ = make_source(user, law["c1"], "EV-9700", pages)
    law["bhasin"].evidence_item = item
    law["bhasin"].save(update_fields=["evidence_item"])
    return item


def rows(client, code="C1"):  # noqa: F811
    return {r["authority_id"]: r for r in search(client, code=code, kind="case") if not r.get("pinpoint_id")}


def test_only_a_case_with_a_copy_here_takes_a_paragraph(client, law, copy, user):  # noqa: F811
    a, o = law["bhasin"].id, law["other"].id
    here = rows(client)
    assert (here[a]["has_text"], here[o]["has_text"]) == (True, False)
    there = client.get("/api/proceedings/C2/cite/search", {"kind": "case"})
    assert rows(client, code="C2")[a]["has_text"] is False and b"EV-9700" not in there.content
    Restriction.objects.create(item=copy, category=Restriction.Category.SEALED, created_by=user)
    refused = client.get("/api/proceedings/C1/cite/format", {"authority": a, "pin_start": "3"})
    assert refused.status_code == 409 and b"EV-9700" not in refused.content


def test_pinpoint_rows_say_which_paragraph_they_are(client, law):  # noqa: F811
    pin = next(r for r in search(client, kind="case") if r.get("pinpoint_id") == law["pin93"].id)
    assert (pin["pin_kind"], pin["pin_start"], pin["pin_end"]) == ("para", "93", "")


def test_the_number_of_queries_does_not_grow(client, law, copy, user):  # noqa: F811
    def count():
        with CaptureQueriesContext(connection) as q:
            search(client, kind="case")
        return len(q)

    count()
    one = count()
    law["other"].evidence_item = make_source(user, law["c1"], "EV-9701", [("[1] x", "embedded")])[0]
    law["other"].save(update_fields=["evidence_item"])
    assert count() == one


def test_the_link_counts_and_its_paragraph_is_listed(client, law, copy, user):  # noqa: F811
    a, o = law["bhasin"].id, law["other"].id
    link = client.get("/api/proceedings/C1/cite/format", {"authority": a, "pin_start": "3", "pin_end": "5"}).json()
    assert link["url"] == f"/c/C1/authorities?id={a}&para=3-5" and link["warnings"] == []
    doc = make_draft(user, f"One [{link['markdown']}]({link['url']}), two [x](/c/C1/authorities?id={a}&pin={law['pin93'].id}), "
                           f"again [y]({link['url']}). [Bad](/c/C1/authorities?id={o}&para=<b>).\n")
    body = toa(client, doc.id)
    found = {c["authority_id"]: c for c in body["cases"]}
    assert (found[a]["cited_count"], found[a]["pinpoints"]) == (3, ["paras 3–5", "para 93"])
    assert found[a]["warnings"] == ["Pinpoint not verified against the text"]  # about the saved one
    assert all("<b>" not in p for c in body["cases"] for p in c["pinpoints"])


def test_the_paragraph_survives_a_sync(law):  # noqa: F811
    text = f"[x](/c/C1/authorities?id={law['bhasin'].id}&para=3-5)"
    assert "&para=3-5" in export_links(text) and import_links(export_links(text)) == text
