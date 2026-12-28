"""A letter is stored like evidence but is found, counted and filtered under correspondence. Synthetic text only."""

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.drafts.testing import client_for, make_text_source, setup_proceedings
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.search import advanced, places, service

LETTER = "evidence_passage.correspondence"
EXHIBIT = "evidence_passage.evidence"


@pytest.fixture
def user(db, monkeypatch):
    user = setup_proceedings(monkeypatch)
    case = Proceeding.objects.get(code="C1")
    for label, area in (("EV-0701", ""), ("COR-0701", "correspondence"), ("CD-0701", "court_documents")):
        version = make_text_source(user, case, label, ["The zinc gutter was replaced."])
        EvidenceItem.objects.filter(pk=version.evidence_item_id).update(area=area)
    return user


def find(user, q="zinc gutter", **params):
    response = client_for(user).get("/api/proceedings/C1/search", {"q": q, **params})
    assert response.status_code == 200, response.content
    return response.json()


def labels(body):
    return {r["label"] for r in body["results"]}


def test_a_result_says_where_it_belongs_and_letters_are_counted_apart(user):
    body = find(user)
    assert {r["label"]: r["area"] for r in body["results"] if r["kind"] == "evidence_passage"} == {
        "EV-0701": "", "COR-0701": "correspondence", "CD-0701": "court_documents"}
    assert body["counts"]["evidence_passage"] == 3
    assert body["place_counts"] == {LETTER: 1}


@pytest.mark.parametrize("mode", ["auto", "text", "literal"])
def test_a_place_narrows_results_total_and_counts(user, mode):
    letters = find(user, kinds=f"correspondence,{LETTER}", mode=mode)
    assert labels(letters) == {"COR-0701"} and letters["total"] == 1
    assert labels(find(user, kinds=EXHIBIT, mode=mode)) == {"EV-0701", "CD-0701"}


def test_a_plain_kind_or_both_places_still_means_everything(user):
    everywhere = {"EV-0701", "COR-0701", "CD-0701"}
    assert labels(find(user, kinds="evidence_passage")) == everywhere
    assert labels(find(user, kinds=f"{LETTER},{EXHIBIT}")) == everywhere


def test_the_place_holds_beside_another_kind_and_with_a_typed_label(user):
    assert labels(find(user, kinds=f"claim,{LETTER}")) == {"COR-0701"}
    item = "evidence_item.correspondence"
    assert labels(find(user, q="COR-0701", kinds=item)) == {"COR-0701"}
    assert labels(find(user, q="EV-0701", kinds=item)) == set()


def test_an_unknown_place_is_not_a_kind(user):
    assert find(user, kinds="evidence_passage.elsewhere")["total"] == find(user)["total"]


def test_many_exhibits_do_not_crowd_out_a_letter(user, monkeypatch):
    monkeypatch.setattr(service, "CANDIDATE_CAP", 1)
    assert labels(find(user, kinds=LETTER, mode="text")) == {"COR-0701"}


def test_the_files_still_being_read_are_reported_for_the_whole_case(user):
    assert find(user, kinds=LETTER)["coverage"] == find(user)["coverage"]


def test_meaning_search_ranks_only_the_place_asked_for(user, monkeypatch):
    asked = {}

    def ranked(user, proceeding, vector, *, block_ids, limit):
        asked["ids"] = block_ids
        return [], {"indexed": 0, "eligible": 0, "capped": False, "partial": False}

    monkeypatch.setattr(advanced.semantic, "ranked", ranked)
    case = Proceeding.objects.get(code="C1")
    known = {"correspondence", "evidence_passage"}
    letter = set(SourceBlock.objects.filter(run__version__evidence_item__label="COR-0701").values_list("pk", flat=True))
    sc = places.narrow(service.Scope.build(case), places.read([LETTER], known))
    advanced.meaning(user, sc, None, None)
    assert asked["ids"] == letter
    advanced.meaning(user, sc, None, {"block:0"})  # a typed filter still applies
    assert asked["ids"] == set()
    advanced.meaning(user, places.narrow(service.Scope.build(case), places.read(["evidence_passage"], known)), None, None)
    assert asked["ids"] is None


def test_an_email_is_listed_once_as_the_message_where_it_first_came():
    file = {"kind": "evidence_item", "key": "item:1", "label": "COR-1", "area": "correspondence", "match": ["exact_label"]}
    passage = {**file, "kind": "evidence_passage", "key": "block:1"}
    message = {"kind": "correspondence", "key": "correspondence:9", "label": "COR-1", "match": ["keyword"]}
    exhibit = {**file, "key": "item:2", "area": ""}  # an evidence copy keeps its own row
    letter = {**file, "key": "item:3", "label": "COR-2"}  # a scanned letter has no message
    rows = places.as_messages([file, passage, exhibit, letter, message])
    assert [r["key"] for r in rows] == ["correspondence:9", "block:1", "item:2", "item:3", "correspondence:9"]
    assert rows[0]["match"] == ["exact_label", "keyword"]
