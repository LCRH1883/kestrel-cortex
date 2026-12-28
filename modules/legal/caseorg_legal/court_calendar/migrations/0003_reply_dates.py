"""Reply dates: the document to reply to, who must reply, and where the date comes from. Additive; old dates keep empty."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('cases', '0012_membership'),
        ('court_calendar', '0002_court_date_source'),
        ('register', '0012_pleading_endings'),
    ]

    operations = [
        migrations.AddField(
            model_name='courtdate',
            name='basis',
            field=models.CharField(blank=True, db_default='', default='', help_text='court, document, agreed or worked_out (due.py); empty: nobody has said', max_length=12),
        ),
        migrations.AddField(
            model_name='courtdate',
            name='basis_note',
            field=models.CharField(blank=True, db_default='', default='', help_text='The order, page, letter or rule', max_length=300),
        ),
        migrations.AddField(
            model_name='courtdate',
            name='counted_event',
            field=models.ForeignKey(blank=True, help_text='The recorded step that day comes from, e.g. service', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='register.proceduralevent'),
        ),
        migrations.AddField(
            model_name='courtdate',
            name='counted_from',
            field=models.DateField(blank=True, help_text='The day a worked-out date was counted from', null=True),
        ),
        migrations.AddField(
            model_name='courtdate',
            name='reply_party',
            field=models.ForeignKey(blank=True, help_text='Who must reply', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='cases.proceedingparty'),
        ),
        migrations.AddField(
            model_name='courtdate',
            name='reply_to',
            field=models.ForeignKey(blank=True, help_text='The court document to reply to', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reply_dates', to='register.documentfamily'),
        ),
    ]
