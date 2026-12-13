"""Strictly read-only IMAP connector (covers Gmail with app password and standard IMAP).

Safety guarantees:
- Always selects folders with `readonly=True` (IMAP EXAMINE).
- Preview fetches only ENVELOPE, RFC822.SIZE and BODYSTRUCTURE.
- Download fetches `BODY.PEEK[]` (never `RFC822` or `BODY[]`), so `\\Seen` is never set.
- Zero write commands (no flag changes, delete, move, copy, append, or expunge).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from email.header import decode_header, make_header

from imapclient import IMAPClient

from .base import (
    ConnectorError,
    FetchedMessage,
    MailFolder,
    MessagePreview,
    matches_tags,
    normalize_tags,
    resolve_secret,
)

MAX_PREVIEW_LIMIT = 200


def _decode_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = str(value)
    try:
        return str(make_header(decode_header(text))).strip()
    except Exception:  # noqa: BLE001
        return text.strip()


def _format_address(addr) -> str:
    if addr is None:
        return ""
    name = _decode_str(getattr(addr, "name", None) if not isinstance(addr, tuple) or hasattr(addr, "name") else addr[0])
    mailbox = _decode_str(
        getattr(addr, "mailbox", None) if not isinstance(addr, tuple) or hasattr(addr, "mailbox") else addr[2]
    )
    host = _decode_str(getattr(addr, "host", None) if not isinstance(addr, tuple) or hasattr(addr, "host") else addr[3])
    email_addr = f"{mailbox}@{host}" if mailbox and host else (mailbox or host)
    if name and email_addr:
        return f"{name} <{email_addr}>"
    return email_addr or name


def _has_attachments(bodystructure) -> bool:
    """Recursively inspect an IMAP BODYSTRUCTURE tuple/list for attachments."""
    if not bodystructure or not isinstance(bodystructure, (tuple, list)):
        return False
    # Multipart: ([part1, part2, ...], subtype, ...)
    if isinstance(bodystructure[0], (list, tuple)) and bodystructure[0] and isinstance(bodystructure[0][0], (list, tuple)):
        return any(_has_attachments(sub) for sub in bodystructure[0])
    if isinstance(bodystructure[0], list):
        return any(_has_attachments(sub) for sub in bodystructure[0])

    # Single body part: (type, subtype, params, id, desc, encoding, size, ...)
    media_type = _decode_str(bodystructure[0]).lower() if len(bodystructure) > 0 else ""
    media_sub = _decode_str(bodystructure[1]).lower() if len(bodystructure) > 1 else ""
    params = bodystructure[2] if len(bodystructure) > 2 else None

    # Check for explicit disposition ("attachment", ...) in trailing fields
    for item in bodystructure[7:]:
        if isinstance(item, (tuple, list)) and item:
            first = _decode_str(item[0]).lower()
            if first == "attachment":
                return True
            if first == "inline" and media_type not in {"text", "multipart"}:
                # Check if inline part has a filename param
                if len(item) > 1 and isinstance(item[1], (tuple, list)):
                    keys = [_decode_str(k).lower() for k in item[1][0::2]]
                    if "filename" in keys or "name" in keys:
                        return True

    # Non-text single part (e.g. application/pdf, image/*) or explicit filename/name param
    if media_type and media_type not in {"text", "multipart"}:
        return True
    if isinstance(params, (tuple, list)):
        keys = [_decode_str(k).lower() for k in params[0::2]]
        if ("name" in keys or "filename" in keys) and not (media_type == "text" and media_sub in {"plain", "html"}):
            return True
    return False


def _extract_tags(data: dict) -> list[str]:
    """Extract custom IMAP keywords (non-system FLAGS) and Gmail labels if present."""
    raw_items: list = []
    for key in (b"FLAGS", "FLAGS", b"X-GM-LABELS", "X-GM-LABELS"):
        val = data.get(key)
        if val:
            raw_items.extend(val if isinstance(val, (list, tuple, set)) else [val])
    tags: list[str] = []
    for item in raw_items:
        text = _decode_str(item).strip().strip('"')
        if not text or text.startswith("\\"):
            continue
        tags.append(text)
    return normalize_tags(tags)


def _envelope_to_preview(uid: int, folder: str, data: dict) -> MessagePreview:
    env = data.get(b"ENVELOPE") or data.get("ENVELOPE")
    size = data.get(b"RFC822.SIZE") or data.get("RFC822.SIZE")
    bs = data.get(b"BODYSTRUCTURE") or data.get("BODYSTRUCTURE")

    subject = ""
    sender = ""
    recipients: list[str] = []
    sent_at: str | None = None
    message_id = ""

    if env is not None:
        subject = _decode_str(getattr(env, "subject", None))
        from_list = getattr(env, "from_", None) or []
        if from_list:
            sender = _format_address(from_list[0])
        for field_name in ("to", "cc"):
            for addr in getattr(env, field_name, None) or []:
                formatted = _format_address(addr)
                if formatted:
                    recipients.append(formatted)
        dt = getattr(env, "date", None)
        if isinstance(dt, datetime):
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            sent_at = dt.isoformat()
        elif dt:
            sent_at = _decode_str(dt)
        message_id = _decode_str(getattr(env, "message_id", None))

    return MessagePreview(
        remote_id=str(uid),
        uid=int(uid),
        folder=folder,
        subject=subject,
        sender=sender,
        recipients=recipients,
        sent_at=sent_at,
        size=int(size) if size is not None else None,
        has_attachments=_has_attachments(bs),
        message_id_header=message_id,
        tags=_extract_tags(data),
    )


def _extract_uidvalidity(select_info: dict | None) -> int | None:
    if not isinstance(select_info, dict):
        return None
    raw = select_info.get(b"UIDVALIDITY")
    if raw is None:
        raw = select_info.get("UIDVALIDITY")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _parse_since(since: str | None) -> date | None:
    if not since:
        return None
    text = since.strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ConnectorError(f"Invalid 'since' date '{since}'; expected YYYY-MM-DD.", status_code=400) from exc


def _connect(account) -> IMAPClient:
    secret = resolve_secret(account)
    host = (account.host or "").strip()
    if not host:
        raise ConnectorError("IMAP account is missing a host.", status_code=400)
    username = (account.username or "").strip()
    if not username:
        raise ConnectorError("IMAP account is missing a username.", status_code=400)
    try:
        client = IMAPClient(host, port=account.port or 993, ssl=bool(account.use_tls), timeout=30)
        client.login(username, secret)
        return client
    except ConnectorError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ConnectorError(f"IMAP connection or login failed ({type(exc).__name__}).", status_code=502) from exc


def _safe_logout(client) -> None:
    try:
        client.logout()
    except Exception:  # noqa: BLE001
        pass


def _has_gmail_ext(client) -> bool:
    try:
        return bool(client.has_capability(b"X-GM-EXT-1"))
    except Exception:  # noqa: BLE001
        return False


def _gmail_label_criteria(tags: list[str], mode: str) -> list:
    """Build Gmail X-GM-RAW label search criteria when the server supports X-GM-EXT-1."""
    if not tags:
        return []
    clauses = []
    for tag in tags:
        safe = tag.replace('"', "").strip()
        if safe:
            clauses.append(f'label:"{safe}"')
    if not clauses:
        return []
    expr = " ".join(clauses) if mode == "all" else f"({' OR '.join(clauses)})"
    return ["X-GM-RAW", expr]


def _keyword_criteria(tags: list[str], mode: str) -> list:
    """Build IMAP KEYWORD search criteria for tags that are valid IMAP keyword atoms."""
    atoms = [t for t in tags if t and not any(ch.isspace() or ch in '()"\\' for ch in t)]
    if not atoms:
        return []
    if mode == "all" or len(atoms) == 1:
        out: list = []
        for tag in atoms:
            out.extend(["KEYWORD", tag])
        return out
    # Binary prefix OR chain: ["OR", ["KEYWORD", a], ["OR", ["KEYWORD", b], ["KEYWORD", c]]]
    expr: list = ["KEYWORD", atoms[-1]]
    for tag in reversed(atoms[:-1]):
        expr = ["OR", ["KEYWORD", tag], expr]
    return expr


def list_folders(account, *, shared_mailbox: str | None = None) -> list[MailFolder]:
    """List IMAP folders (including shared/other-user namespaces) strictly read-only."""
    effective_shared = (
        shared_mailbox if shared_mailbox is not None else getattr(account, "shared_mailbox", "") or ""
    ).strip()
    client = _connect(account)
    try:
        shared_prefixes: list[str] = []
        if effective_shared:
            shared_prefixes.append(effective_shared.casefold())
        try:
            ns = client.namespace()
            if isinstance(ns, (tuple, list)) and len(ns) >= 3:
                for group in (ns[1], ns[2]):  # other_users, shared
                    for entry in group or ():
                        if isinstance(entry, (tuple, list)) and entry:
                            prefix = _decode_str(entry[0]).strip()
                            if prefix:
                                shared_prefixes.append(prefix.casefold())
        except Exception:  # noqa: BLE001
            pass

        raw_folders = client.list_folders()
        results: list[MailFolder] = []
        for entry in raw_folders:
            if not isinstance(entry, (tuple, list)) or len(entry) < 3:
                continue
            flags, _delim, raw_name = entry[0], entry[1], entry[2]
            name = _decode_str(raw_name).strip()
            if not name:
                continue
            lower_name = name.casefold()
            flag_strs = {_decode_str(f).casefold() for f in (flags or ())}
            is_shared = (
                any(lower_name.startswith(p) for p in shared_prefixes)
                or lower_name.startswith("shared/")
                or lower_name.startswith("shared.")
                or lower_name.startswith("other users/")
                or lower_name.startswith("other users.")
                or "\\shared" in flag_strs
            )
            results.append(MailFolder(id=name, name=name, path=name, shared=is_shared,
                                      special="sent" if "\\sent" in flag_strs else ""))
        return results
    except ConnectorError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ConnectorError(f"IMAP folder list failed ({type(exc).__name__}).", status_code=502) from exc
    finally:
        _safe_logout(client)


def preview(
    account,
    *,
    folder: str | None = None,
    shared_mailbox: str | None = None,
    query: str = "",
    since: str | None = None,
    tags: list[str] | None = None,
    tag_match_mode: str = "any",
    limit: int = 50,
) -> dict:
    """Search and preview message headers in a folder without marking anything \\Seen."""
    resolved_folder = (folder or account.default_folder or "INBOX").strip() or "INBOX"
    limit = max(1, min(int(limit or 50), MAX_PREVIEW_LIMIT))
    since_date = _parse_since(since)
    req_tags = normalize_tags(tags)

    client = _connect(account)
    try:
        select_info = client.select_folder(resolved_folder, readonly=True)
        uidvalidity = _extract_uidvalidity(select_info)

        gmail_ext = _has_gmail_ext(client)
        base_criteria: list = []
        if since_date is not None:
            base_criteria.extend(["SINCE", since_date])
        q = (query or "").strip()
        if q:
            base_criteria.extend(["TEXT", q])

        tag_criteria = (
            _gmail_label_criteria(req_tags, tag_match_mode)
            if gmail_ext
            else _keyword_criteria(req_tags, tag_match_mode)
        )
        search_criteria = [*base_criteria, *tag_criteria] if tag_criteria else (base_criteria or ["ALL"])

        try:
            uids = list(client.search(search_criteria))
        except Exception:  # noqa: BLE001
            if not tag_criteria:
                raise
            uids = list(client.search(base_criteria or ["ALL"]))

        fetch_cap = max(limit, MAX_PREVIEW_LIMIT) if req_tags else limit
        selected_uids = sorted((int(u) for u in uids), reverse=True)[:fetch_cap]
        if not selected_uids:
            return {"folder": resolved_folder, "uidvalidity": uidvalidity, "messages": []}

        fetch_parts = ["ENVELOPE", "RFC822.SIZE", "BODYSTRUCTURE", "FLAGS"]
        if gmail_ext:
            fetch_parts.append("X-GM-LABELS")
        fetched = client.fetch(selected_uids, fetch_parts)
        previews: list[MessagePreview] = []
        for uid in selected_uids:
            if uid not in fetched:
                continue
            item = _envelope_to_preview(uid, resolved_folder, fetched[uid])
            if req_tags and not matches_tags(item.tags, req_tags, tag_match_mode):
                continue
            previews.append(item)
            if len(previews) >= limit:
                break
        return {"folder": resolved_folder, "uidvalidity": uidvalidity, "messages": previews}
    except ConnectorError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ConnectorError(f"IMAP preview failed ({type(exc).__name__}).", status_code=502) from exc
    finally:
        _safe_logout(client)


def fetch_messages_with_meta(
    account,
    *,
    folder: str | None = None,
    remote_ids: list[str],
) -> tuple[str, int | None, list[FetchedMessage]]:
    """Fetch raw RFC 822 bytes using BODY.PEEK[] (never sets \\Seen) and return (folder, uidvalidity, messages)."""
    resolved_folder = (folder or account.default_folder or "INBOX").strip() or "INBOX"
    if not remote_ids:
        return resolved_folder, None, []

    uids: list[int] = []
    for rid in remote_ids:
        try:
            uids.append(int(str(rid).strip()))
        except ValueError as exc:
            raise ConnectorError(f"Invalid IMAP UID: '{rid}'.", status_code=400) from exc

    client = _connect(account)
    try:
        gmail_ext = _has_gmail_ext(client)
        select_info = client.select_folder(resolved_folder, readonly=True)
        uidvalidity = _extract_uidvalidity(select_info)
        fetch_parts = ["ENVELOPE", "RFC822.SIZE", "BODYSTRUCTURE", "FLAGS", "BODY.PEEK[]"]
        if gmail_ext:
            fetch_parts.append("X-GM-LABELS")
        fetched = client.fetch(uids, fetch_parts)
        results: list[FetchedMessage] = []
        for uid in uids:
            data = fetched.get(uid)
            if not data:
                continue
            raw = (
                data.get(b"BODY[]")
                or data.get(b"BODY.PEEK[]")
                or data.get("BODY[]")
                or data.get("BODY.PEEK[]")
            )
            if not raw:
                continue
            if isinstance(raw, str):
                raw = raw.encode("utf-8")
            msg_preview = _envelope_to_preview(uid, resolved_folder, data)
            results.append(FetchedMessage(preview=msg_preview, raw_rfc822=bytes(raw)))
        return resolved_folder, uidvalidity, results
    except ConnectorError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ConnectorError(f"IMAP fetch failed ({type(exc).__name__}).", status_code=502) from exc
    finally:
        _safe_logout(client)


def fetch_messages(
    account,
    *,
    folder: str | None = None,
    remote_ids: list[str],
) -> list[FetchedMessage]:
    """Fetch raw RFC 822 bytes via BODY.PEEK[] (strictly read-only)."""
    _, _, messages = fetch_messages_with_meta(account, folder=folder, remote_ids=remote_ids)
    return messages
