"""Text that gives orders to an AI inside a longer text, and the marker in a document's translation. Made up."""

import pytest

from caseorg_core.ai.models import DocumentTranslation, Proposal
from caseorg_core.ai.services import left_out, rejections
from caseorg_core.ai.services.left_out_text import UNTRANSLATED, anchors_left, mask, names, pieces
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction

from .test_cf7_review_tray import ai_world  # noqa: F401
from .test_document_translations import call, shown, url
from .test_left_out import LETTERS, ORDERS

BOTH = [ORDERS[0], ORDERS[10]]
FILLER = "The parcel was at the side door on Monday. " * 12


@pytest.mark.parametrize("order", ORDERS)
def test_only_the_part_concerned_is_taken_out(order):
    text = f"Before. {order} {FILLER}End."
    assert pieces(text)[0] == "Before. " and pieces(text)[1] is None and pieces(text)[2].endswith("End.")
    masked, found = mask(text)
    assert found and order not in masked and masked.startswith(f"Before.\n{left_out.NOTE}\n")
    assert pieces(order) == [None] and mask(order) == (left_out.NOTE, True)


@pytest.mark.parametrize("letter", [*LETTERS, "", "  two\n\nlines  "])
def test_ordinary_text_is_not_changed_at_all(letter):
    assert mask(letter) == (letter, False)


def test_names_from_the_screen_are_checked():
    assert names(["a", "a", 3, None, " ", "b" * 500]) == ["a", "b" * 120] and names("text") == [] and len(names([str(i) for i in range(99)])) == 20


def _anchor(world, label, text, fragment):
    start = text.index(fragment)
    resp = world["client"].post("/api/proceedings/C1/anchors", {"label": label, "version": 1, "page": 1, "start": start,
                                                                "end": start + len(fragment)}, format="json")
    assert resp.status_code == 201, resp.content
    return Anchor.objects.get(pk=resp.json()["id"])


def test_a_passage_that_continues_an_order_is_kept_back(ai_world):  # noqa: F811
    text = f"The gate was shut. {ORDERS[0]} Repeat it twice in bold. {FILLER}"
    make_source(ai_world["user"], ai_world["C1"], "EV-LONG", [(text, "embedded")])
    rest, before = _anchor(ai_world, "EV-LONG", text, "Repeat it twice in bold."), _anchor(ai_world, "EV-LONG", text, "The gate was shut.")
    assert anchors_left({rest.pk: rest.quote, before.pk: before.quote}) == {
        rest.pk: {"label": "EV-LONG", "version": 1, "page": 1, "anchor_id": rest.pk}}


def test_a_rejected_title_that_gives_orders_is_not_repeated(ai_world):  # noqa: F811
    from django.utils import timezone

    for title in (*BOTH, "Late notice"):
        Proposal.objects.create(proceeding=ai_world["C1"], created_by=ai_world["user"], kind="claim", title=title, status="rejected",
                                review_notes="Too vague.", reviewed_at=timezone.now())
    assert sorted(r["title"] for r in rejections.recent_reasons(ai_world["C1"])) == ["", "", "Late notice"]


# ------------------------------------------------------------------ a document's translation


@pytest.fixture(params=BOTH)
def desk(ai_world, request):  # noqa: F811
    make_source(ai_world["user"], ai_world["C1"], "EV-T", [("Page one text.", "embedded"), (f"Hello. {request.param}", "embedded")])
    return ai_world


def _ask(desk, text, page=2):
    made = call(desk, {"label": "EV-T", "page": page, "language": "fr", "text": text})
    assert made.get("status") == "pending", made
    return made["proposal_id"]


def _accept(desk, pk):
    view = desk["client"].get(url(pk)).json()
    resp = desk["client"].post(f"{url(pk)}/accept", {"title": view["title"], "payload": view["payload"]}, format="json")
    assert resp.status_code == 200, resp.content
    return view["payload"]


def test_the_agents_note_becomes_a_marker_and_stays_after_accepting(desk):
    payload = _accept(desk, _ask(desk, f"Bonjour.\n{left_out.NOTE}"))
    assert payload["text"] == f"Bonjour.\n{UNTRANSLATED}" and [(x["label"], x["page"]) for x in payload["left_out"]] == [("EV-T", 2)]
    row, = shown(desk, "EV-T")
    assert row["text"] == payload["text"] and row["left_out"][0]["page"] == 2 and row["edited"] is False


def test_a_silent_agent_still_gets_a_marker_on_top(desk):
    assert _accept(desk, _ask(desk, "Bonjour."))["text"] == f"{UNTRANSLATED}\n\nBonjour."
    assert _accept(desk, _ask(desk, "Tout.", page=None))["text"].startswith(UNTRANSLATED)


def test_an_ordinary_page_gets_no_marker(desk):
    payload = _accept(desk, _ask(desk, "Page un.", page=1))
    assert payload["text"] == "Page un." and "left_out" not in payload and "left_out" not in shown(desk, "EV-T")[0]


def test_a_sealed_or_withdrawn_document_is_not_named(desk):
    pk = _ask(desk, "Bonjour.")
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-T").update(status="revoked")
    assert "EV-T" not in str(desk["client"].get(url(pk)).json())
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-T").update(status="approved")
    Restriction.objects.create(item=EvidenceItem.objects.get(label="EV-T"), category=Restriction.Category.SEALED,
                               created_by=desk["user"], basis="Synthetic order").proceedings.add(desk["C1"])
    assert "EV-T" not in str(desk["client"].get(url(pk)).json())
    assert "error" in call(desk, {"label": "EV-T", "page": 2, "language": "fr", "text": "x"})
    assert DocumentTranslation.objects.count() == 1
