from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import numbering
from caseorg_core.documents.models import EvidenceItem

from ...services import refile


class Command(BaseCommand):
    help = ("Repair letters wrongly numbered as evidence: make them correspondence (or give Correspondence a copy when "
            "they are already used as evidence). Shows what would happen unless --apply is given.")

    def add_arguments(self, parser):
        parser.add_argument("labels", nargs="+", help="Evidence labels, e.g. EV-0003 EV-0004")
        parser.add_argument("--case", default="", help="Case code; needed when more than one case has the label")
        parser.add_argument("--apply", action="store_true", help="Make the changes (default: only show them)")
        parser.add_argument("--user", default="", help="Username recorded as making copies (default: first superuser)")

    def handle(self, *args, labels, apply, user, case="", **options):
        proceeding = Proceeding.objects.filter(code=case).first() if case else None
        if case and proceeding is None:
            raise CommandError(f"No case with code {case}.")
        User = get_user_model()
        actor = User.objects.filter(username=user).first() if user else User.objects.filter(is_superuser=True).first()
        if apply and actor is None:
            raise CommandError("No user to record the change as; pass --user.")
        for label in labels:
            if proceeding is None and EvidenceItem.objects.filter(label=label).count() > 1:
                raise CommandError(f"More than one case has {label}; pass --case.")
            item = numbering.resolve(label, proceeding=proceeding)
            if item is None:
                self.stdout.write(f"{label}: not found")
                continue
            line = refile.refile(item, user=actor) if apply else refile.plan(item)
            self.stdout.write(line if apply else f"(dry run) {line}")
