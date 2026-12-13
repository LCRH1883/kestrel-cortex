"""Run the Django WSGI app on 127.0.0.1 via Waitress for the desktop shell."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from caseorg_core.platform import desktop_server


class Command(BaseCommand):
    help = "Serve the application on 127.0.0.1 using Waitress and emit a JSON readiness line on stdout."

    def add_arguments(self, parser):
        parser.add_argument(
            "--port",
            type=int,
            default=0,
            help="TCP port to bind on 127.0.0.1 (0 picks an OS-assigned ephemeral port).",
        )
        parser.add_argument(
            "--threads",
            type=int,
            default=8,
            help="Waitress worker thread count (default: 8).",
        )
        parser.add_argument(
            "--allow-origin",
            action="append",
            dest="allow_origins",
            default=[],
            help="Additional CSRF trusted origin to allow (repeatable, e.g. tauri://localhost).",
        )

    def handle(self, *args, **options):
        desktop_server.serve_desktop(
            port=options["port"],
            threads=options["threads"],
            allow_origins=options["allow_origins"],
            stdout=self.stdout._out,
        )
