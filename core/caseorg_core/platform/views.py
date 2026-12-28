"""Authentication and health endpoints."""

import re
import shutil
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions

from . import network_share, session_limits, sign_in_wait, two_step
from .disk_encryption import disk_encryption_checks
from .tool_health import tool_checks


@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def session(request: Request) -> Response:
    user = request.user
    if user and user.is_authenticated:
        from caseorg_core.platform import version

        # server_owner: may install server updates (Settings › General asks only then, so others get no 403).
        response = Response({"authenticated": True, "username": user.get_username(), "needs_setup": False,
                             "server_owner": version.EDITION == "server" and user.is_superuser,
                             "limits": session_limits.state(request)})
        # Also here, so a browser signed in before this existed, or after a change of name, is known too.
        sign_in_wait.remember_browser(request, response, user)
        return response
    return Response({"authenticated": False, "needs_setup": not get_user_model().objects.exists()})


@api_view(["POST"])
@permission_classes([AllowAny])
def login_view(request: Request) -> Response:
    username = request.data.get("username", "")
    attempt = sign_in_wait.begin_sign_in(request, username)
    if attempt.wait_s:
        return _must_wait(attempt)
    user = authenticate(
        request,
        username=username,
        password=request.data.get("password", ""),
    )
    if user is None:
        return Response({"detail": "Incorrect username or password."}, status=400)
    attempt.succeeded()
    refused = two_step.refuse_sign_in(request, user)
    if refused is not None:
        return refused
    login(request, user)
    response = Response({"authenticated": True, "username": user.get_username()})
    sign_in_wait.remember_browser(request, response, user, two_step.enrolment(user))
    return response


def _must_wait(attempt: sign_in_wait.Attempt) -> Response:
    return Response(sign_in_wait.refusal(attempt), status=429, headers={"Retry-After": str(attempt.wait_s)})


def _wrong_current_password(request: Request, password) -> Response | None:
    """The refusal when the signed-in user's current password is wrong or must wait; None when it is right."""
    wrong = Response({"detail": "Current password is incorrect."}, status=400)
    if not password:
        return wrong
    attempt = sign_in_wait.begin_password_check(request, request.user)
    if attempt.wait_s:
        return _must_wait(attempt)
    if not request.user.check_password(password):
        return wrong
    attempt.succeeded()
    return None


@api_view(["POST"])
def logout_view(request: Request) -> Response:
    logout(request)
    return Response({"authenticated": False})


@api_view(["GET"])
@permission_classes([AllowAny])
def live(request: Request) -> Response:
    return Response({"ok": True})


@api_view(["GET"])
@permission_classes([AllowAny])
def meta(request: Request) -> Response:
    """Version, edition and schema state for updaters and desktop clients. No sign-in, no secrets."""
    from caseorg_core.platform import version

    try:
        state = version.schema_state()
        schema = {"fingerprint": state["fingerprint"], "status": state["status"]}
    except Exception:  # noqa: BLE001 - reported, not raised
        schema = {"fingerprint": None, "status": "unavailable"}
    return Response(
        {
            "version": version.APP_VERSION,
            "edition": version.EDITION,
            "shared": network_share.is_shared(),
            "api_version": version.API_VERSION,
            "sync_protocol": version.SYNC_PROTOCOL,
            "commit": version.GIT_COMMIT,
            "schema": schema,
        }
    )


@api_view(["GET"])
def health(request: Request) -> Response:
    """Detailed status for the health screen. Requires sign-in."""
    checks: dict[str, dict] = {}

    try:
        with connection.cursor() as cur:
            cur.execute("SELECT version()")
            checks["database"] = {"ok": True, "detail": cur.fetchone()[0].split(",")[0]}
            cur.execute(
                "SELECT default_version, installed_version FROM pg_available_extensions WHERE name = 'vector'"
            )
            row = cur.fetchone()
            checks["pgvector"] = {
                "ok": row is not None,
                "optional": True,
                "detail": (f"{row[0]} available" + (", installed" if row[1] else ", not enabled"))
                if row else "not available (optional)",
            }
    except Exception as exc:  # noqa: BLE001 - reported, not raised
        checks["database"] = {"ok": False, "detail": type(exc).__name__}

    from caseorg_core.search.trigrams import capability

    try:
        trgm = capability()
        checks["pg_trgm"] = {"ok": trgm.ready, "optional": True, "detail": trgm.detail}
    except DatabaseError:
        checks["pg_trgm"] = {"ok": False, "optional": True, "detail": "Could not check pg_trgm"}

    from caseorg_core.platform.rls import rls_status

    try:
        sec = rls_status(connection)
        if sec["is_non_superuser"]:
            role_note = f"non-superuser role '{sec['current_user']}' (rolsuper=false, rolbypassrls=false)"
        else:
            role_note = (
                f"WARNING: privileged role '{sec['current_user']}' "
                f"(rolsuper={str(sec['rolsuper']).lower()}, rolbypassrls={str(sec['rolbypassrls']).lower()})"
            )
        rls_note = f"RLS enabled on {sec['rls_enabled_count']}/{sec['rls_total_count']} sensitive tables"
        checks["database_security"] = {
            "ok": True,
            "status": "ok" if sec["hardened"] else "warn",
            "hardened": sec["hardened"],
            "user": sec["current_user"],
            "rolsuper": sec["rolsuper"],
            "rolbypassrls": sec["rolbypassrls"],
            "rls_enabled": sec["rls_enabled_count"],
            "rls_total": sec["rls_total_count"],
            "detail": f"{role_note}; {rls_note}",
        }
    except Exception as exc:  # noqa: BLE001 - reported, not raised
        checks["database_security"] = {
            "ok": True,
            "status": "warn",
            "hardened": False,
            "detail": type(exc).__name__,
        }

    from django_q.models import OrmQ, Success
    from django_q.status import Stat

    clusters = Stat.get_all()
    pending = OrmQ.objects.count()
    worker_hint = (
        "No worker is running. Restart the desktop application to restore background jobs."
        if getattr(settings, "CASEORG_MODE", "server") == "desktop"
        else "No worker is running. Start it with: docker compose up worker"
    )
    checks["worker"] = {
        "ok": bool(clusters),
        "detail": f"{len(clusters)} cluster(s) running, {pending} queued task(s)"
        if clusters else worker_hint,
    }
    recent = Success.objects.filter(stopped__gte=timezone.now() - timedelta(hours=1)).count()
    checks["worker"]["recent_successes"] = recent

    vault = settings.VAULT_DIR
    try:
        vault.mkdir(parents=True, exist_ok=True)
        probe = vault / ".write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)  # the share process may be checking too
        free_gb = shutil.disk_usage(vault).free / 1e9
        checks["vault"] = {"ok": True, "detail": f"{vault} writable, {free_gb:.1f} GB free"}
    except OSError as exc:
        checks["vault"] = {"ok": False, "detail": f"{vault}: {exc.strerror}"}

    from caseorg_core.ai.services.agent_data_dir import configured_agent_dir, data_dir_problem
    from caseorg_core.ai.services.agent_health import agent_checks

    agent_problem = data_dir_problem()
    checks["agent_data"] = {
        "ok": agent_problem is None,
        "detail": agent_problem or f"AI agent data folder {configured_agent_dir()} is outside the vault and backups",
    }

    checks.update(disk_encryption_checks())
    checks.update(tool_checks())
    checks.update(agent_checks())

    checks["ai"] = {"ok": True, "detail": "Not configured (optional)"}

    # Text coverage: totals per status (numbers only), plus, for ?proceeding=CODE,
    # the incomplete sources that proceeding may see (through documents.scope).
    from caseorg_core.documents import api as documents_api

    coverage = {"totals": documents_api.coverage_totals(), "proceeding": None}
    totals = coverage["totals"]
    incomplete = totals["failed"] + totals["needs_review"]
    waiting = totals["pending"] + totals["running"]
    checks["search_index"] = {
        "ok": incomplete == 0,
        "detail": (
            f"Exact and full-text search available. {totals['ready']} source version(s) searchable"
            + (f", {waiting} waiting for OCR/extraction" if waiting else "")
            + (f", {incomplete} failed or needing review (not fully searchable)" if incomplete else "")
            + "."
        ),
    }
    code = request.query_params.get("proceeding")
    if code:
        from caseorg_core.cases.models import Proceeding

        proceeding = Proceeding.objects.filter(code=code).first()
        if proceeding is not None:
            coverage["proceeding"] = documents_api.coverage_gaps(proceeding)

    healthy = all(c["ok"] or c.get("optional") for c in checks.values())
    return Response({"ok": healthy, "checks": checks, "coverage": coverage})


@api_view(["GET"])
def demo_data_status_view(request: Request) -> Response:
    """Return synthetic demo data counts vs real user records. Requires sign-in."""
    from caseorg_core.cases.management.commands.seed_demo import demo_data_status

    return Response(demo_data_status())


@api_view(["POST"])
def demo_data_remove_view(request: Request) -> Response:
    """Remove all synthetic demo proceedings and evidence while preserving real user records."""
    if request.data.get("confirm") is not True:
        return Response(
            {"detail": "Explicit confirmation (confirm: true) is required to remove demo data."},
            status=400,
        )
    from caseorg_core.cases.management.commands.seed_demo import remove_synthetic_data

    return Response(remove_synthetic_data())


_USERNAME_RE = re.compile(r"^[\w.@+-]{1,150}$")


@api_view(["GET"])
def account_view(request: Request) -> Response:
    """Return current signed-in user's account summary."""
    user = request.user
    return Response(
        {
            "username": user.get_username(),
            "first_name": getattr(user, "first_name", ""),
            "last_name": getattr(user, "last_name", ""),
            "email": getattr(user, "email", ""),
        }
    )


@api_view(["POST"])
def account_change_username_view(request: Request) -> Response:
    """Change the signed-in user's username after verifying their current password."""
    user = request.user
    current_password = request.data.get("current_password") or ""
    refused = _wrong_current_password(request, current_password)
    if refused is not None:
        return refused

    new_username = str(request.data.get("username") or "").strip()
    if not new_username:
        return Response({"detail": "Username is required."}, status=400)
    if not _USERNAME_RE.match(new_username):
        return Response(
            {
                "detail": (
                    "Username must be 1–150 characters using letters, digits, or @/./+/-/_ only."
                )
            },
            status=400,
        )

    User = get_user_model()
    if User.objects.exclude(pk=user.pk).filter(username__iexact=new_username).exists():
        return Response({"detail": "That username is already in use."}, status=400)

    if new_username != user.get_username():
        old_username = user.get_username()
        user.username = new_username
        user.save(update_fields=["username"])
        audit.record(user, actions.ACCOUNT_USERNAME, target=("user", user.pk, new_username),
                     detail={"from": old_username, "to": new_username})

    return Response({"username": user.get_username()})


@api_view(["POST"])
def account_change_password_view(request: Request) -> Response:
    """Change the signed-in user's password and keep the current session active."""
    user = request.user
    current_password = request.data.get("current_password") or ""
    new_password = request.data.get("new_password") or ""
    confirm_password = request.data.get("confirm_password")

    refused = _wrong_current_password(request, current_password)
    if refused is not None:
        return refused
    if not new_password:
        return Response({"detail": "New password is required."}, status=400)
    if confirm_password is not None and new_password != confirm_password:
        return Response({"detail": "New password and confirmation do not match."}, status=400)
    if new_password == current_password:
        return Response(
            {"detail": "New password must be different from your current password."},
            status=400,
        )

    try:
        validate_password(new_password, user=user)
    except ValidationError as exc:
        return Response({"detail": " ".join(exc.messages), "errors": list(exc.messages)}, status=400)

    user.set_password(new_password)
    user.save(update_fields=["password"])
    update_session_auth_hash(request, user)
    session_limits.end_others(user, keep=request.session.session_key)
    audit.record(user, actions.ACCOUNT_PASSWORD, target=("user", user.pk, user.get_username()))
    return Response({"ok": True, "username": user.get_username()})


@api_view(["GET"])
def backups_list_view(request: Request) -> Response:
    """Return auto-backup schedule, stored snapshots, and disk space."""
    from caseorg_core.platform import backups

    return Response(backups.backups_overview())


@api_view(["PATCH"])
def backups_schedule_view(request: Request) -> Response:
    """Update automatic backup schedule and sync the Django Q2 job."""
    from caseorg_core.platform import backups
    from caseorg_core.platform.models import BackupSchedule

    cfg = BackupSchedule.load()
    data = request.data

    if "enabled" in data:
        cfg.enabled = bool(data["enabled"])
    if "frequency" in data:
        freq = str(data["frequency"])
        valid = {c[0] for c in BackupSchedule.Frequency.choices}
        if freq not in valid:
            return Response({"detail": f"Invalid frequency. Choose one of: {', '.join(sorted(valid))}."}, status=400)
        cfg.frequency = freq
    if "retention_count" in data:
        count = str(data["retention_count"])
        if count not in ("1", "2"):
            return Response({"detail": "Choose 1 or 2 backups to keep."}, status=400)
        cfg.retention_count = int(count)
    # Backups always include evidence and files (vault + connected drives).
    cfg.include_vault = True
    if "backup_dir" in data:
        raw_dir = str(data["backup_dir"] or "").strip()
        if raw_dir:
            try:
                backups.validate_backup_dir(raw_dir)
            except backups.BackupError as exc:
                return Response({"detail": str(exc)}, status=400)
        cfg.backup_dir = raw_dir

    cfg.save()
    audit.record(request.user, actions.SETTINGS_BACKUPS, target=("setting", "backups", "Backups"),
                 detail={"enabled": cfg.enabled, "frequency": cfg.frequency, "retention_count": cfg.retention_count,
                         "custom_folder": bool(cfg.backup_dir)})
    backups.sync_django_q_schedule(cfg)
    backups.prune_old_backups(cfg.retention_count)
    return Response(backups.backups_overview())


@api_view(["POST"])
def backups_run_view(request: Request) -> Response:
    """Create a manual backup snapshot right now (always includes evidence and files)."""
    from caseorg_core.platform import backups
    from caseorg_core.platform.models import BackupRecord

    try:
        record = backups.create_backup(
            trigger=BackupRecord.Trigger.MANUAL,
            include_vault=True,
            user=request.user,
        )
    except backups.BackupError as exc:
        return Response({"detail": str(exc)}, status=500)
    return Response(
        {"backup": backups.serialize_record(record), "overview": backups.backups_overview()},
        status=201,
    )


@api_view(["GET"])
def backups_download_view(request: Request, backup_id: int) -> FileResponse | Response:
    """Download a stored backup .tar.gz archive."""
    from caseorg_core.platform import backups
    from caseorg_core.platform.models import BackupRecord

    rec = get_object_or_404(BackupRecord, pk=backup_id)
    path = backups.resolve_archive_path(rec)
    if path is None:
        return Response({"detail": "Backup archive file is no longer on disk."}, status=404)
    audit.record(request.user, actions.BACKUP_DOWNLOADED, target=("backup", rec.id, rec.filename))
    return FileResponse(
        path.open("rb"),
        as_attachment=True,
        filename=rec.filename,
        content_type="application/gzip",
    )


@api_view(["POST"])
def backups_check_view(request: Request, backup_id: int) -> Response:
    """Read a stored backup to the end and say whether it is good (staff). Nothing is changed."""
    from rest_framework.exceptions import PermissionDenied

    from caseorg_core.platform import backups
    from caseorg_core.platform.models import BackupRecord

    if not request.user.is_staff:
        raise PermissionDenied("Only staff can check a backup.")
    return Response(backups.check_backup(get_object_or_404(BackupRecord, pk=backup_id), user=request.user))


@api_view(["DELETE"])
def backups_delete_view(request: Request, backup_id: int) -> Response:
    """Delete a stored backup archive and its record.

    Refuses with HTTP 409 (code ``sole_drive_backup``) when this backup is the only
    remaining verified backup covering files on an evidence drive, unless ``?force=1``
    (or ``{"force": true}``) is passed.
    """
    from caseorg_core.platform import backups
    from caseorg_core.platform.models import BackupRecord

    rec = get_object_or_404(BackupRecord, pk=backup_id)
    raw_force = request.query_params.get("force", "")
    body_force = isinstance(request.data, dict) and bool(request.data.get("force"))
    force = str(raw_force).lower() in ("1", "true", "yes") or body_force
    try:
        backups.delete_backup(rec, force=force, user=request.user)
    except backups.BackupProtectedError as exc:
        return Response(
            {
                "detail": str(exc),
                "code": "sole_drive_backup",
                "uncovered_count": exc.uncovered_count,
                "drives": exc.drives,
            },
            status=409,
        )
    return Response(backups.backups_overview())


@api_view(["GET"])
def updates_status_view(request: Request) -> Response:
    """Return version, schema status, and recent AppUpgrade history for Settings."""
    from caseorg_core.platform import newer_version, version
    from caseorg_core.platform.models import AppUpgrade

    try:
        state = version.schema_state()
        schema = {
            "fingerprint": state["fingerprint"],
            "status": state["status"],
            "pending_count": len(state.get("unapplied") or []),
            "unknown_count": len(state.get("unknown") or []),
        }
    except Exception:  # noqa: BLE001
        schema = {"fingerprint": None, "status": "unavailable", "pending_count": 0, "unknown_count": 0}

    history = [
        {
            "id": row.id,
            "from_version": row.from_version,
            "to_version": row.to_version,
            "from_schema": row.from_schema,
            "to_schema": row.to_schema,
            "status": row.status,
            "started_at": row.started_at.isoformat(),
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
            "detail": row.detail,
        }
        for row in AppUpgrade.objects.all()[:15]
    ]
    return Response(
        {
            "version": version.APP_VERSION,
            "edition": version.EDITION,
            "commit": version.GIT_COMMIT,
            "schema": schema,
            "history": history,
            # Before an upgrade has run, the columns this reads may not exist yet.
            "newer": newer_version.newer(request.user) if schema["status"] == "up_to_date" else None,
        }
    )





@api_view(["GET"])
def diagnostics_view(request: Request) -> Response:
    """Settings → Diagnostics (staff): recent errors from the local error log, and what the desktop app restarted."""
    from rest_framework.exceptions import PermissionDenied

    from . import diagnostics_report, resilience

    if not request.user.is_staff:
        raise PermissionDenied("Only staff can see diagnostics.")
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        database_ok = True
    except Exception:  # noqa: BLE001
        database_ok = False
    return Response({"database_ok": database_ok, "errors": resilience.recent(50), "restarts": diagnostics_report.restarts()})


@api_view(["GET"])
def diagnostics_report_view(request: Request) -> HttpResponse:
    """Settings → Diagnostics → Copy report (staff): plain text without names, file names or addresses."""
    from rest_framework.exceptions import PermissionDenied

    from . import diagnostics_report

    if not request.user.is_staff:
        raise PermissionDenied("Only staff can see diagnostics.")
    return HttpResponse(diagnostics_report.build(), content_type="text/plain; charset=utf-8")
