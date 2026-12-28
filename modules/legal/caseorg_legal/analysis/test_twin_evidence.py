"""Identical bytes received separately (e.g. imported on two desktops) are one candidate and one link.

Separate acquisitions stay separate evidence items with their own provenance. Matching offers their shared
passage once, the Inbox lists one waiting review per proposition and passage, accepting a second review of
the same passage is refused, the issue matrix counts the passage once, and the item shows its twin.
"""

import pytest

from caseorg_core.ai.models import Proposal
from caseorg_core.documents.intake import duplicates_in_case
from caseorg_core.documents.models import Acquisition, EvidenceItem, UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.cases.models import ClaimIssue
from caseorg_legal.arguments import evidence_link_proposals, services as use_services
from caseorg_legal.arguments.models import EvidenceUse

from .models import LinkBasis
from .services import evidence_matching
from .test_evidence_matching import FIXTURES, _search, receipt_case  # noqa: F401


def _twins(user):
    data = (FIXTURES / "ledger.csv").read_bytes()
    first = ingest(user, data, "ledger-desk-a.csv")
    second = ingest(user, data, "ledger-desk-b.csv")
    assert process(first).status == process(second).status == "ready"
    assert first.blob_id == second.blob_id and first.evidence_item_id != second.evidence_item_id
    return sorted((first, second), key=lambda version: version.evidence_item.label)


def _same_passage(user, anchor, version):
    """The anchor's passage located in another item's reading of the same bytes."""
    segments = [evidence_matching.Segment(page=s["page"], start=s["start"], end=s["end"], block=s["block_key"])
                for s in anchor.segments]
    return evidence_matching.create_text_anchor(
        version=version, segments=segments, user=user, run=version.extraction_runs.get(), reuse=True,
    )


def _credits(result, *labels):
    return [row for row in result["candidates"] if row["label"] in labels and "11:32" in row["quote"]]


def _independent_proposals(user, client, monkeypatch):
    """What two desktops produce offline: each proposes its own copy before seeing the other."""
    monkeypatch.setattr(evidence_link_proposals, "twin_pending", lambda *args: [])
    monkeypatch.setattr(evidence_matching, "_earlier_twin", lambda *args: "")
    _search(client)
    monkeypatch.undo()
    bases = LinkBasis.objects.filter(proposition__local_id="P1709", acquisition__blob__isnull=False)
    by_label = {basis.anchor.version.evidence_item.label: basis.proposal for basis in bases}
    assert len(by_label) == 2
    return by_label


def test_identical_imports_are_one_candidate_with_one_proposal(user, client, receipt_case):
    first, second = _twins(user)
    labels = (first.evidence_item.label, second.evidence_item.label)
    result = _search(client)
    credit, = _credits(result, *labels)
    assert credit["label"] == labels[0] and credit["also_received_as"] == [labels[1]]
    assert credit["proposal_id"] is not None and credit["status"] == "related"
    basis, = LinkBasis.objects.filter(proposition__local_id="P1709")
    assert basis.anchor.version_id == first.pk
    assert _search(client) == result
    assert LinkBasis.objects.filter(proposition__local_id="P1709").count() == 1
    # Both items and both acquisitions are kept as received.
    assert Acquisition.objects.filter(blob_id=first.blob_id).count() == 2


def test_proposing_the_twin_of_a_waiting_or_linked_passage_is_refused(user, client, receipt_case):
    first, second = _twins(user)
    _search(client)
    basis = LinkBasis.objects.get(proposition__local_id="P1709")
    twin_anchor = _same_passage(user, basis.anchor, second)
    copy = Acquisition.objects.get(evidence_item=second.evidence_item)
    kwargs = {"proposition_id": basis.proposition_id, "anchor_id": twin_anchor.pk, "acquisition_id": copy.pk,
              "role": "context", "title": "Twin", "claim_local_id": "A1709"}
    with pytest.raises(evidence_link_proposals.ProposalError, match=f"waiting for review as {first.evidence_item.label}"):
        evidence_link_proposals.propose_evidence_use(user, receipt_case, **kwargs)
    accepted = client.post(f"/api/proceedings/C1/ai/proposals/{basis.proposal_id}/accept", {}, format="json")
    assert accepted.status_code == 200, accepted.content
    with pytest.raises(evidence_link_proposals.ProposalError, match=f"already linked .* through {first.evidence_item.label}"):
        evidence_link_proposals.propose_evidence_use(user, receipt_case, **kwargs)


def test_independent_proposals_fold_in_inbox_and_the_second_acceptance_is_refused(
    user, client, receipt_case, monkeypatch,
):
    first, second = _twins(user)
    proposals = _independent_proposals(user, client, monkeypatch)
    a, b = (first.evidence_item.label, second.evidence_item.label)

    inbox = client.get("/api/proceedings/C1/inbox/suggestions").json()
    links = [row for row in inbox["results"] if row["source"] == "proposal"
             and row["item"]["payload"].get("proposition_local_id") == "P1709"]
    row, = links
    assert row["id"] == proposals[a].pk and row["also_received_as"] == [b]
    assert row["status_note"] == f"Also received as {b}"
    count = client.get("/api/proceedings/C1/inbox/suggestions", {"count_only": 1}).json()["suggested"]
    assert count == inbox["counts"]["suggested"]

    credit, = _credits(_search(client), a, b)
    assert credit["proposal_id"] == proposals[a].pk and credit["also_received_as"] == [b]

    accept = "/api/proceedings/C1/ai/proposals/{}/accept"
    assert client.post(accept.format(proposals[a].pk), {}, format="json").status_code == 200
    refused = client.post(accept.format(proposals[b].pk), {}, format="json")
    assert refused.status_code == 409, refused.content
    assert f"already linked to that proposition through {a}" in refused.content.decode()
    assert EvidenceUse.objects.filter(proposition__local_id="P1709").count() == 1
    proposals[b].refresh_from_db()
    assert proposals[b].status == Proposal.Status.PENDING

    inbox = client.get("/api/proceedings/C1/inbox/suggestions").json()
    left, = [r for r in inbox["results"] if r["source"] == "proposal" and r["status"] == "suggested"
             and r["item"]["payload"].get("proposition_local_id") == "P1709"]
    assert left["id"] == proposals[b].pk and left["status_note"] == f"Already linked through {a}, the same file"


def test_issue_matrix_counts_one_passage_of_identical_bytes_once(user, client, receipt_case, monkeypatch):
    first, second = _twins(user)
    proposals = _independent_proposals(user, client, monkeypatch)
    # Both desktops accepted offline before they met: two uses exist after sync and are kept.
    monkeypatch.setattr(evidence_link_proposals, "twin_uses", lambda *args: [])
    monkeypatch.setattr(use_services, "twins", lambda *args: [])
    for proposal in proposals.values():
        response = client.post(f"/api/proceedings/C1/ai/proposals/{proposal.pk}/accept", {}, format="json")
        assert response.status_code == 200, response.content
    monkeypatch.undo()
    assert EvidenceUse.objects.filter(proposition__local_id="P1709").count() == 2

    matrix = client.get("/api/proceedings/C1/analysis/issue-matrix", {"claim": "A1709"}).json()["claims"][0]
    receipt = next(link["proposition"] for link in matrix["propositions"] if link["proposition"]["local_id"] == "P1709")
    row, = receipt["evidence"]["context"]
    assert row["also_received_as"] == [second.evidence_item.label]
    assert receipt["counts"]["context"]["uses"] == 1
    assert receipt["counts"]["context"]["distinct_sources"] == 1


def test_item_shows_only_visible_twins(user, client, receipt_case):
    first, second = _twins(user)
    a, b = first.evidence_item, second.evidence_item
    assert duplicates_in_case(user, receipt_case, b) == [a.label]
    detail = client.get(f"/api/proceedings/C1/evidence/{b.label}").json()
    assert detail["duplicate_of"] == [a.label]

    UseGrant.objects.filter(acquisition__evidence_item=a).update(status=UseGrant.Status.REVOKED)
    assert duplicates_in_case(user, receipt_case, b) == []
    assert client.get(f"/api/proceedings/C1/evidence/{b.label}").json()["duplicate_of"] == []
    UseGrant.objects.filter(acquisition__evidence_item=a).update(status=UseGrant.Status.APPROVED)

    EvidenceItem.objects.filter(pk=a.pk).update(trashed_at="2026-12-01T00:00:00Z")
    assert client.get(f"/api/proceedings/C1/evidence/{b.label}").json()["duplicate_of"] == []


def _forced_twin_uses(user, client, case, monkeypatch):
    """Two desktops accepted the same passage through different items offline; both uses survive sync."""
    first, second = _twins(user)
    proposals = _independent_proposals(user, client, monkeypatch)
    monkeypatch.setattr(evidence_link_proposals, "twin_uses", lambda *args: [])
    monkeypatch.setattr(use_services, "twins", lambda *args: [])
    for proposal in proposals.values():
        assert client.post(f"/api/proceedings/C1/ai/proposals/{proposal.pk}/accept", {}, format="json").status_code == 200
    claim = ClaimIssue.objects.get(proceeding=case, local_id="A1709")
    uses = list(EvidenceUse.objects.filter(proposition__local_id="P1709").order_by("pk"))
    for use in uses:  # and each also linked the passage straight to the allegation
        use_services.create_use(proceeding=use.proceeding, claim=claim, anchor=use.anchor, direction="supports",
                                explanation="", user=user, acquisition_id=use.acquisition_id)
    monkeypatch.undo()
    return first, second


def test_claim_brief_and_claim_list_count_and_list_twin_uses_once(user, client, receipt_case, monkeypatch):
    first, second = _forced_twin_uses(user, client, receipt_case, monkeypatch)
    a, b = first.evidence_item.label, second.evidence_item.label
    assert EvidenceUse.objects.filter(proceeding=receipt_case).count() == 4
    brief = client.get("/api/proceedings/C1/claims/A1709/brief").json()
    direct = [row for row in brief["evidence_uses"] if row["claim"] == "A1709"]
    derived = [row for row in brief["evidence_uses"] if row["claim"] is None]
    assert len(direct) == len(derived) == 1
    for row in direct + derived:
        assert row["label"] == a and row["also_received_as"] == [b]
        assert row["also_received_note"] == f"Also received as {b}"
    claims = client.get("/api/proceedings/C1/claims").json()
    assert next(c for c in claims if c["local_id"] == "A1709")["evidence"]["supports"] == 1


def test_manual_link_of_a_twin_passage_is_refused_with_the_existing_use(user, client, receipt_case):
    first, second = _twins(user)
    result = _search(client)
    credit, = _credits(result, first.evidence_item.label)
    anchor = evidence_link_proposals.Anchor.objects.get(pk=credit["anchor_id"])
    linked = client.post("/api/proceedings/C1/evidence-uses", {
        "claim": "A1709", "anchor_id": anchor.pk, "direction": "supports",
    }, format="json")
    assert linked.status_code == 201, linked.content
    twin = _same_passage(user, anchor, second)
    for target in ({"claim": "A1709"}, {"proposition": "P1708"}):
        if "proposition" in target:
            assert client.post("/api/proceedings/C1/evidence-uses", {
                **target, "anchor_id": anchor.pk, "direction": "context"}, format="json").status_code == 201
        refused = client.post("/api/proceedings/C1/evidence-uses", {
            **target, "anchor_id": twin.pk, "direction": "supports",
        }, format="json")
        assert refused.status_code == 409, refused.content
        body = refused.json()
        word = "allegation" if "claim" in target else "proposition"
        assert body["detail"] == (f"This passage is already linked to that {word} through {first.evidence_item.label}, "
                                  "which holds the same file. Open the existing link instead.")
        assert body["code"] == "same_file_linked" and body["existing_use"]["label"] == first.evidence_item.label
        assert body["existing_use"]["anchor_id"] == anchor.pk
    assert not EvidenceUse.objects.filter(anchor=twin).exists()
    # Another passage of the twin, or the same passage for another allegation, still links normally.
    other = ClaimIssue.objects.create(proceeding=receipt_case, local_id="A1800", title="Other")
    assert client.post("/api/proceedings/C1/evidence-uses", {
        "claim": other.local_id, "anchor_id": twin.pk, "direction": "supports"}, format="json").status_code == 201
