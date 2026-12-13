from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from caseorg_core.documents import numbering

from ...services import refile


class Command(BaseCommand):
    help = ("Repair letters wrongly numbered as evidence: make them correspondence (or give Correspondence a copy when "
            "they are already used as evidence). Shows what would happen unless --apply is given.")

    def add_arguments(self, parser):
        parser.add_argument("labels", nargs="+", help="Evidence labels, e.g. EV-0003 EV-0004")
        parser.add_argument("--apply", action="store_true", help="Make the changes (default: only show them)")
        parser.add_argument("--user", default="", help="Username recorded as making copies (default: first superuser)")

    def handle(self, *args, labels, apply, user, **options):
        User = get_user_model()
        actor = User.objects.filter(username=user).first() if user else User.objects.filter(is_superuser=True).first()
        if apply and actor is None:
            raise CommandError("No user to record the change as; pass --user.")
        for label in labels:
            item = numbering.resolve(label)
            if item is None:
                self.stdout.write(f"{label}: not found")
                continue
            line = refile.refile(item, user=actor) if apply else refile.plan(item)
            self.stdout.write(line if apply else f"(dry run) {line}")
