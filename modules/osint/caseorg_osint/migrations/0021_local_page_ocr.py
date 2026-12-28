import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('osint', '0020_journal_and_visual_citations'),
    ]

    operations = [
        migrations.AddField(
            model_name='searchhit',
            name='visual_page',
            field=models.PositiveIntegerField(null=True),
        ),
        migrations.CreateModel(
            name='VisualReading',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.PositiveIntegerField()),
                ('preview_sha256', models.CharField(max_length=64)),
                ('text', models.TextField()),
                ('lines', models.JSONField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('acquisition', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.acquisition')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('acquisition', 'number'), name='osint_visual_reading')],
            },
        ),
        migrations.RunSQL(
            "CREATE TRIGGER osint_preserve_visual BEFORE UPDATE OR DELETE ON osint_visualreading "
            "FOR EACH ROW EXECUTE FUNCTION osint_preserve_source()",
            "DROP TRIGGER osint_preserve_visual ON osint_visualreading",
        ),
    ]
