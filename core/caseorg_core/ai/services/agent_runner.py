"""Managed agent CLI runner: queueing, per-run privilege overrides, sandboxed execution, and event streaming."""

from __future__ import annotations

import json
import logging
import os
import secrets
import selectors
import subprocess
import time
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core import audit
from caseorg_core.ai.models import (
    AgentEvent,
    AgentPrivilegeOverride,
    AgentRun,
    AgentRuntimeConfig,
    AiProfile,
    McpToken,
)
from caseorg_core.ai.services import agent_launch, agent_registry, agent_runtime, model_catalog
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.review import policy

logger = logging.getLogger(__name__)


class AgentRunError(Exception):
    """Validation or lifecycle error for a managed agent run."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _next_event_seq(run: AgentRun) -> int:
    last = AgentEvent.objects.filter(run=run).aggregate(m=Max("seq")).get("m")
    return (last or 0) + 1


def append_event(
    run: AgentRun,
    kind: str,
    summary: str = "",
    payload: dict[str, Any] | None = None,
) -> AgentEvent:
    return AgentEvent.objects.create(
        run=run,
        seq=_next_event_seq(run),
        kind=kind,
        summary=(summary or "")[:300],
        payload=payload or {},
    )


def create_privilege_override(
    user,
    proceeding: Proceeding,
    *,
    agent_id: str,
    reason: str,
    evidence_item_ids: list[int] | None = None,
    document_version_ids: list[int] | None = None,
) -> AgentPrivilegeOverride:
    """Validate and create an append-only AgentPrivilegeOverride.

    Sealed items and items without an approved grant in ``proceeding`` are strictly refused.
    """
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise AgentRunError("A non-empty reason is required to override privilege for a run.", 400)

    entry = agent_registry.get_agent_entry(agent_id)
    if entry is None:
        raise AgentRunError(f"Unknown agent_id: {agent_id!r}.", 400)

    item_ids = list(dict.fromkeys(int(x) for x in (evidence_item_ids or [])))
    ver_ids = list(dict.fromkeys(int(x) for x in (document_version_ids or [])))
    if not item_ids and not ver_ids:
        raise AgentRunError(
            "Select at least one evidence item or document version for the privilege override.", 400
        )

    for item_id in item_ids:
        item = EvidenceItem.objects.filter(pk=item_id).first()
        if item is None:
            raise AgentRunError(f"Evidence item {item_id} was not found.", 400)
        decision = policy.decide(user, proceeding, item=item, destination=policy.UI)
        if not decision.allowed:
            if decision.reason_code == policy.SEALED:
                raise AgentRunError(
                    f"Evidence item {item.label} is sealed; sealed items cannot be overridden.", 400
                )
            raise AgentRunError(
                f"Evidence item {item.label} does not have an approved grant in {proceeding.code}; "
                "ungranted items cannot be overridden.",
                400,
            )

    for ver_id in ver_ids:
        version = DocumentVersion.objects.select_related("evidence_item").filter(pk=ver_id).first()
        if version is None:
            raise AgentRunError(f"Document version {ver_id} was not found.", 400)
        decision = policy.decide(user, proceeding, version=version, destination=policy.UI)
        if not decision.allowed:
            if decision.reason_code == policy.SEALED:
                raise AgentRunError(
                    f"Document version {version.evidence_item.label} v{version.number} is sealed; "
                    "sealed items cannot be overridden.",
                    400,
                )
            raise AgentRunError(
                f"Document version {version.evidence_item.label} v{version.number} does not have an approved "
                f"grant in {proceeding.code}; ungranted items cannot be overridden.",
                400,
            )

    override = AgentPrivilegeOverride.objects.create(
        proceeding=proceeding,
        user=user,
        agent_id=entry.id,
        provider_name=entry.provider_name,
        reason=clean_reason,
        evidence_item_ids=item_ids,
        document_version_ids=ver_ids,
    )
    audit.record(
        user,
        actions.AGENT_PRIVILEGE_OVERRIDE,
        proceeding=proceeding,
        target=("agent privilege override", override.id, f"{entry.display_name} ({entry.provider_name})"),
        detail={
            "agent_id": entry.id,
            "provider_name": entry.provider_name,
            "evidence_item_ids": item_ids,
            "document_version_ids": ver_ids,
            "reason": clean_reason[:500],
        },
    )
    return override


def enqueue_agent_run(
    user,
    proceeding: Proceeding,
    *,
    agent_id: str,
    prompt: str,
    model_id: str = "",
    reasoning_effort: str = "",
    fast_mode: bool = False,
    auth_method: str = AgentRun.AuthMethod.API_KEY,
    allow_file_tools: bool = False,
    allow_web_search: bool = False,
    persist_session: bool = False,
    timeout_s: int = 300,
    max_turns: int = 15,
    privilege_override_payload: dict[str, Any] | None = None,
    require_binary: bool = True,
) -> AgentRun:
    """Validate confinement, optional privilege override, and enqueue a managed AgentRun in Django Q."""
    entry = agent_registry.get_agent_entry(agent_id)
    if entry is None:
        raise AgentRunError(f"Unknown agent_id: {agent_id!r}. Choose claude, codex, or gemini.", 400)

    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise AgentRunError("Prompt is required.", 400)

    if auth_method not in (AgentRun.AuthMethod.API_KEY, AgentRun.AuthMethod.SUBSCRIPTION):
        raise AgentRunError(f"Invalid auth_method: {auth_method!r}.", 400)

    cfg = AgentRuntimeConfig.load()
    eff_file_tools = bool(allow_file_tools and cfg.allow_scratch_file_tools)
    eff_web_search = bool(allow_web_search and cfg.allow_web_search)
    eff_persist = bool(persist_session and cfg.persist_cli_sessions)

    how = agent_launch.enforcement(entry.id, file_tools=eff_file_tools)
    if not how.enforced:
        raise agent_launch.AgentLaunchRefused(how.detail)

    if require_binary and agent_registry.detect_agent_binary(entry.id) is None:
        raise AgentRunError(
            f"{entry.display_name} CLI ({entry.binary_name}) is not installed or not on PATH.", 400
        )

    bounded_timeout = max(10, min(int(timeout_s or 300), 1800))
    bounded_turns = max(1, min(int(max_turns or 15), 100))

    with transaction.atomic():
        override = None
        if privilege_override_payload is not None:
            override = create_privilege_override(
                user,
                proceeding,
                agent_id=entry.id,
                reason=str(privilege_override_payload.get("reason") or ""),
                evidence_item_ids=privilege_override_payload.get("evidence_item_ids") or [],
                document_version_ids=privilege_override_payload.get("document_version_ids") or [],
            )

        clean_model = (model_id or "").strip()[:200]
        eff_fast = bool(fast_mode and model_catalog.supports_fast_mode(entry.id, clean_model))
        run_id = f"run-{secrets.token_hex(8)}"
        run = AgentRun.objects.create(
            run_id=run_id,
            proceeding=proceeding,
            user=user,
            agent_id=entry.id,
            model_id=clean_model,
            reasoning_effort=model_catalog.normalize_reasoning_effort(reasoning_effort),
            fast_mode=eff_fast,
            auth_method=auth_method,
            prompt=clean_prompt,
            status=AgentRun.Status.QUEUED,
            allow_file_tools=eff_file_tools,
            allow_web_search=eff_web_search,
            persist_session=eff_persist,
            enforced_by=how.enforced_by,
            privilege_override=override,
            timeout_s=bounded_timeout,
            max_turns=bounded_turns,
        )
        append_event(run, AgentEvent.Kind.STATUS, "Run queued", {"enforced_by": how.enforced_by})
        audit.record(
            user,
            actions.AGENT_RUN_STARTED,
            proceeding=proceeding,
            target=("agent run", run.run_id, entry.display_name),
            detail={
                "agent_id": entry.id,
                "model_id": run.model_id,
                "reasoning_effort": run.reasoning_effort,
                "fast_mode": run.fast_mode,
                "auth_method": run.auth_method,
                "enforced_by": run.enforced_by,
                "privilege_override_id": override.id if override else None,
            },
        )
        run_pk = run.pk
        transaction.on_commit(
            lambda: async_task(
                "caseorg_core.ai.services.agent_runner.run_agent_task",
                run_pk,
                task_name=f"agent-run:{run_id}",
            )
        )
    return run


def cancel_agent_run(run: AgentRun, user) -> AgentRun:
    """Mark a queued or running AgentRun as cancelled."""
    if run.status not in (AgentRun.Status.QUEUED, AgentRun.Status.RUNNING):
        return run
    now = timezone.now()
    AgentRun.objects.filter(
        pk=run.pk,
        status__in=(AgentRun.Status.QUEUED, AgentRun.Status.RUNNING),
    ).update(status=AgentRun.Status.CANCELLED, finished_at=now)
    run.refresh_from_db()
    append_event(run, AgentEvent.Kind.STATUS, "Cancellation requested")
    audit.record(
        user,
        actions.AGENT_RUN_CANCELLED,
        proceeding=run.proceeding,
        target=("agent run", run.run_id, run.agent_id),
        detail={"agent_id": run.agent_id},
    )
    return run


def parse_cli_output_line(agent_id: str, raw_line: str) -> dict[str, Any] | None:
    """Parse one stdout line from a managed agent CLI into a normalized event dict."""
    line = (raw_line or "").strip()
    if not line:
        return None
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return {
            "kind": AgentEvent.Kind.MESSAGE,
            "summary": line[:300],
            "payload": {"text": line},
            "cli_session_id": "",
            "final_answer": "",
        }
    if not isinstance(data, dict):
        text = str(data)
        return {
            "kind": AgentEvent.Kind.MESSAGE,
            "summary": text[:300],
            "payload": {"value": data},
            "cli_session_id": "",
            "final_answer": "",
        }

    session_id = str(data.get("session_id") or data.get("thread_id") or "").strip()
    ev_type = str(data.get("type") or "").strip()

    # Final result envelope (Claude Code / Gemini CLI)
    if ev_type == "result":
        result_text = str(data.get("result") or data.get("text") or data.get("response") or "").strip()
        is_err = bool(data.get("is_error"))
        return {
            "kind": AgentEvent.Kind.ERROR if is_err else AgentEvent.Kind.MESSAGE,
            "summary": (result_text or "Run finished")[:300],
            "payload": data,
            "cli_session_id": session_id,
            "final_answer": "" if is_err else result_text,
        }

    # Explicit error event (including Codex CLI `turn.failed`)
    if ev_type in ("error", "turn.failed"):
        raw_err = data.get("error")
        nested_msg = raw_err.get("message") if isinstance(raw_err, dict) else raw_err
        msg = str(data.get("message") or nested_msg or "Agent error")
        return {
            "kind": AgentEvent.Kind.ERROR,
            "summary": msg[:300],
            "payload": data,
            "cli_session_id": session_id,
            "final_answer": "",
        }

    # Tool call / tool result events (Gemini / generic)
    if ev_type in ("tool_use", "tool_call"):
        tool_name = str(data.get("tool_name") or data.get("name") or "tool")
        return {
            "kind": AgentEvent.Kind.TOOL_CALL,
            "summary": f"Tool call: {tool_name}"[:300],
            "payload": data,
            "cli_session_id": session_id,
            "final_answer": "",
        }
    if ev_type == "tool_result":
        tool_name = str(data.get("tool_name") or data.get("name") or "tool")
        return {
            "kind": AgentEvent.Kind.TOOL_RESULT,
            "summary": f"Tool result: {tool_name}"[:300],
            "payload": data,
            "cli_session_id": session_id,
            "final_answer": "",
        }

    # Claude Code assistant/user message envelope with content blocks
    message = data.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), list):
        blocks = message["content"]
        texts: list[str] = []
        for blk in blocks:
            if not isinstance(blk, dict):
                continue
            btype = blk.get("type")
            if btype == "tool_use":
                name = str(blk.get("name") or "tool")
                return {
                    "kind": AgentEvent.Kind.TOOL_CALL,
                    "summary": f"Tool call: {name}"[:300],
                    "payload": {"name": name, "input": blk.get("input"), "id": blk.get("id")},
                    "cli_session_id": session_id,
                    "final_answer": "",
                }
            if btype == "tool_result":
                return {
                    "kind": AgentEvent.Kind.TOOL_RESULT,
                    "summary": f"Tool result ({blk.get('tool_use_id') or 'mcp'})"[:300],
                    "payload": blk,
                    "cli_session_id": session_id,
                    "final_answer": "",
                }
            if btype == "text" and blk.get("text"):
                texts.append(str(blk["text"]))
        joined = "\n".join(texts).strip()
        if joined:
            return {
                "kind": AgentEvent.Kind.MESSAGE,
                "summary": joined[:300],
                "payload": data,
                "cli_session_id": session_id,
                "final_answer": joined if ev_type == "assistant" else "",
            }

    # Codex CLI item.completed envelope
    if ev_type == "item.completed" and isinstance(data.get("item"), dict):
        item = data["item"]
        item_type = str(item.get("type") or "")
        if item_type == "mcp_tool_call":
            tool_name = str(item.get("tool") or item.get("name") or "mcp")
            return {
                "kind": AgentEvent.Kind.TOOL_CALL,
                "summary": f"Tool call: {tool_name}"[:300],
                "payload": item,
                "cli_session_id": session_id,
                "final_answer": "",
            }
        text = str(item.get("text") or "").strip()
        if text:
            return {
                "kind": AgentEvent.Kind.MESSAGE,
                "summary": text[:300],
                "payload": item,
                "cli_session_id": session_id,
                "final_answer": text if item_type == "agent_message" else "",
            }

    # Generic text/content message
    text = str(data.get("content") or data.get("text") or "").strip()
    if text:
        return {
            "kind": AgentEvent.Kind.MESSAGE,
            "summary": text[:300],
            "payload": data,
            "cli_session_id": session_id,
            "final_answer": text if ev_type == "message" and data.get("role") == "assistant" else "",
        }

    if ev_type in ("system", "init", "thread.started", "turn.started", "turn.completed"):
        return {
            "kind": AgentEvent.Kind.STATUS,
            "summary": f"{agent_id}: {ev_type}"[:300],
            "payload": data,
            "cli_session_id": session_id,
            "final_answer": "",
        }

    return {
        "kind": AgentEvent.Kind.MESSAGE,
        "summary": (ev_type or "event")[:300],
        "payload": data,
        "cli_session_id": session_id,
        "final_answer": "",
    }


def _redact_token(text: str, raw_token: str) -> str:
    if raw_token and raw_token in text:
        return text.replace(raw_token, "[REDACTED]")
    return text


def _terminate_process(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except (subprocess.TimeoutExpired, OSError):
        try:
            proc.kill()
            proc.wait(timeout=3)
        except OSError:
            pass


def run_agent_task(
    run_pk: int,
    *,
    binary_override: str | None = None,
    mcp_url_override: str | None = None,
) -> None:
    """Django Q worker task that runs one managed CLI inside the sandbox with an external HTTP MCP token."""
    run = (
        AgentRun.objects.select_related("proceeding", "user", "privilege_override")
        .filter(pk=run_pk)
        .first()
    )
    if run is None:
        return
    if run.status == AgentRun.Status.CANCELLED:
        return

    now = timezone.now()
    updated = AgentRun.objects.filter(pk=run.pk, status=AgentRun.Status.QUEUED).update(
        status=AgentRun.Status.RUNNING,
        started_at=now,
    )
    if not updated:
        return
    run.refresh_from_db()
    append_event(run, AgentEvent.Kind.STATUS, "Run started")

    entry = agent_registry.get_agent_entry(run.agent_id)
    token: McpToken | None = None
    proc: subprocess.Popen[str] | None = None
    final_status = AgentRun.Status.FAILED
    final_answer = ""
    cli_session_id = ""
    error_detail = ""
    exit_code: int | None = None

    try:
        if entry is None:
            raise AgentRunError(f"Unknown agent_id: {run.agent_id!r}.")

        binary = binary_override or (
            str(b) if (b := agent_registry.detect_agent_binary(run.agent_id)) is not None else None
        )
        if not binary:
            raise AgentRunError(
                f"{entry.display_name} CLI ({entry.binary_name}) is not installed on this machine."
            )

        scratch_dir = agent_runtime.prepare_run_scratch(run.run_id)
        mcp_url = (mcp_url_override or getattr(settings, "AGENT_MCP_URL", "http://127.0.0.1:8000/mcp")).strip()

        # Mint the short-lived per-run McpToken right before spawn so the raw bearer
        # token is NEVER persisted in the Django Q queue table or in AgentRun/AgentEvent.
        token_ttl = max(int(run.timeout_s or 300) + 300, 1800)
        token, raw_token = McpToken.mint(
            name=f"agent-run:{run.run_id}",
            created_by=run.user,
            destination=AiProfile.Destination.HOSTED_AI,
            proceeding=run.proceeding,
            expires_at=timezone.now() + timedelta(seconds=token_ttl),
            privilege_override=run.privilege_override,
        )
        AgentRun.objects.filter(pk=run.pk).update(mcp_token=token)
        run.mcp_token = token

        spec = agent_runtime.build_cli_launch_spec(
            run.agent_id,
            run.run_id,
            scratch_dir=scratch_dir,
            allow_file_tools=run.allow_file_tools,
            allow_web_search=run.allow_web_search,
            persist_session=run.persist_session,
            mcp_url=mcp_url,
            mcp_token_env_var="CASEORG_MCP_TOKEN",
            model_id=run.model_id or None,
            reasoning_effort=run.reasoning_effort or None,
            fast_mode=bool(run.fast_mode),
            max_turns=run.max_turns,
            prompt=run.prompt,
        )
        enforced_by = spec["effective_capabilities"]["enforced_by"]
        if run.enforced_by != enforced_by:
            AgentRun.objects.filter(pk=run.pk).update(enforced_by=enforced_by)
            run.enforced_by = enforced_by

        child_env = dict(spec["env"])
        child_env["CASEORG_MCP_TOKEN"] = raw_token
        if run.auth_method == AgentRun.AuthMethod.API_KEY:
            api_key_val = (os.environ.get(entry.env_api_key_name) or "").strip()
            if api_key_val:
                child_env[entry.env_api_key_name] = api_key_val

        argv = list(spec["wrapper"]) + [str(binary)] + list(spec["flags"])
        proc = subprocess.Popen(
            argv,
            cwd=spec["cwd"],
            env=child_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        deadline = time.monotonic() + float(run.timeout_s or 300)
        last_cancel_check = time.monotonic()
        cancelled = False
        timed_out = False

        sel = selectors.DefaultSelector()
        assert proc.stdout is not None
        assert proc.stderr is not None
        sel.register(proc.stdout, selectors.EVENT_READ, data="stdout")
        sel.register(proc.stderr, selectors.EVENT_READ, data="stderr")
        stderr_chunks: list[str] = []
        stderr_bytes = 0
        max_stderr_bytes = 65536
        open_streams = 2
        try:
            while open_streams > 0:
                now_mono = time.monotonic()
                if now_mono >= deadline:
                    timed_out = True
                    _terminate_process(proc)
                    break
                if now_mono - last_cancel_check >= 0.4:
                    last_cancel_check = now_mono
                    cur_status = AgentRun.objects.filter(pk=run.pk).values_list("status", flat=True).first()
                    if cur_status == AgentRun.Status.CANCELLED:
                        cancelled = True
                        _terminate_process(proc)
                        break
                events = sel.select(timeout=0.2)
                if not events:
                    if proc.poll() is not None:
                        # Drain any remaining buffered stdout/stderr lines
                        for leftover in proc.stdout:
                            parsed = parse_cli_output_line(run.agent_id, _redact_token(leftover, raw_token))
                            if parsed:
                                if parsed["cli_session_id"]:
                                    cli_session_id = parsed["cli_session_id"]
                                if parsed["final_answer"]:
                                    final_answer = parsed["final_answer"]
                                append_event(run, parsed["kind"], parsed["summary"], parsed["payload"])
                        for err_line in proc.stderr:
                            if stderr_bytes < max_stderr_bytes:
                                stderr_chunks.append(err_line)
                                stderr_bytes += len(err_line)
                        break
                    continue
                for key, _mask in events:
                    stream = key.fileobj
                    if key.data == "stdout":
                        line = stream.readline()
                        if line == "":
                            sel.unregister(stream)
                            open_streams -= 1
                            continue
                        parsed = parse_cli_output_line(run.agent_id, _redact_token(line, raw_token))
                        if parsed:
                            if parsed["cli_session_id"]:
                                cli_session_id = parsed["cli_session_id"]
                            if parsed["final_answer"]:
                                final_answer = parsed["final_answer"]
                            append_event(run, parsed["kind"], parsed["summary"], parsed["payload"])
                    else:
                        err_line = stream.readline()
                        if err_line == "":
                            sel.unregister(stream)
                            open_streams -= 1
                            continue
                        if stderr_bytes < max_stderr_bytes:
                            stderr_chunks.append(err_line)
                            stderr_bytes += len(err_line)
        finally:
            sel.close()

        exit_code = proc.wait(timeout=5)
        stderr_text = _redact_token("".join(stderr_chunks).strip(), raw_token)

        # Re-check cancellation flag in case cancel arrived just as the process exited
        if not cancelled:
            cur_status = AgentRun.objects.filter(pk=run.pk).values_list("status", flat=True).first()
            if cur_status == AgentRun.Status.CANCELLED:
                cancelled = True

        if cancelled:
            final_status = AgentRun.Status.CANCELLED
            error_detail = "Cancelled by user."
        elif timed_out:
            final_status = AgentRun.Status.FAILED
            error_detail = f"Agent run timed out after {run.timeout_s} seconds."
        elif exit_code == 0:
            final_status = AgentRun.Status.COMPLETED
        else:
            final_status = AgentRun.Status.FAILED
            error_detail = stderr_text[:2000] or f"Agent CLI exited with code {exit_code}."

    except agent_launch.AgentLaunchRefused as exc:
        final_status = AgentRun.Status.REFUSED
        error_detail = str(exc)
    except Exception as exc:
        logger.exception("Agent run %s failed", run.run_id)
        final_status = AgentRun.Status.FAILED
        error_detail = str(exc)[:2000]
    finally:
        if proc is not None:
            _terminate_process(proc)
        if token is not None:
            McpToken.objects.filter(pk=token.pk, revoked_at__isnull=True).update(revoked_at=timezone.now())
        agent_runtime.cleanup_run_scratch(
            run.run_id,
            agent_id=run.agent_id,
            persist_session=run.persist_session,
        )
        finished_at = timezone.now()
        AgentRun.objects.filter(pk=run.pk).update(
            status=final_status,
            cli_session_id=cli_session_id[:200],
            final_answer=final_answer,
            error_detail=error_detail,
            exit_code=exit_code,
            finished_at=finished_at,
        )
        if final_status == AgentRun.Status.COMPLETED:
            append_event(run, AgentEvent.Kind.STATUS, "Run completed", {"exit_code": exit_code})
        elif final_status == AgentRun.Status.CANCELLED:
            append_event(run, AgentEvent.Kind.STATUS, "Run cancelled", {"exit_code": exit_code})
        else:
            append_event(
                run,
                AgentEvent.Kind.ERROR,
                (error_detail or f"Run {final_status}")[:300],
                {"status": final_status, "exit_code": exit_code},
            )
        audit.record(
            run.user,
            actions.AGENT_RUN_CANCELLED if final_status == AgentRun.Status.CANCELLED else actions.AGENT_RUN_FINISHED,
            proceeding=run.proceeding,
            target=("agent run", run.run_id, run.agent_id),
            detail={
                "agent_id": run.agent_id,
                "status": final_status,
                "exit_code": exit_code,
            },
        )
