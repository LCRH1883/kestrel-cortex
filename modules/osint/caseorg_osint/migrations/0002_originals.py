import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('osint', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Acquisition',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('series', models.UUIDField(default=uuid.uuid4, editable=False)),
                ('version', models.PositiveIntegerField()),
                ('request_id', models.UUIDField()),
                ('request_fingerprint', models.CharField(max_length=64)),
                ('title', models.CharField(max_length=240)),
                ('filename', models.CharField(max_length=255)),
                ('sha256', models.CharField(max_length=64)),
                ('size', models.PositiveBigIntegerField()),
                ('url', models.URLField(blank=True, max_length=2048)),
                ('publisher', models.CharField(blank=True, max_length=240)),
                ('limitations', models.TextField(blank=True)),
                ('captured_at', models.DateTimeField()),
                ('published_at', models.DateTimeField(blank=True, null=True)),
                ('observed_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('text_status', models.CharField(max_length=12)),
                ('page_count', models.PositiveIntegerField(default=0)),
                ('read_allowed', models.BooleanField(default=True)),
                ('report_allowed', models.BooleanField(default=False)),
                ('collector', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('investigation', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.investigation')),
                ('previous', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='osint.acquisition')),
                ('source_reference', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='osint.evidencereference')),
            ],
            options={
                'ordering': ('-created_at', '-pk'),
            },
        ),
        migrations.CreateModel(
            name='SourceAnchor',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(max_length=8)),
                ('page', models.PositiveIntegerField(null=True)),
                ('start', models.PositiveIntegerField(null=True)),
                ('end', models.PositiveIntegerField(null=True)),
                ('quote', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('acquisition', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.acquisition')),
            ],
        ),
        migrations.CreateModel(
            name='SourcePage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.PositiveIntegerField()),
                ('text', models.TextField()),
                ('acquisition', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.acquisition')),
            ],
        ),
        migrations.AddConstraint(
            model_name='acquisition',
            constraint=models.UniqueConstraint(fields=('investigation', 'request_id'), name='osint_unique_capture_request'),
        ),
        migrations.AddConstraint(
            model_name='acquisition',
            constraint=models.UniqueConstraint(fields=('investigation', 'series', 'version'), name='osint_unique_capture_version'),
        ),
        migrations.AddConstraint(
            model_name='sourcepage',
            constraint=models.UniqueConstraint(fields=('acquisition', 'number'), name='osint_unique_capture_page'),
        ),
        migrations.RunSQL(
            sql="""
                CREATE FUNCTION osint_preserve_source() RETURNS trigger AS $$
                BEGIN
                    IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'osint_acquisition' THEN
                        IF (to_jsonb(NEW) - ARRAY['read_allowed', 'report_allowed'])
                            = (to_jsonb(OLD) - ARRAY['read_allowed', 'report_allowed']) THEN
                            RETURN NEW;
                        END IF;
                    END IF;
                    RAISE EXCEPTION 'A preserved source record is immutable';
                END;
                $$ LANGUAGE plpgsql;
                CREATE TRIGGER osint_preserve_receipt BEFORE UPDATE OR DELETE ON osint_acquisition
                    FOR EACH ROW EXECUTE FUNCTION osint_preserve_source();
                CREATE TRIGGER osint_preserve_page BEFORE UPDATE OR DELETE ON osint_sourcepage
                    FOR EACH ROW EXECUTE FUNCTION osint_preserve_source();
                CREATE TRIGGER osint_preserve_anchor BEFORE UPDATE OR DELETE ON osint_sourceanchor
                    FOR EACH ROW EXECUTE FUNCTION osint_preserve_source();
            """,
            reverse_sql="""
                DROP TRIGGER osint_preserve_anchor ON osint_sourceanchor;
                DROP TRIGGER osint_preserve_page ON osint_sourcepage;
                DROP TRIGGER osint_preserve_receipt ON osint_acquisition;
                DROP FUNCTION osint_preserve_source();
            """,
        ),
    ]
