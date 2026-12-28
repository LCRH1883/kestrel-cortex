"""Remove private decision history belonging to demo cases during their reset."""
from django.db import connection, transaction

from .models import AdmissibilityRecord


@transaction.atomic
def remove_synthetic() -> int:
    records = AdmissibilityRecord.objects.filter(proceeding__is_synthetic=True)
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'on'")
        try:
            return records.delete()[0]
        finally:
            cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'off'")
