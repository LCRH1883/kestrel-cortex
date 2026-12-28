"""Tests for the Agent Proposals framework, propose_* MCP tools, accept/edit/reject API, and security guards."""

from __future__ import annotations

import json
from datetime import date

from caseorg_core.ai.mcp_server import handle_jsonrpc_message
from caseorg_core.ai.models import (
    AgentEvent,
    AgentPrivilegeOverride,
    AgentRun,
    AiProfile,
    McpToken,
    Proposal,
    Snippet,
)
from caseorg_core.ai.tests import ai_world  # noqa: F401 - pytest fixture
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import ClaimIssue, Party, Position, ProceedingParty
from caseorg_core.chronology.models import Event, EventLink, Precision
from caseorg_core.citations.models import Anchor, SourceComment
from caseorg_core.documents.models import Acquisition, EvidenceItem, UseGrant
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.review.models import ItemTag, Restriction
from caseorg_core.tasks.models import Task
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import Argument, EvidenceUse


def _mcp_call(raw_token: str, tool_name: str, arguments: dict, req_id: int = 1) -> tuple[dict, bool]:
    resp = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        },
        raw_token=raw_token,
    )
    assert resp is not None and "result" in resp, resp
    result = resp["result"]
    body = json.loads(result["content"][0]["text"])
    return body, bool(result.get("isError"))


def test_task_and_event_proposals_require_explicit_review(ai_world):
    client, user, proceeding = ai_world["client"], ai_world["user"], ai_world["C1"]
    _, token = McpToken.mint(name="planning", created_by=user, proceeding=proceeding)
    base = "/api/proceedings/C1/ai/proposals"
    task_count = Task.objects.count()
    event_count = Event.objects.count()
    anchor_id = ai_world["anchor_pub"]["id"]

    task, error = _mcp_call(token, "propose_task", {"title": "Check delivery", "due_date": "2026-12-31"})
    assert not error and task["status"] == "pending"
    event, error = _mcp_call(token, "propose_event", {
        "title": "Delivery", "description": "A parcel arrived", "anchor_id": anchor_id,
    })
    assert not error and event["status"] == "pending"
    _, error = _mcp_call(token, "propose_event", {
        "title": "Bad date", "description": "A parcel arrived", "anchor_id": anchor_id, "date_start": "2026-02-30",
    })
    assert error
    _, error = _mcp_call(token, "propose_event", {"title": "Uncited", "description": "A parcel arrived"})
    assert error
    assert Task.objects.count() == task_count
    assert Event.objects.count() == event_count
    assert client.get(f"{base}?status=pending").json()["pending_count"] == 2

    response = client.post(f"{base}/{task['proposal_id']}/accept", {"title": "Check parcel delivery"}, format="json")
    assert response.status_code == 200, response.json()
    saved_task = Task.objects.get(proceeding=proceeding, title="Check parcel delivery")
    assert saved_task.due_date == date(2026, 12, 31)
    assert saved_task.status == Task.Status.TODO

    stored = Proposal.objects.get(pk=event["proposal_id"])
    assert stored.citations[0]["anchor_id"] == anchor_id
    # A replica can assign a different local ID. The stable source identity governs review.
    stored.citations = [{**stored.citations[0], "anchor_id": 0}]
    stored.save(update_fields=["citations"])
    view = client.get(f"{base}/{event['proposal_id']}").json()
    assert view["citations"][0]["anchor_id"] == anchor_id
    response = client.post(f"{base}/{event['proposal_id']}/accept", {}, format="json")
    assert response.status_code == 200, response.json()
    saved_event = Event.objects.get(description="A parcel arrived")
    assert saved_event.precision == Precision.UNKNOWN
    assert EventLink.objects.filter(proceeding=proceeding, event=saved_event).exists()
    assert saved_event.accounts.get().anchor_id == anchor_id

    from caseorg_core.sync import hooks
    from caseorg_core.sync.identity import uuid_for

    from caseorg_core.sync.export_scope import ExportScope

    handler = hooks.snapshot_handler(Proposal)
    if handler:
        assert handler.prepare(stored, None, ExportScope(user), None, {})
        scope = ExportScope(user)
        scope._item_ok[Anchor.objects.get(pk=anchor_id).version.evidence_item_id] = False
        assert not handler.prepare(stored, None, scope, None, {})

    for proposed, record in ((event, saved_event), (task, saved_task)):
        result = Proposal.objects.get(pk=proposed["proposal_id"])
        assert result.created_object_id == str(uuid_for(record))
        assert "id" not in result.created_summary
        url = f"{base}/{result.pk}"
        view = client.get(url).json()
        assert view["created_object_id"] == str(record.pk)
        assert view["created_summary"]["id"] == record.pk
        # Numeric PKs from older installations must never resolve by coincidence.
        result.created_object_id = str(record.pk)
        result.save(update_fields=["created_object_id"])
        assert client.get(url).json()["created_object_id"] == ""
        change = {"model": "ai.Proposal", "fields": {"kind": result.kind}}
        caps = set(hooks.capabilities())
        assert hooks.supports_batch([change], caps)
        assert not hooks.supports_batch([change], caps - {"planning-results-v1"})


def test_mcp_propose_tools_only_create_pending_proposals_and_accept_applies_all_kinds(ai_world):  # noqa: F811
    client = ai_world["client"]
    user = ai_world["user"]
    c1 = ai_world["C1"]
    anchor_pub_id = ai_world["anchor_pub"]["id"]

    # Ensure a ProceedingParty exists for position proposals
    party = Party.objects.create(name="Acme Contracting Ltd.", short_name="Acme")
    ProceedingParty.objects.create(proceeding=c1, party=party, role="Defendant", side=ProceedingParty.Side.OPPOSING)

    _, raw_token = McpToken.mint(
        name="proposals-test",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
    )

    # Record baseline counts of every real domain table
    counts_before = {
        "claim": ClaimIssue.objects.count(),
        "position": Position.objects.count(),
        "argument": Argument.objects.count(),
        "evidence_use": EvidenceUse.objects.count(),
        "comment": SourceComment.objects.count(),
        "item_tag": ItemTag.objects.count(),
        "draft": WorkingDocument.objects.count(),
        "snippet": Snippet.objects.count(),
    }

    # Call all 8 propose_* MCP tools
    calls = [
        ("propose_claim", {"title": "Late delivery of invoices", "summary": "Invoices arrived 30 days late", "rationale": "Found in EV-9501"}),
        ("propose_position", {"claim_local_id": "A12", "party_name": "Acme Contracting Ltd.", "stance": "denies", "text": "Denies any delay", "rationale": "Draft defense"}),
        ("propose_argument", {"claim_local_id": "A12", "title": "Approval was never signed", "body": "The March 10 email proves pending status.", "side": "ours"}),
        ("propose_evidence_use", {"claim_local_id": "A12", "anchor_id": anchor_pub_id, "role": "supports", "note": "Directly confirms pending approval"}),
        ("propose_comment", {"anchor_id": anchor_pub_id, "body": "Check signature line on page 1", "title": "Verify signature"}),
        ("propose_tag", {"label": "EV-9501", "tag_name": "key-invoice", "rationale": "Core invoice evidence"}),
        ("propose_draft", {"title": "Summary of March 10 approval", "content": "# Summary\n\nApproval remained pending.", "kind": "note"}),
        ("propose_snippet", {"title": "March 10 pending approval", "body": "Director had not signed.", "anchor_ids": [anchor_pub_id], "kind": "quote"}),
    ]

    proposal_ids: dict[str, int] = {}
    for idx, (tool_name, args) in enumerate(calls, start=1):
        res, is_err = _mcp_call(raw_token, tool_name, args, req_id=idx)
        assert not is_err, (tool_name, res)
        assert res["status"] == "pending"
        proposal_ids[res["kind"]] = res["proposal_id"]

    # CRITICAL INVARIANT: zero real domain records were created before explicit human acceptance!
    assert ClaimIssue.objects.count() == counts_before["claim"]
    assert Position.objects.count() == counts_before["position"]
    assert Argument.objects.count() == counts_before["argument"]
    assert EvidenceUse.objects.count() == counts_before["evidence_use"]
    assert SourceComment.objects.count() == counts_before["comment"]
    assert ItemTag.objects.count() == counts_before["item_tag"]
    assert WorkingDocument.objects.count() == counts_before["draft"]
    assert Snippet.objects.count() == counts_before["snippet"]

    # List API returns all 8 pending proposals and pending_count == 8
    list_resp = client.get("/api/proceedings/C1/ai/proposals?status=pending")
    assert list_resp.status_code == 200
    assert list_resp.json()["pending_count"] == 8
    assert len(list_resp.json()["proposals"]) == 8

    # Accept claim with edit-before-accept!
    claim_pid = proposal_ids["claim"]
    acc_claim = client.post(
        f"/api/proceedings/C1/ai/proposals/{claim_pid}/accept",
        {
            "title": "Edited: Late delivery of invoices",
            "payload": {
                "title": "Edited: Late delivery of invoices",
                "local_id": "P99",
                "summary": "Edited summary",
                "claim_type": "claim",
            },
            "review_notes": "Tightened wording",
        },
        format="json",
    )
    assert acc_claim.status_code == 200, acc_claim.content
    body = acc_claim.json()
    assert body["proposal"]["status"] == "accepted"
    assert body["proposal"]["created_object_type"] == "cases.ClaimIssue"
    assert body["created"]["local_id"] == "P99"
    assert ClaimIssue.objects.filter(proceeding=c1, local_id="P99", title="Edited: Late delivery of invoices").exists()

    # Double-accept returns 409 Conflict
    dup = client.post(f"/api/proceedings/C1/ai/proposals/{claim_pid}/accept", {}, format="json")
    assert dup.status_code == 409

    # Accept all remaining 7 kinds as-is
    expected_types = {
        "position": "cases.Position",
        "argument": "arguments.Argument",
        "evidence_use": "arguments.EvidenceUse",
        "comment": "citations.SourceComment",
        "tag": "review.ItemTag",
        "draft": "drafts.WorkingDocument",
        "snippet": "ai.Snippet",
    }
    for kind, expected_obj_type in expected_types.items():
        pid = proposal_ids[kind]
        resp = client.post(f"/api/proceedings/C1/ai/proposals/{pid}/accept", {"review_notes": f"ok {kind}"}, format="json")
        assert resp.status_code == 200, (kind, resp.content)
        data = resp.json()
        assert data["proposal"]["status"] == "accepted"
        assert data["proposal"]["created_object_type"] == expected_obj_type
        assert data["proposal"]["created_object_id"]

    duplicate, failed = _mcp_call(raw_token, "propose_evidence_use", dict(calls)["propose_evidence_use"])
    assert failed and duplicate["status"] == 409
    comment = Proposal.objects.get(pk=proposal_ids["comment"])
    assert comment.created_summary["label"] == "EV-9501" and comment.created_summary["anchor_id"] == anchor_pub_id
    assert comment.citations[0]["anchor_id"] == anchor_pub_id

    # Verify real domain objects now exist
    assert Position.objects.count() == counts_before["position"] + 1
    assert Argument.objects.count() == counts_before["argument"] + 1
    assert EvidenceUse.objects.count() == counts_before["evidence_use"] + 1
    assert SourceComment.objects.count() == counts_before["comment"] + 1
    assert ItemTag.objects.count() == counts_before["item_tag"] + 1
    assert WorkingDocument.objects.count() == counts_before["draft"] + 1
    assert Snippet.objects.count() == counts_before["snippet"] + 1
    assert Snippet.objects.order_by("-id").first().status == Snippet.Status.APPROVED

    # Audit events recorded for creation and acceptance
    assert AuditEvent.objects.filter(action=actions.AI_PROPOSAL_CREATED).count() == 8
    assert AuditEvent.objects.filter(action=actions.AI_PROPOSAL_ACCEPTED).count() == 8


def test_reject_proposal_records_audit_and_leaves_domain_untouched(ai_world):  # noqa: F811
    client = ai_world["client"]
    user = ai_world["user"]
    c1 = ai_world["C1"]

    _, raw_token = McpToken.mint(
        name="reject-test",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
    )
    claims_before = ClaimIssue.objects.count()
    res, is_err = _mcp_call(raw_token, "propose_claim", {"title": "Speculative claim"})
    assert not is_err
    pid = res["proposal_id"]

    rej = client.post(
        f"/api/proceedings/C1/ai/proposals/{pid}/reject",
        {"review_notes": "Not supported by pleadings"},
        format="json",
    )
    assert rej.status_code == 200, rej.content
    assert rej.json()["proposal"]["status"] == "rejected"
    assert rej.json()["proposal"]["review_notes"] == "Not supported by pleadings"
    assert ClaimIssue.objects.count() == claims_before
    assert AuditEvent.objects.filter(action=actions.AI_PROPOSAL_REJECTED).exists()

    # Rejecting or accepting an already-rejected proposal returns 409
    assert client.post(f"/api/proceedings/C1/ai/proposals/{pid}/reject", {}, format="json").status_code == 409
    assert client.post(f"/api/proceedings/C1/ai/proposals/{pid}/accept", {}, format="json").status_code == 409


def test_proposals_enforce_scope_privilege_sealed_and_post_proposal_revocation(ai_world):  # noqa: F811
    client = ai_world["client"]
    user = ai_world["user"]
    c1 = ai_world["C1"]
    priv_anchor_id = ai_world["anchor_priv"]["id"]
    pub_anchor_id = ai_world["anchor_pub"]["id"]
    priv_item = EvidenceItem.objects.get(label="EV-9502")
    pub_item = EvidenceItem.objects.get(label="EV-9501")

    # Create a sealed item + anchor and an ungranted item + anchor
    pub_anchor = Anchor.objects.select_related("version__evidence_item").get(pk=pub_anchor_id)
    sealed_item = EvidenceItem.objects.create(label="EV-9598", title="Sealed exhibit", created_by=user)
    sealed_ver = sealed_item.versions.create(number=1, blob=pub_anchor.version.blob, created_by=user)
    sealed_acq = Acquisition.objects.create(
        evidence_item=sealed_item, blob=pub_anchor.version.blob, created_by=user
    )
    UseGrant.objects.create(acquisition=sealed_acq, proceeding=c1, status=UseGrant.Status.APPROVED)
    Restriction.objects.create(item=sealed_item, category=Restriction.Category.SEALED, created_by=user)
    sealed_anchor = Anchor.objects.create(version=sealed_ver, kind=Anchor.Kind.PAGES, page_start=1, page_end=1, created_by=user)

    ungranted_item = EvidenceItem.objects.create(label="EV-9599", title="Ungranted inbox exhibit", created_by=user)
    ungranted_ver = ungranted_item.versions.create(number=1, blob=pub_anchor.version.blob, created_by=user)
    ungranted_anchor = Anchor.objects.create(version=ungranted_ver, kind=Anchor.Kind.PAGES, page_start=1, page_end=1, created_by=user)

    # 1. Hosted MCP token without override REFUSES privileged, sealed, and ungranted items
    _, raw_hosted = McpToken.mint(
        name="hosted-no-override",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
    )
    for tool_name, args in [
        ("propose_tag", {"label": "EV-9502", "tag_name": "priv-tag"}),
        ("propose_comment", {"anchor_id": priv_anchor_id, "body": "priv comment"}),
        ("propose_evidence_use", {"claim_local_id": "A12", "anchor_id": priv_anchor_id}),
        ("propose_snippet", {"title": "Priv", "body": "Priv", "anchor_ids": [priv_anchor_id]}),
        ("propose_tag", {"label": "EV-9598", "tag_name": "sealed-tag"}),
        ("propose_comment", {"anchor_id": sealed_anchor.id, "body": "sealed comment"}),
        ("propose_tag", {"label": "EV-9599", "tag_name": "ungranted-tag"}),
        ("propose_comment", {"anchor_id": ungranted_anchor.id, "body": "ungranted comment"}),
    ]:
        res, is_err = _mcp_call(raw_hosted, tool_name, args)
        assert is_err is True, (tool_name, args, res)
        # An item that is not in the case at all is simply not found: its existence is not disclosed.
        assert res.get("status") == (404 if args.get("label") == "EV-9599" else 403)

    # 2. Hosted MCP token WITH AgentPrivilegeOverride covering EV-9502 still refuses EV-9502,
    #    but STILL refuses sealed (EV-9598) and ungranted (EV-9599)!
    override = AgentPrivilegeOverride.objects.create(
        proceeding=c1,
        user=user,
        agent_id="claude",
        provider_name="Anthropic",
        reason="One-run review of EV-9502",
        evidence_item_ids=[priv_item.id, sealed_item.id, ungranted_item.id],
    )
    _, raw_override = McpToken.mint(
        name="hosted-with-override",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
        privilege_override=override,
    )
    ok_res, ok_err = _mcp_call(raw_override, "propose_comment", {"anchor_id": priv_anchor_id, "body": "Allowed via override"})
    assert ok_err is True, ok_res
    assert ok_res["status"] == 403

    for tool_name, args in [
        ("propose_tag", {"label": "EV-9598", "tag_name": "still-sealed"}),
        ("propose_comment", {"anchor_id": sealed_anchor.id, "body": "still sealed"}),
        ("propose_tag", {"label": "EV-9599", "tag_name": "still-ungranted"}),
        ("propose_comment", {"anchor_id": ungranted_anchor.id, "body": "still ungranted"}),
    ]:
        res, is_err = _mcp_call(raw_override, tool_name, args)
        assert is_err is True, (tool_name, args, res)
        assert res.get("status") == (404 if args.get("label") == "EV-9599" else 403)

    # 3. Post-proposal revocation/sealing: create valid proposals on EV-9501, then seal EV-9501 -> accept MUST refuse!
    p_comment, err1 = _mcp_call(raw_hosted, "propose_comment", {"anchor_id": pub_anchor_id, "body": "Will be sealed"})
    p_tag, err2 = _mcp_call(raw_hosted, "propose_tag", {"label": "EV-9501", "tag_name": "will-be-sealed"})
    p_use, err3 = _mcp_call(raw_hosted, "propose_evidence_use", {"claim_local_id": "A12", "anchor_id": pub_anchor_id})
    p_snip, err4 = _mcp_call(raw_hosted, "propose_snippet", {"title": "Will be sealed", "body": "Body", "anchor_ids": [pub_anchor_id]})
    p_event, err5 = _mcp_call(raw_hosted, "propose_event", {
        "title": "Will be sealed", "description": "A parcel arrived", "anchor_id": pub_anchor_id,
    })
    assert not any([err1, err2, err3, err4, err5])

    # Seal EV-9501 AFTER the proposals were created
    Restriction.objects.create(item=pub_item, category=Restriction.Category.SEALED, created_by=user)

    comments_before = SourceComment.objects.count()
    tags_before = ItemTag.objects.count()
    uses_before = EvidenceUse.objects.count()
    snippets_before = Snippet.objects.count()

    events_before = Event.objects.count()
    for p_res in (p_comment, p_tag, p_use, p_snip, p_event):
        acc = client.post(f"/api/proceedings/C1/ai/proposals/{p_res['proposal_id']}/accept", {}, format="json")
        assert acc.status_code == 403, (p_res, acc.content)
        # Proposal remains pending and no domain object was created
        assert Proposal.objects.get(pk=p_res["proposal_id"]).status == Proposal.Status.PENDING

    assert SourceComment.objects.count() == comments_before
    assert ItemTag.objects.count() == tags_before
    assert EvidenceUse.objects.count() == uses_before
    assert Snippet.objects.count() == snippets_before
    assert Event.objects.count() == events_before


def test_mcp_proposal_links_agent_run_and_appends_proposal_event(ai_world):  # noqa: F811
    client = ai_world["client"]
    user = ai_world["user"]
    c1 = ai_world["C1"]

    tok, raw_tok = McpToken.mint(
        name="run-linked",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
    )
    run = AgentRun.objects.create(
        run_id="run_test_proposals_01",
        proceeding=c1,
        user=user,
        agent_id="claude",
        model_id="claude-sonnet",
        prompt="Identify key claims",
        status=AgentRun.Status.RUNNING,
        mcp_token=tok,
    )

    res, is_err = _mcp_call(raw_tok, "propose_claim", {"title": "Linked claim from run"})
    assert not is_err, res

    proposal = Proposal.objects.get(pk=res["proposal_id"])
    assert proposal.run_id == run.id

    ev = AgentEvent.objects.filter(run=run, kind=AgentEvent.Kind.PROPOSAL).first()
    assert ev is not None
    assert ev.payload["proposal_id"] == proposal.id
    assert ev.payload["kind"] == "claim"

    # Filtering proposals by run_id works and AgentRun API reports proposal_count == 1
    by_run = client.get(f"/api/proceedings/C1/ai/proposals?run_id={run.run_id}")
    assert by_run.status_code == 200
    assert [p["id"] for p in by_run.json()["proposals"]] == [proposal.id]

    AgentEvent.objects.create(run=run, seq=ev.seq + 1, kind="status", summary="Synthetic")
    runs_resp = client.get("/api/proceedings/C1/ai/runs")
    assert runs_resp.status_code == 200
    matching = [r for r in runs_resp.json() if r["run_id"] == run.run_id]
    assert len(matching) == 1
    assert matching[0]["proposal_count"] == 1 and matching[0]["event_count"] == 2


def test_revoked_citation_blocks_edited_accept_but_allows_rejection(ai_world):
    client = ai_world["client"]
    proposal = Proposal.objects.create(
        proceeding=ai_world["C1"], kind="deadline", title="Synthetic confidential detail",
        created_by=ai_world["user"], payload={"date": "2031-06-04", "from": "EV-9501"},
        citations=[{"label": "EV-9502", "version": 1, "quote": "Synthetic confidential detail"}],
    )
    url = f"/api/proceedings/C1/ai/proposals/{proposal.pk}"
    assert UseGrant.objects.filter(acquisition__evidence_item__label="EV-9502").update(status="revoked")
    response = client.post(f"{url}/accept", {"payload": proposal.payload}, format="json")
    assert response.status_code == 403
    result = client.post(f"{url}/reject", {}, format="json").json()["proposal"]
    assert result["status"] == "rejected"
    assert not result["payload"] and not result["citations"]
    assert "Synthetic confidential detail" not in str(result)
