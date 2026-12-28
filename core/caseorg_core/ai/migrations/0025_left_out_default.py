from django.db import migrations, models


class Migration(migrations.Migration):
    """An app from before 0024 can still save a question or a summary while an update runs."""

    dependencies = [
        ('ai', '0024_left_out'),
    ]

    operations = [
        migrations.AlterField(
            model_name='aiquestion',
            name='left_out',
            field=models.JSONField(blank=True, db_default=[], default=list),
        ),
        migrations.AlterField(
            model_name='documentsummary',
            name='left_out',
            field=models.JSONField(blank=True, db_default=[], default=list, help_text='Places kept from the AI (services/left_out.py)'),
        ),
    ]
