"""Backfill RestrictionChange rows for existing Restriction rows."""

from django.db import migrations


def backfill(apps, schema_editor):
    Restriction = apps.get_model("review", "Restriction")
    RestrictionChange = apps.get_model("review", "RestrictionChange")
    existing = set(RestrictionChange.objects.values_list("restriction_id", flat=True))
    rows = []
    for r in Restriction.objects.all().iterator():
        if r.id in existing:
            continue
        rows.append(
            RestrictionChange(
                restriction_id=r.id,
                action="created",
                reason=r.basis,
                changed_by_id=r.created_by_id,
                changed_at=r.created_at,
            )
        )
        if not r.active or r.lifted_at is not None:
            rows.append(
                RestrictionChange(
                    restriction_id=r.id,
                    action="lifted",
                    reason=r.lift_reason,
                    changed_by_id=r.lifted_by_id,
                    changed_at=r.lifted_at or r.created_at,
                )
            )
    if rows:
        RestrictionChange.objects.bulk_create(rows)


class Migration(migrations.Migration):

    dependencies = [
        ("review", "0004_restriction_change"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
