from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from caseorg_core.search import trigrams


class Command(BaseCommand):
    help = "Check optional similar-spelling search, or provision pg_trgm and its indexes."

    def add_arguments(self, parser):
        parser.add_argument("--install", action="store_true", help="Provision with the database owner role.")

    def handle(self, *args, **options):
        try:
            cap = trigrams.provision() if options["install"] else trigrams.capability()
        except (DatabaseError, ValueError) as exc:
            raise CommandError(f"Could not provision similar-spelling search: {exc}") from exc
        if options["install"] and not cap.ready:
            raise CommandError(cap.detail)
        self.stdout.write(f"{cap.detail}. Extension install privilege: {'yes' if cap.can_install else 'no'}.")
