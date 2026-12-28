from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ai', '0023_requirement_and_person_note_proposals'),
    ]

    operations = [
        migrations.AddField(
            model_name='aiquestion',
            name='left_out',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='documentsummary',
            name='left_out',
            field=models.JSONField(blank=True, default=list, help_text='Places kept from the AI (services/left_out.py)'),
        ),
    ]
