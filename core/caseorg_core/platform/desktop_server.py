"""Cross-platform loopback WSGI server for desktop mode (Waitress)."""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from typing import TextIO

from django.conf import settings

from . import network_share, processes

LOOPBACK_HOST = "127.0.0.1"


def _start_parent_watchdog(server) -> None:
    """Exit cleanly if the desktop shell parent process dies unexpectedly."""
    raw = (os.environ.get("CASEORG_PARENT_PID") or "").strip()
    if not raw.isdigit():
        return
    ppid = int(raw)
    if ppid <= 1:
        return
    processes.end_helpers_with_this_process()

    def _watch() -> None:
        while True:
            time.sleep(2.0)
            if not processes.is_running(ppid):
                try:
                    server.close()
                finally:
                    os._exit(0)

    threading.Thread(target=_watch, name="parent-watchdog", daemon=True).start()


def bind_loopback_socket(port: int = 0) -> tuple[socket.socket, int]:
    """Bind and listen on ``127.0.0.1:<port>`` (0 = OS-assigned ephemeral port).

    Returns ``(sock, actual_port)`` so the caller knows the real port before starting Waitress.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform != "win32":  # there it means something else: another program could take over the port
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((LOOPBACK_HOST, int(port)))
    sock.listen(128)
    actual_port = int(sock.getsockname()[1])
    return sock, actual_port


def ready_payload(port: int) -> dict[str, object]:
    """Machine-readable JSON payload emitted on stdout once the server is listening."""
    return {
        "status": "ready",
        "url": f"http://{LOOPBACK_HOST}:{port}",
        "port": int(port),
    }


def configure_runtime_origins(port: int, allow_origins: list[str] | None = None) -> None:
    """Ensure the bound loopback port and any extra origins are accepted by Django.

    The share process trusts its own address only, and leaves AGENT_MCP_URL alone: /mcp is closed there."""
    shared = network_share.is_shared()
    hosts = list(getattr(settings, "ALLOWED_HOSTS", []) or [])
    for host in (LOOPBACK_HOST, "localhost"):
        if host not in hosts:
            hosts.append(host)
    settings.ALLOWED_HOSTS = hosts

    origins = list(getattr(settings, "CSRF_TRUSTED_ORIGINS", []) or [])
    candidates = [
        f"http://{LOOPBACK_HOST}:{port}",
        f"http://localhost:{port}",
        *(o.strip() for o in (allow_origins or []) if o and o.strip() and not shared),
    ]
    for origin in candidates:
        if origin not in origins:
            origins.append(origin)
    settings.CSRF_TRUSTED_ORIGINS = origins
    if not shared and not (os.environ.get("AGENT_MCP_URL") or "").strip():
        settings.AGENT_MCP_URL = f"http://{LOOPBACK_HOST}:{port}/mcp"


def serve_desktop(
    *,
    port: int = 0,
    threads: int = 8,
    allow_origins: list[str] | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Bind loopback, announce readiness as one JSON line on stdout, and serve Django via Waitress."""
    from django.core.wsgi import get_wsgi_application
    from waitress.server import create_server

    out = stdout or sys.stdout
    sock, actual_port = bind_loopback_socket(port)
    try:
        configure_runtime_origins(actual_port, allow_origins=allow_origins)
        application = get_wsgi_application()
        server = create_server(application, sockets=[sock], threads=max(1, int(threads)))
    except Exception:
        sock.close()
        raise

    out.write(json.dumps(ready_payload(actual_port)) + "\n")
    out.flush()
    _start_parent_watchdog(server)
    try:
        server.run()
    finally:
        server.close()
