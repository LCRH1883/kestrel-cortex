"""Can this desktop sync with this server? The version handshake behind ``POST /api/sync/v1/hello``.

Both sides must speak the same ``sync_protocol`` (wire format). Within the same protocol, migrations are
backward-compatible (expand/contract) and the applier ignores unknown fields/tables, so additive schema or
minor version differences still sync (``ok: True``) while reporting an advisory status when one side is ahead.
"""

from __future__ import annotations

import re

COMPATIBLE = "compatible"
PROTOCOL_MISMATCH = "protocol_mismatch"
UPDATE_DESKTOP = "update_desktop"
UPDATE_SERVER = "update_server"
SCHEMA_MISMATCH = "schema_mismatch"

DETAILS = {
    COMPATIBLE: "This desktop and the server are compatible.",
    PROTOCOL_MISMATCH: "This desktop and the server use different sync versions. Update both apps to the same "
    "release, then sync again.",
    UPDATE_DESKTOP: "The server has a newer version of the app. Sync can still run, but update this desktop app "
    "when convenient.",
    UPDATE_SERVER: "This desktop has a newer version of the app than the server. Sync can still run, but update "
    "the server when convenient.",
    SCHEMA_MISMATCH: "This desktop and the server have slightly different schemas on the same sync protocol. "
    "Sync can still run; update both when convenient.",
}

_SEMVER = re.compile(r"^\s*v?(\d+)\.(\d+)\.(\d+)")
_FINGERPRINT = re.compile(r"^s-(\d+)-")


def semver(value: str) -> tuple[int, int, int] | None:
    m = _SEMVER.match(value or "")
    return tuple(int(x) for x in m.groups()) if m else None


def migration_count(fingerprint: str) -> int | None:
    m = _FINGERPRINT.match(fingerprint or "")
    return int(m.group(1)) if m else None


def compare(*, client_protocol, client_fingerprint: str, client_version: str,
            server_protocol: int, server_fingerprint: str, server_version: str) -> str:
    """One of the status constants above."""
    if client_protocol != server_protocol:
        return PROTOCOL_MISMATCH
    if client_fingerprint == server_fingerprint:
        return COMPATIBLE
    ours, theirs = semver(server_version), semver(client_version)
    if ours is None or theirs is None or ours == theirs:
        ours, theirs = migration_count(server_fingerprint), migration_count(client_fingerprint)
        if ours is None or theirs is None:
            return SCHEMA_MISMATCH
    if ours > theirs:
        return UPDATE_DESKTOP
    if theirs > ours:
        return UPDATE_SERVER
    return SCHEMA_MISMATCH
