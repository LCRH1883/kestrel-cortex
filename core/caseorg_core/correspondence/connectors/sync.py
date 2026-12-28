"""Preview and idempotent selective import for read-only mail accounts."""

from __future__ import annotations

from email.parser import BytesHeaderParser
import hashlib
import io
import re
from datetime import date

from django.core import signing
from django.db import transaction
from django.utils import timezone

from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, EvidenceItem
from caseorg_core.review.models import ItemTag, Tag

from ..models import Correspondence, MailAccount, MailArchivedMessage, MailSyncState
from ..services import ingest
from ..services.ingest import MailOptions
from . import graph, imap
from .base import ConnectorError, FetchedMessage, matches_tags, normalize_tags

SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _state_folder(effective_shared: str, resolved_folder: str) -> str:
    key = f"{effective_shared}:{resolved_folder}" if effective_shared else resolved_folder
    return key if len(key) <= 200 else f"folder:{hashlib.sha256(key.encode()).hexdigest()}"


def _norm_message_id(raw: str | None) -> str:
    return str(raw or "").strip().casefold()[:1000]


def _extract_raw_message_id(raw_rfc822: bytes) -> str:
    try:
        hdrs = BytesHeaderParser().parsebytes(raw_rfc822)
        return _norm_message_id(hdrs.get("Message-ID", ""))
    except Exception:  # noqa: BLE001
        return ""


def _resolve_folder(account: MailAccount, folder: str | None) -> str:
    fallback = "Inbox" if account.kind == MailAccount.Kind.MICROSOFT_GRAPH else "INBOX"
    return (folder or account.default_folder or fallback).strip() or fallback


def _effective_shared_mailbox(account: MailAccount, shared_mailbox: str | None) -> str:
    configured = (account.shared_mailbox or "").strip()
    if shared_mailbox is None:
        return configured
    if account.kind == MailAccount.Kind.MICROSOFT_GRAPH and shared_mailbox.strip().casefold() != configured.casefold():
        raise ConnectorError("Use the mailbox saved on this Graph connection.", status_code=400)
    return configured if account.kind == MailAccount.Kind.MICROSOFT_GRAPH else shared_mailbox.strip()


def selected_folders(account: MailAccount) -> list[str]:
    if account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
        return list(dict.fromkeys(folder.strip() for folder in (account.allowed_folders or []) if folder.strip()))
    return normalize_tags(account.allowed_folders)


def _validate_graph_case(account, proceeding) -> None:
    if account.kind == MailAccount.Kind.MICROSOFT_GRAPH and (
        proceeding and account.proceeding_id and account.proceeding_id != proceeding.pk
    ):
        raise ConnectorError("This older Graph connection is assigned to another case. Import to the Correspondence Inbox first.", status_code=400)


def _validate_folder_allowed(account: MailAccount, folder: str) -> str:
    allowed = selected_folders(account)
    if account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
        if folder in allowed:
            return folder
        if folder.casefold() in graph.WELL_KNOWN_FOLDERS:
            for selected in allowed:
                if selected.casefold() == folder.casefold():
                    return selected
    elif not allowed or folder.casefold() in {f.casefold() for f in allowed}:
        return folder
    raise ConnectorError("Select one of the allowed folders saved on this mail connection.", status_code=400)


def _apply_item_tags(user, proceeding, label: str, tag_names: list[str]) -> list[str]:
    clean_tags = normalize_tags(tag_names)
    if not clean_tags or not label:
        return []
    if proceeding is not None:
        item = scope.find_item(proceeding, label)
    else:
        item = EvidenceItem.objects.filter(proceeding__isnull=True, label=label).first()
    if item is None:
        return []
    applied: list[str] = []
    for raw_name in clean_tags:
        name = raw_name[:60].strip()
        if not name:
            continue
        tag_obj = Tag.objects.filter(name__iexact=name).first()
        if tag_obj is None:
            tag_obj, _ = Tag.objects.get_or_create(name=name)
        ItemTag.objects.get_or_create(
            item=item,
            tag=tag_obj,
            proceeding=proceeding,
            defaults={"added_by": user},
        )
        applied.append(tag_obj.name)
    return applied


def list_account_folders(
    account: MailAccount,
    *,
    shared_mailbox: str | None = None,
) -> dict:
    """List available mail folders (including shared folders/mailboxes) strictly read-only."""
    if not account.enabled:
        raise ConnectorError("This mail account is disabled.", status_code=400)

    effective_shared = _effective_shared_mailbox(account, shared_mailbox)
    if account.kind == MailAccount.Kind.IMAP:
        folders = imap.list_folders(account, shared_mailbox=effective_shared)
    elif account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
        folders = graph.list_folders(account, shared_mailbox=effective_shared)
        paths = {_state_folder(effective_shared, f.id): f.path for f in folders}
        if any(account.folder_paths.get(key) != path for key, path in paths.items()):
            with transaction.atomic():
                saved = MailAccount.objects.select_for_update().filter(pk=account.pk, shared_mailbox=account.shared_mailbox).first()
                if saved:
                    saved.folder_paths.update(paths)
                    saved.save(update_fields=["folder_paths"])
                    account.folder_paths = saved.folder_paths
    else:
        raise ConnectorError(f"Unsupported mail account kind: {account.kind}.", status_code=400)

    from ..services.sent_folders import is_sent_ref, looks_sent

    allowed = selected_folders(account)
    allowed_lower = {f.casefold() for f in allowed}
    rows = []
    for f in folders:
        if account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
            refs = (f"id:{f.id}", f.id, f.path)
            is_allowed = any(ref in allowed for ref in refs)
        else:
            refs = (f.id, f.path)
            is_allowed = not allowed_lower or bool({f.id.casefold(), f.path.casefold()} & allowed_lower)
        rows.append({**f.to_dict(), "allowed": is_allowed,
                     "sent": any(is_sent_ref(account, ref) for ref in refs),
                     "looks_sent": looks_sent(f.path, f.special)})

    return {
        "account_id": account.id,
        "shared_mailbox": effective_shared,
        "allowed_folders": allowed,
        "folders": rows,
    }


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
    shared_mailbox: str | None = None,
    query: str = "",
    since: str | None = None,
    tags: list[str] | None = None,
    tag_match_mode: str | None = None,
    hide_archived: bool = False,
    limit: int = 50,
    cursor: str = "",
) -> dict:
    """Preview messages from an account without importing anything into the database."""
    if not account.enabled:
        raise ConnectorError("This mail account is disabled.", status_code=400)

    resolved_folder = _resolve_folder(account, folder)
    effective_shared = _effective_shared_mailbox(account, shared_mailbox)
    resolved_folder = _validate_folder_allowed(account, resolved_folder)
    account_tags = normalize_tags(account.required_tags)
    req_tags = normalize_tags(tags)
    effective_mode = tag_match_mode or account.tag_match_mode or MailAccount.TagMatchMode.ANY
    query_tags = req_tags or account_tags
    query_mode = effective_mode if req_tags else (account.tag_match_mode or MailAccount.TagMatchMode.ANY)

    ledger = MailArchivedMessage.objects.filter(account=account)
    uidvalidity = None
    uidvalidity_changed = False
    if account.kind == MailAccount.Kind.IMAP:
        res = imap.preview(
            account,
            folder=resolved_folder,
            shared_mailbox=effective_shared,
            query=query,
            since=since,
            tags=query_tags,
            tag_match_mode=query_mode,
            limit=limit,
        )
        resolved_folder = res["folder"]
        uidvalidity = res.get("uidvalidity")
        _, uidvalidity_changed = _sync_uidvalidity(account, resolved_folder, uidvalidity)
        remote_ledger = ledger.filter(folder=_state_folder(effective_shared, resolved_folder))
        if uidvalidity is not None:
            remote_ledger = remote_ledger.filter(uidvalidity=uidvalidity)
        pages = [("", res["messages"], "")]
        offset = 0
    elif account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
        folder_id = graph.resolve_folder_ref(account, resolved_folder, shared_mailbox=effective_shared)
        remote_ledger = ledger
        signature = [account.pk, folder_id, effective_shared, query, since, account_tags,
                     account.tag_match_mode, req_tags, effective_mode, hide_archived]
        page_url, offset = "", 0
        if cursor:
            try:
                saved = signing.loads(cursor, salt="correspondence.graph.preview", max_age=3600)
                if saved["scope"] != signature:
                    raise signing.BadSignature
                page_url, offset = saved["url"], saved["offset"]
            except signing.BadSignature as exc:
                raise ConnectorError("The folder or search filters changed. Preview again to start a new search.") from exc
        pages = graph.preview_pages(
            account, folder=folder_id, shared_mailbox=effective_shared,
            query=query, since=since, cursor_url=page_url,
        )
    else:
        raise ConnectorError(f"Unsupported mail account kind: {account.kind}.", status_code=400)

    messages = []
    archived_hidden_count = 0
    seen = set()
    next_cursor = ""
    for page_url, page, next_url in pages:
        matching = [
            m for m in page
            if matches_tags(m.tags, account_tags, account.tag_match_mode) and matches_tags(m.tags, req_tags, effective_mode)
        ]
        start = offset
        offset = 0
        matching = matching[start:]
        ids = [m.remote_id for m in matching]
        header_ids = {_norm_message_id(m.message_id_header) for m in matching} - {""}
        archived_rids = set(remote_ledger.filter(remote_id__in=ids).values_list("remote_id", flat=True))
        archived_headers = set(ledger.filter(message_id_header__in=header_ids).values_list("message_id_header", flat=True))
        for index, m in enumerate(matching, start=start + 1):
            if m.remote_id in seen:
                continue
            seen.add(m.remote_id)
            is_archived = m.remote_id in archived_rids or _norm_message_id(m.message_id_header) in archived_headers
            if hide_archived and is_archived:
                archived_hidden_count += 1
                continue
            messages.append({**m.to_dict(), "already_archived": is_archived})
            if len(messages) >= limit:
                if page_url and (index < start + len(matching) or next_url):
                    next_cursor = signing.dumps({
                        "scope": signature,
                        "url": page_url if index < start + len(matching) else next_url,
                        "offset": index if index < start + len(matching) else 0,
                    }, salt="correspondence.graph.preview")
                break
        if len(messages) >= limit:
            break

    return {
        "account_id": account.id,
        "folder": resolved_folder,
        "shared_mailbox": effective_shared,
        "applied_tags": normalize_tags([*account_tags, *req_tags]),
        "uidvalidity": uidvalidity,
        "uidvalidity_changed": uidvalidity_changed,
        "archived_hidden_count": archived_hidden_count,
        "messages": messages,
        "next_cursor": next_cursor,
    }


def _safe_eml_filename(account_id: int, remote_id: str) -> str:
    stem = SAFE_NAME_RE.sub("_", str(remote_id))[:48].strip("_") or "msg"
    return f"mail-{account_id}-{stem}.eml"


def import_selected(user, proceeding, account: MailAccount, **options) -> dict:
    if account.kind != MailAccount.Kind.MICROSOFT_GRAPH:
        return _import_selected(user, proceeding, account, **options)
    with transaction.atomic():
        account = MailAccount.objects.select_for_update().get(pk=account.pk)
        return _import_selected(user, proceeding, account, **options)


def _import_selected(
    user,
    proceeding,
    account: MailAccount,
    *,
    folder: str | None = None,
    shared_mailbox: str | None = None,
    remote_ids: list[str],
    tags: list[str] | None = None,
    tag_match_mode: str | None = None,
    graph_folder_id: str | None = None,
) -> dict:
    """Archive-only import: never deletes on server, never refetches previously archived messages."""
    if not account.enabled:
        raise ConnectorError("This mail account is disabled.", status_code=400)
    if not remote_ids:
        raise ConnectorError("Select at least one message to import.", status_code=400)

    _validate_graph_case(account, proceeding)
    resolved_folder = _resolve_folder(account, folder)
    effective_shared = _effective_shared_mailbox(account, shared_mailbox)
    resolved_folder = _validate_folder_allowed(account, resolved_folder)
    account_tags = normalize_tags(account.required_tags)
    req_tags = normalize_tags(tags)
    effective_mode = tag_match_mode or account.tag_match_mode or MailAccount.TagMatchMode.ANY

    state_folder = _state_folder(effective_shared, graph_folder_id or resolved_folder)
    existing_state = MailSyncState.objects.filter(account=account, folder=state_folder).first()
    clean_ids = [str(rid).strip() for rid in remote_ids if str(rid).strip()]

    # Check the durable archive ledger BEFORE contacting the mail server so already-archived
    # messages (including ones later deleted in the app) are never refetched.
    archived_qs = MailArchivedMessage.objects.filter(account=account, remote_id__in=clean_ids)
    if account.kind != MailAccount.Kind.MICROSOFT_GRAPH:
        archived_qs = archived_qs.filter(folder=state_folder)
    if account.kind == MailAccount.Kind.IMAP and existing_state and existing_state.uidvalidity is not None:
        archived_qs = archived_qs.filter(uidvalidity=existing_state.uidvalidity)
    archived_by_rid = {row.remote_id: row for row in archived_qs}

    imported: list[dict] = []
    skipped: list[dict] = []
    filtered_out: list[dict] = []
    errors: list[dict] = []

    pending_ids: list[str] = []
    for rid in clean_ids:
        archived_row = archived_by_rid.get(rid)
        if archived_row is not None:
            if graph_folder_id and archived_row.folder != state_folder:
                # This ID was returned by the selected folder's delta feed. Keep its folder membership without refetching MIME.
                MailArchivedMessage.objects.get_or_create(
                    account=account, folder=state_folder, remote_id=rid,
                    defaults={"request_id": archived_row.request_id, "message_id_header": archived_row.message_id_header,
                              "evidence_label": archived_row.evidence_label},
                )
            skipped.append(
                {
                    "remote_id": rid,
                    "request_id": archived_row.request_id,
                    "label": archived_row.evidence_label,
                    "parse_status": "",
                    "parse_message": "Already archived; not refetched from server.",
                    "children": [],
                    "errors": [],
                    "tags": [],
                    "already_archived": True,
                }
            )
        else:
            pending_ids.append(rid)

    if not pending_ids:
        from ..services import sent_folders

        if sent_folders.is_sent_key(account, state_folder):
            sent_folders.mark_sent(account, state_folder, [row["remote_id"] for row in skipped])
        return {
            "account_id": account.id,
            "folder": resolved_folder,
            "shared_mailbox": effective_shared,
            "uidvalidity": existing_state.uidvalidity if existing_state else None,
            "uidvalidity_changed": False,
            "imported": imported,
            "skipped": skipped,
            "filtered_out": filtered_out,
            "errors": errors,
        }

    uidvalidity: int | None = None
    fetched_list: list[FetchedMessage]

    if account.kind == MailAccount.Kind.IMAP:
        resolved_folder, uidvalidity, fetched_list = imap.fetch_messages_with_meta(
            account, folder=resolved_folder, remote_ids=pending_ids
        )
    elif account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
        folder_id = graph_folder_id or graph.resolve_folder_ref(account, resolved_folder, shared_mailbox=effective_shared)
        state_folder = _state_folder(effective_shared, folder_id)
        category_filters = tuple(
            (required, mode)
            for required, mode in ((account_tags, account.tag_match_mode), (req_tags, effective_mode))
            if required
        )
        fetched_list, rejected = graph.fetch_messages(
            account,
            folder=folder_id,
            shared_mailbox=effective_shared,
            remote_ids=pending_ids,
            fetch_tags=account.auto_apply_tags,
            skip_missing=graph_folder_id is not None,
            category_filters=category_filters,
        )
        filtered_out.extend({
            "remote_id": message.remote_id, "tags": message.tags,
            "detail": "Message does not match the required tags.",
        } for message in rejected)
    else:
        raise ConnectorError(f"Unsupported mail account kind: {account.kind}.", status_code=400)

    state, _ = MailSyncState.objects.get_or_create(account=account, folder=state_folder)
    uidvalidity_changed = False
    if account.kind == MailAccount.Kind.IMAP and uidvalidity is not None:
        if state.uidvalidity is not None and state.uidvalidity != uidvalidity:
            uidvalidity_changed = True
            state.last_uid = 0
        state.uidvalidity = uidvalidity

    archived_msg_ids = {
        row.message_id_header: row
        for row in MailArchivedMessage.objects.filter(account=account).exclude(message_id_header="")
    }

    from ..services import sent_folders

    sent_mail = sent_folders.is_sent_key(account, state_folder)
    source_label = effective_shared or account.username or account.host
    folder_name = account.folder_paths.get(state_folder, resolved_folder)
    received_from = f"{account.name} ({source_label} · {folder_name})"[:200]
    options = MailOptions(
        proceeding=proceeding,
        received_from=received_from,
        custodian=(account.custodian or effective_shared or account.username or "")[:200],
        method=Acquisition.Method.OWN_RECORDS,
        direction=Correspondence.Direction.OUTGOING if sent_mail else "",
    )

    max_uid = state.last_uid or 0

    for item in fetched_list:
        rid = item.preview.remote_id
        msg_tags = normalize_tags(item.preview.tags)
        if not matches_tags(msg_tags, account_tags, account.tag_match_mode or MailAccount.TagMatchMode.ANY) or not matches_tags(
            msg_tags, req_tags, effective_mode
        ):
            filtered_out.append(
                {
                    "remote_id": rid,
                    "tags": msg_tags,
                    "detail": "Message does not match the required tags.",
                }
            )
            continue

        msg_id_hdr = _norm_message_id(item.preview.message_id_header) or _extract_raw_message_id(item.raw_rfc822)
        if msg_id_hdr and msg_id_hdr in archived_msg_ids:
            prior = archived_msg_ids[msg_id_hdr]
            MailArchivedMessage.objects.update_or_create(
                account=account,
                folder=state_folder,
                remote_id=rid,
                defaults={
                    "uidvalidity": uidvalidity,
                    "request_id": prior.request_id,
                    "message_id_header": msg_id_hdr,
                    "evidence_label": prior.evidence_label,
                },
            )
            skipped.append(
                {
                    "remote_id": rid,
                    "request_id": prior.request_id,
                    "label": prior.evidence_label,
                    "parse_status": "",
                    "parse_message": "Already archived; not re-imported.",
                    "children": [],
                    "errors": [],
                    "tags": msg_tags,
                    "already_archived": True,
                }
            )
            continue

        request_id = build_request_id(account.id, state_folder, uidvalidity, rid)
        filename = _safe_eml_filename(account.id, rid)
        try:
            out = ingest.import_mail_file(
                user=user,
                stream=io.BytesIO(item.raw_rfc822),
                filename=filename,
                request_id=request_id,
                options=options,
            )
            MailArchivedMessage.objects.update_or_create(
                account=account,
                folder=state_folder,
                remote_id=rid,
                defaults={
                    "uidvalidity": uidvalidity,
                    "request_id": request_id,
                    "message_id_header": msg_id_hdr,
                    "evidence_label": out.label,
                },
            )
            if msg_id_hdr:
                archived_msg_ids[msg_id_hdr] = MailArchivedMessage(
                    account=account,
                    folder=state_folder,
                    remote_id=rid,
                    request_id=request_id,
                    message_id_header=msg_id_hdr,
                    evidence_label=out.label,
                )
            applied_tags = (
                _apply_item_tags(user, proceeding, out.label, msg_tags)
                if account.auto_apply_tags and msg_tags
                else []
            )
            entry = {
                "remote_id": rid,
                "request_id": request_id,
                "label": out.label,
                "parse_status": out.parse_status,
                "parse_message": out.parse_message,
                "children": out.children,
                "errors": out.errors,
                "tags": applied_tags or msg_tags,
                "already_archived": out.replayed,
            }
            if out.replayed:
                skipped.append(entry)
            else:
                imported.append(entry)
            if item.preview.uid is not None and item.preview.uid > max_uid:
                max_uid = item.preview.uid
        except Exception as exc:  # noqa: BLE001
            errors.append({"remote_id": rid, "detail": f"Import failed ({type(exc).__name__})."})

    if sent_mail:
        # Includes messages first archived from another folder (e.g. a copy sent to yourself).
        sent_folders.mark_sent(account, state_folder, [row["remote_id"] for row in imported + skipped])

    state.last_uid = max_uid
    state.last_synced_at = timezone.now()
    state.last_error = errors[0]["detail"] if errors else ""
    state.save(update_fields=["uidvalidity", "last_uid", "last_synced_at", "last_error"])

    return {
        "account_id": account.id,
        "folder": resolved_folder,
        "shared_mailbox": effective_shared,
        "uidvalidity": uidvalidity,
        "uidvalidity_changed": uidvalidity_changed,
        "imported": imported,
        "skipped": skipped,
        "filtered_out": filtered_out,
        "errors": errors,
    }


def test_account_connection(
    account: MailAccount,
    *,
    shared_mailbox: str | None = None,
) -> dict:
    """Strictly read-only connection check: verifies secret, login/token, and lists folders."""
    res = list_account_folders(account, shared_mailbox=shared_mailbox)
    folders = res["folders"]
    shared_count = sum(1 for f in folders if f.get("shared"))
    return {
        "ok": True,
        "account_id": account.id,
        "kind": account.kind,
        "shared_mailbox": res["shared_mailbox"],
        "folder_count": len(folders),
        "shared_folder_count": shared_count,
        "sample_folders": [f["path"] for f in folders[:10]],
    }


def sync_allowed_folders(
    user,
    proceeding,
    account: MailAccount,
    *,
    shared_mailbox: str | None = None,
    since: str | None = None,
    limit_per_folder: int = 100,
    scheduled: bool = False,
) -> dict:
    """Collect selected Graph folders incrementally, or batch-preview configured IMAP folders."""
    if not account.enabled:
        raise ConnectorError("This mail account is disabled.", status_code=400)

    effective_shared = _effective_shared_mailbox(account, shared_mailbox)
    _validate_graph_case(account, proceeding)
    folders_to_sync = selected_folders(account)
    if account.kind == MailAccount.Kind.MICROSOFT_GRAPH:
        cutoff = date.fromisoformat(graph._parse_since(since)[:10]) if since else None
        results = [
            _sync_graph_folder(user, proceeding, account.pk, folder, effective_shared, cutoff, limit_per_folder, scheduled)
            for folder in folders_to_sync
        ]
        return {
            "account_id": account.id,
            "shared_mailbox": effective_shared,
            "folders_synced": len(results),
            "imported_count": sum(r["imported"] for r in results),
            "skipped_count": sum(r["skipped"] for r in results),
            "filtered_out_count": sum(r["filtered_out"] for r in results),
            "archived_hidden_count": 0,
            "error_count": sum(len(r["errors"]) for r in results),
            "folders": results,
        }
    folders_to_sync = folders_to_sync or [_resolve_folder(account, None)]

    folder_results: list[dict] = []
    total_imported = 0
    total_skipped = 0
    total_filtered_out = 0
    total_archived_hidden = 0
    total_errors = 0

    for folder_name in folders_to_sync:
        prev = preview_account(
            account,
            folder=folder_name,
            shared_mailbox=effective_shared,
            since=since,
            hide_archived=True,
            limit=limit_per_folder,
        )
        archived_hidden = int(prev.get("archived_hidden_count", 0))
        total_archived_hidden += archived_hidden
        new_ids = [m["remote_id"] for m in prev["messages"] if not m.get("already_archived")]
        if not new_ids:
            folder_results.append(
                {
                    "folder": prev["folder"],
                    "imported": 0,
                    "skipped": 0,
                    "filtered_out": 0,
                    "archived_hidden": archived_hidden,
                    "errors": [],
                }
            )
            continue

        imp = import_selected(
            user,
            proceeding,
            account,
            folder=folder_name,
            shared_mailbox=effective_shared,
            remote_ids=new_ids,
        )
        total_imported += len(imp["imported"])
        total_skipped += len(imp["skipped"])
        total_filtered_out += len(imp["filtered_out"])
        total_errors += len(imp["errors"])
        folder_results.append(
            {
                "folder": imp["folder"],
                "imported": len(imp["imported"]),
                "skipped": len(imp["skipped"]),
                "filtered_out": len(imp["filtered_out"]),
                "archived_hidden": archived_hidden,
                "errors": imp["errors"],
            }
        )

    return {
        "account_id": account.id,
        "shared_mailbox": effective_shared,
        "folders_synced": len(folders_to_sync),
        "imported_count": total_imported,
        "skipped_count": total_skipped,
        "filtered_out_count": total_filtered_out,
        "archived_hidden_count": total_archived_hidden,
        "error_count": total_errors,
        "folders": folder_results,
    }


def _sync_graph_folder(user, proceeding, account_id, folder, mailbox, since, limit, scheduled, *, max_pages=None):
    """Commit each delta page independently so retries resume at the last durable page."""
    result = {"folder": folder, "imported": 0, "skipped": 0, "filtered_out": 0, "archived_hidden": 0,
              "errors": [], "has_more": False}
    visited = set()
    reset_expired = False
    while True:
        with transaction.atomic():
            account = MailAccount.objects.select_for_update().filter(pk=account_id).first()
            if account is None or not account.enabled or (scheduled and not account.auto_sync):
                break
            try:
                _validate_graph_case(account, proceeding)
                _validate_folder_allowed(account, folder)
                _effective_shared_mailbox(account, mailbox)
                folder_id = graph.resolve_folder_ref(account, folder, shared_mailbox=mailbox)
            except ConnectorError as exc:
                result["errors"].append({"detail": str(exc)})
                break
            key = _state_folder(mailbox, folder_id)
            state, _ = MailSyncState.objects.get_or_create(account=account, folder=key)
            if since is not None and state.graph_since != since:
                state.graph_since = since
                state.delta_link = ""
            try:
                page = graph.delta_page(account, folder_id=folder_id, shared_mailbox=mailbox,
                                        cursor=state.delta_link, limit=limit)
                next_link = page.get("@odata.nextLink")
                cursor = next_link or page.get("@odata.deltaLink")
                if not cursor or (next_link and (next_link == state.delta_link or next_link in visited)):
                    raise ConnectorError("Microsoft Graph returned an invalid delta page.", status_code=424)
                visited.add(state.delta_link)
                tags = normalize_tags(account.required_tags)
                cutoff = state.graph_since.isoformat() if state.graph_since else ""
                ids = []
                for row in page.get("value", []):
                    if not row.get("id") or "@removed" in row:
                        continue
                    if cutoff and (row.get("receivedDateTime") or "")[:10] < cutoff:
                        continue
                    if matches_tags(row.get("categories") or [], tags, account.tag_match_mode):
                        ids.append(row["id"])
                    else:
                        result["filtered_out"] += 1
                if ids:
                    imported = _import_selected(user, proceeding, account, folder=folder, shared_mailbox=mailbox,
                                                remote_ids=list(dict.fromkeys(ids)), graph_folder_id=folder_id)
                    for count in ("imported", "skipped", "filtered_out"):
                        result[count] += len(imported[count])
                    result["errors"].extend(imported["errors"])
                if not result["errors"]:
                    state.delta_link = cursor
                    state.last_synced_at = timezone.now()
            except ConnectorError as exc:
                if exc.status_code == 410 and state.delta_link and not reset_expired:
                    reset_expired = True
                    visited.clear()
                    state.delta_link = ""
                    state.save(update_fields=["delta_link", "graph_since"])
                    continue
                result["errors"].append({"detail": str(exc)})
            state.last_error = result["errors"][0]["detail"] if result["errors"] else ""
            state.save(update_fields=["delta_link", "graph_since", "last_synced_at", "last_error"])
            result["has_more"] = not result["errors"] and bool(next_link)
            if not result["has_more"] or (max_pages and len(visited) >= max_pages) or (scheduled and len(visited) >= 3):
                break
    return result
