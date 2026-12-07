"""Strictly read-only Microsoft Graph connector (Mail.Read scope only).

Safety guarantees:
- Uses ONLY HTTP GET requests against https://graph.microsoft.com/v1.0.
- Preview reads message headers via $select (never mutates read/unread state).
- Download fetches exact raw RFC 822 MIME bytes via `/me/messages/{id}/$value`.
- Never sends POST, PATCH, PUT, or DELETE requests to Microsoft Graph.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from .base import ConnectorError, FetchedMessage, MessagePreview, resolve_secret

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
SELECT_FIELDS = "id,subject,from,toRecipients,receivedDateTime,hasAttachments,internetMessageId"
MAX_PREVIEW_LIMIT = 200


def _graph_get(url: str, token: str, *, accept: str = "application/json") -> bytes:
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": accept,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise ConnectorError(f"Microsoft Graph request failed with HTTP {exc.code}.", status_code=502) from exc
    except urllib.error.URLError as exc:
        raise ConnectorError(f"Microsoft Graph connection failed: {exc.reason}.", status_code=502) from exc
    except Exception as exc:  # noqa: BLE001
        raise ConnectorError(f"Microsoft Graph request failed ({type(exc).__name__}).", status_code=502) from exc


def _format_recipient(obj: dict | None) -> str:
    if not isinstance(obj, dict):
        return ""
    ea = obj.get("emailAddress") if isinstance(obj.get("emailAddress"), dict) else obj
    name = (ea.get("name") or "").strip()
    addr = (ea.get("address") or "").strip()
    if name and addr and name.casefold() != addr.casefold():
        return f"{name} <{addr}>"
    return addr or name


def _parse_since(since: str | None) -> str | None:
    if not since:
        return None
    text = since.strip()[:10]
    try:
        d = date.fromisoformat(text)
    except ValueError as exc:
        raise ConnectorError(f"Invalid 'since' date '{since}'; expected YYYY-MM-DD.", status_code=400) from exc
    return f"{d.isoformat()}T00:00:00Z"


def preview(
    account,
    *,
    folder: str | None = None,
    query: str = "",
    since: str | None = None,
    limit: int = 50,
) -> dict:
    """Preview messages in a Microsoft Graph mail folder using GET + $select."""
    token = resolve_secret(account)
    resolved_folder = (folder or account.default_folder or "Inbox").strip() or "Inbox"
    limit = max(1, min(int(limit or 50), MAX_PREVIEW_LIMIT))
    since_iso = _parse_since(since)
    q = (query or "").strip()

    params: dict[str, str] = {
        "$select": SELECT_FIELDS,
        "$top": str(limit),
    }
    if q:
        safe_q = q.replace('"', "")
        params["$search"] = f'"{safe_q}"'
    else:
        params["$orderby"] = "receivedDateTime desc"
        if since_iso:
            params["$filter"] = f"receivedDateTime ge {since_iso}"

    encoded_folder = urllib.parse.quote(resolved_folder, safe="")
    qs = urllib.parse.urlencode(params, safe="$,:")
    url = f"{GRAPH_BASE}/me/mailFolders/{encoded_folder}/messages?{qs}"

    raw = _graph_get(url, token, accept="application/json")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConnectorError("Microsoft Graph returned invalid JSON.", status_code=502) from exc

    previews: list[MessagePreview] = []
    for row in payload.get("value", []):
        if not isinstance(row, dict):
            continue
        received = row.get("receivedDateTime")
        if q and since_iso and isinstance(received, str) and received < since_iso:
            continue
        recipients = [
            formatted
            for r in (row.get("toRecipients") or [])
            if (formatted := _format_recipient(r))
        ]
        previews.append(
            MessagePreview(
                remote_id=str(row.get("id") or ""),
                uid=None,
                folder=resolved_folder,
                subject=str(row.get("subject") or ""),
                sender=_format_recipient(row.get("from")),
                recipients=recipients,
                sent_at=received if isinstance(received, str) else None,
                size=None,
                has_attachments=bool(row.get("hasAttachments", False)),
                message_id_header=str(row.get("internetMessageId") or ""),
            )
        )

    return {
        "folder": resolved_folder,
        "uidvalidity": None,
        "delta_link": str(payload.get("@odata.deltaLink") or payload.get("@odata.nextLink") or ""),
        "messages": previews,
    }


def fetch_messages(
    account,
    *,
    folder: str | None = None,
    remote_ids: list[str],
) -> list[FetchedMessage]:
    """Download exact raw RFC 822 MIME bytes via GET /me/messages/{id}/$value."""
    token = resolve_secret(account)
    resolved_folder = (folder or account.default_folder or "Inbox").strip() or "Inbox"
    if not remote_ids:
        return []

    results: list[FetchedMessage] = []
    for mid in remote_ids:
        clean_id = str(mid).strip()
        if not clean_id:
            continue
        encoded_id = urllib.parse.quote(clean_id, safe="")
        url = f"{GRAPH_BASE}/me/messages/{encoded_id}/$value"
        raw_bytes = _graph_get(url, token, accept="message/rfc822")
        msg_preview = MessagePreview(
            remote_id=clean_id,
            uid=None,
            folder=resolved_folder,
            subject="",
            sender="",
            size=len(raw_bytes),
        )
        results.append(FetchedMessage(preview=msg_preview, raw_rfc822=raw_bytes))
    return results
