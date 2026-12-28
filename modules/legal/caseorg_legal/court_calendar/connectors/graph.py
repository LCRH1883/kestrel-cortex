"""Microsoft Graph Calendar connector (one-way push of court & trial dates).

Uses Microsoft Graph REST API v1.0 with an OAuth bearer token read from a server
environment variable (Calendars.ReadWrite / Calendars.ReadWrite.Shared for shared
mailboxes). Supports listing calendars so the user can pick which calendar to sync to,
and idempotent create/update/delete of events tracked by this app.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from datetime import timedelta

from ..times import repeated_hour
from .base import (
    CalendarConnectorError,
    CalendarEventPayload,
    ExternalCalendar,
    _local_dt,
    resolve_secret,
)

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
REQUEST_TIMEOUT = 30


def _mailbox_root(account, shared_mailbox: str | None = None) -> str:
    effective = (
        shared_mailbox if shared_mailbox is not None else getattr(account, "shared_mailbox", "") or ""
    ).strip()
    if effective:
        encoded = urllib.parse.quote(effective, safe="")
        return "/".join((GRAPH_BASE, "users", encoded))
    return f"{GRAPH_BASE}/me"


def _graph_request(
    token: str,
    method: str,
    url: str,
    *,
    body: dict | None = None,
) -> tuple[int, dict]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    data: bytes | None = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")

    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read()
            if not raw:
                return status, {}
            return status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and method == "DELETE":
            return 404, {}
        detail = ""
        try:
            err_body = json.loads(exc.read().decode("utf-8", errors="replace"))
            detail = err_body.get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            pass
        if exc.code in (401, 403):
            raise CalendarConnectorError(
                f"Microsoft Graph rejected the token (HTTP {exc.code}). "
                "Ensure the token is valid and grants Calendars.ReadWrite.",
                status_code=502,
            ) from exc
        raise CalendarConnectorError(
            f"Microsoft Graph calendar error (HTTP {exc.code}){': ' + detail if detail else ''}.",
            status_code=502,
        ) from exc
    except urllib.error.URLError as exc:
        raise CalendarConnectorError(f"Could not reach Microsoft Graph: {exc.reason}", status_code=502) from exc


def list_calendars(account, *, shared_mailbox: str | None = None) -> list[ExternalCalendar]:
    """List calendars available in the user's mailbox or shared mailbox."""
    token = resolve_secret(account.secret_env_var)
    root = _mailbox_root(account, shared_mailbox)
    params = urllib.parse.urlencode(
        {"$top": "100", "$select": "id,name,canEdit,isDefaultCalendar,owner"},
        safe="$,",
        quote_via=urllib.parse.quote,
    )
    _status, data = _graph_request(token, "GET", f"{root}/calendars?{params}")
    results: list[ExternalCalendar] = []
    for row in data.get("value") or []:
        cid = str(row.get("id") or "").strip()
        name = str(row.get("name") or "").strip()
        if not cid or not name:
            continue
        owner_obj = row.get("owner") or {}
        owner = str(owner_obj.get("address") or owner_obj.get("name") or "").strip()
        results.append(
            ExternalCalendar(
                id=cid,
                name=name,
                can_edit=bool(row.get("canEdit", True)),
                is_default=bool(row.get("isDefaultCalendar", False)),
                owner=owner,
            )
        )
    return results


def for_graph(payload: CalendarEventPayload) -> CalendarEventPayload:
    """Graph receives local clock strings and a zone without the fold.
    Use UTC for both ends if either clock reading would lose its occurrence.
    """
    if payload.all_day or payload.timezone == "UTC":
        return payload
    zone = payload.timezone or "America/Vancouver"
    if any(repeated_hour(_local_dt(instant, zone)) for instant in (payload.start_at, payload.end_at)):
        return replace(payload, timezone="UTC")
    return payload


def _event_to_graph_body(payload: CalendarEventPayload) -> dict:
    payload = for_graph(payload)
    tz = payload.timezone or "America/Vancouver"
    if payload.all_day:
        start_d = _local_dt(payload.start_at, tz).date()
        end_d = _local_dt(payload.end_at, tz).date()
        if end_d <= start_d:
            end_d = start_d + timedelta(days=1)
        start_obj = {"dateTime": f"{start_d.isoformat()}T00:00:00", "timeZone": tz}
        end_obj = {"dateTime": f"{end_d.isoformat()}T00:00:00", "timeZone": tz}
    else:
        start_local = _local_dt(payload.start_at, tz)
        end_local = _local_dt(payload.end_at, tz)
        start_obj = {"dateTime": start_local.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": tz}
        end_obj = {"dateTime": end_local.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": tz}

    body: dict = {
        "subject": payload.summary,
        "isAllDay": payload.all_day,
        "start": start_obj,
        "end": end_obj,
        "body": {"contentType": "text", "content": payload.description},
        "categories": list(payload.categories),
        "showAs": "tentative" if payload.status == "TENTATIVE" else "busy",
    }
    if payload.location:
        body["location"] = {"displayName": payload.location}
    if payload.reminder_minutes is not None and payload.reminder_minutes > 0:
        body["isReminderOn"] = True
        body["reminderMinutesBeforeStart"] = int(payload.reminder_minutes)
    else:
        body["isReminderOn"] = False
    return body


def upsert_event(
    account,
    calendar_id: str,
    payload: CalendarEventPayload,
    *,
    external_event_id: str = "",
    shared_mailbox: str | None = None,
) -> tuple[str, str]:
    """Create or update an event in the chosen Microsoft Graph calendar.

    Returns (external_event_id, change_key_or_etag).
    """
    token = resolve_secret(account.secret_env_var)
    root = _mailbox_root(account, shared_mailbox)
    cal_seg = urllib.parse.quote(calendar_id, safe="")
    body = _event_to_graph_body(payload)

    if external_event_id:
        ev_seg = urllib.parse.quote(external_event_id, safe="")
        url = f"{root}/calendars/{cal_seg}/events/{ev_seg}"
        try:
            _status, data = _graph_request(token, "PATCH", url, body=body)
            return str(data.get("id") or external_event_id), str(data.get("changeKey") or "")
        except CalendarConnectorError as exc:
            # If the remote event was manually deleted (404), recreate it cleanly.
            if "HTTP 404" not in str(exc):
                raise

    url = f"{root}/calendars/{cal_seg}/events"
    _status, data = _graph_request(token, "POST", url, body=body)
    new_id = str(data.get("id") or "").strip()
    if not new_id:
        raise CalendarConnectorError("Microsoft Graph did not return an event ID.", status_code=502)
    return new_id, str(data.get("changeKey") or "")


def delete_event(
    account,
    calendar_id: str,
    external_event_id: str,
    *,
    shared_mailbox: str | None = None,
) -> None:
    """Delete a previously synced app-owned event from the chosen Graph calendar."""
    if not external_event_id:
        return
    token = resolve_secret(account.secret_env_var)
    root = _mailbox_root(account, shared_mailbox)
    cal_seg = urllib.parse.quote(calendar_id, safe="")
    ev_seg = urllib.parse.quote(external_event_id, safe="")
    _graph_request(token, "DELETE", f"{root}/calendars/{cal_seg}/events/{ev_seg}")
