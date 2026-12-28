"""Who asks in a correspondence request, and "Not a request" for one added by mistake. Only adds."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('register', '0012_pleading_endings'),
    ]

    operations = [
        migrations.AddField(
            model_name='correspondencerequest',
            name='asked_by',
            field=models.CharField(blank=True, choices=[('you', 'You'), ('them', 'Them')], db_default='', default='', max_length=8),
        ),
        migrations.AlterField(
            model_name='correspondencerequestactivity',
            name='kind',
            field=models.CharField(choices=[('draft', 'Draft'), ('dispatch', 'Dispatched copy'), ('acknowledgment', 'Acknowledgment'), ('response', 'Response'), ('partial', 'Partial response recorded'), ('close', 'Closed'), ('reopen', 'Reopened'), ('not_request', 'Not a request')], max_length=16),
        ),
    ]
