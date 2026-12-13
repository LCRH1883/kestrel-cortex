"""Offer previously skipped thread, attachment and draft links to already paired copies."""
from itertools import batched

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import CharField
from django.db.models.functions import Cast

from caseorg_core.sync.applier import LATE_LINKS
from caseorg_core.sync.identity import current_replica
from caseorg_core.sync.models import SyncChange, SyncIdentity


class Command(BaseCommand):
    help = "Count locally authored links. Add --queue to replay them through normal sync policy."

    def add_arguments(self, parser):
        parser.add_argument("--queue", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        origin = current_replica().uuid
        count = 0
        for label, field in {**LATE_LINKS, "drafts.WorkingRevision": "document_id"}.items():
            model = apps.get_model(label)
            linked = model.objects.exclude(**{field: None}).order_by().annotate(
                local_key=Cast("pk", CharField())).values("local_key")
            identities = SyncIdentity.objects.filter(
                table_name=model._meta.db_table, origin_replica=origin,
                deleted_at__isnull=True, row_pk__in=linked,
            )
            count += identities.count()
            if not options["queue"]:
                continue
            for batch in batched(identities.order_by("created_at", "id").iterator(), 500):
                SyncChange.objects.bulk_create([
                    SyncChange(table_name=row.table_name, row_pk=row.row_pk, row_uuid=row.uuid,
                               op=SyncChange.Op.UPDATE, origin_replica=origin)
                    for row in batch
                ], batch_size=500)
        verb = "Queued" if options["queue"] else "Found"
        self.stdout.write(f"{verb} {count} local links. No originals changed.")
