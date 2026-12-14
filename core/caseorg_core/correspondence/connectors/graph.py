"""Strictly read-only Microsoft Graph mail connector.

Safety guarantees:
- Uses ONLY HTTP GET requests against https://graph.microsoft.com/v1.0.
- Preview reads headers and requests body text only for a text search.
- Download fetches exact raw RFC 822 MIME bytes through the selected folder.
- Never sends POST, PATCH, PUT, or DELETE requests to Microsoft Graph.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from datetime import date
from html import unescape

from django.utils.html import strip_tags

from .graph_oauth import access_token

from .base import (
    ConnectorError,
    FetchedMessage,
    MailFolder,
    MessagePreview,
    matches_tags,
    normalize_tags,
)

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
SELECT_FIELDS = "id,subject,from,toRecipients,receivedDateTime,hasAttachments,internetMessageId,categories"
WELL_KNOWN_FOLDERS = frozenset(
    {
        "archive",
        "clutter",
        "conflicts",
        "conversationhistory",
        "deleteditems",
        "drafts",
        "inbox",
        "junkemail",
        "localfailures",
        "msgfolderroot",
        "outbox",
        "recoverableitemsdeletions",
        "scheduled",
        "searchfolders",
        "sentitems",
        "serverfailures",
        "syncissues",
    }
)


def _mailbox_prefix(account, shared_mailbox: str | None = None) -> tuple[str, str]:
    """Return (base_url, effective_shared_mailbox). Use the selected shared mailbox or the signed-in account."""
    effective = (
        shared_mailbox if shared_mailbox is not None else getattr(account, "shared_mailbox", "") or ""
    ).strip()
    if effective:
        encoded = _path_id(effective)
        return "/".join((GRAPH_BASE, "users", encoded)), effective
    return f"{GRAPH_BASE}/me", ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


urlopen = urllib.request.build_opener(_NoRedirect()).open


def _graph_get(url: str, token: str, *, accept: str = "application/json", page_size: int | None = None) -> bytes:
    target = urllib.parse.urlsplit(url)
    if (target.scheme, target.netloc) != ("https", "graph.microsoft.com") or not target.path.startswith("/v1.0/"):
        raise ConnectorError("Microsoft Graph returned an invalid continuation URL.", status_code=424)
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": accept,
            "Content-Type": "application/json",
            "Prefer": 'IdType="ImmutableId"' + (f", odata.maxpagesize={int(page_size)}" if page_size else ""),
        },
    )
    try:
        with urlopen(req, timeout=30) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        errors = {
            401: "Microsoft Graph rejected this connection. Reconnect Microsoft or check the Entra credentials.",
            403: "Microsoft Graph denied read access to this mailbox. Verify the mailbox address and its Exchange permissions.",
            404: "Microsoft Graph could not find the mailbox, folder, or message.",
            410: "Microsoft Graph expired the folder sync state.",
            429: "Microsoft Graph throttled this connection. Try again later.",
        }
        status = exc.code if exc.code in errors else 424
        detail = errors.get(exc.code, f"Microsoft Graph could not complete the request (HTTP {exc.code}).")
        raise ConnectorError(detail, status_code=status) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ConnectorError("Could not reach Microsoft Graph. Check the connection and try again.",
                             status_code=424) from exc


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


def _graph_get_json(url: str, token: str, *, page_size: int | None = None) -> dict:
    raw = _graph_get(url, token, accept="application/json", page_size=page_size)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConnectorError("Microsoft Graph returned invalid JSON.", status_code=424) from exc
    if not isinstance(payload, dict):
        raise ConnectorError("Microsoft Graph returned unexpected JSON structure.", status_code=424)
    return payload


def _pages(url: str, token: str) -> Iterator[dict]:
    seen = set()
    while url:
        if url in seen:
            raise ConnectorError("Microsoft Graph repeated a continuation URL.", status_code=424)
        seen.add(url)
        page = _graph_get_json(url, token)
        yield page
        url = page.get("@odata.nextLink") or ""


def list_folders(account, *, shared_mailbox: str | None = None) -> list[MailFolder]:
    """Discover folder metadata without reading messages, including nested and paged folders."""
    token = access_token(account)
    root, effective_mb = _mailbox_prefix(account, shared_mailbox)
    qs = "$top=100&$select=id,displayName,childFolderCount,totalItemCount"
    queue = [(f"{root}/mailFolders?{qs}", "")]
    results = []
    for url, parent in queue:
        for page in _pages(url, token):
            for row in page.get("value", []):
                if not isinstance(row, dict) or not row.get("id"):
                    continue
                folder_id = row["id"]
                name = row.get("displayName") or folder_id
                path = f"{parent}/{name}" if parent else name
                results.append(MailFolder(
                    id=folder_id, name=name, path=path, shared=bool(effective_mb),
                    total_count=row.get("totalItemCount"),
                ))
                if row.get("childFolderCount"):
                    encoded_id = urllib.parse.quote(folder_id, safe="")
                    queue.append((f"{root}/mailFolders/{encoded_id}/childFolders?{qs}", path))
    return results


def resolve_folder_ref(account, folder: str, *, shared_mailbox: str | None = None) -> str:
    """Resolve a legacy display path to one exact Graph ID. Opaque IDs are case-sensitive."""
    if folder.startswith("id:") and len(folder) > 3:
        return folder[3:]
    if folder.casefold() in WELL_KNOWN_FOLDERS:
        return folder
    # Graph IDs can contain slashes. Prefer the exact ID before interpreting a legacy path.
    folders = list_folders(account, shared_mailbox=shared_mailbox)
    if any(f.id == folder for f in folders):
        return folder
    matches = [f.id for f in folders if f.path.casefold() == folder.casefold()]
    if len(matches) == 1:
        return matches[0]
    raise ConnectorError(f"Select a valid, unambiguous Graph folder for '{folder}'.", status_code=400)


def _path_id(value: str) -> str:
    if not value or value in {".", ".."}:
        raise ConnectorError("Invalid Microsoft Graph identifier.", status_code=400)
    return urllib.parse.quote(value, safe="")


def _folder_messages_url(account, folder_id: str, shared_mailbox: str | None) -> str:
    root, _ = _mailbox_prefix(account, shared_mailbox)
    return f"{root}/mailFolders/{_path_id(folder_id)}/messages"


def delta_page(account, *, folder_id: str, shared_mailbox: str, cursor: str, limit: int) -> dict:
    """Read one page of changes for the selected folder.

    Page size goes in the Prefer header: on message delta, ``$top`` caps the
    whole initial sync (Graph returns the newest N then a deltaLink), which
    silently skipped older mail.
    """
    url = _folder_messages_url(account, folder_id, shared_mailbox)
    qs = urllib.parse.urlencode({"$select": SELECT_FIELDS}, safe="$,")
    # Graph issues opaque continuation URLs for this same collection and can
    # use canonical IDs instead of the aliases in the first request.
    if cursor and not urllib.parse.urlsplit(cursor).path.casefold().endswith("/messages/delta"):
        raise ConnectorError("Microsoft Graph returned an invalid delta continuation.", status_code=424)
    return _graph_get_json(cursor or f"{url}/delta?{qs}", access_token(account), page_size=limit)


def preview_pages(
    account,
    *,
    folder: str,
    shared_mailbox: str,
    query: str,
    since: str | None,
    cursor_url: str = "",
) -> Iterator[tuple[str, list[MessagePreview], str]]:
    """Walk the selected folder even when Graph's indexed search would cap the results."""
    token = access_token(account)
    since_iso = _parse_since(since)
    needle = " ".join(query.casefold().split())
    fields = f"{SELECT_FIELDS},body" if needle else SELECT_FIELDS
    params = {"$select": fields, "$top": "100", "$orderby": "receivedDateTime desc"}
    if since_iso:
        params["$filter"] = f"receivedDateTime ge {since_iso}"
    qs = urllib.parse.urlencode(params, safe="$,:", quote_via=urllib.parse.quote)
    url = cursor_url or f"{_folder_messages_url(account, folder, shared_mailbox)}?{qs}"

    for payload in _pages(url, token):
        previews = []
        for row in payload.get("value", []):
            if not isinstance(row, dict) or not row.get("id"):
                continue
            received = row.get("receivedDateTime")
            if since_iso and (not isinstance(received, str) or received[:10] < since_iso[:10]):
                continue
            subject = str(row.get("subject") or "")
            sender = _format_recipient(row.get("from"))
            if needle:
                body = row.get("body") or {}
                content = body.get("content") or ""
                if body.get("contentType", "").casefold() == "html":
                    content = unescape(strip_tags(content.replace("><", "> <")))
                if not any(needle in " ".join(value.casefold().split()) for value in (subject, sender, content)):
                    continue
            recipients = [
                formatted
                for r in (row.get("toRecipients") or [])
                if (formatted := _format_recipient(r))
            ]
            previews.append(
                MessagePreview(
                    remote_id=row["id"],
                    uid=None,
                    folder=folder,
                    subject=subject,
                    sender=sender,
                    recipients=recipients,
                    sent_at=received if isinstance(received, str) else None,
                    has_attachments=bool(row.get("hasAttachments", False)),
                    message_id_header=str(row.get("internetMessageId") or ""),
                    tags=normalize_tags(row.get("categories") or []),
                )
            )
        next_url = payload.get("@odata.nextLink") or ""
        yield url, previews, next_url
        url = next_url


def fetch_messages(
    account,
    *,
    folder: str | None = None,
    shared_mailbox: str | None = None,
    remote_ids: list[str],
    fetch_tags: bool = False,
    skip_missing: bool = False,
    category_filters: tuple[tuple[list[str], str], ...] = (),
) -> tuple[list[FetchedMessage], list[MessagePreview]]:
    """Download MIME through the selected folder so a message ID cannot widen scope."""
    token = access_token(account)
    resolved_folder = (folder or account.default_folder or "Inbox").strip() or "Inbox"
    results: list[FetchedMessage] = []
    rejected: list[MessagePreview] = []
    for mid in remote_ids:
        clean_id = str(mid).strip()
        if not clean_id:
            continue
        encoded_id = _path_id(clean_id)
        tags: list[str] = []
        subject = message_id = ""
        url = f"{_folder_messages_url(account, resolved_folder, shared_mailbox)}/{encoded_id}"
        try:
            if fetch_tags or category_filters:
                meta = _graph_get_json(f"{url}?$select=id,subject,categories,internetMessageId", token)
                tags = normalize_tags(meta.get("categories") or [])
                subject = str(meta.get("subject") or "")
                message_id = str(meta.get("internetMessageId") or "")
            preview = MessagePreview(
                remote_id=clean_id,
                uid=None,
                folder=resolved_folder,
                subject=subject,
                sender="",
                message_id_header=message_id,
                tags=tags,
            )
            if any(not matches_tags(tags, required, mode) for required, mode in category_filters):
                rejected.append(preview)
                continue
            raw_bytes = _graph_get(f"{url}/$value", token, accept="message/rfc822")
        except ConnectorError as exc:
            if skip_missing and exc.status_code == 404:
                continue  # The message left this folder between delta and download.
            raise
        preview.size = len(raw_bytes)
        results.append(FetchedMessage(preview=preview, raw_rfc822=raw_bytes))
    return results, rejected
