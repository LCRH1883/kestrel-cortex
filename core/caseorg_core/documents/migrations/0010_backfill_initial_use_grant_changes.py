"""Backfill an initial UseGrantChange row for existing UseGrant rows that have no changes yet."""

from django.db import migrations


def backfill(apps, schema_editor):
    UseGrant = apps.get_model("documents", "UseGrant")
    UseGrantChange = apps.get_model("documents", "UseGrantChange")
    existing = set(UseGrantChange.objects.values_list("grant_id", flat=True))
    rows = []
    for grant in UseGrant.objects.select_related("acquisition").all().iterator():
        if grant.id in existing:
            continue
        rows.append(
            UseGrantChange(
                grant_id=grant.id,
                from_status="",
                to_status=grant.status,
                reason=grant.basis,
                changed_by_id=grant.reviewed_by_id,
                changed_at=grant.reviewed_at or grant.acquisition.created_at,
            )
        )
    if rows:
        UseGrantChange.objects.bulk_create(rows)


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0009_usegrantchange_initial_status"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
