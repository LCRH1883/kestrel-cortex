from django.core.management.base import BaseCommand
from django.db.models import Q

from caseorg_core.documents.models import DocumentVersion, EvidenceItem


class Command(BaseCommand):
    help = "List mail with an earlier Evidence label or a conflicting Correspondence placement for review."

    def handle(self, *args, **options):
        items = EvidenceItem.objects.filter(
            versions__kind__in=[DocumentVersion.Kind.EMAIL, DocumentVersion.Kind.MAILBOX],
            trashed_at__isnull=True,
        ).filter(
            Q(area="correspondence", label_aliases__label__startswith="EV-")
            | Q(area="", cases__placed_in="correspondence")
        ).order_by("label").values_list("label", "area").distinct()
        for label, area in items.iterator():
            self.stdout.write(f"{label}\t{area or 'evidence'}")
