"""Preview one page of scoped historical email receipts."""

import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Exists, OuterRef

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.services.attachment_discovery import preview_receipt_occurrences
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion


class Command(BaseCommand):
    help = "Preview historical email attachment corrections without writing decisions."

    def add_arguments(self, parser):
        parser.add_argument("--case", required=True, help="Case code")
        parser.add_argument("--user", required=True, help="Active reviewer username")
        parser.add_argument("--after", default="", help="Stable receipt cursor from the previous page")
        parser.add_argument("--limit", type=int, default=25, help="Maximum parent receipts to scan (1–100)")

    def handle(self, *args, **options):
        limit = options["limit"]
        after = options["after"]
        if not 1 <= limit <= 100:
            raise CommandError("The receipt limit must be between 1 and 100.")
        if len(after) > 64:
            raise CommandError("The receipt cursor is invalid.")
        proceeding = Proceeding.objects.filter(code=options["case"], trashed_at__isnull=True).first()
        if proceeding is None:
            raise CommandError("No such active case.")
        users = get_user_model()
        actor = users.objects.filter(**{users.USERNAME_FIELD: options["user"]}, is_active=True).first()
        if actor is None:
            raise CommandError("No such active reviewer.")

        email_versions = DocumentVersion.objects.filter(
            evidence_item_id=OuterRef("evidence_item_id"), blob_id=OuterRef("blob_id"), kind=DocumentVersion.Kind.EMAIL,
        )
        receipts = list(scope.visible_acquisitions(proceeding).filter(
            Exists(email_versions), request_id__gt=after,
        ).select_related("evidence_item").order_by("request_id")[:limit + 1])
        page = receipts[:limit]
        verified_blobs = {}
        rows = []
        for receipt in page:
            if scope.decide(actor, proceeding, acquisition=receipt).allowed:
                rows.append({
                    "receipt": receipt.request_id,
                    "label": receipt.evidence_item.label,
                    "occurrences": list(preview_receipt_occurrences(
                        actor, proceeding, receipt, verified_blobs=verified_blobs,
                    )),
                })
        return json.dumps({"receipts": rows, "next_after": page[-1].request_id if len(receipts) > limit else None})
