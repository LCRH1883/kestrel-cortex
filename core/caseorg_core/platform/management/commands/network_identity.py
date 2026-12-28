"""Make, or keep, this computer's identity for sharing on the network. Needs no database."""

from __future__ import annotations

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from caseorg_core.platform import network_identity


class Command(BaseCommand):
    help = "Print this computer's network certificate, key and SHA-256 as one JSON line, making them the first time."
    requires_system_checks = []

    def handle(self, *args, **options):
        if not settings.DATA_DIR:
            raise CommandError("DATA_DIR is not set.")
        try:
            identity = network_identity.ensure(settings.DATA_DIR)
        except OSError as exc:
            raise CommandError(f"The network identity could not be read or saved: {exc}") from exc
        self.stdout.write(json.dumps(identity))
