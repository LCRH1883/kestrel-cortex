"""Read-only mail accounts of the signed-in user: set-up, sign-in, preview, import and sync."""

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition

from .connectors import (
    ConnectorError, import_selected, list_account_folders, preview_account, sync_allowed_folders,
    test_account_connection,
)
from .connectors import graph_oauth
from .jobs import serialize_graph_sync, start_graph_sync
from .models import MailAccount, MailArchivedMessage, MailSyncRun
from .services import ledger, sent_folders
from .api_shared import _proceeding
from .api_account_forms import (
    MailAccountCreateForm, MailAccountImportForm, MailAccountPreviewForm, MailAccountUpdateForm,
    _clean_sent_folders, _serialize_account,
)


@api_view(["GET", "POST"])
def mail_accounts(request: Request) -> Response:
    """List or create read-only mail accounts. Never returns raw secrets."""
    if request.method == "GET":
        rows = MailAccount.objects.filter(created_by=request.user).select_related("proceeding").prefetch_related("sync_states")
        return Response({"results": [_serialize_account(a) for a in rows]})
    form = MailAccountCreateForm(data=request.data)
    form.is_valid(raise_exception=True)
    values = form.validated_data
    client_secret = values.pop("client_secret", "")
    if client_secret:
        try:
            values["graph_client_secret"] = graph_oauth.encrypt_client_secret(
                client_secret=client_secret, tenant_id=values.get("tenant_id", ""),
                client_id=values.get("client_id", ""), mailbox=values["shared_mailbox"],
            )
        except ConnectorError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
    acc = MailAccount.objects.create(created_by=request.user, **values)
    return Response(_serialize_account(acc), status=201)


@api_view(["PATCH", "DELETE"])
@transaction.atomic
def mail_account_detail(request: Request, account_id: int) -> Response:
    acc = get_object_or_404(MailAccount.objects.select_for_update(), pk=account_id, created_by=request.user)
    if request.method == "PATCH":
        form = MailAccountUpdateForm(data=request.data)
        form.is_valid(raise_exception=True)
        client_secret = form.validated_data.pop("client_secret", "")
        if client_secret and acc.kind != MailAccount.Kind.MICROSOFT_GRAPH:
            return Response({"detail": "Client secrets are available for Graph application connections."}, status=400)
        if acc.kind == MailAccount.Kind.MICROSOFT_GRAPH:
            changed = {key for key, value in form.validated_data.items() if getattr(acc, key) != value}
            identity_fields = {"shared_mailbox", "tenant_id", "client_id", "secret_env_var"}
            app_fields = {"tenant_id", "client_id", "secret_env_var"}
            if changed & app_fields and (acc.graph_tokens or acc.graph_client_secret):
                return Response({"detail": "Create a new connection to change the Entra application."}, status=400)
            if acc.archived_messages.exists() and (
                changed & identity_fields or ("proceeding" in changed and acc.proceeding_id)
            ):
                return Response({"detail": "Create a new connection to change the mailbox, credentials, or case."},
                                status=400)
            if client_secret:
                if acc.secret_env_var or acc.graph_identity:
                    return Response({"detail": "Create a new connection to use an Entra client secret."}, status=400)
                try:
                    acc.graph_client_secret = graph_oauth.encrypt_client_secret(
                        client_secret=client_secret, tenant_id=form.validated_data.get("tenant_id", acc.tenant_id),
                        client_id=form.validated_data.get("client_id", acc.client_id),
                        mailbox=form.validated_data.get("shared_mailbox", acc.shared_mailbox),
                    )
                except ConnectorError as exc:
                    return Response({"detail": str(exc)}, status=exc.status_code)
                acc.graph_tokens = ""
            if "shared_mailbox" in changed:
                if acc.graph_client_secret and not form.validated_data["shared_mailbox"]:
                    return Response({"detail": "Set the application connection's mailbox address."}, status=400)
                form.validated_data.update(allowed_folders=[], sent_folders=[], folder_paths={}, auto_sync=False)
                acc.graph_tokens = ""
            if form.validated_data.get("auto_sync") and not (
                (acc.graph_tokens or acc.graph_client_secret)
                and form.validated_data.get("allowed_folders", acc.allowed_folders)
            ):
                return Response({"detail": "Connect Microsoft and select folders first."}, status=400)
            if changed & (identity_fields | {"required_tags", "tag_match_mode", "proceeding"}):
                acc.sync_states.update(delta_link="")
        if acc.kind == MailAccount.Kind.IMAP and (
            not form.validated_data.get("secret_env_var", acc.secret_env_var) or form.validated_data.get("auto_sync")
        ):
            return Response({"detail": "IMAP needs a password environment variable and uses manual sync."}, status=400)
        data = form.validated_data
        if "sent_folders" in data or "allowed_folders" in data:
            # Folders taken out of the selection stop counting as sent mail.
            data["sent_folders"] = _clean_sent_folders(
                acc.kind, data.get("allowed_folders", acc.allowed_folders or []),
                data.get("sent_folders", acc.sent_folders or []), strict="sent_folders" in data,
            )
        sent_changed = data.get("sent_folders", acc.sent_folders) != acc.sent_folders
        for field_name, val in data.items():
            setattr(acc, field_name, val)
        acc.save()
        if sent_changed:
            sent_folders.refresh_directions(acc)
        return Response(_serialize_account(acc))
    acc.delete()
    return Response(status=204)


@api_view(["POST"])
@transaction.atomic
def mail_account_graph_sign_in(request: Request, account_id: int) -> Response:
    account = get_object_or_404(MailAccount.objects.select_for_update(), pk=account_id,
                                created_by=request.user, kind=MailAccount.Kind.MICROSOFT_GRAPH)
    if account.graph_client_secret:
        return Response({"detail": "Use Test for this application connection."}, status=400)
    if not account.graph_tokens and account.archived_messages.exists():
        return Response({"detail": "Create a new Graph connection to replace a legacy token."}, status=400)
    key = f"graph-sign-in-{account_id}"
    try:
        if request.data.get("action") == "start":
            flow, public = graph_oauth.begin(account)
            request.session[key] = flow
            return Response(public)
        if request.data.get("action") != "complete" or key not in request.session:
            return Response({"detail": "Start Microsoft sign-in first."}, status=400)
        flow, connected = graph_oauth.finish(account, request.session[key])
        if connected:
            request.session.pop(key, None)
        else:
            request.session[key] = flow
        return Response({"connected": connected})
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)


@api_view(["GET"])
def mail_account_folders(request: Request, account_id: int) -> Response:
    """List folders (including shared mailbox/namespace folders) for a mail account."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    shared_mailbox = request.GET.get("shared_mailbox")
    try:
        result = list_account_folders(
            acc,
            shared_mailbox=shared_mailbox if shared_mailbox is not None else None,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["POST"])
def mail_account_preview(request: Request, account_id: int) -> Response:
    """Preview messages from a mail account without importing anything."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    form = MailAccountPreviewForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result = preview_account(
            acc,
            folder=data.get("folder") or None,
            shared_mailbox=data["shared_mailbox"] if "shared_mailbox" in request.data else None,
            query=data.get("query") or "",
            since=data.get("since") or None,
            tags=data.get("tags") or None,
            tag_match_mode=data.get("tag_match_mode") or None,
            hide_archived=bool(data.get("hide_archived", False)),
            limit=data.get("limit") or 50,
            cursor=data.get("cursor", ""),
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["POST"])
def mail_account_import(request: Request, account_id: int, code: str | None = None) -> Response:
    """Import selected messages from a mail account into a proceeding (or Inbox if no proceeding)."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    proceeding = _proceeding(code) if code else None
    form = MailAccountImportForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result = import_selected(
            request.user,
            proceeding,
            acc,
            folder=data.get("folder") or None,
            shared_mailbox=data["shared_mailbox"] if "shared_mailbox" in request.data else None,
            remote_ids=data["remote_ids"],
            tags=data.get("tags") or None,
            tag_match_mode=data.get("tag_match_mode") or None,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response({"proceeding": proceeding.code if proceeding else None, **result})


@api_view(["POST"])
def mail_account_test(request: Request, account_id: int) -> Response:
    """Strictly read-only connection test for a mail account."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    shared = request.data.get("shared_mailbox") if isinstance(request.data, dict) else None
    try:
        result = test_account_connection(
            acc,
            shared_mailbox=shared if shared is not None else None,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["POST"])
def mail_account_sync_all(request: Request, account_id: int, code: str | None = None) -> Response:
    """Archive-only batch sync across all allowed folders (or default folder) matching required tags."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    proceeding = _proceeding(code) if code else None
    data = request.data if isinstance(request.data, dict) else {}
    limit = serializers.IntegerField(min_value=1, max_value=200).run_validation(data.get("limit_per_folder", 100))
    since = serializers.CharField(allow_blank=True, max_length=40).run_validation(data.get("since", ""))
    try:
        result = sync_allowed_folders(
            request.user,
            proceeding,
            acc,
            shared_mailbox=data["shared_mailbox"] if "shared_mailbox" in data else None,
            since=since or None,
            limit_per_folder=limit,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response({"proceeding": proceeding.code if proceeding else None, **result})


@api_view(["GET"])
def mail_sync_runs(request: Request) -> Response:
    rows = MailSyncRun.objects.filter(account__created_by=request.user).select_related("account").order_by("-updated_at")
    return Response({"results": [serialize_graph_sync(row) for row in rows]})


@api_view(["POST"])
def mail_account_start_sync(request: Request, account_id: int) -> Response:
    data = request.data if isinstance(request.data, dict) else {}
    since = serializers.CharField(allow_blank=True, max_length=40).run_validation(data.get("since", ""))
    mailbox = serializers.CharField(allow_blank=True, max_length=320).run_validation(
        data["shared_mailbox"],
    ) if "shared_mailbox" in data else None
    try:
        run = start_graph_sync(request.user, account_id, mailbox=mailbox, since=since or None)
    except MailAccount.DoesNotExist as exc:
        raise Http404 from exc
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(serialize_graph_sync(run), status=202)


@api_view(["GET"])
def mail_account_archived(request: Request, account_id: int) -> Response:
    """List durable archive-only ledger rows for a mail account (shows in-app vs locally deleted)."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    folder = (request.GET.get("folder") or "").strip()
    q = (request.GET.get("q") or "").strip()
    try:
        limit = int(request.GET.get("limit") or 100)
    except ValueError:
        limit = 100
    limit = max(1, min(limit, 200))

    qs = MailArchivedMessage.objects.filter(account=acc)
    proc_code = (request.GET.get("proceeding") or "").strip()
    held = Acquisition.objects.all()
    if proc_code:
        held = scope.visible_acquisitions(_proceeding(proc_code))
        qs = ledger.held_in(qs, held)
    else:
        qs = ledger.with_message(qs)
    if folder:
        qs = qs.filter(folder=folder)
    if q:
        qs = qs.filter(
            Q(evidence_label__icontains=q)
            | Q(message_id_header__icontains=q)
            | Q(folder__icontains=q)
            | Q(remote_id__icontains=q)
        )
    total = qs.count()
    rows = list(qs[:limit])
    # The number the item has now: filing it in a case may have given it another.
    current = dict(
        held.filter(blob__sha256__in=[r.message_sha for r in rows if r.message_sha],
                    evidence_item__correspondence__isnull=False)
        .order_by("-evidence_item_id").values_list("blob__sha256", "evidence_item__label")
    )
    return Response(
        {
            "account_id": acc.id,
            "total": total,
            "items": [
                {
                    "id": r.id,
                    "folder": r.folder,
                    "remote_id": r.remote_id,
                    "message_id_header": r.message_id_header,
                    "evidence_label": current.get(r.message_sha, r.evidence_label),
                    "still_in_app": r.message_sha in current,
                    "archived_at": r.archived_at,
                }
                for r in rows
            ],
        }
    )
