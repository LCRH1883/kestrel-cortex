from caseorg_core.chronology.models import Event, EventAccount
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_legal.arguments.models import EvidenceUse

from .test_evidence_matching import FIXTURES, _search, receipt_case  # noqa: F401


def test_credit_event_is_a_separate_review_with_header_and_original_row(user, client, receipt_case):
    ledger = ingest(user, (FIXTURES / "ledger.csv").read_bytes(), "ledger.csv")
    process(ledger)
    candidate, = _search(client)["candidates"]
    root = "/api/proceedings/C1"
    assert client.post(f"{root}/ai/proposals/{candidate['proposal_id']}/accept", {}, format="json").status_code == 200
    use = EvidenceUse.objects.get(anchor_id=candidate["anchor_id"])
    body = {"use_id": use.pk, "claim": "A1709"}
    base = f"{root}/analysis/suggestions"
    result = client.post(f"{base}/rules", body, format="json")
    assert result.status_code == 200, result.content
    assert result.json() == client.post(f"{base}/rules", body, format="json").json()
    url = f"{base}/{result.json()['local_id']}"
    pending = client.get(url).json()
    assert pending["kind"] == "event"
    assert pending["payload"]["date"]["time"] == "11:32"
    assert pending["payload"]["date"]["date_text"].endswith("-07:00")
    assert len(pending["citations"]) == 2
    preview = {entry["label"]: entry["value"] for entry in pending["preview"]}
    assert "one account" in preview["Creates"] and "ledger row" in preview["Creates"]
    assert "11:32" in preview["Date"]
    assert "first_credit_local" in pending["citations"][1]["quote"]
    # A synchronized second citation from the same reading cannot stand in for the header.
    from .models import GraphSuggestion
    suggestion = GraphSuggestion.objects.get(proceeding=receipt_case, local_id=result.json()["local_id"])
    heading = suggestion.citations.order_by("order").last()
    original = heading.anchor_id
    suggestion.citations.filter(pk=heading.pk).update(anchor_id=use.anchor_id)
    assert client.get(url).status_code == 404
    suggestion.citations.filter(pk=heading.pk).update(anchor_id=original)
    assert not Event.objects.filter(description__contains="R-1709").exists()
    review = client.post(f"{url}/review", {"revision": pending["revision"], "action": "accept"}, format="json")
    assert review.status_code == 200, review.content
    event = Event.objects.get(description__contains="R-1709")
    assert event.time.strftime("%H:%M") == "11:32" and not event.timezone
    assert EventAccount.objects.get(event=event).evidence_use_id == use.pk
    assert event.claim_links.get().claim.local_id == "A1709"
    graph_url = f"{root}/analysis/graph?root=use:{use.pk}&depth=2"
    graph = client.get(graph_url)
    assert graph.status_code == 200, graph.content
    nodes = {node["id"]: node for node in graph.json()["nodes"]}
    assert f"event:{event.pk}" in nodes and f"prop:{use.proposition_id}" in nodes
    assert f"anchor={use.anchor_id}" in nodes[f"anchor:{use.anchor_id}"]["href"]
    # A hearing grant for the same copy cannot replace the original litigation purpose.
    UseGrant.objects.create(acquisition=use.acquisition, proceeding=receipt_case, purpose=UseGrant.Purpose.HEARING,
                            status=UseGrant.Status.APPROVED)
    UseGrant.objects.filter(acquisition=use.acquisition, purpose="litigation").update(status="revoked")
    assert client.get(url).status_code == 404
    assert client.get(graph_url).status_code == 404
    assert client.post(f"{base}/rules", body, format="json").status_code == 404


def test_match_existing_event_is_pinned_and_reviewed_once(user, client, receipt_case):
    from caseorg_core.chronology.models import ClaimEvent, EventLink
    from caseorg_core.cases.models import Proceeding

    process(ingest(user, (FIXTURES / "ledger.csv").read_bytes(), "ledger.csv"))
    candidate, = _search(client)["candidates"]
    root = "/api/proceedings/C1"
    assert client.post(f"{root}/ai/proposals/{candidate['proposal_id']}/accept", {}, format="json").status_code == 200
    use = EvidenceUse.objects.get(anchor_id=candidate["anchor_id"])
    event = Event.objects.create(description="Bank entry", precision="unknown", created_by=user, is_synthetic=True)
    EventLink.objects.create(event=event, proceeding=Proceeding.objects.get(code="C1"))
    body = {"use_id": use.pk, "claim": "A1709", "event_id": event.pk, "role": "earlier_context"}
    base = f"{root}/analysis/suggestions"
    result = client.post(f"{base}/rules", body, format="json")
    assert result.status_code == 200, result.content
    assert result.json() == client.post(f"{base}/rules", body, format="json").json()
    assert not ClaimEvent.objects.filter(event=event).exists()
    url = f"{base}/{result.json()['local_id']}"
    pending = client.get(url).json()
    assert pending["kind"] == "claim_event"
    review = client.post(f"{url}/review", {
        "revision": pending["revision"], "action": "accept", "edits": {"role": "later_context"},
    }, format="json")
    assert review.status_code == 200, review.content
    assert ClaimEvent.objects.get(event=event).role == "later_context"
    assert client.get(url).status_code == 200
    UseGrant.objects.filter(acquisition=use.acquisition).update(status="revoked")
    assert client.get(url).status_code == 404


def test_opted_in_acceptance_proposes_only_one_account_for_shared_row(
    user, client, receipt_case, django_capture_on_commit_callbacks,
):
    from .models import GraphSuggestion
    from .services import link_jobs, link_timeline

    process(ingest(user, (FIXTURES / "ledger.csv").read_bytes(), "ledger.csv"))
    root = "/api/proceedings/C1"
    link_jobs.set_enabled(receipt_case, user, True)
    for fact in ("P1709", "P1708"):
        row, = _search(client, proposition_local_id=fact)["candidates"]
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"{root}/ai/proposals/{row['proposal_id']}/accept", {}, format="json")
            assert response.status_code == 200, response.content
        suggestion = GraphSuggestion.objects.get(proceeding=receipt_case, rule=link_timeline.RULE)
        assert suggestion.status == GraphSuggestion.Status.PROPOSED
        assert suggestion.payload["date"]["time"] == "11:32"
        assert not Event.objects.filter(description__contains="R-1709").exists()
    assert EvidenceUse.objects.filter(proposition__local_id__in=("P1709", "P1708")).count() == 2


def test_opt_out_before_commit_suppresses_automatic_credit_review(
    user, client, receipt_case, django_capture_on_commit_callbacks,
):
    from .models import GraphSuggestion
    from .services import link_jobs, link_timeline

    process(ingest(user, (FIXTURES / "ledger.csv").read_bytes(), "ledger.csv"))
    link_jobs.set_enabled(receipt_case, user, True)
    row, = _search(client)["candidates"]
    with django_capture_on_commit_callbacks(execute=True):
        result = client.post(f"/api/proceedings/C1/ai/proposals/{row['proposal_id']}/accept", {}, format="json")
        assert result.status_code == 200
        link_jobs.set_enabled(receipt_case, user, False)
        link_jobs.set_enabled(receipt_case, user, True)
    assert not GraphSuggestion.objects.filter(rule=link_timeline.RULE).exists()
    assert EvidenceUse.objects.filter(anchor_id=row["anchor_id"]).exists()
