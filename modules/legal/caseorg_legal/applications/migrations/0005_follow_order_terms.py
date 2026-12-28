import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('applications', '0004_order_term_pinpoint'),
    ]

    operations = [
        migrations.AddField(
            model_name='orderterm',
            name='changed_by',
            field=models.ForeignKey(blank=True, help_text="The term of a later order that took this one's place", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='changes', to='applications.orderterm'),
        ),
        migrations.AddField(
            model_name='orderterm',
            name='done_on',
            field=models.DateField(blank=True, help_text='The day it was done, as a person recorded it', null=True),
        ),
        migrations.AddField(
            model_name='orderterm',
            name='due_basis',
            field=models.CharField(blank=True, db_default='', default='', help_text='Where the date comes from (court_calendar/due.py)', max_length=12),
        ),
        migrations.AddField(
            model_name='orderterm',
            name='due_basis_note',
            field=models.CharField(blank=True, db_default='', default='', help_text='How a worked-out date was worked out', max_length=300),
        ),
        migrations.AddField(
            model_name='orderterm',
            name='due_counted_from',
            field=models.DateField(blank=True, help_text='The day a worked-out date was counted from', null=True),
        ),
        migrations.AddField(
            model_name='orderterm',
            name='summary',
            field=models.CharField(blank=True, db_default='', default='', help_text='A short sentence for lists; blank shows the exact words', max_length=240),
        ),
        migrations.AlterField(
            model_name='orderterm',
            name='status',
            field=models.CharField(choices=[('active', 'Active'), ('complied', 'Complied'), ('breach_alleged', 'Breach alleged'), ('extended', 'Extended'), ('varied', 'Varied'), ('stayed', 'Stayed'), ('satisfied', 'Satisfied'), ('appealed', 'Appealed'), ('replaced', 'Replaced'), ('set_aside', 'Set aside')], default='active', max_length=20),
        ),
    ]
