"""Private export transport and fallback behaviour, synthetic fixtures only."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import socket
import subprocess
import tempfile
from threading import Thread

import pytest

from caseorg_core.platform import backup_export, backups


@pytest.fixture
def channel(monkeypatch):
    # macOS limits local socket names to 103 bytes, shorter than many pytest paths.
    if not hasattr(socket, "AF_UNIX"):
        pytest.skip("Production export uses Unix sockets")
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        path = str(Path(tmp) / "export.sock")
        monkeypatch.setenv("BACKUP_EXPORT_SOCKET", path)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(path)
            listener.listen()
            listener.settimeout(5)

            def run(handler):
                def once():
                    conn, _ = listener.accept()
                    with conn:
                        handler(conn)

                thread = Thread(target=once)
                thread.start()
                return thread

            yield run


def test_export_private_transport_with_rewound_dump(channel, tmp_path, monkeypatch):
    payload = b"PGDMP" + b"x" * (backup_export.CHUNK + 32)
    monkeypatch.setenv("POSTGRES_DB", backups.upgrade.db_params()["dbname"])
    monkeypatch.setenv("POSTGRES_HOST", "db")
    monkeypatch.setenv("POSTGRES_USER", "synthetic_owner")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test-only")

    def fake_dump(cmd, *, env, stdout, **kwargs):
        assert cmd == ["pg_dump", "-Fc", "--no-password"]
        assert env["PGUSER"] == "synthetic_owner"
        stdout.write(payload)
        stdout.seek(12)

    monkeypatch.setattr(subprocess, "run", fake_dump)
    thread = channel(backup_export._export)
    target = tmp_path / "db.dump"
    backups._dump_database(target)
    thread.join(5)
    assert target.read_bytes() == payload


@pytest.mark.parametrize("mode", ["truncated", "corrupt", "wrong_database", "no_dump", "invalid_format"])
def test_invalid_dump_aborts_archive(mode, channel, tmp_path):
    payload = b"PGDMP-test"
    database = backups.upgrade.db_params()["dbname"]
    if mode == "invalid_format":
        payload = b"invalid"

    def faulty(conn):
        assert conn.recv(128) == backup_export.REQUEST
        if mode == "no_dump":
            return
        header = {
            "database": "other" if mode == "wrong_database" else database,
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        data = payload[:-1] if mode == "truncated" else payload
        if mode == "corrupt":
            data = data[:-1] + b"!"
        conn.sendall(json.dumps(header).encode() + b"\n" + data)

    thread = channel(faulty)
    with pytest.raises(backups.BackupError, match="backup service failed"):
        backups._dump_database(tmp_path / "db.dump")
    thread.join(5)


def test_no_fallback_to_filtered_dump(monkeypatch, tmp_path):
    monkeypatch.setenv("BACKUP_EXPORT_SOCKET", str(tmp_path / "missing.sock"))
    with pytest.raises(backups.BackupError, match="backup service failed"):
        backups._dump_database(tmp_path / "db.dump")
