"""Preview and idempotent selective import for read-only mail accounts."""

from __future__ import annotations

import hashlib
import io
import re

from django.utils import timezone

from caseorg_core.documents.models import Acquisition

from ..models import MailAccount, MailSyncState
from ..services import ingest
from ..services.ingest import MailOptions
from . import graph, imap
from .base import ConnectorError, FetchedMessage

SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def build_request_id(account_id: int, folder: str, uidvalidity: int | None, remote_id: str) -> str:
    """Deterministic idempotency key fitting within Acquisition.request_id (max_length=64)."""
    raw = f"mailacct:{account_id}:{folder}:{uidvalidity or 'graph'}:{remote_id}"
    if len(raw) <= 64:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]
    return f"mailacct:{account_id}:{digest}"


def _sync_uidvalidity(account: MailAccount, folder: str, uidvalidity: int | None) -> tuple[MailSyncState | None, bool]:
    """Detect IMAP UIDVALIDITY changes and reset the folder cursor safely if it changed."""
    if account.kind != MailAccount.Kind.IMAP or uidvalidity is None:
        return None, False
    state = MailSyncState.objects.filter(account=account, folder=folder).first()
    if state is None:
        return None, False
    if state.uidvalidity is not None and state.uidvalidity != uidvalidity:
        state.uidvalidity = uidvalidity
        state.last_uid = 0
        state.last_error = f"UIDVALIDITY changed; cursor reset to 0 (new UIDVALIDITY={uidvalidity})."
        state.save(update_fields=["uidvalidity", "last_uid", "last_error"])
        return state, True
    return state, False


def preview_account(
    account: MailAccount,
    *,
    folder: str | None = None,
    query: str = "",
    since: str | None = None,
    limit: int = 50,
) -> dict:
    """Preview messages from an account without importing anything into the database."""
    if not account.enabled:
        raise ConnectorError("This mail account is disabled.", status_code=400)

    if account.kind == MailAccount.Kind.IMAP:
        res = imap.preview(account, folder=folder, query=query, since=since, limit=limit)
    elif account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
        res = graph.preview(account, folder=folder, query=query, since=since, limit=limit)
    else:
        raise ConnectorError(f"Unsupported mail account kind: {account.kind}.", status_code=400)

    resolved_folder = res["folder"]
    uidvalidity = res.get("uidvalidity")
    _, uidvalidity_changed = _sync_uidvalidity(account, resolved_folder, uidvalidity)

    return {
        "account_id": account.id,
        "folder": resolved_folder,
        "uidvalidity": uidvalidity,
        "uidvalidity_changed": uidvalidity_changed,
        "messages": [m.to_dict() for m in res["messages"]],
    }


def _safe_eml_filename(account_id: int, remote_id: str) -> str:
    stem = SAFE_NAME_RE.sub("_", str(remote_id))[:48].strip("_") or "msg"
    return f"mail-{account_id}-{stem}.eml"


def import_selected(
    user,
    proceeding,
    account: MailAccount,
    *,
    folder: str | None = None,
    remote_ids: list[str],
) -> dict:
    """Fetch selected messages read-only and ingest them through ingest.import_mail_file."""
    if not account.enabled:
        raise ConnectorError("This mail account is disabled.", status_code=400)
    if not remote_ids:
        raise ConnectorError("Select at least one message to import.", status_code=400)

    uidvalidity: int | None = None
    fetched_list: list[FetchedMessage]

    if account.kind == MailAccount.Kind.IMAP:
        resolved_folder, uidvalidity, fetched_list = imap.fetch_messages_with_meta(
            account, folder=folder, remote_ids=remote_ids
        )
    elif account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
        resolved_folder = (folder or account.default_folder or "Inbox").strip() or "Inbox"
        fetched_list = graph.fetch_messages(account, folder=resolved_folder, remote_ids=remote_ids)
    else:
        raise ConnectorError(f"Unsupported mail account kind: {account.kind}.", status_code=400)

    state, _ = MailSyncState.objects.get_or_create(account=account, folder=resolved_folder)
    uidvalidity_changed = False
    if account.kind == MailAccount.Kind.IMAP and uidvalidity is not None:
        if state.uidvalidity is not None and state.uidvalidity != uidvalidity:
            uidvalidity_changed = True
            state.last_uid = 0
        state.uidvalidity = uidvalidity

    received_from = f"{account.name} ({account.username or account.host})"[:200]
    options = MailOptions(
        proceeding=proceeding,
        received_from=received_from,
        custodian=(account.custodian or account.username or "")[:200],
        method=Acquisition.Method.OWN_RECORDS,
    )

    imported: list[dict] = []
    skipped: list[dict] = []
    errors: list[dict] = []
    max_uid = state.last_uid or 0

    for item in fetched_list:
        rid = item.preview.remote_id
        request_id = build_request_id(account.id, resolved_folder, uidvalidity, rid)
        filename = _safe_eml_filename(account.id, rid)
        try:
            out = ingest.import_mail_file(
                user=user,
                stream=io.BytesIO(item.raw_rfc822),
                filename=filename,
                request_id=request_id,
                options=options,
            )
            entry = {
                "remote_id": rid,
                "request_id": request_id,
                "label": out.label,
                "parse_status": out.parse_status,
                "parse_message": out.parse_message,
                "children": out.children,
                "errors": out.errors,
            }
            if out.replayed:
                skipped.append(entry)
            else:
                imported.append(entry)
            if item.preview.uid is not None and item.preview.uid > max_uid:
                max_uid = item.preview.uid
        except Exception as exc:  # noqa: BLE001
            errors.append({"remote_id": rid, "detail": f"Import failed ({type(exc).__name__})."})

    state.last_uid = max_uid
    state.last_synced_at = timezone.now()
    state.last_error = errors[0]["detail"] if errors else ""
    state.save(update_fields=["uidvalidity", "last_uid", "last_synced_at", "last_error"])

    return {
        "account_id": account.id,
        "folder": resolved_folder,
        "uidvalidity": uidvalidity,
        "uidvalidity_changed": uidvalidity_changed,
        "imported": imported,
        "skipped": skipped,
        "errors": errors,
    }
