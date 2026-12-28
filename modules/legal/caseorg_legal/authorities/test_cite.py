"""Citing a paragraph, or a page of the law report, from the decision's own text. All made up."""

import json

import pytest

from caseorg_core.ai.services.tools import dispatch_tool
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import grant, make_source
from caseorg_core.review.models import Restriction
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture

from . import decision_text
from .models import AuthorityPinpoint, PinpointUse
from .test_decision_text import body, decision, get

SECOND = "She kept 🔑 the key, and she did not say so."


@pytest.fixture(autouse=True)
def fresh_cache():
    decision_text._cache.clear()


@pytest.fixture
def ames(world):
    """Six numbered paragraphs on two pages; paragraph 2 holds a character outside the basic plane."""
    authority, version = decision(world, ["\n".join([body(1), body(2, SECOND), body(3)]),
                                          "\n".join(body(n) for n in range(4, 7))])
    return authority, version


def place(out, number, **more):
    p = next(p for p in out["paragraphs"] if p["number"] == number)
    return {"version": out["copy"]["version"], "run_id": out["run_id"], "from_key": p["key"], "start": number,
            "proposition": "Silence is not consent.", **more}


def cite(world, authority, data, code="C1", path="cite"):
    return world["client"].post(f"/api/proceedings/{code}/authorities/{authority.id}/{path}", data, format="json")


def saved():
    return AuthorityPinpoint.objects.count(), PinpointUse.objects.count(), Anchor.objects.count()


def test_a_paragraph_its_passage_and_its_use_in_one_step(world, ames):
    authority, version = ames
    out = get(world, authority)
    resp = cite(world, authority, place(out, "2", claim="A12", role="limiting", checked=True, quote="did not say so"))
    assert resp.status_code == 201, resp.content
    got = resp.json()
    pin = AuthorityPinpoint.objects.get(id=got["pinpoint_id"])
    assert (pin.kind, pin.start, pin.end, pin.quote) == ("para", "2", "", "did not say so") and pin.verified_on
    assert pin.anchor.quote == SECOND and pin.anchor.version_id == version.id
    use = PinpointUse.objects.get(id=got["use_id"])
    assert (use.claim.local_id, use.role, use.proceeding.code) == ("A12", "limiting", "C1")
    row = next(p for p in got["authority"]["pinpoints"] if p["id"] == pin.id)
    assert row["copy_state"] == "current" and row["source"]["anchor_id"] == pin.anchor_id


def test_a_range_over_two_pages(world, ames):
    authority, _ = ames
    out = get(world, authority)
    resp = cite(world, authority, place(out, "3", end="5"))
    assert resp.status_code == 201, resp.content
    pin = AuthorityPinpoint.objects.get(id=resp.json()["pinpoint_id"])
    assert pin.label == "paras. 3–5" and [s["page"] for s in pin.anchor.segments] == [1, 2]
    assert resp.json()["use_id"] is None


def test_a_number_the_person_changed_goes_to_that_paragraph(world, ames):
    authority, _ = ames
    out = get(world, authority)
    pressed_two = place(out, "2")
    resp = cite(world, authority, {**pressed_two, "start": "4"})
    pin = AuthorityPinpoint.objects.get(id=resp.json()["pinpoint_id"])
    assert pin.start == "4" and pin.anchor.page_start == 2 and "key" not in pin.anchor.quote


def test_all_or_nothing(world, ames, monkeypatch):
    authority, _ = ames
    out, before = get(world, authority), saved()
    assert cite(world, authority, place(out, "2", claim="A999")).status_code == 404
    assert cite(world, authority, place(out, "2", argument_id=999_999)).status_code == 404

    from . import services

    def refuse(**kwargs):
        raise services.AuthorityError("No.", 409)

    monkeypatch.setattr(services, "attach_pinpoint", refuse)
    assert cite(world, authority, place(out, "2", claim="A12")).status_code == 409
    assert saved() == before


@pytest.mark.parametrize("change, status", [
    ({"run_id": 999_999}, 409), ({"start": "44"}, 409), ({"start": "15 to 20"}, 400), ({"end": "1"}, 400),
    ({"proposition": " "}, 400), ({"version": 9}, 404), ({"kind": "page", "start": "410"}, 409),
    ({"kind": "page", "start": "410", "typed": True, "from_key": "99-0"}, 409),
])
def test_what_is_refused_saves_nothing(world, ames, change, status):
    authority, _ = ames
    out, before = get(world, authority), saved()
    resp = cite(world, authority, {**place(out, "2"), **change})
    assert resp.status_code == status, resp.content
    assert saved() == before


def test_a_page_of_the_report_keeps_the_selected_words(world, ames):
    """The offsets are the browser's: the key takes two units there and one character here."""
    authority, _ = ames
    out = get(world, authority)
    a = len("She kept 🔑 ".encode("utf-16-le")) // 2
    b = a + len("the key")
    data = place(out, "2", kind="page", typed=True, words={"from_part": 0, "from_offset": a, "to_part": 0, "to_offset": b})
    data["start"] = "412"
    resp = cite(world, authority, data)
    assert resp.status_code == 201, resp.content
    pin = AuthorityPinpoint.objects.get(id=resp.json()["pinpoint_id"])
    assert (pin.kind, pin.start, pin.anchor.quote) == ("page", "412", "the key")
    split = {"from_part": 0, "from_offset": a - 2, "to_part": 0, "to_offset": b}  # inside the pair
    before = saved()
    assert cite(world, authority, {**data, "words": split}).status_code == 409
    assert cite(world, authority, {**data, "words": {**split, "from_part": 7}}).status_code == 409
    assert saved() == before


def unsure_decision(world):
    authority, _ = decision(world, ["\n".join([*(body(n) for n in range(1, 5)), "[S] Its number was misread.",
                                               *(body(n) for n in range(6, 20))])], label="EV-9310")
    out = get(world, authority)
    return authority, out, next(p for p in out["paragraphs"] if p["state"] == "check")


def test_an_unsure_number_must_be_typed(world):
    authority, out, unsure = unsure_decision(world)
    data = {**place(out, "3"), "from_key": unsure["key"], "start": "5"}
    before = saved()
    assert cite(world, authority, data).status_code == 409
    # Typed, but that number is printed with certainty somewhere else.
    wrong = cite(world, authority, {**data, "start": "7", "typed": True})
    assert wrong.status_code == 409 and "another place" in wrong.json()["detail"]
    # Typed for a paragraph that carries a sure number: the sure one is what counts.
    assert cite(world, authority, {**place(out, "3"), "start": "5", "typed": True}).status_code == 409
    assert saved() == before
    resp = cite(world, authority, {**data, "typed": True})
    assert resp.status_code == 201, resp.content
    assert AuthorityPinpoint.objects.get(id=resp.json()["pinpoint_id"]).start == "5"


def test_the_same_passage_is_stored_once(world, ames):
    authority, _ = ames
    out = get(world, authority)
    pins = [AuthorityPinpoint.objects.get(id=cite(world, authority, place(out, "2")).json()["pinpoint_id"])
            for _ in range(2)]
    assert pins[0].id != pins[1].id and pins[0].anchor_id == pins[1].anchor_id


@pytest.mark.parametrize("quote, result", [
    ("she did not say so", "same"), ("She kept … the key", "same_marked"), ("she did say so", "changed"),
    ("A wholly different sentence about boats and weather.", "absent"),
])
def test_the_quotation_is_compared_and_nothing_is_saved(world, ames, quote, result):
    authority, _ = ames
    out, before = get(world, authority), saved()
    resp = cite(world, authority, {**place(out, "2"), "quote": quote}, path="quote-check")
    assert resp.status_code == 200 and resp.json()["result"] == result, resp.content
    assert saved() == before
    # A quotation that differs never stops anybody from saving.
    assert cite(world, authority, place(out, "2", quote=quote)).status_code == 201


@pytest.mark.parametrize("path", ["cite", "quote-check"])
def test_a_hidden_copy_gives_nothing(world, ames, path):
    authority, version = ames
    data = place(get(world, authority), "2", quote="she did not say so")
    before = saved()
    other = cite(world, authority, data, code="C2", path=path)
    assert other.status_code == 404 and b"key" not in other.content and b"EV-9300" not in other.content
    Restriction.objects.create(item=version.evidence_item, category=Restriction.Category.SEALED, created_by=world["user"])
    sealed = cite(world, authority, data, path=path)
    assert sealed.status_code == 404 and b"key" not in sealed.content and b"EV-9300" not in sealed.content
    assert saved() == before


def test_another_case_with_the_copy_cites_for_itself(world, ames):
    authority, version = ames
    grant(world["user"], world["C2"], version.evidence_item, version.blob)
    data = place(get(world, authority, code="C2"), "2")
    assert cite(world, authority, {**data, "claim": "A50"}, code="C2").status_code == 404  # only C1 has that one
    resp = cite(world, authority, {**data, "claim": "A12"}, code="C2")
    use = PinpointUse.objects.get(id=resp.json()["use_id"])
    assert use.proceeding.code == use.claim.proceeding.code == "C2"


def test_ai_gets_nothing_new(world, ames):
    authority, _ = ames
    cite(world, authority, place(get(world, authority), "2", claim="A12"))
    out = json.dumps(dispatch_tool("list_authority_pinpoints", {"query": "Ames"}, user=world["user"],
                                   proceeding=world["C1"], destination="hosted_ai"), default=str)
    assert "Silence is not consent." in out
    assert not any(word in out for word in ("copy_state", "copy_ask", "copy_version"))


def test_the_copy_is_not_exchanged_under_its_pinpoints(world, ames):
    authority, _ = ames
    cite(world, authority, place(get(world, authority), "2"))
    make_source(world["user"], world["C1"], "EV-9311", [(body(1), "embedded")])
    resp = world["client"].patch(f"/api/proceedings/C1/authorities/{authority.id}", {"evidence_label": "EV-9311"}, format="json")
    assert resp.status_code == 409 and "Use Replace file on EV-9300" in resp.json()["detail"]
