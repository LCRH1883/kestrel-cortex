"""Keep this product's migrations out of databases owned by other Django apps."""

from django.apps import apps
from django.core.management.base import CommandError
from django.core.management.commands.migrate import Command as DjangoMigrateCommand
from django.db import connections
from django.db.migrations.recorder import MigrationRecorder


class Command(DjangoMigrateCommand):
    def handle(self, *args, **options):
        database = connections[options["database"]]
        applied = MigrationRecorder(database).applied_migrations()
        foreign_apps = {app_label for app_label, name in applied} - set(apps.app_configs)
        if foreign_apps:
            labels = ", ".join(sorted(foreign_apps))
            raise CommandError(f"Choose a separate OSINT database. This database contains migrations for {labels}.")
        return super().handle(*args, **options)
