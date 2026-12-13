from django.db import migrations


def schedule(apps, schema_editor):
    apps.get_model("django_q", "Schedule").objects.update_or_create(
        name="reconcile-document-jobs",
        defaults={"func": "caseorg_legal.analysis.services.document_jobs.reconcile",
                  "schedule_type": "I", "minutes": 5, "repeats": -1},
    )


def remove(apps, schema_editor):
    apps.get_model("django_q", "Schedule").objects.filter(name="reconcile-document-jobs").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("analysis", "0008_documentjob_documentjobitem_documentrow_and_more"),
        ("django_q", "0019_alter_task_options_alter_ormq_key_alter_ormq_lock_and_more"),
    ]
    operations = [migrations.RunPython(schedule, remove)]
