"""The names step 3 gives to left-out rulings and bases for relief, and to a position. World of ``test_court``."""

import pytest

from caseorg_core.citations.models import Anchor

from .models import PropositionPosition
from .test_court import WORDS, _with_relief, c, call, link  # noqa: F401  (c is the fixture)
from .test_proof import _source, w  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


def left_out(c, kind="proof"):  # noqa: F811
    said = call(c, "post", "analysis/exports/check",
                {"kind": kind, "audience": "shareable", "scope": {"kind": "claim", "id": "A1"}}, 200)
    assert said["left_out"] == len(said["left_out_rows"])
    return {(r["what"], r["label"], r["title"]): r["url"] for r in said["left_out_rows"]}


def private_fact(c, *, sealed=False):  # noqa: F811
    """P5 comes to rest on a source of this case that is not cleared for sharing."""
    from caseorg_core.documents.models import Acquisition, UseGrant
    from caseorg_core.review.models import Restriction
    from caseorg_legal.arguments.models import EvidenceUse

    item, _, _ = _source(c["user"], "EV-PRIVATE", [c["x1"]])
    acquisition = Acquisition.objects.get(evidence_item=item)
    UseGrant.objects.filter(acquisition=acquisition).update(audience=UseGrant.Audience.PRIVATE)
    EvidenceUse.objects.create(
        proceeding=c["x1"], proposition=c["P5"], evidence_item=item, acquisition=acquisition,
        anchor=Anchor.objects.filter(version__evidence_item=item).first(), direction="supports", author=c["user"])
    if sealed:
        Restriction.objects.create(item=item, category=Restriction.Category.SEALED, basis="Synthetic",
                                   created_by=c["user"]).proceedings.add(c["x1"])


def test_rulings_and_bases_for_relief_are_named(c):  # noqa: F811
    _with_relief(c)
    link(c, c["good"])
    private_fact(c)
    named = left_out(c)
    assert named[("Basis for relief", "R1", "Damages for delay")] == "/c/X1/case/relief?relief=R1"
    assert named[("Ruling", "", WORDS)] == f"/c/X1/applications/{c['app'].id}?term={c['good'].id}"
    paper = c["term"](exact_text="Paper ruling", source_version=c["paper"], source_page=1, scope="All")
    link(c, paper)
    assert ("Link to a ruling", "", "Paper ruling") in left_out(c)


def test_nothing_is_said_when_the_reason_is_hidden_here(c):  # noqa: F811
    _with_relief(c)
    paper = c["term"](exact_text="Paper ruling", source_version=c["paper"], source_page=1, scope="All")
    link(c, paper)
    before = left_out(c)
    private_fact(c, sealed=True)
    assert left_out(c) == before


def test_a_position_is_named_by_its_fact(c):  # noqa: F811
    item, _, _ = _source(c["user"], "EV-PRIVATE", [c["x1"]])
    from caseorg_core.documents.models import UseGrant

    UseGrant.objects.filter(acquisition__evidence_item=item).update(audience=UseGrant.Audience.PRIVATE)
    PropositionPosition.objects.create(
        proposition=c["P5"], party=c["x1"].parties.first(), stance="denies", created_by=c["user"],
        anchor=Anchor.objects.filter(version__evidence_item=item).first())
    (key,), (url,) = zip(*[(k, u) for k, u in left_out(c, "matrix").items() if k[0] == "Position"])
    assert key[1] == "P5" and url == "/c/X1/analysis/matrix?proposition=P5"
