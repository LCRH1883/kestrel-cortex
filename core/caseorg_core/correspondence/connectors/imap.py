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

from .base import ConnectorError, FetchedMessage, MessagePreview, resolve_secret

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


def preview(
    account,
    *,
    folder: str | None = None,
    query: str = "",
    since: str | None = None,
    limit: int = 50,
) -> dict:
    """Search and preview message headers in a folder without marking anything \\Seen."""
    resolved_folder = (folder or account.default_folder or "INBOX").strip() or "INBOX"
    limit = max(1, min(int(limit or 50), MAX_PREVIEW_LIMIT))
    since_date = _parse_since(since)

    client = _connect(account)
    try:
        select_info = client.select_folder(resolved_folder, readonly=True)
        uidvalidity = _extract_uidvalidity(select_info)

        criteria: list = []
        if since_date is not None:
            criteria.extend(["SINCE", since_date])
        q = (query or "").strip()
        if q:
            criteria.extend(["TEXT", q])
        if not criteria:
            criteria = ["ALL"]

        uids = list(client.search(criteria))
        selected_uids = sorted((int(u) for u in uids), reverse=True)[:limit]
        if not selected_uids:
            return {"folder": resolved_folder, "uidvalidity": uidvalidity, "messages": []}

        fetched = client.fetch(selected_uids, ["ENVELOPE", "RFC822.SIZE", "BODYSTRUCTURE"])
        previews = [
            _envelope_to_preview(uid, resolved_folder, fetched[uid])
            for uid in selected_uids
            if uid in fetched
        ]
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
        select_info = client.select_folder(resolved_folder, readonly=True)
        uidvalidity = _extract_uidvalidity(select_info)
        fetched = client.fetch(uids, ["ENVELOPE", "RFC822.SIZE", "BODYSTRUCTURE", "BODY.PEEK[]"])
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
