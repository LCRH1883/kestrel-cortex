"""Can this desktop sync with this server? The version handshake behind ``POST /api/sync/v1/hello``.

Both sides must speak the same ``sync_protocol`` (wire format). Within the same protocol, additive schema
or minor version differences are advisory. A page that requires a missing capability or pushes an
unknown table pauses independently of the version comparison.
"""

from __future__ import annotations

import re

COMPATIBLE = "compatible"
PROTOCOL_MISMATCH = "protocol_mismatch"
UPDATE_DESKTOP = "update_desktop"
UPDATE_SERVER = "update_server"
SCHEMA_MISMATCH = "schema_mismatch"
RECORD_NOT_SYNCABLE = "record_not_syncable"
LEGACY_RECORD_REFUSAL = "This kind of record does not sync."
UPDATE_SERVER_FOR_RECORDS = "Update the server to receive the next group of records, then sync again."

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


def plain_version(value: str) -> str:
    """``value`` as x.y.z, or "" when it is not a version (or an absurdly long one)."""
    parts = semver(value) if len(value) <= 64 else None
    text = ".".join(str(n) for n in parts) if parts else ""
    return text if len(text) <= 20 else ""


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
