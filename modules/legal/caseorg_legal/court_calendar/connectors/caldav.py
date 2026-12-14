"""CalDAV calendar connector (Apple iCloud, Fastmail, Nextcloud, Radicale, etc.).

Uses Python stdlib (urllib.request + xml.etree.ElementTree) with HTTP Basic Auth
read from a server environment variable. Discovers available calendars via PROPFIND
so the user can choose which calendar to sync to, and pushes RFC 5545 VEVENTs via PUT.
"""

from __future__ import annotations

import base64
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .base import (
    CalendarConnectorError,
    CalendarEventPayload,
    ExternalCalendar,
    render_ics,
    resolve_secret,
)

REQUEST_TIMEOUT = 30
NS = {
    "d": "DAV:",
    "c": "urn:ietf:params:xml:ns:caldav",
}

PROPFIND_PRINCIPAL = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop>
    <d:current-user-principal/>
    <c:calendar-home-set/>
  </d:prop>
</d:propfind>"""

PROPFIND_HOME = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop>
    <c:calendar-home-set/>
  </d:prop>
</d:propfind>"""

PROPFIND_CALENDARS = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop>
    <d:displayname/>
    <d:resourcetype/>
    <c:supported-calendar-component-set/>
  </d:prop>
</d:propfind>"""


def _auth_header(username: str, password: str) -> str:
    raw = f"{username}:{password}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def _dav_request(
    account,
    method: str,
    url: str,
    *,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    password = resolve_secret(account.secret_env_var)
    username = (account.username or "").strip()
    if not username:
        raise CalendarConnectorError("CalDAV account requires a username.", status_code=400)
    req_headers = {
        "Authorization": _auth_header(username, password),
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            status = getattr(resp, "status", 200)
            resp_headers = {k.lower(): v for k, v in resp.headers.items()} if resp.headers else {}
            return status, resp_headers, resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and method == "DELETE":
            return 404, {}, b""
        if exc.code in (401, 403):
            raise CalendarConnectorError(
                f"CalDAV server rejected credentials (HTTP {exc.code}). Check username and app password.",
                status_code=502,
            ) from exc
        raise CalendarConnectorError(f"CalDAV request failed (HTTP {exc.code}).", status_code=502) from exc
    except urllib.error.URLError as exc:
        raise CalendarConnectorError(f"Could not reach CalDAV server: {exc.reason}", status_code=502) from exc


def _resolve_href(base_url: str, href: str) -> str:
    return urllib.parse.urljoin(base_url, href.strip())


def _parse_calendars_from_multistatus(base_url: str, xml_bytes: bytes) -> list[ExternalCalendar]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise CalendarConnectorError("Invalid XML returned by CalDAV server.", status_code=502) from exc

    calendars: list[ExternalCalendar] = []
    for resp in root.findall(".//d:response", NS):
        href_el = resp.find("d:href", NS)
        if href_el is None or not (href_el.text or "").strip():
            continue
        href = _resolve_href(base_url, href_el.text)
        res_type = resp.find(".//d:resourcetype", NS)
        if res_type is None or res_type.find("c:calendar", NS) is None:
            continue
        comp_set = resp.find(".//c:supported-calendar-component-set", NS)
        if comp_set is not None:
            comps = {
                (el.attrib.get("name") or "").upper()
                for el in comp_set.findall("c:comp", NS)
            }
            if comps and "VEVENT" not in comps:
                continue
        name_el = resp.find(".//d:displayname", NS)
        name = (name_el.text or "").strip() if name_el is not None else ""
        if not name:
            name = href.rstrip("/").rsplit("/", 1)[-1] or href
        calendars.append(ExternalCalendar(id=href, name=name, can_edit=True))
    return calendars


def list_calendars(account) -> list[ExternalCalendar]:
    """Discover VEVENT-capable calendars on the CalDAV server."""
    base_url = (account.caldav_url or "").strip()
    if not base_url:
        raise CalendarConnectorError("CalDAV account requires caldav_url.", status_code=400)

    # First try listing calendars directly at caldav_url (works if user pasted calendar-home-set).
    _st, _hdrs, raw = _dav_request(
        account,
        "PROPFIND",
        base_url,
        body=PROPFIND_CALENDARS.encode("utf-8"),
        headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
    )
    direct = _parse_calendars_from_multistatus(base_url, raw)
    if direct:
        return direct

    # Otherwise follow current-user-principal -> calendar-home-set discovery.
    _st, _hdrs, raw_p = _dav_request(
        account,
        "PROPFIND",
        base_url,
        body=PROPFIND_PRINCIPAL.encode("utf-8"),
        headers={"Depth": "0", "Content-Type": "application/xml; charset=utf-8"},
    )
    try:
        p_root = ET.fromstring(raw_p)
    except ET.ParseError:
        return []

    home_href = p_root.findtext(".//c:calendar-home-set/d:href", default="", namespaces=NS).strip()
    if not home_href:
        principal_href = p_root.findtext(".//d:current-user-principal/d:href", default="", namespaces=NS).strip()
        if not principal_href:
            return []
        principal_url = _resolve_href(base_url, principal_href)
        _st, _hdrs, raw_h = _dav_request(
            account,
            "PROPFIND",
            principal_url,
            body=PROPFIND_HOME.encode("utf-8"),
            headers={"Depth": "0", "Content-Type": "application/xml; charset=utf-8"},
        )
        try:
            h_root = ET.fromstring(raw_h)
        except ET.ParseError:
            return []
        home_href = h_root.findtext(".//c:calendar-home-set/d:href", default="", namespaces=NS).strip()
        if not home_href:
            return []
        home_url = _resolve_href(principal_url, home_href)
    else:
        home_url = _resolve_href(base_url, home_href)

    _st, _hdrs, raw_cals = _dav_request(
        account,
        "PROPFIND",
        home_url,
        body=PROPFIND_CALENDARS.encode("utf-8"),
        headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
    )
    return _parse_calendars_from_multistatus(home_url, raw_cals)


def _event_resource_url(calendar_url: str, uid: str) -> str:
    base = calendar_url.rstrip("/") + "/"
    safe_uid = urllib.parse.quote(uid, safe="@._-")
    return f"{base}{safe_uid}.ics"


def upsert_event(
    account,
    calendar_url: str,
    payload: CalendarEventPayload,
    *,
    external_event_id: str = "",
) -> tuple[str, str]:
    """Create or update a single VEVENT .ics resource in the chosen CalDAV calendar."""
    event_url = external_event_id if external_event_id.startswith("http") else _event_resource_url(calendar_url, payload.uid)
    ics_bytes = render_ics([payload]).encode("utf-8")
    _status, resp_headers, _body = _dav_request(
        account,
        "PUT",
        event_url,
        body=ics_bytes,
        headers={"Content-Type": "text/calendar; charset=utf-8"},
    )
    etag = resp_headers.get("etag", "").strip()
    return event_url, etag


def delete_event(account, calendar_url: str, external_event_id: str) -> None:
    """Delete a previously synced app-owned VEVENT .ics resource from the CalDAV calendar."""
    if not external_event_id:
        return
    event_url = (
        external_event_id
        if external_event_id.startswith("http")
        else _event_resource_url(calendar_url, external_event_id)
    )
    _dav_request(account, "DELETE", event_url)
