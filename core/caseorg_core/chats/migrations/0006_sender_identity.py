# Sender identity (Teams email / Entra ID) and a lookup index for message ids. Additive only.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('chats', '0005_message_external_id'),
    ]

    operations = [
        migrations.AddField(
            model_name='chatparticipant',
            name='handle',
            field=models.CharField(blank=True, help_text='Account identity when the export gives one (Teams: email, else Entra ID)', max_length=320),
        ),
        migrations.AddField(
            model_name='participantmapping',
            name='handle',
            field=models.CharField(blank=True, max_length=320),
        ),
        migrations.AddIndex(
            model_name='chatmessage',
            index=models.Index(condition=models.Q(('external_id', ''), _negated=True), fields=['run', 'external_id'], name='chat_msg_external'),
        ),
    ]
