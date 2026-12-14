"""Backfill: case labels from titles, party order, and one "brought by" row per claim."""

from django.db import migrations


def forwards(apps, schema_editor):
    Proceeding = apps.get_model("cases", "Proceeding")
    ProceedingParty = apps.get_model("cases", "ProceedingParty")
    ClaimIssue = apps.get_model("cases", "ClaimIssue")
    ClaimParty = apps.get_model("cases", "ClaimParty")

    for p in Proceeding.objects.filter(label=""):
        p.label = (p.title or p.code)[:200]
        p.save(update_fields=["label"])

    # Order within each (proceeding, role) by creation order, so the title keeps today's order.
    last_key, n = None, 0
    for pp in ProceedingParty.objects.order_by("proceeding_id", "role", "id"):
        key = (pp.proceeding_id, pp.role)
        n = n + 1 if key == last_key else 1
        last_key = key
        if pp.order != n:
            pp.order = n
            pp.save(update_fields=["order"])

    existing = set(
        ClaimParty.objects.filter(relation="advanced_by", party__isnull=False).values_list("claim_id", "party_id")
    )
    ClaimParty.objects.bulk_create(
        [
            ClaimParty(claim_id=c.id, relation="advanced_by", party_id=c.advanced_by_id)
            for c in ClaimIssue.objects.exclude(advanced_by=None).only("id", "advanced_by_id")
            if (c.id, c.advanced_by_id) not in existing
        ]
    )


class Migration(migrations.Migration):
    dependencies = [("cases", "0002_case_page_parties")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
