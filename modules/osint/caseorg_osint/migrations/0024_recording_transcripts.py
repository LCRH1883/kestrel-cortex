import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('osint', '0023_trash_and_attachments'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Transcription',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('model_name', models.CharField(max_length=20)),
                ('revision', models.CharField(max_length=64)),
                ('language', models.CharField(blank=True, max_length=8)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('acquisition', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.acquisition')),
            ],
        ),
        migrations.AddField(
            model_name='searchhit',
            name='transcript_line',
            field=models.PositiveBigIntegerField(null=True),
        ),
        migrations.CreateModel(
            name='TranscriptLine',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.PositiveIntegerField()),
                ('start', models.PositiveIntegerField()),
                ('end', models.PositiveIntegerField()),
                ('text', models.TextField()),
                ('language', models.CharField(blank=True, max_length=8)),
                ('transcription', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='lines', to='osint.transcription')),
            ],
        ),
        migrations.CreateModel(
            name='TranscriptionJob',
            fields=[
                ('transcription', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, related_name='job', serialize=False, to='osint.transcription')),
                ('state', models.CharField(choices=[('running', 'Running'), ('stopped', 'Stopped'), ('done', 'Finished'), ('failed', 'Failed')], default='running', max_length=8)),
                ('run', models.UUIDField()),
                ('done_ms', models.PositiveIntegerField(default=0)),
                ('total_ms', models.PositiveIntegerField(null=True)),
                ('line_count', models.PositiveIntegerField(default=0)),
                ('detected', models.CharField(blank=True, max_length=8)),
                ('error', models.CharField(blank=True, max_length=240)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('requested_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name='transcription',
            constraint=models.UniqueConstraint(fields=('acquisition', 'model_name', 'revision', 'language'), name='osint_transcription_settings'),
        ),
        migrations.AddConstraint(
            model_name='transcriptline',
            constraint=models.UniqueConstraint(fields=('transcription', 'number'), name='osint_transcript_number'),
        ),
        migrations.AddConstraint(
            model_name='transcriptline',
            constraint=models.CheckConstraint(condition=models.Q(('end__gt', models.F('start'))), name='osint_transcript_time'),
        ),
        migrations.RunSQL(
            """
            CREATE TRIGGER osint_preserve_transcription BEFORE UPDATE OR DELETE ON osint_transcription
                FOR EACH ROW EXECUTE FUNCTION osint_preserve_source();
            CREATE FUNCTION osint_preserve_transcript_line() RETURNS trigger AS $$
            BEGIN
                IF TG_OP = 'DELETE' AND EXISTS (
                    SELECT 1 FROM osint_transcription t
                    WHERE t.id = OLD.transcription_id AND osint_erasable(t.acquisition_id)
                ) THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION 'A preserved transcript line is immutable';
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER osint_preserve_line BEFORE UPDATE OR DELETE ON osint_transcriptline
                FOR EACH ROW EXECUTE FUNCTION osint_preserve_transcript_line();
            """,
            """
            DROP TRIGGER osint_preserve_line ON osint_transcriptline;
            DROP FUNCTION osint_preserve_transcript_line();
            DROP TRIGGER osint_preserve_transcription ON osint_transcription;
            """,
        ),
    ]
