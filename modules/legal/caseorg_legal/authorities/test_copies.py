"""Pinpoints when the decision's file is replaced: what follows by itself, and what a person decides. All made up."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.citations import carry
from caseorg_core.citations.testing import grant, make_source
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture

from . import decision_text
from .models import AuthorityPinpoint, PinpointUse
from .test_cite import cite, place
from .test_decision_text import body, decision, get

WORDS = {1: "The lease began in the spring.", 2: "The first letter asked for repairs.", 3: "No answer was ever sent to it.",
         4: "The roof was mended in the autumn.", 5: "Costs follow the event in the ordinary way."}


@pytest.fixture(autouse=True)
def fresh_cache():
    decision_text._cache.clear()


def page(words=None, numbers=None):
    words = {**WORDS, **(words or {})}
    return "\n".join(body((numbers or {}).get(n, n), text) for n, text in words.items() if text)


@pytest.fixture
def ames(world):
    """A decision with one pinpoint, to paragraph 3, used in C1."""
    authority, version = decision(world, [page()])
    resp = cite(world, authority, place(get(world, authority), "3", claim="A12", checked=True, quote="No answer was ever sent"))
    return authority, version, AuthorityPinpoint.objects.get(id=resp.json()["pinpoint_id"])


def replace(world, old, text, *cases, origin="embedded"):
    """A new version of the file, readable in C1 and in ``cases``, and the carrying that follows."""
    item, new, _ = make_source(world["user"], world["C1"], "EV-9300", [(text, origin)], blob_seed=f"v{old.number + 1}")
    new.parent = old
    new.save(update_fields=["parent"])
    for case in cases:
        grant(world["user"], case, item, new.blob)
    carry.forward(new, world["user"])
    return new


def row(world, authority, pin, code="C1"):
    out = world["client"].get(f"/api/proceedings/{code}/authorities/{authority.id}").json()
    return next(p for p in out["pinpoints"] if p["id"] == pin.id)


def look(world, pin, code="C1"):
    return world["client"].get(f"/api/proceedings/{code}/pinpoints/{pin.id}/copy")


def decide(world, pin, action, shown, **more):
    return world["client"].post(f"/api/proceedings/C1/pinpoints/{pin.id}/copy", {
        "action": action, "anchor_id": shown["anchor_id"], "run_id": shown["run_id"], **more}, format="json")


def test_the_same_words_under_the_same_number_follow(world, ames):
    authority, v1, pin = ames
    v2 = replace(world, v1, "A better scan\n" + page())
    before = pin.anchor_id
    pin.refresh_from_db()
    assert pin.anchor_id != before and pin.anchor.version_id == v2.id and pin.anchor.quote == WORDS[3]
    assert pin.verified_on and row(world, authority, pin)["copy_state"] == "current"
    assert look(world, pin).status_code == 409  # nothing to compare


def test_the_same_words_under_another_number_wait_for_a_person(world, ames):
    authority, v1, pin = ames
    v2 = replace(world, v1, page(numbers={1: 1, 2: 2, 3: 4, 4: 5, 5: 6}, words={2: "The first letter asked for repairs.\n[3] A new one."}))
    pin.refresh_from_db()
    assert pin.anchor.version_id == v1.id
    got = row(world, authority, pin)
    assert (got["copy_state"], got["copy_version"], got["copy_ask"]) == ("older_copy", 2, True)
    shown = look(world, pin).json()
    assert (shown["found"], shown["can_move"]) == ("same_words", True)
    assert (shown["new"]["start"], shown["new"]["text"], shown["old"]["text"]) == ("4", WORDS[3], WORDS[3])
    assert shown["quote_check"]["result"] == "same"
    resp = decide(world, pin, "use_new", shown)
    assert resp.status_code == 200, resp.content
    pin.refresh_from_db()
    assert (pin.start, pin.end, pin.anchor.version_id) == ("4", "", v2.id) and pin.verified_on
    assert row(world, authority, pin)["copy_state"] == "current"
    assert PinpointUse.objects.filter(pinpoint=pin).count() == 1


def test_changed_words_under_the_same_number(world, ames):
    authority, v1, pin = ames
    v2 = replace(world, v1, page(words={3: "An answer was sent to it in June."}))
    shown = look(world, pin).json()
    assert shown["found"] == "same_number" and shown["new"]["text"] == "An answer was sent to it in June."
    assert shown["quote_check"]["result"] in ("changed", "absent")
    assert decide(world, pin, "use_new", shown).status_code == 200
    pin.refresh_from_db()
    # The person had checked other words, so "checked" does not come along; the quotation is theirs and stays.
    assert pin.anchor.version_id == v2.id and pin.verified_on is None and pin.quote == "No answer was ever sent"


def test_a_paragraph_that_is_gone_can_only_be_kept(world, ames):
    authority, v1, pin = ames
    replace(world, v1, "\n".join(body(n, f"Quite another sentence, number {n * 11}.") for n in (1, 2)))
    shown = look(world, pin).json()
    assert (shown["found"], shown["can_move"], shown["new"]["text"]) == ("missing", False, "")
    assert decide(world, pin, "use_new", shown).status_code == 409
    assert decide(world, pin, "keep_old", shown).status_code == 200
    pin.refresh_from_db()
    got = row(world, authority, pin)
    assert pin.anchor.version_id == v1.id and (got["copy_state"], got["copy_ask"]) == ("older_copy", False)


def test_words_that_stand_in_several_places(world, ames):
    """The number tells them apart; a page of the report does not, so that one stays."""
    authority, v1, pin = ames
    out = get(world, authority)
    by_page = cite(world, authority, place(out, "3", kind="page", typed=True) | {"start": "412"}).json()["pinpoint_id"]
    v2 = replace(world, v1, page(words={5: WORDS[3]}))
    shown = look(world, pin).json()
    assert (shown["found"], shown["new"]["start"], shown["can_move"]) == ("same_words", "3", True)
    assert decide(world, pin, "use_new", shown).status_code == 200
    pin.refresh_from_db()
    assert pin.anchor.version_id == v2.id and pin.verified_on
    other = AuthorityPinpoint.objects.get(id=by_page)
    shown = look(world, other).json()
    assert (shown["found"], shown["can_move"]) == ("several", False)
    assert decide(world, other, "use_new", shown).status_code == 409


def test_an_unsure_number_is_typed_by_the_person(world, ames):
    authority, v1, pin = ames
    text = page().replace("[3] ", "[S] ")
    v2 = replace(world, v1, text)
    pin.refresh_from_db()
    assert pin.anchor.version_id == v1.id
    shown = look(world, pin).json()
    assert (shown["found"], shown["new"]["start"]) == ("same_words", "")
    assert decide(world, pin, "use_new", shown).status_code == 409
    assert decide(world, pin, "use_new", shown, start="3 or 4").status_code == 409
    assert decide(world, pin, "use_new", shown, start="3").status_code == 200
    pin.refresh_from_db()
    assert (pin.start, pin.anchor.version_id) == ("3", v2.id)


def test_kept_is_asked_again_only_for_the_next_version(world, ames):
    authority, v1, pin = ames
    v2 = replace(world, v1, page(words={3: "Something else entirely stands here."}))
    decide(world, pin, "keep_old", look(world, pin).json())
    assert row(world, authority, pin)["copy_ask"] is False
    replace(world, v2, page(words={3: "And now a third wording stands here."}))
    got = row(world, authority, pin)
    assert (got["copy_ask"], got["copy_version"]) == (True, 3)


def test_a_pinpoint_another_case_reads_stays_until_that_case_has_the_new_copy(world, ames):
    authority, v1, pin = ames
    grant(world["user"], world["C2"], v1.evidence_item, v1.blob)
    replace(world, v1, page())  # C2 has no permitted copy of the new file
    pin.refresh_from_db()
    assert pin.anchor.version_id == v1.id
    got = row(world, authority, pin)
    assert (got["copy_state"], got["copy_ask"]) == ("older_copy", False)
    shown = look(world, pin).json()
    assert shown["can_move"] is False and decide(world, pin, "use_new", shown).status_code == 409
    assert row(world, authority, pin, code="C2")["copy_state"] == "current"  # the newest one C2 may open


def test_with_the_new_copy_in_both_cases_it_follows(world, ames):
    authority, v1, pin = ames
    grant(world["user"], world["C2"], v1.evidence_item, v1.blob)
    v2 = make_source(world["user"], world["C1"], "EV-9300", [(page(), "embedded")], blob_seed="v2")[1]
    v2.parent = v1
    v2.save(update_fields=["parent"])
    grant(world["user"], world["C2"], v2.evidence_item, v2.blob)
    carry.forward(v2, world["user"])
    pin.refresh_from_db()
    assert pin.anchor.version_id == v2.id


def test_an_old_page_and_a_changed_pinpoint_are_refused(world, ames):
    authority, v1, pin = ames
    replace(world, v1, page(words={3: "An answer was sent to it in June."}))
    shown = look(world, pin).json()
    assert decide(world, pin, "use_new", {**shown, "run_id": 999_999}).status_code == 409
    assert decide(world, pin, "use_new", {**shown, "anchor_id": 999_999}).status_code == 409
    assert decide(world, pin, "keep_old", {**shown, "anchor_id": 999_999}).status_code == 409


def test_a_case_without_the_copy_is_told_nothing(world, ames):
    authority, v1, pin = ames
    replace(world, v1, page(words={3: "An answer was sent to it in June."}))
    resp = look(world, pin, code="C2")
    assert resp.status_code == 404 and b"EV-9300" not in resp.content and b"June" not in resp.content
    got = row(world, authority, pin, code="C2")
    assert got["copy_state"] == "" and "copy_version" not in got


def test_a_number_that_differs_and_one_entered_by_hand(world, ames):
    authority, _, pin = ames
    AuthorityPinpoint.objects.filter(id=pin.id).update(start="2")
    by_hand = AuthorityPinpoint.objects.create(authority=authority, start="9", proposition="x", created_by=world["user"])
    assert row(world, authority, pin)["copy_state"] == "number_differs"
    assert row(world, authority, by_hand)["copy_state"] == "by_hand"


def test_the_number_of_queries_does_not_grow_with_the_pinpoints(world, ames):
    authority, v1, pin = ames
    replace(world, v1, page(words={3: "An answer was sent to it in June."}))

    def count():
        with CaptureQueriesContext(connection) as q:
            row(world, authority, pin)
        return len(q)

    count()
    one = count()
    for n in range(12):
        AuthorityPinpoint.objects.create(authority=authority, start="3", proposition=f"x{n}", anchor=pin.anchor,
                                         created_by=world["user"])
    assert count() == one
