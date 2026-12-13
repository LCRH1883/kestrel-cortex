"""Record each existing respondent as an individual pick, so the new selection matches what was saved.

created_at stays empty for these rows: they were chosen before selections were dated.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    Application = apps.get_model("applications", "Application")
    ApplicationRespondent = apps.get_model("applications", "ApplicationRespondent")
    rows = []
    for app in Application.objects.prefetch_related("respondents"):
        have = set(ApplicationRespondent.objects.filter(application=app, party__isnull=False).values_list("party_id", flat=True))
        rows += [
            ApplicationRespondent(application=app, party_id=p.id)
            for p in app.respondents.all()
            if p.id not in have
        ]
    ApplicationRespondent.objects.bulk_create(rows)
    # auto_now_add filled created_at; clear it for the backfilled rows.
    ApplicationRespondent.objects.filter(id__in=[r.id for r in rows if r.id]).update(created_at=None)


class Migration(migrations.Migration):
    dependencies = [("applications", "0002_application_respondents")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
