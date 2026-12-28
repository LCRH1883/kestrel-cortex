from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('osint', '0024_recording_transcripts'),
    ]

    operations = [
        migrations.AddField(
            model_name='transcriptionjob',
            name='attempts',
            field=models.PositiveSmallIntegerField(db_default=0, default=0),
        ),
        migrations.AddField(
            model_name='transcriptionjob',
            name='queued_ms',
            field=models.PositiveIntegerField(db_default=0, default=0),
        ),
        migrations.RunSQL("UPDATE osint_transcriptionjob SET queued_ms = done_ms", migrations.RunSQL.noop),
    ]
