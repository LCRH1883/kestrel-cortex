"""Single-owner transfer through local stdin and stdout only."""
import sys
import tarfile
import tempfile

from cryptography.exceptions import InvalidTag
from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist, MultipleObjectsReturned
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from django.http import Http404
from rest_framework.exceptions import APIException

from caseorg_osint.audit import record
from caseorg_osint.backup_archive import BackupError
from caseorg_osint.investigation_transfer import export_investigation, import_investigation, TransferError
from caseorg_osint.sealed_archive import seal, unseal


class Command(BaseCommand):
    help = "Move a private copy of one investigation between trusted OSINT workspaces."
    requires_system_checks = ()

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("export", "import"))
        parser.add_argument("investigation", type=int, nargs="?")

    def handle(self, *args, action, investigation, **options):
        source = sys.stdin.buffer
        line = source.readline(1026)
        if not line.endswith(b"\n") or not 12 <= len(line) - 1 <= 1024:
            raise CommandError("Enter a transfer password of 12 to 1024 UTF-8 bytes.")
        try:
            user = get_user_model().objects.get(is_active=True)
            with tempfile.TemporaryFile() as archive:
                if action == "export":
                    export_investigation(user, investigation, archive)
                    archive.seek(0)
                    seal(archive, sys.stdout.buffer, line[:-1])
                    sys.stdout.buffer.flush()
                    record(user, investigation, "Export · investigation transfer")
                else:
                    unseal(source, archive, line[:-1])
                    archive.seek(0)
                    inv = import_investigation(user, archive)
                    record(user, inv.pk, "Import · investigation transfer")
                    self.stdout.write(f"Imported {inv.title} as a separate investigation (#{inv.pk}).")
        except TransferError as exc:
            raise CommandError(str(exc)) from exc
        except (ObjectDoesNotExist, MultipleObjectsReturned) as exc:
            raise CommandError("Check the investigation and the single active owner account.") from exc
        except (InvalidTag, BackupError, APIException, DatabaseError, Http404, ValueError, KeyError,
                TypeError, OSError, tarfile.TarError, EOFError) as exc:
            raise CommandError("Could not verify this transfer. Check the password, file and OSINT version.") from exc
