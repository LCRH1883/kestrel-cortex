"""How a desktop talks to its server (S3): a small JSON/file transport over Python's ``urllib``.

The server address must use ``https://`` over the public internet; plain ``http://`` is allowed only for this
computer (``localhost``, ``127.0.0.1``, ``::1``) and private local-network addresses (RFC 1918, CGNAT/Tailscale
``100.64.0.0/10``, link-local, IPv6 ULA, ``*.local``/``*.lan``/``*.home.arpa``/``*.internal``, or single-label
LAN hostnames). Redirects are refused, so the device token is never sent anywhere else. Tests pass their own
transport with the same methods (``request_json``, ``request_raw``, ``download``).

``upload_blob`` (S4) sends one vault file to the hub through its resumable upload (S2), in chunks that
each carry their SHA-256, resuming from the hub's offset when it answers 409.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import shutil
import urllib.error
import urllib.request
from urllib.parse import urlsplit

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
LOCAL_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")
CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
MAX_JSON_BYTES = 64 * 1024 * 1024
CHUNK = 1024 * 1024
UPLOAD_CHUNK = 8 * 1024 * 1024
MAX_UPLOAD_RESUMES = 5


class SyncError(Exception):
    """Sync could not go on; the message is plain language for the Settings → Sync screen."""


class Offline(SyncError):
    """The server could not be reached."""


def normalize_server_url(raw: str) -> str:
    """``https://host[:port][/prefix]`` without a trailing slash. Raises SyncError when it is not allowed."""
    url = (raw or "").strip().rstrip("/")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        _ = parts.port  # raises ValueError for a bad port
    except ValueError:
        raise SyncError("That server address is not valid.") from None
    if parts.scheme not in ("https", "http") or not host:
        raise SyncError("Enter the server address, starting with https://")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise SyncError("The server address must not contain a user name, password, ? or #.")
    if parts.scheme == "http" and not _is_http_allowed(host):
        raise SyncError("Public server addresses must start with https:// (http:// only works on your local network).")
    return url


def _is_loopback(host: str) -> bool:
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_http_allowed(host: str) -> bool:
    """True when plain http:// is permitted (loopback or private LAN / mDNS hostname)."""
    if _is_loopback(host):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # Hostname: allow mDNS / LAN suffixes or single-label LAN names (no dot).
        bare = host.rstrip(".")
        if not bare:
            return False
        return "." not in bare or bare.endswith(LOCAL_SUFFIXES)
    if ip.is_unspecified or ip.is_multicast:
        return False
    if ip.is_private or ip.is_link_local:
        return True
    return isinstance(ip, ipaddress.IPv4Address) and ip in CGNAT_NET


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # urllib then returns the 3xx as an error response


# A proxy or the server answers these while the server restarts or updates: wait and try again, never give up.
RESTARTING_STATUSES = frozenset({502, 503, 504})
RESTARTING_DETAIL = "The server is restarting or being updated. Sync will try again shortly."


class HttpTransport:
    """``request_json`` and ``download`` over HTTPS (or local-network HTTP). Raises Offline when unreachable."""

    def __init__(self, timeout: float = 60.0):
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def _open(self, method: str, url: str, token: str | None, body: dict | None, *,
              raw: bytes | None = None, extra: dict | None = None):
        parts = urlsplit(url)
        if parts.scheme != "https" and not (parts.scheme == "http" and _is_http_allowed((parts.hostname or "").lower())):
            raise SyncError("Refusing to send sync data over plain http:// to a public address.")
        headers = {"Accept": "application/json", "User-Agent": "cortex-sync", **(extra or {})}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif raw is not None:
            data = raw
            headers["Content-Type"] = "application/octet-stream"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            return self._opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            if exc.code in RESTARTING_STATUSES:
                exc.close()
                raise Offline(RESTARTING_DETAIL) from exc
            return exc
        except (urllib.error.URLError, OSError) as exc:
            raise Offline("The server could not be reached. Check the address and your connection.") from exc

    @staticmethod
    def _read_json(resp) -> tuple[int, dict]:
        status = resp.status
        raw = resp.read(MAX_JSON_BYTES + 1)
        try:
            data = json.loads(raw.decode("utf-8") or "{}") if len(raw) <= MAX_JSON_BYTES else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            data = {}
        return status, data if isinstance(data, dict) else {}

    def request_json(self, method: str, url: str, *, token: str | None = None,
                     body: dict | None = None) -> tuple[int, dict]:
        with self._open(method, url, token, body) as resp:
            return self._read_json(resp)

    def request_raw(self, method: str, url: str, *, token: str | None = None, data: bytes = b"",
                    headers: dict | None = None) -> tuple[int, dict]:
        """Send raw bytes (an upload chunk) and read a JSON answer."""
        with self._open(method, url, token, None, raw=data, extra=headers) as resp:
            return self._read_json(resp)

    def download(self, url: str, *, token: str | None, out) -> int:
        """Write the response body to the open binary file ``out`` when the status is 200."""
        with self._open("GET", url, token, None) as resp:
            if resp.status == 200:
                shutil.copyfileobj(resp, out, CHUNK)
            return resp.status


def upload_blob(transport, base_url: str, sha256: str, path, media_type: str, token: str) -> bool:
    """Upload one file to the hub's vault. True when it was sent, False when the hub already had it.

    ``base_url`` is the sync API root (``…/api/sync/v1``). Raises SyncError when the hub refuses it.
    """
    size = path.stat().st_size
    status, body = transport.request_json("POST", f"{base_url}/blobs/uploads", token=token,
                                          body={"sha256": sha256, "size": size, "media_type": media_type})
    if status == 200 and body.get("status") in ("exists", "complete"):
        return body.get("status") == "complete"
    if status != 201 or not body.get("upload_id"):
        raise SyncError(body.get("detail") or f"The server did not accept a file (answer {status}).")
    url = f"{base_url}/blobs/uploads/{body['upload_id']}"
    offset, resumes = int(body.get("offset") or 0), 0
    with open(path, "rb") as f:
        while True:
            f.seek(offset)
            chunk = f.read(UPLOAD_CHUNK)
            status, answer = transport.request_raw("PATCH", url, token=token, data=chunk, headers={
                "Upload-Offset": str(offset), "Upload-Chunk-SHA256": hashlib.sha256(chunk).hexdigest()})
            if status == 200 and answer.get("status") == "complete":
                return True
            if status == 200 and answer.get("status") == "partial":
                offset = int(answer["offset"])
                continue
            if status == 409 and resumes < MAX_UPLOAD_RESUMES and isinstance(answer.get("offset"), int):
                offset, resumes = answer["offset"], resumes + 1  # the hub holds a different amount: resume there
                continue
            raise SyncError(answer.get("detail") or f"A file upload stopped (answer {status}). Sync again.")
