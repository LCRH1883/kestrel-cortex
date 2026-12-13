"""Fixed-purpose PostgreSQL export for hardened Compose installations.

Only the exporter gets the database owner credentials. Its private Unix socket
accepts no arguments, paths or SQL. The web and worker containers mount the
socket directory read-only. No TCP listener or vault mount is needed.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile

TIMEOUT = 600
CHUNK = 1024 * 1024
REQUEST = b"backup-v1\n"
log = logging.getLogger(__name__)


def _export(conn: socket.socket) -> None:
    conn.settimeout(10)
    with conn.makefile("rb") as request:
        if request.readline(32) != REQUEST:
            return
    db = os.environ["POSTGRES_DB"]
    env = {
        "PATH": os.environ["PATH"],
        "PGHOST": os.environ["POSTGRES_HOST"],
        "PGPORT": os.environ.get("POSTGRES_PORT", "5432"),
        "PGUSER": os.environ["POSTGRES_USER"],
        "PGPASSWORD": os.environ["POSTGRES_PASSWORD"],
        "PGDATABASE": db,
    }
    with tempfile.TemporaryFile() as dump:
        # Complete the dump before allowing the client to receive any bytes.
        subprocess.run(["pg_dump", "-Fc", "--no-password"], env=env, stdout=dump,
                       timeout=TIMEOUT, check=True)
        # pg_dump may seek back to rewrite the custom archive's table of contents.
        size = dump.seek(0, os.SEEK_END)
        dump.seek(0)
        digest = hashlib.file_digest(dump, "sha256").hexdigest()
        dump.seek(0)
        header = {"database": db, "size": size, "sha256": digest}
        conn.settimeout(TIMEOUT)
        conn.sendall(json.dumps(header).encode() + b"\n")
        with conn.makefile("wb") as response:
            shutil.copyfileobj(dump, response, CHUNK)


def serve(path: Path) -> None:
    os.umask(0o077)
    if path.is_socket():
        path.unlink()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        listener.listen(4)
        while True:
            conn, _ = listener.accept()
            with conn:
                try:
                    _export(conn)
                except (OSError, subprocess.SubprocessError):
                    log.exception("Database export failed")


def receive(path: str, target: Path, database: str) -> None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(TIMEOUT + 30)
        client.connect(path)
        client.sendall(REQUEST)
        with client.makefile("rb") as stream:
            line = stream.readline(1024)
            if not line.endswith(b"\n"):
                raise ValueError("No completed database export. Check the backup service logs.")
            header = json.loads(line)
            if (not isinstance(header, dict) or header.get("database") != database
                    or type(header.get("size")) is not int or header["size"] < 5):
                raise ValueError("Unexpected database export header.")
            digest = hashlib.sha256()
            with target.open("xb") as output:
                while chunk := stream.read(CHUNK):
                    digest.update(chunk)
                    output.write(chunk)
                if output.tell() != header["size"] or digest.hexdigest() != header.get("sha256"):
                    raise ValueError("Incomplete or damaged database export.")
            with target.open("rb") as dump:
                if dump.read(5) != b"PGDMP":
                    raise ValueError("Invalid PostgreSQL archive.")


if __name__ == "__main__":
    serve(Path(os.environ["BACKUP_EXPORT_SOCKET"]))
