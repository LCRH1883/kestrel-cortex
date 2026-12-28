"""The container side of `osint backup` and `osint restore`. Archives pass through stdin and stdout."""

import sys

from django.core.management.base import BaseCommand, CommandError

from caseorg_osint import backup_archive


class Command(BaseCommand):
    help = "Write, check or unpack a workspace backup."
    # Restoring starts from a database that may be empty or older than this version.
    requires_migrations_checks = False
    requires_system_checks = ()

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("write", "check", "originals", "database", "in-use", "verify",
                                               "after-restore"))

    def handle(self, *args, action, **options):
        try:
            getattr(self, "do_" + action.replace("-", "_"))()
        except backup_archive.BackupError as exc:
            raise CommandError(str(exc)) from exc

    def do_write(self):
        missing = backup_archive.write(sys.stdin.buffer, sys.stdout.buffer)
        sys.stdout.buffer.flush()
        if missing:
            self.stderr.write(f"Warning: {len(missing)} preserved file(s) are missing or damaged in this workspace "
                              "and are not in the backup.")

    def do_check(self):
        self.stdout.write(backup_archive.summary(backup_archive.read(sys.stdin.buffer)))

    def do_originals(self):
        backup_archive.read(sys.stdin.buffer, on_original=backup_archive.restore_original)

    def do_database(self):
        backup_archive.read(sys.stdin.buffer, dump_to=sys.stdout.buffer)
        sys.stdout.buffer.flush()

    def do_in_use(self):
        self.stdout.write("yes" if backup_archive.in_use() else "no")

    def do_verify(self):
        failed = len(backup_archive.unverified())
        if failed:
            self.stderr.write(f"Warning: {failed} preserved file(s) could not be verified.")

    def do_after_restore(self):
        from caseorg_osint.transcription_models import stop_jobs

        # The dump deliberately omits the task queue. Keep every settled part and offer Continue immediately.
        from caseorg_osint.analyst_models import PageWatch
        from caseorg_osint.workspace_models import stop_pending
        PageWatch.objects.update(active=False)
        stop_pending()
        stop_jobs()
        self.do_verify()
