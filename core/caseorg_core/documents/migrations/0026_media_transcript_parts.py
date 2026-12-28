from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("documents", "0025_case_owned_evidence_and_vaults")]

    operations = [
        migrations.AddField(
            model_name="mediatranscriptjob",
            name="done_s",
            field=models.FloatField(db_default=0, default=0, help_text="How far the recording has been heard; a long one takes several tasks"),
        ),
        migrations.AddField(
            model_name="mediatranscriptjob",
            name="total_s",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="mediatranscriptjob",
            name="partial",
            field=models.JSONField(blank=True, help_text="{language, probability, segments} heard so far; cleared when the transcript is saved", null=True),
        ),
        migrations.AddField(
            model_name="mediatranscriptjob",
            name="heartbeat_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
