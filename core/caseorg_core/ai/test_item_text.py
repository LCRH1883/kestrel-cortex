"""Reading chosen items for AI (``item_text``): whole pages in pieces, each item read once, a fair share per item, and
an honest account of what was not read. Synthetic data only."""

from __future__ import annotations

import pytest

from django.contrib.auth import get_user_model

from caseorg_core.ai.services import item_text
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.extraction.models import SourceBlock

pytestmark = pytest.mark.django_db


@pytest.fixture
def world(db):
    return {"user": get_user_model().objects.create_user(username="reader", password="unused-test-password"),
            "C1": Proceeding.objects.create(code="C1", label="Synthetic case")}


def long_page(word: str, n: int) -> str:
    return " ".join(f"{word}{i}" for i in range(n))


def test_pieces_cover_the_whole_text_exactly_and_end_at_a_space():
    text = long_page("w", 700)  # about 3,800 characters
    parts = item_text.pieces(text)
    assert "".join(p for _, p in parts) == text
    assert all(text[o:o + len(p)] == p and len(p) <= item_text.PASSAGE_CHARS for o, p in parts)
    assert all(p.endswith(" ") for _, p in parts[:-1]), "cut after a space, never inside a word"
    assert item_text.pieces("   \n ") == []


def test_a_long_page_is_read_to_the_end_and_passes_the_final_check(world):
    user, c1 = world["user"], world["C1"]
    page = long_page("alpha", 600) + " Respond by 15 January."
    make_source(user, c1, "EV-9601", [(page, "embedded")])
    found = item_text.gather(user, c1, ["EV-9601"], "local_ai")
    assert found.complete
    assert len(found.passages) > 1, "a page longer than one passage is sent in pieces"
    assert found.passages[-1]["quote"].rstrip().endswith("Respond by 15 January.")
    assert "".join(p["quote"] for p in found.passages) == page


def test_an_item_with_sections_is_not_read_twice_from_its_pages(world):
    user, c1 = world["user"], world["C1"]
    _item, version, _ = make_source(user, c1, "EV-9602", [("Page copy of the letter.", "embedded")])
    run = version.extraction_runs.get()
    SourceBlock.objects.create(run=run, order=10, page=None, origin="embedded", text="Dear Ms Lee,",
                               search_text="dear ms lee,", block_type="paragraph")
    SourceBlock.objects.create(run=run, order=11, page=None, origin="embedded", text="Our reply.",
                               search_text="our reply.", block_type="paragraph")
    found = item_text.gather(user, c1, ["EV-9602"], "local_ai")
    assert [p["quote"] for p in found.passages] == ["Dear Ms Lee,", "Our reply."]


def test_one_long_item_cannot_crowd_out_the_rest_and_the_shortfall_is_reported(world):
    user, c1 = world["user"], world["C1"]
    make_source(user, c1, "EV-9603", [(long_page("big", 2000), "embedded")])
    make_source(user, c1, "EV-9604", [("A short note about the hearing on 3 May.", "embedded")])
    capped = item_text.gather(user, c1, ["EV-9603", "EV-9604"], "local_ai", max_chars=24000, max_item_chars=3000)
    assert {p["label"] for p in capped.passages} == {"EV-9603", "EV-9604"}
    assert capped.partly_read == ["EV-9603"] and capped.not_read == [] and not capped.complete

    tight = item_text.gather(user, c1, ["EV-9603", "EV-9604"], "local_ai", max_chars=3000)
    assert {p["label"] for p in tight.passages} == {"EV-9603"}
    assert tight.partly_read == ["EV-9603"] and tight.not_read == ["EV-9604"]
    passages, complete = item_text.ordered_passages(user, c1, ["EV-9603"], "local_ai", max_chars=3000)
    assert passages and not complete


def test_small_budget_keeps_partial_text_and_later_items(world):
    user, case = world["user"], world["C1"]
    make_source(user, case, "EV-9605", [("A" * 1700, "embedded")])
    make_source(user, case, "EV-9606", [("Second note", "embedded")])
    result = item_text.gather(user, case, ["EV-9605", "EV-9606"], "local_ai",
                              max_chars=111, max_item_chars=100)
    assert [hit["quote"] for hit in result.passages] == ["A" * 100, "Second note"]
    assert result.partly_read == ["EV-9605"] and not result.not_read


def test_open_passage_continues_exact_block_and_never_substitutes_another_page(world):
    from caseorg_core.ai.services import tools

    user, case = world["user"], world["C1"]
    text = "a" * 100 + "end"
    _, version, _ = make_source(user, case, "EV-9607", [(text, "embedded")])
    run = version.extraction_runs.get()
    SourceBlock.objects.create(run=run, page=None, order=2, text="unrelated", origin="embedded")

    def read(**args):
        return tools.dispatch_tool("open_passage", {"label": "EV-9607", "limit_chars": 100, **args},
                                   user=user, proceeding=case, destination="local_ai")

    first = read()
    assert first["truncated"] and first["next_offset"] == 100
    rest = read(block_id=first["block_id"], offset=first["next_offset"])
    assert first["text"] + rest["text"] == text and not rest["truncated"]
    assert "error" in read(page=3) and "error" in read(page=0)
    quoted = read(version="1", page="1", offset="0")
    assert quoted == first
    assert read(block_id=str(first["block_id"]), offset="100") == rest
    for invalid in (True, 1.0, "-1", "+1", "1.0", "1e0", " 1", "١", "1" * 10000, "2147483648"):
        assert "error" in read(version=invalid)
        assert "error" in read(page=invalid)
    for invalid in ("-1", "0.0", False, " 0"):
        assert "error" in read(offset=invalid)
    for invalid in ("-1", "0", "9223372036854775808", False):
        assert "error" in read(block_id=invalid)
