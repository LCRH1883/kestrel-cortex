"""REST API for managed AI agent runs, registry status, and per-run privilege overrides."""

from __future__ import annotations

from django.db.models import Count, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.ai.api import can_manage_ai_settings, change_saved_key
from caseorg_core.ai.models import AgentEvent, AgentPrivilegeOverride, AgentRun, AgentRuntimeConfig, Proposal
from caseorg_core.ai.services import (
    agent_continue,
    agent_installer,
    agent_launch,
    agent_registry,
    agent_runner,
    key_store,
    left_out_tools,
    model_catalog,
)
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope as doc_scope


class PrivilegeOverrideIn(serializers.Serializer):
    reason = serializers.CharField(max_length=2000)
    evidence_item_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, default=list
    )
    document_version_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, default=list
    )


class AgentRunIn(serializers.Serializer):
    agent_id = serializers.ChoiceField(choices=[(aid, aid) for aid in agent_registry.AGENT_IDS])
    prompt = serializers.CharField(max_length=12000)
    model_id = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    reasoning_effort = serializers.ChoiceField(
        choices=[("", "Default")] + [(e, e) for e in model_catalog.REASONING_EFFORTS],
        required=False,
        allow_blank=True,
        default="",
    )
    fast_mode = serializers.BooleanField(required=False, default=False)
    auth_method = serializers.ChoiceField(
        choices=AgentRun.AuthMethod.choices, required=False, default=AgentRun.AuthMethod.API_KEY
    )
    allow_file_tools = serializers.BooleanField(required=False, default=False)
    allow_web_search = serializers.BooleanField(required=False, default=False)
    persist_session = serializers.BooleanField(required=False, default=False)
    timeout_s = serializers.IntegerField(min_value=10, max_value=1800, required=False, default=300)
    max_turns = serializers.IntegerField(min_value=1, max_value=100, required=False, default=15)
    privilege_override = PrivilegeOverrideIn(required=False, allow_null=True, default=None)


class AgentRunContinueIn(serializers.Serializer):
    prompt = serializers.CharField(max_length=12000)
    auth_method = serializers.ChoiceField(choices=AgentRun.AuthMethod.choices, required=False, default=None,
                                          allow_null=True)


def _override_labels(proceeding, overrides):
    ids = {pk for row in overrides if row for pk in row.evidence_item_ids or []}
    return dict(doc_scope.visible_items(proceeding).filter(pk__in=ids).values_list("id", "label")) if ids else {}


def _serialize_override(override: AgentPrivilegeOverride | None, labels_by_id=None) -> dict | None:
    if override is None:
        return None
    item_ids = list(override.evidence_item_ids or [])
    if labels_by_id is None:
        labels_by_id = _override_labels(override.proceeding, [override])
    return {
        "id": override.id,
        "proceeding": override.proceeding.code,
        "user": override.user.username,
        "agent_id": override.agent_id,
        "provider_name": override.provider_name,
        "reason": override.reason,
        "evidence_item_ids": item_ids,
        "evidence_labels": [labels_by_id.get(i, f"#{i}") for i in item_ids],
        "document_version_ids": list(override.document_version_ids or []),
        "created_at": override.created_at.isoformat(),
    }


def _serialize_event(ev: AgentEvent) -> dict:
    return {
        "id": ev.id,
        "seq": ev.seq,
        "kind": ev.kind,
        "summary": ev.summary,
        # The places are named with the run, and only to a person who may see them.
        "payload": {} if ev.summary == left_out_tools.EVENT else ev.payload,
        "created_at": ev.created_at.isoformat(),
    }


def _serialize_run(run: AgentRun, *, include_events: bool = False, labels=None, user=None) -> dict:
    entry = agent_registry.get_agent_entry(run.agent_id)
    event_count = getattr(run, "event_count", None)
    if event_count is None:
        event_count = run.events.count()
    proposal_count = getattr(run, "proposal_count", None)
    if proposal_count is None:
        proposal_count = run.proposals.count()
    out = {
        "id": run.id,
        "run_id": run.run_id,
        "proceeding": run.proceeding.code,
        "user": run.user.username,
        "agent_id": run.agent_id,
        "agent_display_name": entry.display_name if entry else run.agent_id,
        "provider_name": entry.provider_name if entry else "",
        "model_id": run.model_id,
        "reasoning_effort": run.reasoning_effort,
        "fast_mode": bool(run.fast_mode),
        "auth_method": run.auth_method,
        "prompt": run.prompt,
        "status": run.status,
        "allow_file_tools": run.allow_file_tools,
        "allow_web_search": run.allow_web_search,
        "persist_session": run.persist_session,
        "enforced_by": run.enforced_by,
        "has_privilege_override": run.privilege_override_id is not None,
        "privilege_override": _serialize_override(run.privilege_override, labels),
        "continues": run.continues.run_id if run.continues_id else None,
        "cli_session_id": run.cli_session_id,
        "final_answer": run.final_answer,
        "error_detail": run.error_detail,
        "exit_code": run.exit_code,
        "timeout_s": run.timeout_s,
        "max_turns": run.max_turns,
        "event_count": event_count,
        "proposal_count": proposal_count,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "created_at": run.created_at.isoformat(),
    }
    if include_events:
        out["events"] = [_serialize_event(e) for e in run.events.all()]
        out.update(left_out_tools.of_run(user, run))
    return out


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def agents_registry(request: Request) -> Response:
    cfg = AgentRuntimeConfig.load()
    return Response(
        {
            "agents": agent_registry.agent_registry_status(cfg),
            "runtime_policy": {
                "allow_scratch_file_tools": cfg.allow_scratch_file_tools,
                "allow_web_search": cfg.allow_web_search,
                "persist_cli_sessions": cfg.persist_cli_sessions,
            },
        }
    )


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def agent_runs(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        # Separate aggregates avoid multiplying every event by every proposal on each poll.
        def count_for_run(model):
            counts = model.objects.filter(run_id=OuterRef("pk")).order_by().values("run_id").annotate(n=Count("*"))
            return Coalesce(Subquery(counts.values("n")), 0)

        qs = (
            AgentRun.objects.filter(proceeding=proceeding)
            .select_related("proceeding", "user", "continues", "privilege_override__proceeding", "privilege_override__user")
            .annotate(
                event_count=count_for_run(AgentEvent),
                proposal_count=count_for_run(Proposal),
            )[:50]
        )
        labels = _override_labels(proceeding, (r.privilege_override for r in qs))
        return Response([_serialize_run(r, labels=labels) for r in qs])

    form = AgentRunIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        run = agent_runner.enqueue_agent_run(
            request.user,
            proceeding,
            agent_id=data["agent_id"],
            prompt=data["prompt"],
            model_id=data["model_id"],
            reasoning_effort=data["reasoning_effort"],
            fast_mode=data["fast_mode"],
            auth_method=data["auth_method"],
            allow_file_tools=data["allow_file_tools"],
            allow_web_search=data["allow_web_search"],
            persist_session=data["persist_session"],
            timeout_s=data["timeout_s"],
            max_turns=data["max_turns"],
            privilege_override_payload=data.get("privilege_override"),
        )
    except agent_launch.AgentLaunchRefused as exc:
        return Response({"detail": str(exc)}, status=400)
    except agent_runner.AgentRunError as exc:
        return Response({"detail": str(exc)}, status=exc.status)

    run = (
        AgentRun.objects.select_related(
            "proceeding", "user", "continues", "privilege_override__proceeding", "privilege_override__user"
        )
        .prefetch_related("events")
        .get(pk=run.pk)
    )
    return Response(_serialize_run(run, include_events=True, user=request.user), status=202)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def agent_run_detail(request: Request, code: str, run_id: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    run = get_object_or_404(
        AgentRun.objects.select_related(
            "proceeding", "user", "continues", "privilege_override__proceeding", "privilege_override__user"
        ).prefetch_related("events"),
        proceeding=proceeding,
        run_id=run_id,
    )
    return Response(_serialize_run(run, include_events=True, user=request.user))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def agent_run_cancel(request: Request, code: str, run_id: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    run = get_object_or_404(
        AgentRun.objects.select_related(
            "proceeding", "user", "continues", "privilege_override__proceeding", "privilege_override__user"
        ).prefetch_related("events"),
        proceeding=proceeding,
        run_id=run_id,
    )
    agent_runner.cancel_agent_run(run, request.user)
    run.refresh_from_db()
    return Response(_serialize_run(run, include_events=True, user=request.user))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def agent_run_continue(request: Request, code: str, run_id: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    earlier = get_object_or_404(
        AgentRun.objects.select_related("proceeding", "continues"), proceeding=proceeding, run_id=run_id
    )
    form = AgentRunContinueIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        run = agent_runner.continue_agent_run(
            request.user, earlier, prompt=form.validated_data["prompt"],
            auth_method=form.validated_data["auth_method"],
        )
    except agent_continue.ContinueRefused as exc:
        return Response({"detail": str(exc)}, status=409)
    except agent_launch.AgentLaunchRefused as exc:
        return Response({"detail": str(exc)}, status=400)
    except agent_runner.AgentRunError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(_serialize_run(run, include_events=True, user=request.user), status=202)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def privilege_overrides(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    qs = (
        AgentPrivilegeOverride.objects.filter(proceeding=proceeding)
        .select_related("proceeding", "user")[:100]
    )
    labels = _override_labels(proceeding, qs)
    return Response([_serialize_override(o, labels) for o in qs])


def _require_agent_manage(request: Request, agent_id: str) -> tuple[agent_registry.AgentRegistryEntry | None, Response | None]:
    if not can_manage_ai_settings(request.user):
        return None, Response({"detail": "Staff permission is required to manage AI agents."}, status=403)
    entry = agent_registry.get_agent_entry(agent_id)
    if entry is None:
        return None, Response({"detail": f"Unknown agent: {agent_id}."}, status=404)
    return entry, None


@api_view(["POST", "DELETE"])
@permission_classes([IsAuthenticated])
def agent_install(request: Request, agent_id: str) -> Response:
    entry, err = _require_agent_manage(request, agent_id)
    if err is not None:
        return err
    assert entry is not None
    try:
        if request.method == "DELETE":
            agent_installer.uninstall_managed(entry.id)
            audit.record(
                request.user,
                actions.SETTINGS_AI,
                target=("agent", entry.id, entry.display_name),
                detail={"action": "uninstall_managed"},
            )
            return Response({"agent_id": entry.id, "install_state": agent_installer.get_install_state(entry.id)})
        state = agent_installer.start_install(entry.id)
        audit.record(
            request.user,
            actions.SETTINGS_AI,
            target=("agent", entry.id, entry.display_name),
            detail={"action": "install_managed"},
        )
        return Response({"agent_id": entry.id, "install_state": state}, status=202)
    except (agent_installer.AgentInstallError, agent_launch.AgentLaunchRefused) as exc:
        return Response({"detail": str(exc)}, status=400)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def agent_version(request: Request, agent_id: str) -> Response:
    """Use another version of the agent that is still on this computer."""
    entry, err = _require_agent_manage(request, agent_id)
    if err is not None:
        return err
    assert entry is not None
    version = request.data.get("version")
    try:
        state = agent_installer.use_version(entry.id, version if isinstance(version, str) else "")
    except (agent_installer.AgentInstallError, agent_launch.AgentLaunchRefused) as exc:
        return Response({"detail": str(exc)}, status=400)
    audit.record(
        request.user,
        actions.SETTINGS_AI,
        target=("agent", entry.id, entry.display_name),
        detail={"action": "use_version", "version": version},
    )
    return Response(
        {"agent_id": entry.id, "install_state": state, "kept_versions": agent_installer.kept_versions(entry.id)}
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def agent_login(request: Request, agent_id: str) -> Response:
    entry, err = _require_agent_manage(request, agent_id)
    if err is not None:
        return err
    assert entry is not None
    api_key = str((request.data or {}).get("api_key") or "").strip() or None
    if api_key and key_store.available():
        # This sign-in writes the key into the agent's own folder; this computer's password store keeps it instead.
        return Response({"detail": f"Save the key with the API key button. It is kept in {key_store.place()}."},
                        status=409)
    try:
        session = agent_installer.start_login(entry.id, api_key=api_key)
    except (agent_installer.AgentInstallError, agent_launch.AgentLaunchRefused) as exc:
        return Response({"detail": str(exc)}, status=400)
    audit.record(
        request.user,
        actions.SETTINGS_AI,
        target=("agent", entry.id, entry.display_name),
        detail={"action": "login_managed", "mode": "api_key" if api_key else "oauth"},
    )
    return Response(
        {
            "agent_id": entry.id,
            "login_session": session,
            "auth": agent_installer.check_auth_status(entry.id, force=bool(api_key)),
        }
    )


@api_view(["PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def agent_key(request: Request, agent_id: str) -> Response:
    """Save, replace or remove an agent's API key in this computer's keychain. The key is never returned."""
    entry, err = _require_agent_manage(request, agent_id)
    if err is not None:
        return err
    assert entry is not None
    refused = change_saved_key(request, key_store.agent_slot(entry.id))
    if refused is not None:
        return refused
    audit.record(
        request.user,
        actions.SETTINGS_AI,
        target=("agent", entry.id, entry.display_name),
        detail={"change": "key_removed" if request.method == "DELETE" else "key_saved"},
    )
    return Response({"agent_id": entry.id, "key": agent_registry.key_state(entry)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def agent_login_code(request: Request, agent_id: str) -> Response:
    entry, err = _require_agent_manage(request, agent_id)
    if err is not None:
        return err
    assert entry is not None
    code = str((request.data or {}).get("code") or "")
    try:
        session = agent_installer.submit_login_code(entry.id, code)
    except agent_installer.AgentInstallError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"agent_id": entry.id, "login_session": session})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def agent_login_cancel(request: Request, agent_id: str) -> Response:
    entry, err = _require_agent_manage(request, agent_id)
    if err is not None:
        return err
    assert entry is not None
    session = agent_installer.cancel_login(entry.id)
    return Response({"agent_id": entry.id, "login_session": session})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def agent_logout(request: Request, agent_id: str) -> Response:
    entry, err = _require_agent_manage(request, agent_id)
    if err is not None:
        return err
    assert entry is not None
    auth = agent_installer.logout_managed(entry.id)
    audit.record(
        request.user,
        actions.SETTINGS_AI,
        target=("agent", entry.id, entry.display_name),
        detail={"action": "logout_managed"},
    )
    return Response({"agent_id": entry.id, "auth": auth})
