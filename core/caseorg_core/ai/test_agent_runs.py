"""Tests for managed AgentRun lifecycle, external HTTP MCP bridge, and per-run AgentPrivilegeOverride."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.utils import timezone
from django_q.models import OrmQ

from caseorg_core.ai.models import AgentEvent, AgentPrivilegeOverride, AgentRun, AiProfile, McpToken
from caseorg_core.ai.services import agent_runner, landlock_exec
from caseorg_core.ai.tests import PRIVILEGED_TEXT, PUBLIC_TEXT, ai_world  # noqa: F401 - pytest fixture
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review import policy
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture


def _post_mcp(client: Client, payload: dict, *, token: str):
    return client.post(
        "/mcp",
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )


# ------------------------------------------------------------------ 1. Append-only guard


def test_agent_privilege_override_is_append_only_in_orm_and_postgres(ai_world):  # noqa: F811
    user = ai_world["user"]
    c1 = ai_world["C1"]
    priv_item = EvidenceItem.objects.get(label="EV-9502")

    with pytest.raises(ValueError, match="non-empty reason"):
        AgentPrivilegeOverride.objects.create(
            proceeding=c1,
            user=user,
            agent_id="claude",
            provider_name="Anthropic",
            reason="   ",
            evidence_item_ids=[priv_item.id],
        )

    ov = AgentPrivilegeOverride.objects.create(
        proceeding=c1,
        user=user,
        agent_id="claude",
        provider_name="Anthropic",
        reason="One-run review of counsel letter",
        evidence_item_ids=[priv_item.id],
    )

    # ORM refuses update and delete
    ov.reason = "Tampered reason"
    with pytest.raises(ValueError, match="append-only"):
        ov.save()
    with pytest.raises(ValueError, match="append-only"):
        ov.delete()

    # PostgreSQL trigger refuses raw SQL UPDATE and DELETE
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(
                    "UPDATE ai_agentprivilegeoverride SET reason = %s WHERE id = %s",
                    ["Tampered via SQL", ov.id],
                )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("DELETE FROM ai_agentprivilegeoverride WHERE id = %s", [ov.id])

    # SET LOCAL caseorg.allow_synthetic_purge = 'on' permits DELETE for synthetic reset,
    # while UPDATE remains strictly refused.
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("SET LOCAL caseorg.allow_synthetic_purge = 'on'")
                cur.execute(
                    "UPDATE ai_agentprivilegeoverride SET reason = %s WHERE id = %s",
                    ["Still refused", ov.id],
                )

    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SET LOCAL caseorg.allow_synthetic_purge = 'on'")
            ov.delete(allow_synthetic_purge=True)

    assert not AgentPrivilegeOverride.objects.filter(pk=ov.pk).exists()


# ------------------------------------------------------------------ 2. Policy + MCP override enforcement


def test_legacy_override_cannot_release_privileged_items_to_mcp(
    ai_world,  # noqa: F811
):
    raw_client = Client()
    api_client = ai_world["client"]
    user = ai_world["user"]
    c1 = ai_world["C1"]

    # Create additional synthetic items:
    # - EV-9503: privileged (DISPUTED), NOT in override
    # - EV-9504: sealed item (with approved grant in C1)
    # - EV-9505: ungranted item (grant revoked in C1)
    make_source(user, c1, "EV-9503", [("DISPUTED PRIVILEGE MEMO: keep confidential.", "embedded")])
    make_source(user, c1, "EV-9504", [("SEALED COURT ORDER: strictly hidden from all AI.", "embedded")])
    make_source(user, c1, "EV-9505", [("REVOKED GRANT DOC: no longer permitted in C1.", "embedded")])

    priv_listed = EvidenceItem.objects.get(label="EV-9502")
    priv_unlisted = EvidenceItem.objects.get(label="EV-9503")
    sealed_item = EvidenceItem.objects.get(label="EV-9504")
    ungranted_item = EvidenceItem.objects.get(label="EV-9505")

    PrivilegeAssessment.objects.create(
        item=priv_unlisted,
        proceeding=c1,
        state=PrivilegeAssessment.State.DISPUTED,
        grounds=[PrivilegeAssessment.Ground.LITIGATION],
        private_rationale="Disputed privilege",
        reviewer=user,
        reviewed_at=timezone.now(),
    )
    Restriction.objects.create(
        item=sealed_item,
        category=Restriction.Category.SEALED,
        audience=Restriction.Audience.ALL,
        active=True,
        created_by=user,
    )
    UseGrant.objects.filter(acquisition__evidence_item=ungranted_item, proceeding=c1).update(
        status=UseGrant.Status.REVOKED
    )

    # Default hosted_ai token refuses privileged item EV-9502
    _, raw_default = McpToken.mint(
        name="default-hosted",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
    )
    resp_denied = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9502", "version": 1, "page": 1}},
        },
        token=raw_default,
    )
    assert resp_denied.status_code == 200
    assert resp_denied.json()["result"]["isError"] is True
    assert "privilege_asserted" in resp_denied.json()["result"]["content"][0]["text"]

    # Create an override covering EV-9502 (and deliberately inject sealed/ungranted IDs into a raw override
    # to prove policy.decide STILL refuses them even if an override row somehow names them!).
    ov = AgentPrivilegeOverride.objects.create(
        proceeding=c1,
        user=user,
        agent_id="claude",
        provider_name="Anthropic",
        reason="Explicit one-run review of EV-9502",
        evidence_item_ids=[priv_listed.id, sealed_item.id, ungranted_item.id],
    )
    _, raw_override = McpToken.mint(
        name="override-hosted",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
        privilege_override=ov,
    )

    # Even a direct policy call with a historical waiver must deny access.
    dec = policy.decide(
        user,
        c1,
        item=priv_listed,
        destination=policy.HOSTED_AI,
        override_item_ids={priv_listed.id},
    )
    assert not dec.allowed and dec.reason_code == policy.PRIVILEGE_ASSERTED
    assert policy.PRIVILEGE_ASSERTED in dec.flags

    resp_with_waiver = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9502", "version": 1, "page": 1}},
        },
        token=raw_override,
    )
    assert resp_with_waiver.status_code == 200
    assert resp_with_waiver.json()["result"]["isError"] is True
    assert "CONFIDENTIAL ATTORNEY-CLIENT ADVICE" not in resp_with_waiver.json()["result"]["content"][0]["text"]

    # Unlisted privileged item EV-9503 is STILL REFUSED
    resp_unlisted = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9503", "version": 1, "page": 1}},
        },
        token=raw_override,
    )
    assert resp_unlisted.json()["result"]["isError"] is True
    assert "privilege_disputed" in resp_unlisted.json()["result"]["content"][0]["text"]

    # Sealed item EV-9504 is STILL REFUSED even though its ID was in override_item_ids!
    dec_sealed = policy.decide(
        user, c1, item=sealed_item, destination=policy.HOSTED_AI, override_item_ids={sealed_item.id}
    )
    assert dec_sealed.allowed is False and dec_sealed.reason_code == policy.SEALED
    resp_sealed = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9504", "version": 1, "page": 1}},
        },
        token=raw_override,
    )
    assert resp_sealed.json()["result"]["isError"] is True

    # Ungranted item EV-9505 is STILL REFUSED even though its ID was in override_item_ids!
    dec_ungranted = policy.decide(
        user, c1, item=ungranted_item, destination=policy.HOSTED_AI, override_item_ids={ungranted_item.id}
    )
    assert dec_ungranted.allowed is False and dec_ungranted.reason_code == policy.NO_GRANT
    resp_ungranted = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9505", "version": 1, "page": 1}},
        },
        token=raw_override,
    )
    assert resp_ungranted.json()["result"]["isError"] is True

    # Override from ANOTHER proceeding does NOT apply in C1
    other_proc = Proceeding.objects.create(code="C-OTHER", title="Other case")
    other_ov = AgentPrivilegeOverride.objects.create(
        proceeding=other_proc,
        user=user,
        agent_id="claude",
        provider_name="Anthropic",
        reason="Other proceeding override",
        evidence_item_ids=[priv_listed.id],
    )
    _, raw_other_ov = McpToken.mint(
        name="wrong-proc-override",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
        privilege_override=other_ov,
    )
    resp_wrong_proc = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9502", "version": 1, "page": 1}},
        },
        token=raw_other_ov,
    )
    assert resp_wrong_proc.json()["result"]["isError"] is True

    # API rejects creating an AgentPrivilegeOverride that names a sealed or ungranted item (HTTP 400)
    resp_api_sealed = api_client.post(
        "/api/proceedings/C1/ai/runs",
        {
            "agent_id": "claude",
            "prompt": "Summarize EV-9504",
            "privilege_override": {
                "reason": "Attempt sealed override",
                "evidence_item_ids": [sealed_item.id],
            },
        },
        format="json",
    )
    assert resp_api_sealed.status_code == 400
    assert "sealed" in resp_api_sealed.json()["detail"].lower() or "installed" in resp_api_sealed.json()["detail"].lower()


def test_disabled_account_cannot_start_queued_agent(ai_world, sandbox_places):
    user = ai_world["user"]
    run = AgentRun.objects.create(run_id="disabled-account", proceeding=ai_world["C1"],
                                  user=user, agent_id="claude", prompt="Synthetic question")
    user.is_active = False
    user.save(update_fields=["is_active"])
    agent_runner.run_agent_task(run.pk)
    run.refresh_from_db()
    assert "no longer active" in run.error_detail
    assert run.mcp_token_id is None


# ------------------------------------------------------------------ 3. Sandboxed runner, token lifecycle & cancellation


@pytest.fixture
def sandbox_places(settings, tmp_path):
    settings.VAULT_DIR = tmp_path / "vault"
    settings.BACKUP_DIR = tmp_path / "backups"
    settings.AGENT_DATA_DIR = tmp_path / "agent-data"
    settings.VAULT_DIR.mkdir(exist_ok=True)
    (settings.VAULT_DIR / "secret.bin").write_text("vault-secret-bytes")
    return tmp_path


def _install_fake_cli(agent_data_dir: Path, agent_id: str, script_body: str) -> Path:
    ver_dir = agent_data_dir / agent_id / "versions" / "1.0.0"
    ver_dir.mkdir(parents=True, exist_ok=True)
    cli_path = ver_dir / agent_id
    cli_path.write_text(f"#!{sys.executable}\n{script_body}\n", encoding="utf-8")
    os.chmod(cli_path, 0o755)
    return cli_path


@pytest.mark.skipif(landlock_exec.abi_version() < 1, reason="Linux Landlock is not available here")
def test_sandboxed_agent_run_external_mcp_bridge_token_redaction_and_cleanup(
    ai_world, sandbox_places, monkeypatch  # noqa: F811
):
    c1 = ai_world["C1"]
    client = ai_world["client"]
    monkeypatch.setenv("DJANGO_SECRET_KEY", "super-secret-django-key")
    monkeypatch.setenv("POSTGRES_PASSWORD", "super-secret-db-pass")

    fake_script = """
import json, os, pathlib, sys

args = sys.argv[1:]
cfg_path = args[args.index("--mcp-config") + 1]
cfg = json.loads(pathlib.Path(cfg_path).read_text())
mcp_url = cfg["mcpServers"]["cortex"]["url"]
tok = os.environ.get("CASEORG_MCP_TOKEN", "")

# Verify sandbox blocks /vault, host /tmp, and secrets
vault_denied = False
try:
    pathlib.Path("/vault").iterdir()
except OSError:
    vault_denied = True

host_tmp_denied = False
try:
    pathlib.Path("/tmp/_cortex_test_escape").write_text("x")
except OSError:
    host_tmp_denied = True

leaked_env = [k for k in ("DJANGO_SECRET_KEY", "POSTGRES_PASSWORD", "VAULT_DIR", "BACKUP_DIR") if k in os.environ]

print(json.dumps({"type": "system", "session_id": "sess-sandbox-42"}), flush=True)
print(json.dumps({
    "type": "tool_use",
    "tool_name": "search_case",
    "mcp_url": mcp_url,
    "has_token": bool(tok),
    "vault_denied": vault_denied,
    "host_tmp_denied": host_tmp_denied,
    "leaked_env": leaked_env,
}), flush=True)
# Deliberately echo the raw token to stdout to verify runner redacts it before saving!
print(json.dumps({
    "type": "result",
    "session_id": "sess-sandbox-42",
    "result": f"Found answer via {mcp_url} (token={tok})",
}), flush=True)
"""
    cli_path = _install_fake_cli(sandbox_places / "agent-data", "claude", fake_script)

    # Enqueue via API (mocking async_task so we inspect OrmQ and run synchronously)
    enqueued: list[tuple] = []
    monkeypatch.setattr(agent_runner, "async_task", lambda *a, **kw: enqueued.append((a, kw)))

    resp = client.post(
        "/api/proceedings/C1/ai/runs",
        {"agent_id": "claude", "prompt": "Find the invoice approval date"},
        format="json",
    )
    assert resp.status_code == 202, resp.json()
    run_data = resp.json()
    run_id = run_data["run_id"]
    run = AgentRun.objects.get(run_id=run_id)
    assert run.status == AgentRun.Status.QUEUED
    assert run.enforced_by == "os-sandbox"
    assert run.mcp_token is None  # token is NOT minted until task starts (never in OrmQ!)
    assert not OrmQ.objects.filter(payload__contains="co_mcp_").exists()

    # Execute the worker task inside the REAL Landlock sandbox
    agent_runner.run_agent_task(
        run.pk,
        binary_override=str(cli_path),
        mcp_url_override="http://127.0.0.1:8000/mcp",
    )

    run.refresh_from_db()
    assert run.status == AgentRun.Status.COMPLETED, run.error_detail
    assert run.exit_code == 0
    assert run.cli_session_id == "sess-sandbox-42"
    assert "[REDACTED]" in run.final_answer
    assert "co_mcp_" not in run.final_answer

    # Per-run McpToken was minted, attached, and automatically revoked on completion
    assert run.mcp_token is not None
    assert run.mcp_token.revoked_at is not None
    assert run.mcp_token.destination == AiProfile.Destination.HOSTED_AI
    assert run.mcp_token.proceeding_id == c1.id

    # Verify events captured inside sandbox
    events = list(run.events.order_by("seq"))
    tool_events = [e for e in events if e.kind == AgentEvent.Kind.TOOL_CALL]
    assert len(tool_events) == 1
    payload = tool_events[0].payload
    assert payload["mcp_url"] == "http://127.0.0.1:8000/mcp"
    assert payload["has_token"] is True
    assert payload["host_tmp_denied"] is True
    assert payload["leaked_env"] == []

    # Raw token never appears in any AgentEvent
    for ev in events:
        assert "co_mcp_" not in json.dumps(ev.payload)
        assert "co_mcp_" not in ev.summary

    # Per-run scratch, temp (with mcp-config JSON), and cache dirs are deleted on cleanup
    agent_root = sandbox_places / "agent-data"
    assert not (agent_root / "scratch" / run_id).exists()
    assert not (agent_root / "tmp" / run_id).exists()
    assert not (agent_root / "cache" / "runs" / run_id).exists()

    # API detail & list endpoints
    detail = client.get(f"/api/proceedings/C1/ai/runs/{run_id}").json()
    assert detail["status"] == "completed"
    assert len(detail["events"]) == len(events)


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(landlock_exec.abi_version() < 1, reason="Linux Landlock is not available here")
def test_agent_run_cancellation_terminates_process_revokes_token_and_cleans_scratch(
    ai_world, sandbox_places  # noqa: F811
):
    user = ai_world["user"]
    c1 = ai_world["C1"]

    slow_script = """
import json, time
print(json.dumps({"type": "system", "session_id": "sess-slow"}), flush=True)
for _ in range(60):
    time.sleep(0.25)
"""
    cli_path = _install_fake_cli(sandbox_places / "agent-data", "claude", slow_script)

    run = AgentRun.objects.create(
        run_id="run-cancel-test",
        proceeding=c1,
        user=user,
        agent_id="claude",
        prompt="Long running task",
        status=AgentRun.Status.QUEUED,
        enforced_by="os-sandbox",
        timeout_s=60,
    )

    t = threading.Thread(
        target=agent_runner.run_agent_task,
        args=(run.pk,),
        kwargs={"binary_override": str(cli_path), "mcp_url_override": "http://127.0.0.1:8000/mcp"},
    )
    t.start()

    # Wait until the run transitions to running
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        run.refresh_from_db()
        if run.status == AgentRun.Status.RUNNING:
            break
        time.sleep(0.1)
    assert run.status == AgentRun.Status.RUNNING

    agent_runner.cancel_agent_run(run, user)
    t.join(timeout=10)
    assert not t.is_alive()

    run.refresh_from_db()
    assert run.status == AgentRun.Status.CANCELLED
    assert run.mcp_token is not None and run.mcp_token.revoked_at is not None
    agent_root = sandbox_places / "agent-data"
    assert not (agent_root / "scratch" / run.run_id).exists()
    assert not (agent_root / "tmp" / run.run_id).exists()


def test_parse_cli_output_line_handles_codex_turn_failed():
    parsed = agent_runner.parse_cli_output_line(
        "codex",
        json.dumps({"type": "turn.failed", "error": {"message": "401 Unauthorized"}}),
    )
    assert parsed is not None
    assert parsed["kind"] == AgentEvent.Kind.ERROR
    assert "401 Unauthorized" in parsed["summary"]


def test_agents_registry_endpoint_and_override_list(ai_world, sandbox_places, monkeypatch):  # noqa: F811
    client = ai_world["client"]
    user = ai_world["user"]
    c1 = ai_world["C1"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-only")
    _install_fake_cli(sandbox_places / "agent-data", "claude", "print('ok')")

    reg = client.get("/api/ai/agents/registry")
    assert reg.status_code == 200
    body = reg.json()
    by_id = {a["id"]: a for a in body["agents"]}
    assert set(by_id) == {"claude", "codex", "gemini"}
    assert by_id["claude"]["available"] is True
    assert by_id["claude"]["has_api_key"] is True
    assert "sk-ant-test-only" not in json.dumps(body)  # NEVER leak key values

    # Privilege override list endpoint
    priv_item = EvidenceItem.objects.get(label="EV-9502")
    AgentPrivilegeOverride.objects.create(
        user=user, proceeding=c1, agent_id="claude", provider_name="Anthropic",
        reason="Audit check", evidence_item_ids=[priv_item.id]
    )
    ov_resp = client.get("/api/proceedings/C1/ai/privilege-overrides")
    assert ov_resp.status_code == 200
    rows = ov_resp.json()
    assert len(rows) == 1
    assert rows[0]["reason"] == "Audit check"
    assert rows[0]["evidence_labels"] == ["EV-9502"]


def test_missing_agent_binary_uses_the_registered_name_once(ai_world, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(agent_runner.agent_launch, "enforcement", lambda *a, **kw: SimpleNamespace(enforced=True))
    monkeypatch.setattr(agent_runner.agent_registry, "detect_agent_binary", lambda entry: None)
    for agent in ("codex", "gemini"):
        with pytest.raises(agent_runner.AgentRunError, match="not installed") as exc:
            agent_runner.enqueue_agent_run(ai_world["user"], ai_world["C1"], agent_id=agent, prompt="Synthetic")
        assert str(exc.value).count("CLI") == 1
