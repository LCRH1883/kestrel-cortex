"""An AI's suggested order for a binder becomes a new draft edition only when a person accepts it."""

import io
import uuid

import pytest

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import tools
from caseorg_core.documents import fixtures
from caseorg_core.documents.intake import import_file
from caseorg_core.review import policy
from caseorg_core.review.models import Restriction
from caseorg_core.sync import hooks

from . import ordering, services
from .models import Binder, BinderLeaf
from .tests import c1_edition, world  # noqa: F401


@pytest.fixture
def desk(world):  # noqa: F811
    """Volume 1: tab A (cover + 2 pages), tab B (3 pages + blank), tab C (1 page). Volume 2: one untabbed page."""
    case = world["C1"]
    versions = [
        import_file(user=world["user"], stream=io.BytesIO(fixtures.text_pdf([[f"{name} page {n}"] for n in (1, 2, 3)])),
                    filename=f"{name}.pdf", proceeding=case, request_id=uuid.uuid4().hex, synthetic=True).version
        for name in ("first", "second", "third")
    ]
    binder = Binder.objects.create(proceeding=case, title="Demo desk", created_by=world["user"])
    edition = services.new_edition(binder, print_settings={"paper": "letter"})
    source = BinderLeaf.Kind.SOURCE

    def leaf(volume, number, tab, kind=source, version=None, page=None, printed=""):
        return BinderLeaf.objects.create(edition=edition, volume=volume, leaf=number, tab=tab, kind=kind,
                                         version=version, source_page=page, printed_label=printed)

    leaf(1, 1, "A", BinderLeaf.Kind.COVER)
    leaf(1, 2, "A", version=versions[0], page=1, printed="1")
    leaf(1, 3, "A", version=versions[0], page=2, printed="2")
    leaf(1, 10, "B", version=versions[1], page=1, printed="1")
    leaf(1, 11, "B", version=versions[1], page=2, printed="2")
    leaf(1, 12, "B", version=versions[1], page=3, printed="3")
    leaf(1, 13, "B", BinderLeaf.Kind.BLANK)
    leaf(1, 14, "C", version=versions[2], page=1, printed="1")
    leaf(2, 1, "", version=versions[0], page=1)
    return {**world, "case": case, "binder": binder, "edition": edition, "versions": versions}


def call(desk, name, args, destination=policy.LOCAL_AI):
    return tools.dispatch_tool(name, args, user=desk["user"], proceeding=desk["case"], destination=destination)


def ask(desk, order=("1-14", "1-1", "1-10", "2-1"), **extra):
    made = call(desk, "propose_binder_order", {
        "title": "Put the letter first", "edition_id": desk["edition"].pk, "order": list(order), "rationale": "By date",
        **extra,
    })
    return made


def rows(edition):
    return list(edition.leaves.order_by("volume", "leaf").values_list(
        "volume", "leaf", "tab", "kind", "version_id", "source_page", "printed_label"))


def test_the_agent_sees_sections_and_only_suggests(desk):
    listed = call(desk, "list_binder_sections", {})
    assert {"binder": "Demo desk", "edition_id": desk["edition"].pk}.items() <= next(
        b for b in listed["binders"] if b["binder"] == "Demo desk").items()
    sections = call(desk, "list_binder_sections", {"edition_id": desk["edition"].pk})["sections"]
    assert [(s["id"], s["tab"], s["first_leaf"], s["last_leaf"], s["cover_sheet"]) for s in sections] == [
        ("1-1", "A", 1, 3, True), ("1-10", "B", 10, 13, False), ("1-14", "C", 14, 14, False), ("2-1", "", 1, 1, False)]
    assert sections[0]["label"] == desk["versions"][0].evidence_item.label

    before = rows(desk["edition"])
    made = ask(desk)
    assert made["status"] == "pending", made
    assert rows(desk["edition"]) == before and desk["binder"].editions.count() == 1
    stored = Proposal.objects.get(pk=made["proposal_id"]).payload
    assert set(stored) == {"edition", "map", "order", "tabs"}  # no titles or labels in the stored suggestion


def test_accepting_makes_a_new_draft_and_leaves_the_old_edition_alone(desk):
    before = rows(desk["edition"])
    a, b, c = (v.pk for v in desk["versions"])
    made = ask(desk)
    url = f"/api/proceedings/C1/ai/proposals/{made['proposal_id']}"
    view = desk["client"].get(url).json()
    assert view["accept_blocked"] == ""
    assert [(s["id"], s["was_position"]) for s in view["payload"]["sections"]] == [
        ("1-14", 3), ("1-1", 1), ("1-10", 2), ("2-1", 4)]

    # The screen sends back what it was shown.
    done = desk["client"].post(f"{url}/accept", {"payload": view["payload"]}, format="json")
    assert done.status_code == 200, done.content
    new = desk["binder"].editions.get(number=2)
    assert not new.is_frozen and new.print_settings == {"paper": "letter"}
    assert rows(new) == [
        (1, 1, "C", "source", c, 1, "1"),
        (1, 2, "A", "cover", None, None, ""), (1, 3, "A", "source", a, 1, "1"), (1, 10, "A", "source", a, 2, "2"),
        (1, 11, "B", "source", b, 1, "1"), (1, 12, "B", "source", b, 2, "2"), (1, 13, "B", "source", b, 3, "3"),
        (1, 14, "B", "blank", None, None, ""), (2, 1, "", "source", a, 1, "")]
    assert rows(desk["edition"]) == before
    view = desk["client"].get(url).json()
    assert view["status"] == "accepted" and view["created_object_id"] == str(new.pk)
    assert view["created_summary"]["label"] == "2"
    assert desk["client"].post(f"{url}/accept", {}, format="json").status_code == 409
    assert desk["binder"].editions.count() == 2


def test_tabs_can_run_in_sequence_again(desk):
    made = ask(desk, tabs="in_order")
    url = f"/api/proceedings/C1/ai/proposals/{made['proposal_id']}/accept"
    assert desk["client"].post(url, {}, format="json").status_code == 200
    new = desk["binder"].editions.get(number=2)
    assert [(leaf, tab) for volume, leaf, tab, *_ in rows(new) if volume == 1] == [
        (1, "A"), (2, "B"), (3, "B"), (10, "B"), (11, "C"), (12, "C"), (13, "C"), (14, "C")]


def test_bad_orders_are_refused(desk):
    for order in (["1-1", "1-10"], ["1-1", "1-1", "1-10", "1-14", "2-1"], ["1-1", "1-10", "1-14", "9-9"],
                  ["1-1", "1-10", "1-14", "2-1"], []):
        assert "error" in ask(desk, order), order
    assert "error" in ask(desk, tabs="renumber")
    assert "error" in ask(desk, edition_id=c1_edition(1).pk + 9999)
    other = Binder.objects.create(proceeding=desk["C2"], title="Other case")
    assert call(desk, "list_binder_sections", {"edition_id": services.new_edition(other).pk})["status"] == 404
    assert not Proposal.objects.filter(kind="binder_order").exists()


def test_a_binder_changed_since_needs_a_new_suggestion(desk):
    made = ask(desk)
    services.delete_leaf(desk["edition"], desk["edition"].leaves.get(volume=1, leaf=13))
    url = f"/api/proceedings/C1/ai/proposals/{made['proposal_id']}"
    view = desk["client"].get(url).json()
    assert view["accept_blocked"] == ordering.CHANGED and "sections" not in view["payload"]
    assert desk["client"].post(f"{url}/accept", {}, format="json").status_code == 409
    assert desk["binder"].editions.count() == 1
    assert desk["client"].post(f"{url}/reject", {}, format="json").status_code == 200


def test_a_frozen_edition_can_be_the_starting_point_and_stays_frozen(desk):
    frozen = c1_edition(1)
    assert frozen.is_frozen
    before, digest = rows(frozen), frozen.manifest_sha256
    keys = [s.key for s in ordering.sections_of(ordering.read_leaves(frozen))]
    made = ask(desk, list(reversed(keys)), edition_id=frozen.pk)
    assert "proposal_id" in made, made
    url = f"/api/proceedings/C1/ai/proposals/{made['proposal_id']}/accept"
    assert desk["client"].post(url, {}, format="json").status_code == 200
    frozen.refresh_from_db()
    assert frozen.is_frozen and frozen.manifest_sha256 == digest and rows(frozen) == before
    new = frozen.binder.editions.order_by("-number").first()
    assert new.pk != frozen.pk and not new.is_frozen and new.leaves.count() == len(before)
    assert new.placements.count() == frozen.placements.count()
    assert all(p.leaf.version_id == p.version_id for p in new.placements.select_related("leaf"))


def test_a_document_ai_may_not_use_keeps_its_place_without_its_name(desk):
    item = desk["versions"][1].evidence_item
    Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, basis="Synthetic",
                               created_by=desk["user"])
    answer = call(desk, "list_binder_sections", {"edition_id": desk["edition"].pk}, policy.HOSTED_AI)
    held = answer["sections"][1]
    assert held["id"] == "1-10" and held["withheld"] is True
    assert "label" not in held and "title" not in held and item.label not in str(answer)


def test_an_older_copy_waits_until_it_knows_this_kind():
    change = {"model": "ai.Proposal", "fields": {"kind": "binder_order"}}
    caps = set(hooks.capabilities())
    assert hooks.supports_batch([change], caps)
    assert not hooks.supports_batch([change], caps - {"binder-order-proposals-v1"})
