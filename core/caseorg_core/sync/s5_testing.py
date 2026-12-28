"""S5 test helpers: several real copies (one hub, desktops) in one test process. Synthetic data only.

Each copy is its own PostgreSQL database, cloned from the migrated test database (``CREATE DATABASE … TEMPLATE``)
and given its own replica id. ``Copies.on(copy)`` points Django's default connection at one copy. A desktop syncs
with the real ``client.sync_once``; its transport (``CopyTransport``) switches to the hub's database for each
request and answers it with the hub's real sync views, then switches back. Every copy therefore runs the same
code a desktop and a server run: triggers, outbox, export scope, push merge rules, applier.

``Copy.capabilities`` / ``Copy.protocol`` let one copy act as an older or newer release.
"""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager

import psycopg
from django.db import connections
from psycopg import sql

from caseorg_core.platform import version

from . import clone, hooks, identity
from .models import Replica
from .s3_testing import HubTransport, _target

HUB_URL = "https://hub.example"


class Copy:
    def __init__(self, name: str, database: str):
        self.name, self.database = name, database
        self.capabilities: list[str] | None = None  # None: this release's own
        self.protocol: int | None = None  # None: this release's own
        self.user = None
        self.replica = None


class Copies:
    """Disposable databases cloned from the test database; ``drop()`` removes them."""

    def __init__(self, prefix: str):
        self.conn = connections["default"]
        self.template = self.conn.settings_dict["NAME"]
        self.prefix = prefix
        self.copies: list[Copy] = []
        self.current: Copy | None = None
        self._real_caps, self._real_protocol = hooks.capabilities, version.SYNC_PROTOCOL

    def _admin(self):
        s = self.conn.settings_dict
        return psycopg.connect(dbname="postgres", user=s["USER"], password=s["PASSWORD"], host=s["HOST"] or None,
                               port=s["PORT"] or None, autocommit=True)

    def _database(self, name: str, template: str) -> Copy:
        database = f"{self.template}_{self.prefix}_{name}"[:63]
        self._switch(None)
        self.conn.close()
        with self._admin() as admin:
            admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))
            admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(database),
                                                                          sql.Identifier(template)))
        copy = Copy(name, database)
        self.copies.append(copy)
        return copy

    def copy_of(self, source: Copy, name: str) -> Copy:
        """A byte-for-byte copy of another copy's database, as a backup restored on another computer would be."""
        copy = self._database(name, source.database)
        copy.user, copy.replica = source.user, source.replica
        return copy

    def empty(self, name: str) -> Copy:
        """An empty database (no tables), as on a computer that receives a restored backup."""
        return self._database(name, "template0")

    def create(self, name: str) -> Copy:
        copy = self._database(name, self.template)
        with self.on(copy):
            # Each copy is its own installation: a new replica id, captured by the triggers from now on.
            Replica.objects.filter(pk=1).update(uuid=uuid.uuid4(), role=Replica.Role.HUB)
            identity.install_identity()
            clone.trust_this_database()  # made on purpose: not a copied desktop
            copy.replica = Replica.objects.get(pk=1).uuid
        return copy

    def drop(self) -> None:
        self._switch(None)
        self.conn.close()
        with self._admin() as admin:
            for copy in self.copies:
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(copy.database)))

    def _switch(self, copy: Copy | None) -> None:
        if copy is self.current:
            return
        self.conn.close()
        self.conn.settings_dict["NAME"] = copy.database if copy else self.template
        self.current = copy
        caps = copy.capabilities if copy and copy.capabilities is not None else None
        hooks.capabilities = (lambda c=list(caps): sorted(c)) if caps is not None else self._real_caps
        version.SYNC_PROTOCOL = copy.protocol if copy and copy.protocol is not None else self._real_protocol

    @contextmanager
    def on(self, copy: Copy):
        previous = self.current
        self._switch(copy)
        try:
            yield copy
        finally:
            self._switch(previous)


class CopyTransport(HubTransport):
    """A desktop's network: every request is answered by the hub copy's real views, in the hub's database."""

    def __init__(self, copies: Copies, hub: Copy):
        super().__init__()
        self.copies, self.hub = copies, hub

    def request_json(self, method, url, *, token=None, body=None):
        with self.copies.on(self.hub):
            headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
            resp = self.client.generic(method, _target(url), json.dumps(body) if body is not None else "",
                                       content_type="application/json", **headers)
            try:
                return resp.status_code, json.loads(resp.content or b"{}")
            except ValueError:
                return resp.status_code, {}

    def request_raw(self, method, url, *, token=None, data=b"", headers=None):
        with self.copies.on(self.hub):
            return super().request_raw(method, url, token=token, data=data, headers=headers)

    def download(self, url, *, token, out):
        with self.copies.on(self.hub):
            return super().download(url, token=token, out=out)
