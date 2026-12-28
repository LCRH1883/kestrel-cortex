# Audio and video transcripts: mark checked (by whom, when) and word corrections as an overlay (expand only).

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0022_evidence_details_and_placeholders"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="mediatranscript",
            name="word_edits",
            field=models.JSONField(blank=True, default=dict,
                                   help_text='{"<segment>:<word>": "corrected text"}; what was heard stays in segments'),
        ),
        migrations.AddField(
            model_name="mediatranscript",
            name="checked_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name="+", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="mediatranscript",
            name="checked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
