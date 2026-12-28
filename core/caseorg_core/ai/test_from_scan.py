"""Quotes compared with text read from a picture of the page are marked, and nothing else is. Made-up text."""

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.ai.services import from_scan
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import Segment, create_text_anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.extraction.models import ExtractionRun

TEXT = "The gate was left open on Tuesday."


@pytest.fixture
def files(db):
    user = get_user_model().objects.create_superuser("scan-reviewer", password="unused-test-password")
    case = Proceeding.objects.create(code="S1", label="Made-up case")
    out = {"case": case}
    for label, origin in (("EV-0001", "embedded"), ("EV-0002", "ocr")):
        _, version, _ = make_source(user, case, label, [(TEXT, origin)])
        if origin == "ocr":
            ExtractionRun.objects.filter(version=version).update(ocr_pages=[1])
        out[label] = create_text_anchor(version=version, segments=[Segment(page=1, start=0, end=len(TEXT))], user=user)
    return out


def _marked(case, *citations):
    return ["scan" in c for c in from_scan.mark(case, [{"citations": list(citations)}])[0]["citations"]]


def test_a_quote_from_a_passage_or_a_named_page(files):
    typed, scanned = files["EV-0001"].id, files["EV-0002"].id
    assert _marked(files["case"], {"anchor_id": typed, "quote_check": "matches"},
                   {"anchor_id": scanned, "quote_check": "matches"}) == [False, True]
    assert _marked(files["case"], {"label": "EV-0001", "page": 1, "quote_check": "matches"},
                   {"label": "EV-0002", "version": 1, "page": 1, "quote_check": "matches"},
                   {"label": "EV-0002", "quote_check": "matches"},
                   {"label": "EV-0002", "page": 2, "quote_check": "matches"}) == [False, True, True, False]


def test_a_saved_citation_is_not_changed_and_other_cases_say_nothing(files):
    stored = {"label": "EV-0002", "page": 1, "quote_check": "matches"}
    assert _marked(files["case"], stored) == [True] and "scan" not in stored
    other = Proceeding.objects.create(code="S2", label="Another case")
    assert _marked(other, stored) == [False]


def test_an_unchecked_quote_costs_nothing(files, django_assert_num_queries):
    with django_assert_num_queries(0):
        assert _marked(files["case"], {"anchor_id": files["EV-0002"].id}) == [False]
