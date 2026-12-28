"""Test helpers for sync S3/S4: in-process transports standing in for the network. Synthetic data only.

- ``HubTransport`` sends requests to this process's own hub views (Django test client). The hub refuses to
  pair with its own replica, so the desktop's replica uuid is swapped for a fixed one.
- ``ReplayTransport`` answers from recorded responses, so a pull can be replayed into a wiped database
  that plays the part of a fresh desktop.
- ``wipe_synced_rows`` empties every synced table, the identity map, the outbox and the vault's files.
"""

from __future__ import annotations

import json
import os
import uuid
from urllib.parse import urlsplit

from django.conf import settings
from django.db import connection
from rest_framework.test import APIClient

from . import registry

SPOKE = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8200")


def _target(url: str) -> str:
    parts = urlsplit(url)
    return parts.path + (f"?{parts.query}" if parts.query else "")


class HubTransport:
    def __init__(self, replica=SPOKE):
        self.client = APIClient()
        self.replica = replica

    def request_json(self, method, url, *, token=None, body=None):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        if body and "replica_uuid" in body:
            body = {**body, "replica_uuid": str(self.replica)}
        resp = self.client.generic(method, _target(url), json.dumps(body) if body is not None else "",
                                   content_type="application/json", **headers)
        try:
            data = json.loads(resp.content or b"{}")
        except ValueError:
            data = {}
        return resp.status_code, data

    def request_raw(self, method, url, *, token=None, data=b"", headers=None):
        meta = {f"HTTP_{k.upper().replace('-', '_')}": v for k, v in (headers or {}).items()}
        if token:
            meta["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        resp = self.client.generic(method, _target(url), data, content_type="application/octet-stream", **meta)
        try:
            return resp.status_code, json.loads(resp.content or b"{}")
        except ValueError:
            return resp.status_code, {}

    def download(self, url, *, token, out):
        resp = self.client.get(_target(url), HTTP_AUTHORIZATION=f"Bearer {token}")
        if resp.status_code == 200:
            out.write(b"".join(resp.streaming_content))
        return resp.status_code


class ReplayTransport:
    """``routes``: {"POST /api/sync/v1/hello": (status, body)}; ``files``: {sha256: bytes}."""

    def __init__(self, routes: dict, files: dict | None = None, on_download=None):
        self.routes, self.files, self.on_download = routes, files or {}, on_download
        self.calls: list[str] = []

    def request_json(self, method, url, *, token=None, body=None):
        key = f"{method} {urlsplit(url).path}"
        self.calls.append(f"{method} {_target(url)}")
        answer = self.routes[key]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def request_raw(self, method, url, *, token=None, data=b"", headers=None):
        return self.request_json(method, url, token=token)

    def download(self, url, *, token, out):
        sha = urlsplit(url).path.rsplit("/", 1)[-1]
        self.calls.append(f"GET {_target(url)}")
        if self.on_download:
            self.on_download(sha)
        if sha not in self.files:
            return 404
        out.write(self.files[sha])
        return 200


def wipe_synced_rows() -> None:
    """Make this database look like a fresh desktop: no synced rows, identities, changes or files."""
    tables = sorted({m._meta.db_table for m in registry.identity_models()})
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")  # fire pending deferred checks; TRUNCATE refuses otherwise
        cur.execute("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE")
        cur.execute("DELETE FROM sync_identity")
        cur.execute("DELETE FROM sync_syncchange")
        cur.execute("SET CONSTRAINTS ALL DEFERRED")
    for base in (settings.VAULT_DIR / "blobs", settings.VAULT_DIR / "inbox", settings.VAULT_DIR / "cases"):
        if not base.exists():
            continue
        for root, _, files in os.walk(base):
            for name in files:
                path = os.path.join(root, name)
                os.chmod(path, 0o644)
                os.unlink(path)
