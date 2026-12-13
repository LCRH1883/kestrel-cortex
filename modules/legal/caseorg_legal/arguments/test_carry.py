"""An evidence link follows its passage onto a replaced file, with the copy of the new file the case may use."""

from caseorg_core.citations import carry
from caseorg_core.citations.models import AnchorCarry
from caseorg_core.citations.testing import make_source

from .models import EvidenceUse
from .tests import PAGE, anchor, client, link, procs, source, user  # noqa: F401 - fixtures


def test_evidence_link_moves_with_the_passage_only_where_the_new_copy_is_permitted(client, source, procs):  # noqa: F811
    item, v1, acq_c1, acq_c2 = source
    a = anchor(client)
    in_c1 = link(client, claim="A2", anchor_id=a, direction="supports").json()["id"]
    in_c2 = link(client, "C2", claim="A8", anchor_id=a, direction="context").json()["id"]

    # The better scan is added in C1 only: C2 has no permitted copy of it yet.
    _, v2, acq_new = make_source(v1.created_by, procs["C1"], "EV-8001", [("Cover\n" + PAGE, "ocr")],
                                 blob_seed="EV-8001-v2")
    v2.parent = v1
    v2.save(update_fields=["parent"])

    assert carry.forward(v2) == {"moved": 1, "flagged": 0}
    row = AnchorCarry.objects.get(version=v2)
    assert row.moved == {"evidence_uses": 1}
    moved = EvidenceUse.objects.get(id=in_c1)
    assert (moved.anchor_id, moved.acquisition_id) == (row.new_anchor_id, acq_new.id)
    stays = EvidenceUse.objects.get(id=in_c2)
    assert (stays.anchor_id, stays.acquisition_id) == (a, acq_c2.id)
